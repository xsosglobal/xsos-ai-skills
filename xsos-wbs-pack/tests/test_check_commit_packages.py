"""check_commit_packages.py 的用例：规则本身 + 造真 git 仓库跑端到端（含开关文件）。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/check_commit_packages.py"
SPEC = spec_from_file_location("check_commit_packages", SCRIPT)
check = module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(check)

WBS = (
    "# WBS\n\n| wp_id | title_cn | type |\n|---|---|---|\n"
    "| WP-BE-001 | 一 | backend |\n| WP-FE-002 | 二 | frontend |\n"
)
KNOWN = check.known_packages(WBS)
CODE = ["internal/app.go"]
DOCS = ["docs/wbs/02-wbs.md"]


class RuleTest(unittest.TestCase):
    def test_known_packages_reads_table_rows_only(self):
        self.assertEqual(KNOWN, {"WP-BE-001", "WP-FE-002"})
        self.assertEqual(check.known_packages("见 WP-BE-009\n"), set())

    def test_code_commit_with_known_package_passes(self):
        self.assertEqual(check.commit_problems("feat(WP-BE-001): 加字段\n", CODE, KNOWN), [])

    def test_code_commit_without_package_fails(self):
        problems = check.commit_problems("fix: 修个 bug\n", CODE, KNOWN)
        self.assertEqual(len(problems), 1)
        self.assertIn("没写包号", problems[0])

    def test_docs_only_commit_is_skipped(self):
        self.assertEqual(check.commit_problems("docs: 改文案\n", DOCS, KNOWN), [])
        self.assertEqual(check.commit_problems("chore: 空提交\n", [], KNOWN), [])

    def test_other_repo_package_alone_does_not_satisfy_code_commit(self):
        problems = check.commit_problems("feat(WP-BE-999): x\n", CODE, KNOWN)
        self.assertEqual(len(problems), 1)
        self.assertIn("都不在本仓库", problems[0])

    def test_mentioning_other_repo_packages_is_fine(self):
        msg = "feat(WP-BE-001): 对接 discussion 的 WP-FS-037\n"
        self.assertEqual(check.commit_problems(msg, CODE, KNOWN), [])
        self.assertEqual(check.commit_problems("docs: 记录 WP-FS-037 的联动\n", DOCS, KNOWN), [])

    def test_package_pattern_does_not_match_inside_longer_ids(self):
        self.assertEqual(check.WP_RE.findall("XWP-BE-001 WP-BE-0012 WP-BE-001"), ["WP-BE-0012", "WP-BE-001"])

    def test_bug_fix_with_work_package_passes(self):
        msg = "fix(WP-BE-001): 修复\n\nBug-Fix: BUG-60F08645390F\nWork-Package: WP-BE-001\n"
        self.assertEqual(check.commit_problems(msg, CODE, KNOWN), [])

    def test_bug_fix_without_work_package_fails(self):
        msg = "fix(WP-BE-001): 修复\n\nBug-Fix: BUG-60F08645390F\n"
        problems = check.commit_problems(msg, CODE, KNOWN)
        self.assertEqual(len(problems), 1)
        self.assertIn("Work-Package", problems[0])

    def test_bug_fix_value_must_be_twelve_upper_hex(self):
        for value in ("BUG-60f08645390f", "BUG-123", "60F08645390F", ""):
            msg = f"fix(WP-BE-001): x\n\nBug-Fix: {value}\nWork-Package: WP-BE-001\n"
            problems = check.commit_problems(msg, CODE, KNOWN)
            self.assertTrue(any("Bug-Fix" in p for p in problems), value)

    def test_bug_fix_may_name_several_bugs(self):
        msg = "fix(WP-BE-001): x\n\nBug-Fix: BUG-60F08645390F, BUG-E0A3CE5C4B2F\nWork-Package: WP-BE-001\n"
        self.assertEqual(check.commit_problems(msg, CODE, KNOWN), [])

    def test_work_package_trailer_must_name_known_package(self):
        msg = "fix(WP-BE-001): x\n\nBug-Fix: BUG-60F08645390F\nWork-Package: WP-BE-777\n"
        problems = check.commit_problems(msg, CODE, KNOWN)
        self.assertTrue(any("Work-Package 尾注的包号不在" in p for p in problems))

REQ = (
    "# 需求\n\n## WP-BE-001 一\n\n- 来源：BUG-504831A9907E\n- 提出人：质量部\n\n"
    "## WP-FE-002 二\n\n- 来源：内部：产品负责人定\n"
)
SOURCES = check.bug_sources(REQ, WBS)
FIX = "fix(WP-BE-001): 修\n\nBug-Fix: BUG-504831A9907E\nWork-Package: WP-BE-001\n"


class BugSourceRuleTest(unittest.TestCase):
    """WP-QA-001：来源是 BUG 的包，代码提交必须带列全的 Bug-Fix 与对应 Work-Package 尾注。"""

    def problems(self, message, paths=CODE, sources=SOURCES):
        return check.commit_problems(message, paths, KNOWN, sources=sources)

    def test_bug_sourced_package_requires_trailer(self):
        problems = self.problems("fix(WP-BE-001): 修")
        self.assertEqual(len(problems), 1)
        self.assertIn("WP-BE-001 的来源是 BUG-504831A9907E", problems[0])
        self.assertIn("Bug-Fix: BUG-504831A9907E 和 Work-Package: WP-BE-001", problems[0])
        self.assertEqual(self.problems(FIX), [])

    def test_bug_trailer_must_list_all_sources(self):
        sources = {"WP-BE-001": ["BUG-504831A9907E", "BUG-FCC1FFA0F90E"]}
        problems = self.problems(FIX, sources=sources)
        self.assertEqual(len(problems), 1)
        self.assertIn("缺 Bug-Fix 尾注里的 BUG-FCC1FFA0F90E", problems[0])
        both = FIX.replace("Bug-Fix: BUG-504831A9907E", "Bug-Fix: BUG-504831A9907E, BUG-FCC1FFA0F90E")
        self.assertEqual(self.problems(both, sources=sources), [])

    def test_bug_trailer_needs_matching_work_package(self):
        message = "fix(WP-BE-001): 修\n\nBug-Fix: BUG-504831A9907E\nWork-Package: WP-FE-002\n"
        problems = self.problems(message)
        self.assertEqual(len(problems), 1)
        self.assertIn("缺 Work-Package: WP-BE-001 尾注", problems[0])

    def test_non_bug_or_docs_only_commits_unaffected(self):
        self.assertEqual(self.problems("feat(WP-FE-002): 内部来源"), [])
        self.assertEqual(self.problems("docs(WP-BE-001): 立包", paths=DOCS), [])
        self.assertEqual(self.problems("fix(WP-BE-001): 修", sources={}), [])
        # 正文里顺带提到修 BUG 的包，标题与尾注点名的是别的包：不要求那个 BUG 的尾注。
        self.assertEqual(self.problems("feat(WP-FE-002): 前端\n\n沿用 WP-BE-001 的接口"), [])

    def test_source_lookup_order(self):
        wbs = WBS.replace("| WP-BE-001 | 一 | backend |", "| WP-BE-001 | 一，来源：BUG-AAAAAAAAAAAA。另见 BUG-BBBBBBBBBBBB | backend |")
        wbs = wbs.replace("| WP-FE-002 | 二 | frontend |", "| WP-FE-002 | 来源：BUG-CCCCCCCCCCCC | frontend |")
        # 01 有小节时只看小节：WP-BE-001 取 01 的编号，WP-FE-002 小节写内部来源，不回落到 02。
        self.assertEqual(check.bug_sources(REQ, wbs), {"WP-BE-001": ["BUG-504831A9907E"]})
        # 01 没有小节时读 02 该行「来源：」到第一个句号。
        self.assertEqual(check.bug_sources("", wbs), {"WP-BE-001": ["BUG-AAAAAAAAAAAA"], "WP-FE-002": ["BUG-CCCCCCCCCCCC"]})
        # 来源是「内部」、背景里顺带提到 BUG 编号；或 BUG 编号在第一个句号之后：都不算。
        internal = "## WP-BE-001 一\n\n- 来源：内部：产品负责人定（起因 BUG-504831A9907E 漏尾注）。\n"
        self.assertEqual(check.bug_sources(internal, WBS), {})
        later = "## WP-BE-001 一\n\n- 来源：会议纪要。另见 BUG-504831A9907E\n"
        self.assertEqual(check.bug_sources(later, WBS), {})
        # 两处都没有来源行：不要求尾注。
        self.assertEqual(check.bug_sources("", WBS), {})


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
        self.git("init", "-q", "-b", "main")
        self.write("docs/wbs/02-wbs.md", WBS)
        self.commit("docs: init pack")
        self.git("branch", "base")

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

    def run_script(self):
        return subprocess.run([sys.executable, str(SCRIPT), "base..HEAD", "--pack", str(self.repo / "docs/wbs")], cwd=self.repo, capture_output=True, text=True)

    def test_clean_range_passes(self):
        self.commit("feat(WP-BE-001): 代码", "internal/a.go")
        self.commit("docs: 只改文档", "docs/wbs/CHANGELOG.md")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("通过", result.stdout)

    def test_missing_package_only_warns_without_switch(self):
        self.commit("fix: 没写包号", "internal/a.go")
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertIn("提示，不失败", result.stdout)

    def test_missing_package_blocks_with_switch(self):
        self.write("docs/wbs/commit-check.enabled", "")
        self.commit("docs: 开启提交包号检查")
        self.commit("fix: 没写包号", "internal/a.go")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("没写包号", result.stderr)

    def test_merge_commits_are_skipped(self):
        self.write("docs/wbs/commit-check.enabled", "")
        self.commit("docs: 开启")
        self.git("checkout", "-q", "-b", "side")
        self.commit("feat(WP-FE-002): 前端", "web/a.ts")
        self.git("checkout", "-q", "main")
        self.commit("feat(WP-BE-001): 后端", "internal/b.go")
        self.git("merge", "-q", "--no-ff", "side", "-m", "Merge branch side")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_package_added_in_same_range_is_known(self):
        self.write("docs/wbs/commit-check.enabled", "")
        self.write("docs/wbs/02-wbs.md", WBS + "| WP-BE-003 | 三 | backend |\n")
        self.commit("docs(WP-BE-003): 立包")
        self.commit("feat(WP-BE-003): 实现", "internal/c.go")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_package_table_is_read_from_range_tip_not_worktree(self):
        self.write("docs/wbs/02-wbs.md", WBS + "| WP-BE-004 | 四 | backend |\n")
        self.commit("docs(WP-BE-004): 立包")
        self.commit("feat(WP-BE-004): 实现", "internal/d.go")
        tip = self.git("rev-parse", "HEAD").strip()
        # 工作树回到旧的 02-wbs.md（模拟本机陈旧工作区），按末端提交读仍能认出 WP-BE-004。
        self.git("checkout", "-q", "base")
        self.write("docs/wbs/commit-check.enabled", "")
        result = subprocess.run([sys.executable, str(SCRIPT), f"base..{tip}", "--pack", str(self.repo / "docs/wbs")], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_rule3_respects_enable_file(self):
        self.write("docs/wbs/01-requirements.md", REQ)
        self.commit("docs(WP-BE-001): 立包")
        self.commit("fix(WP-BE-001): 没带尾注", "internal/e.go")
        warned = self.run_script()
        self.assertEqual(warned.returncode, 0)
        self.assertIn("BUG-504831A9907E", warned.stdout)
        self.write("docs/wbs/commit-check.enabled", "")
        self.commit("docs: 开启提交包号检查")
        blocked = self.run_script()
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("Bug-Fix: BUG-504831A9907E 和 Work-Package: WP-BE-001", blocked.stderr)
        self.git("reset", "-q", "--hard", "base")
        self.write("docs/wbs/01-requirements.md", REQ)
        self.write("docs/wbs/commit-check.enabled", "")
        self.commit("docs(WP-BE-001): 立包")
        self.commit(FIX, "internal/e.go")
        self.assertEqual(self.run_script().returncode, 0)


if __name__ == "__main__":
    unittest.main()
