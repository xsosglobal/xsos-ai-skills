"""三个提交检查共用 docs/wbs/package-exempt-paths.txt（WP-RULE-016）：规则 + 三个脚本端到端。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

SCRIPTS = Path(__file__).parents[1] / "scripts"
SPEC = spec_from_file_location("package_exempt_paths", SCRIPTS / "package_exempt_paths.py")
exempt = module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(exempt)

WBS = "# WBS\n\n| wp_id | title_cn | type | owner | status |\n|---|---|---|---|---|\n| WP-BE-001 | 一 | backend | a | todo |\n"


class ExemptPathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x", "PR_TITLE": "docs: 改交接文档"}
        self.git("init", "-q", "-b", "main")
        self.write("docs/wbs/02-wbs.md", WBS)
        self.write("docs/wbs/commit-check.enabled", "")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def start(self, exempt_text=None):
        if exempt_text is not None:
            self.write("docs/wbs/package-exempt-paths.txt", exempt_text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs: init pack")
        self.git("branch", "base")
        self.git("checkout", "-q", "-b", "work")
        # 改 docs/ 之下、但不在 docs/wbs/ 里的交接文档，提交不写包号
        self.write("docs/handoff/x.md", "交接")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs: 改交接文档")

    def run_all(self):
        cmds = {
            "commit": [sys.executable, str(SCRIPTS / "check_commit_packages.py"), "base..HEAD", "--pack", "docs/wbs"],
            "registered": [sys.executable, str(SCRIPTS / "check_package_registered.py"), "base..HEAD", "docs/wbs"],
            "single": [sys.executable, str(SCRIPTS / "check_pr_single_package.py"), "base..HEAD", "docs/wbs"],
        }
        return {k: subprocess.run(v, cwd=self.repo, env=self.env, capture_output=True, text=True) for k, v in cmds.items()}

    def test_parse_rules(self):
        self.assertEqual(exempt.parse_exempt_paths("# 注释\n\ndocs/wbs/\ndocs/README.md  # 单个文件\n"),
                         ("docs/wbs/", "docs/README.md"))
        self.assertTrue(exempt.is_exempt("docs/wbs/02-wbs.md", ("docs/wbs/",)))
        self.assertFalse(exempt.is_exempt("docs/wbsx/a.md", ("docs/wbs/",)))
        self.assertFalse(exempt.is_exempt("docs/README.md.bak", ("docs/README.md",)))
        self.assertTrue(exempt.needs_package(["rules/a.md"]))
        self.assertFalse(exempt.needs_package(["docs/a.md"]))

    def test_exempt_paths_shared(self):
        # 没有清单：默认 docs/，交接文档不算代码，三项都过
        self.start()
        for name, r in self.run_all().items():
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")

    def test_exempt_paths_narrowed_blocks_all_three(self):
        # 清单收窄到 docs/wbs/：同一个改动在三个脚本里都成了代码，没写包号全部失败
        self.start("docs/wbs/\n")
        for name, r in self.run_all().items():
            self.assertEqual(r.returncode, 1, f"{name}: {r.stdout}")

    def test_exempt_paths_read_from_base(self):
        # PR 里删掉收窄清单不能自己放宽：以目标分支上的版本为准
        self.start("docs/wbs/\n")
        (self.repo / "docs/wbs/package-exempt-paths.txt").unlink()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs: 删掉清单")
        for name, r in self.run_all().items():
            self.assertEqual(r.returncode, 1, f"{name}: {r.stdout}")

    def test_exempt_paths_outside_docs_fail(self):
        with self.assertRaises(ValueError):
            exempt.parse_exempt_paths("docs/wbs/\napps/\n")
        for bad in ("/docs/", "docs/../apps/", "docsx/", "README.md"):
            with self.assertRaises(ValueError):
                exempt.parse_exempt_paths(bad + "\n")
        # 清单放宽到 docs/ 以外：三个脚本都退出 1（提交包号检查不管开没开闸）
        (self.repo / "docs/wbs/commit-check.enabled").unlink()
        self.start("docs/\napps/\n")
        for name, r in self.run_all().items():
            self.assertEqual(r.returncode, 1, f"{name}: {r.stdout}")
            self.assertIn("docs/", r.stderr)


if __name__ == "__main__":
    unittest.main()
