"""check_package_task.py 的用例：造真 git 仓库端到端跑。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/check_package_task.py"
HEAD = "| wp_id | title_cn | status | scope |\n|---|---|---|---|\n"
OLD = "| WP-BE-001 | 旧包 | todo | 旧 |\n"
SOURCE = "- 来源：内部：现场发现显示不对\n"
TASK = "- 所属任务：T-0004\n"


class PackageTaskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.pack = self.repo / "docs/wbs"
        self.pack.mkdir(parents=True)
        self.git("init", "-q", "-b", "develop")
        self.write("02-wbs.md", "# WBS\n\n" + HEAD + OLD)
        self.write("01-requirements.md", "# 需求\n\n## WP-BE-001 旧包\n\n- 旧。\n")

    def git(self, *args):
        ident = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER")
                 for key, value in (("NAME", "t"), ("EMAIL", "t@x"))}
        subprocess.run(["git", *args], cwd=self.repo, env={**os.environ, **ident}, check=True, capture_output=True)

    def write(self, name, text):
        (self.pack / name).write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")

    def base(self, enabled=True):
        if enabled:
            self.write("package-task.enabled", "")
        self.commit()
        self.git("branch", "base")

    def add(self, section="", scope="新", wp="WP-FE-002"):
        self.write("02-wbs.md", "# WBS\n\n" + HEAD + OLD + f"| {wp} | 新包 | todo | {scope} |\n")
        if section is not None:
            self.write("01-requirements.md",
                       f"# 需求\n\n## {wp} 新包\n\n{section}\n## WP-BE-001 旧包\n\n- 旧。\n")
        self.commit()

    def check(self, rev_range="base..HEAD", pack=None):
        done = subprocess.run([sys.executable, str(SCRIPT), rev_range, str(pack or self.pack)],
                              cwd=self.repo, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def test_complete_package_passes(self):
        self.base()
        self.add(SOURCE + TASK)
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("新包 1 个", out)

    def test_new_package_without_task_fails(self):
        self.base()
        self.add(SOURCE)
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("WP-FE-002", out)
        self.assertIn("- 所属任务：T-0001", out)

    def test_task_only_in_scope_fails(self):
        self.base()
        self.add(None, scope="来源：内部：现场发现；所属任务：T-0004")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("没有「## WP-FE-002 标题」", out)
        self.assertIn("范围里不算", out)

    def test_new_package_without_source_fails(self):
        self.base()
        self.add(TASK)
        self.assertIn("缺来源", self.check()[1])
        self.add("- 来源：REQ-001\n" + TASK)
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("无法反查", out)

    def test_schema2_source_refs_count_as_source(self):
        self.base()
        self.add("- source_refs: `SRC-001`\n" + TASK)
        self.assertEqual(self.check()[0], 0)

    def test_bad_or_multiple_tasks_fail(self):
        self.base()
        for line in ("T-1", "T-0000", "T-00012", "任务中心", "见 T-0004", "T-0004、T-0005", "", "T-0004\n- 所属任务：T-0004"):
            with self.subTest(line=line):
                self.add(SOURCE + f"- 所属任务：{line}\n")
                self.assertEqual(self.check()[0], 1)
        self.add(SOURCE + "- 所属任务：T-0004（玄枢任务中心）\n")
        self.assertEqual(self.check()[0], 0)

    def test_existing_package_ignored(self):
        self.base()
        self.write("02-wbs.md", "# WBS\n\n" + HEAD + OLD.replace("todo", "done"))
        self.commit()
        code, out = self.check()
        self.assertEqual(code, 0)
        self.assertIn("新包 0 个", out)

    def test_switch_removed_in_pr_still_blocks(self):
        self.base()
        (self.pack / "package-task.enabled").unlink()
        self.add(SOURCE)
        self.assertEqual(self.check()[0], 1)

    def test_switch_added_in_pr_blocks(self):
        self.base(enabled=False)
        self.write("package-task.enabled", "")
        self.add(SOURCE)
        self.assertEqual(self.check()[0], 1)

    def test_disabled_only_warns(self):
        self.base(enabled=False)
        self.add(SOURCE)
        code, out = self.check()
        self.assertEqual(code, 0)
        self.assertIn("提示", out)
        self.assertIn("WP-FE-002", out)

    def test_reads_commits_not_worktree(self):
        self.base()
        self.add(SOURCE)
        path = self.pack / "01-requirements.md"
        path.write_text(path.read_text(encoding="utf-8").replace(SOURCE, SOURCE + TASK), encoding="utf-8")
        self.assertEqual(self.check()[0], 1)

    def test_git_error_fails(self):
        self.base()
        self.add(SOURCE + TASK)
        for bad in ("nosuchref..HEAD", "HEAD", "base...HEAD", "..HEAD", "base..", "--all..HEAD"):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.check(f"{bad}")[0], 0)
        with tempfile.TemporaryDirectory() as outside:
            self.assertEqual(self.check(pack=outside)[0], 1)


if __name__ == "__main__":
    unittest.main()
