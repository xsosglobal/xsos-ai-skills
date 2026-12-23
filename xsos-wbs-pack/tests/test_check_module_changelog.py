"""check_module_changelog.py 的用例：造真 git 仓库，经命令行跑（WP-QA-002）。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/check_module_changelog.py"
SWITCH = "docs/wbs/module-changelog-check.enabled"
HEAD_LINE = "# CHANGELOG\n\n2026-12-22 之前的记录见 docs/wbs/CHANGELOG.md。\n"


class ModuleChangelogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
        self.git("init", "-q", "-b", "main")
        self.write("docs/wbs/02-wbs.md", "# WBS\n")
        self.write("CHANGELOG.md", HEAD_LINE)
        self.write("src/app.py", "x = 1\n")
        self.commit("init")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def append(self, path, text):
        self.write(path, (self.repo / path).read_text(encoding="utf-8") + text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def enable(self):
        self.write(SWITCH, "")
        self.commit("docs: 开模块变化日志检查")

    def branch(self):
        self.git("branch", "-f", "base")
        self.git("checkout", "-q", "-b", "work")

    def check(self, rev_range="base..HEAD"):
        return subprocess.run([sys.executable, str(SCRIPT), rev_range], cwd=self.repo, env=self.env,
                              capture_output=True, text=True)

    def test_code_without_root_changelog_fails(self):
        self.enable()
        self.branch()
        self.write("src/app.py", "x = 2\n")
        self.commit("feat(WP-BE-001): 改代码")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/app.py", r.stderr)
        self.assertIn("没改根目录 CHANGELOG.md", r.stderr)
        self.assertIn("（WP-BE-123）", r.stderr)

    def test_code_with_root_changelog_passes(self):
        self.enable()
        self.branch()
        self.write("src/app.py", "x = 2\n")
        self.append("CHANGELOG.md", "\n## 2026-12-22\n\n- 材料对照表可以按牌号筛选。（WP-BE-001）\n")
        self.commit("feat(WP-BE-001): 改代码并记变化日志")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("通过", r.stdout)
        # 新建根目录 CHANGELOG.md 也算（仓库原来没有这个文件）
        self.git("checkout", "-q", "main")
        self.git("rm", "-q", "CHANGELOG.md")
        self.commit("chore: 去掉旧文件")
        self.git("branch", "-f", "base")
        self.git("checkout", "-q", "-b", "work2")
        self.write("src/new.go", "package x\n")
        self.write("CHANGELOG.md", HEAD_LINE + "\n- 新增导出。（xsos-apps:WP-FE-002）\n")
        self.commit("feat(WP-FE-002): 新文件")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_non_code_paths_exempt(self):
        self.enable()
        self.branch()
        for path in ("docs/guide/a.txt", "docs/wbs/02-wbs.md", "README.md", "apps/x/NOTES.MD",
                     "tests/fixtures/sample.json", "pkg/__fixtures__/a.yaml", "go/testdata/in.txt",
                     "web/__snapshots__/a.snap", "src/测试 资料/说明.md"):
            self.write(path, "x\n")
        self.commit("docs: 只改文档与夹具")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # 夹具目录名只认整段目录，tests/ 下的普通测试文件、名为 fixtures.py 的文件仍算代码
        self.write("tests/fixtures.py", "x\n")
        self.commit("test(WP-BE-001): 测试")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("tests/fixtures.py", r.stderr)

    def test_changelog_elsewhere_or_deleted_fails(self):
        self.enable()
        self.branch()
        self.write("apps/x/main.py", "y\n")
        self.write("apps/x/CHANGELOG.md", "- 子目录（WP-BE-001）\n")
        self.write("docs/wbs/CHANGELOG.md", "- 开发流水（WP-BE-001）\n")
        self.commit("feat(WP-BE-001): 子目录日志")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("没改根目录 CHANGELOG.md", r.stderr)
        self.git("rm", "-q", "CHANGELOG.md")
        self.commit("chore(WP-BE-001): 删根日志")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("删了根目录 CHANGELOG.md", r.stderr)

    def test_changelog_lines_need_package_id(self):
        self.enable()
        self.branch()
        self.write("src/app.py", "x = 2\n")
        self.append("CHANGELOG.md", "\n- 改了点东西。\n")
        self.commit("feat(WP-BE-001): 日志没写包号")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("没有包号", r.stderr)

    def test_switch_controls_blocking(self):
        # 没开关：只提示，退出码 0
        self.branch()
        self.write("src/app.py", "x = 2\n")
        self.commit("feat(WP-BE-001): 改代码")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("提示，不失败", r.stdout)
        self.assertIn("src/app.py", r.stdout)
        # PR 自己加开关：当场拦截
        self.write(SWITCH, "")
        self.commit("docs: 开开关")
        self.assertEqual(self.check().returncode, 1)
        # 目标分支上有开关，PR 删掉也照样拦截
        self.git("checkout", "-q", "main")
        self.enable()
        self.git("branch", "-f", "base")
        self.git("checkout", "-q", "-b", "work3")
        self.write("src/app.py", "x = 3\n")
        self.git("rm", "-q", SWITCH)
        self.commit("feat(WP-BE-001): 删开关")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_merge_base_and_bad_range(self):
        self.enable()
        self.branch()
        self.write("docs/a.txt", "a\n")
        self.commit("docs: 只改文档")
        # 目标分支在分叉后进了代码（没记日志），不算本 PR 的改动
        self.git("checkout", "-q", "base")
        self.write("src/other.py", "z\n")
        self.commit("feat: 目标分支后来进的代码")
        self.git("checkout", "-q", "work")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # 把目标分支合进来也不算
        self.git("merge", "-q", "--no-edit", "base")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for bad in ("base", "base...HEAD", "..HEAD", "nope..HEAD"):
            r = self.check(bad)
            self.assertEqual(r.returncode, 1, f"{bad}: {r.stdout}{r.stderr}")
            self.assertIn("模块变化日志检查失败", r.stderr)


if __name__ == "__main__":
    unittest.main()
