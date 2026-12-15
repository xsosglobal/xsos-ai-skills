"""check_pr_single_package.py 的用例：造真 git 仓库，经命令行跑（PR 标题走环境变量）。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/check_pr_single_package.py"

WBS = (
    "# WBS\n\n| wp_id | title_cn | type | owner | status |\n|---|---|---|---|---|\n"
    "| WP-BE-001 | 一 | backend | a | todo |\n| WP-FE-002 | 二 | frontend | a | todo |\n"
)


class PrSinglePackageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
        for key in ("PR_TITLE", "PR_BASE", "PR_HEAD"):
            self.env.pop(key, None)
        self.git("init", "-q", "-b", "main")
        self.write("docs/wbs/02-wbs.md", WBS)
        self.commit("docs: init pack")
        self.git("branch", "base")
        self.git("checkout", "-q", "-b", "work")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message, path=None):
        if path:
            self.write(path, message)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def check(self, title=None, base=None, head=None, rev_range="base..HEAD", extra=()):
        env = dict(self.env)
        if title is not None:
            env["PR_TITLE"] = title
        if base is not None:
            env["PR_BASE"] = base
        if head is not None:
            env["PR_HEAD"] = head
        return subprocess.run([sys.executable, str(SCRIPT), rev_range, "docs/wbs", *extra],
                              cwd=self.repo, env=env, capture_output=True, text=True)

    def test_multiple_packages_fail(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        self.commit("feat(WP-FE-002): 前端", "web/a.ts")
        r = self.check("feat(WP-BE-001): 两件事")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("WP-BE-001", r.stderr)
        self.assertIn("WP-FE-002", r.stderr)
        self.assertIn("must link exactly one package", r.stderr)
        # 一个提交同时点名两个包也算多个
        self.git("reset", "-q", "--hard", "base")
        self.commit("feat(WP-BE-001): x\n\nWork-Package: WP-BE-001\nWork-Package: WP-FE-002", "internal/b.go")
        self.assertEqual(self.check("feat(WP-BE-001): x").returncode, 1)

    def test_single_package_pass(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        self.commit("fix: 补测试\n\nWork-Package: WP-BE-001", "internal/a_test.go")
        r = self.check("feat(WP-BE-001): 后端加字段")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("passed", r.stdout)
        # 跨仓库引用不计数，本仓库仍只有一个包
        self.commit("feat(WP-BE-001): y\n\nWork-Package: xsos-delivery-control:WP-RULE-016", "internal/c.go")
        self.assertEqual(self.check("feat(WP-BE-001): 后端加字段").returncode, 0)

    def test_title_missing_package_fail(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        r = self.check("后端加字段")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PR 标题没写包号", r.stderr)
        self.assertIn("names no package", r.stderr)

    def test_title_mismatch_fail(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        r = self.check("feat(WP-FE-002): 标题写错包")
        self.assertEqual(r.returncode, 1)
        self.assertIn("must match", r.stderr)

    def test_foreign_only_fail(self):
        self.commit("feat: 实现\n\nWork-Package: xsos-delivery-control:WP-RULE-016", "internal/a.go")
        r = self.check("feat(xsos-delivery-control:WP-RULE-016): 实现")
        self.assertEqual(r.returncode, 1)
        self.assertIn("only foreign packages", r.stderr)
        # 没有 WBS pack 的仓库（规则源本身）允许只引用别的仓库的包
        (self.repo / "docs/wbs/02-wbs.md").unlink()
        self.assertEqual(self.check("feat(xsos-delivery-control:WP-RULE-016): 实现").returncode, 0)

    def test_docs_only_pass(self):
        self.write("docs/wbs/02-wbs.md", WBS + "| WP-BE-050 | 新 | backend | a | todo |\n| WP-BE-051 | 新 | backend | a | todo |\n")
        self.commit("docs(wbs): 立包 WP-BE-050、WP-BE-051")
        self.commit("docs(wbs): WP-BE-001 改 review", "docs/wbs/CHANGELOG.md")
        self.assertEqual(self.check("docs(wbs): 立包两个包").returncode, 0)
        self.assertEqual(self.check("").returncode, 0)

    def test_release_pr_pass(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        self.commit("feat(WP-FE-002): 前端", "web/a.ts")
        self.assertEqual(self.check("release: 发布", base="main", head="develop").returncode, 0)
        self.assertEqual(self.check("release: 发布", base="main", head="release/2026-12-15").returncode, 0)
        # 只认 develop、release/* 合到 main；其他组合照常检查
        self.assertEqual(self.check("release: 发布", base="main", head="feature/x").returncode, 1)
        self.assertEqual(self.check("release: 发布", base="develop", head="release/x").returncode, 1)

    def test_missing_title_arg_fail(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        r = self.check(None)
        self.assertEqual(r.returncode, 1)
        self.assertIn("PR title missing", r.stderr)
        # 纯文档 PR 取不到标题也失败，不静默通过
        self.git("reset", "-q", "--hard", "base")
        self.commit("docs: x", "docs/wbs/CHANGELOG.md")
        self.assertEqual(self.check(None).returncode, 1)
        # 标题经参数传入同样有效；标题里的 shell 字符原样当文字
        r = self.check(None, extra=("--pr-title", "$(echo injected) 后端"))
        self.assertEqual(r.returncode, 0)

    def test_git_error_fail(self):
        self.commit("feat(WP-BE-001): 后端", "internal/a.go")
        r = self.check("feat(WP-BE-001): x", rev_range="nosuchref..HEAD")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nosuchref", r.stderr)
        # 不在 git 仓库里跑：git 出错，失败并说明
        with tempfile.TemporaryDirectory() as empty:
            env = {**self.env, "PR_TITLE": "feat(WP-BE-001): x", "GIT_CEILING_DIRECTORIES": str(Path(empty).parent)}
            r = subprocess.run([sys.executable, str(SCRIPT), "base..HEAD", "docs/wbs"], cwd=empty, env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("git", r.stderr)
        r = self.check("feat(WP-BE-001): x", rev_range="HEAD")
        self.assertEqual(r.returncode, 1)
        self.assertIn("<base_ref>..HEAD", r.stderr)


if __name__ == "__main__":
    unittest.main()
