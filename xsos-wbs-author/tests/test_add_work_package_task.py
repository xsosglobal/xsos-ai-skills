"""立包 spec 的所属任务（WP-QA-003）。"""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("author_fixture", Path(__file__).with_name("test_add_work_package.py"))
fixture = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fixture
spec.loader.exec_module(fixture)


class OwningTaskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def add(self, pack, data):
        done = subprocess.run([sys.executable, str(fixture.SCRIPT), str(pack), "--spec", "-", "--no-id-ledger"],
                              input=json.dumps(data, ensure_ascii=False), capture_output=True, text=True,
                              env={**fixture.os.environ, "XSOS_SKILLS_SKIP_UPDATE_CHECK": "1"})
        return done.returncode, done.stdout + done.stderr

    def test_task_line_written(self):
        pack = fixture.make_pack(self.root / "docs/wbs")
        code, out = self.add(pack, {**fixture.MINIMAL_SPEC, "task": "T-0004", "proposer": "测试"})
        self.assertEqual(code, 0, out)
        self.assertIn("- 来源：REQ-3A7F0C21B9E4\n- 所属任务：T-0004\n- 提出人：测试\n",
                      (pack / "01-requirements.md").read_text(encoding="utf-8"))

    def test_task_line_written_schema2(self):
        pack = fixture.make_v2_pack(self.root / "docs/wbs")
        module = fixture.load()
        writes, wp_id = module.build(pack, {**fixture.V2_SPEC, "task": "T-0004"})
        section = writes[pack / "01-requirements.md"].split(f"## {wp_id} ", 1)[1]
        self.assertRegex(section, r"- source_refs: `SRC-\d+`\n- 所属任务：T-0004\n")

    def test_task_required_when_enabled(self):
        pack = fixture.make_pack(self.root / "docs/wbs")
        (pack / "package-task.enabled").write_text("", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in pack.iterdir()}
        for value in (None, "", "T-1", "T-0000", "玄枢", ["T-0004"]):
            with self.subTest(value=value):
                code, out = self.add(pack, {**fixture.MINIMAL_SPEC, "task": value})
                self.assertNotEqual(code, 0)
                self.assertIn("任务", out)
        self.assertEqual(before, {p.name: p.read_bytes() for p in pack.iterdir()})

    def test_task_optional_when_disabled(self):
        pack = fixture.make_pack(self.root / "docs/wbs")
        code, out = self.add(pack, fixture.MINIMAL_SPEC)
        self.assertEqual(code, 0, out)
        self.assertIn("`task` 没填", out)


if __name__ == "__main__":
    unittest.main()
