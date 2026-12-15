"""check_package_registered.py 的用例：规则本身 + 造真 git 仓库端到端（ls-remote 注入，不联网）。"""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/check_package_registered.py"
SPEC = spec_from_file_location("check_package_registered", SCRIPT)
check = module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(check)

WBS = (
    "# WBS\n\n| wp_id | title_cn | type | owner | status |\n|---|---|---|---|---|\n"
    "| WP-BE-001 | 一 | backend | a | todo |\n| WP-FE-002 | 二 | frontend | a | done |\n"
    "| WP-BE-003 | 三 | backend | a | proposed |\n| WP-BE-004 | 四 | backend | a | cancelled |\n"
)
STATUSES = check.parse_wbs_statuses(WBS)
CODE = ["internal/app.go"]
DOCS = ["docs/wbs/02-wbs.md"]


def problems(msg, paths=CODE, check_refs=False, refs=()):
    return check.commit_problems(msg, paths, STATUSES, "origin/develop", check_refs, lambda wp: wp in refs)


class RuleTest(unittest.TestCase):
    def test_parse_statuses_by_header(self):
        self.assertEqual(STATUSES["WP-BE-001"], "todo")
        self.assertEqual(STATUSES["WP-BE-003"], "proposed")
        self.assertEqual(len(STATUSES), 4)

    def test_registered_todo_package_passes(self):
        self.assertEqual(problems("feat(WP-BE-001): 加字段\n"), [])

    def test_trailer_package_passes(self):
        self.assertEqual(problems("feat: 加字段\n\nWork-Package: WP-FE-002\n"), [])

    def test_unregistered_package_fails_with_both_languages(self):
        out = problems("feat(WP-BE-099): x\n")
        self.assertEqual(len(out), 1)
        self.assertIn("还没有", out[0])
        self.assertIn("is not in 02-wbs.md", out[0])

    def test_proposed_and_cancelled_fail(self):
        self.assertIn("proposed", problems("feat(WP-BE-003): x\n")[0])
        self.assertIn("cancelled", problems("feat(WP-BE-004): x\n")[0])

    def test_docs_only_commit_skipped(self):
        self.assertEqual(problems("docs(wbs): 立包 WP-BE-099\n", DOCS), [])

    def test_no_package_on_code_commit_fails(self):
        self.assertEqual(len(problems("fix: 没写包号\n")), 1)

    def test_prefixed_cross_repo_package_is_skipped(self):
        self.assertEqual(problems("feat: 规则实现\n\nWork-Package: xsos-delivery-control:WP-RULE-015\n"), [])

    def test_prefixed_plus_local_still_checks_local(self):
        msg = "feat(WP-BE-099): x\n\nWork-Package: xsos-delivery-control:WP-RULE-015\n"
        self.assertEqual(len(problems(msg)), 1)

    def test_body_mentions_do_not_count(self):
        self.assertEqual(len(problems("fix: 修\n\n对接 WP-BE-001 的做法\n")), 1)

    def test_check_refs_requires_reservation(self):
        self.assertEqual(len(problems("feat(WP-BE-001): x\n", check_refs=True, refs=())), 1)
        self.assertEqual(problems("feat(WP-BE-001): x\n", check_refs=True, refs=("WP-BE-001",)), [])
        self.assertEqual(problems("feat(WP-BE-001): x\n", check_refs=False, refs=()), [])


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
        self.git("init", "-q", "-b", "main")
        self.write("docs/wbs/02-wbs.md", WBS)
        self.commit("docs: init pack")
        self.git("branch", "base")
        self.git("checkout", "-q", "-b", "work")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message, path=None):
        if path:
            self.write(path, message)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def run_check(self, refs=None):
        ls = (lambda wp: wp in refs) if refs is not None else None
        return check.run("base..HEAD", self.repo / "docs/wbs", refs is not None, ls)

    def test_registered_code_passes(self):
        self.commit("feat(WP-BE-001): 代码", "internal/a.go")
        self.assertEqual(self.run_check(), [])

    def test_same_pr_registration_and_code_is_blocked(self):
        self.write("docs/wbs/02-wbs.md", WBS + "| WP-BE-050 | 新 | backend | a | todo |\n")
        self.commit("docs(wbs): 立包 WP-BE-050")
        self.commit("feat(WP-BE-050): 代码", "internal/a.go")
        failures = self.run_check()
        self.assertEqual(len(failures), 1)
        self.assertIn("WP-BE-050", failures[0][2][0])

    def test_registration_only_pr_passes(self):
        self.write("docs/wbs/02-wbs.md", WBS + "| WP-BE-050 | 新 | backend | a | todo |\n")
        self.commit("docs(wbs): 立包 WP-BE-050")
        self.assertEqual(self.run_check(), [])

    def test_check_refs_end_to_end(self):
        self.commit("feat(WP-BE-001): 代码", "internal/a.go")
        self.assertEqual(len(self.run_check(refs=set())), 1)
        self.assertEqual(self.run_check(refs={"WP-BE-001"}), [])

    def test_merge_commits_are_skipped(self):
        self.git("checkout", "-q", "-b", "side", "base")
        self.commit("feat(WP-BE-001): 侧枝", "web/a.ts")
        self.git("checkout", "-q", "work")
        self.git("merge", "-q", "--no-ff", "-m", "Merge branch side", "side")
        self.assertEqual(self.run_check(), [])

    def test_cli_exit_codes(self):
        import sys
        self.commit("feat(WP-BE-099): 没立包", "internal/a.go")
        r = subprocess.run([sys.executable, str(SCRIPT), "base..HEAD", str(self.repo / "docs/wbs")], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("package-registered check failed", r.stderr)
        r = subprocess.run([sys.executable, str(SCRIPT), "nosuchref..HEAD", str(self.repo / "docs/wbs")], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
