"""发布登记脚本（record_release.py）的测试——对应基线 S9 与 WP-REL-002 双写。用本地假的需求讨论与 WBS 中心接口，不联网。"""
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import importlib.util
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "record_release.py"
_spec = importlib.util.spec_from_file_location("record_release", SCRIPT)
record_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(record_release)


class Fake(BaseHTTPRequestHandler):
    posts, latest, status = [], {}, 200
    # WBS 中心（路径前缀 /wbs）：收到的请求、返回码与返回体
    wbs_posts, wbs_status, wbs_reply = [], 201, {"release_id": 1, "existing": False}

    def log_message(self, *a):
        pass

    def reply(self, code, value):
        data = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if Fake.status != 200:
            return self.reply(Fake.status, {"error": "down"})
        v = Fake.latest.get("version")
        self.reply(200, {"items": [{**Fake.latest}] if v else []})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/wbs/"):
            Fake.wbs_posts.append({"path": self.path, "auth": self.headers.get("Authorization"), **body})
            return self.reply(Fake.wbs_status, Fake.wbs_reply)
        Fake.posts.append({"auth": self.headers.get("Authorization"), **body})
        self.reply(Fake.status, {"ok": True})


def sh(cwd, *args):
    return subprocess.run(list(args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class RecordReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/api/v1/discussion"
        cls.wbs_url = f"http://127.0.0.1:{cls.server.server_port}/wbs"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Fake.posts, Fake.latest, Fake.status = [], {}, 200
        Fake.wbs_posts, Fake.wbs_status, Fake.wbs_reply = [], 201, {"release_id": 1, "existing": False}
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.home = Path(tempfile.mkdtemp())  # 本机记录与钥匙文件都放临时目录，不碰真实 ~/.xsos
        self.addCleanup(shutil.rmtree, self.home, True)
        self.log = self.home / "dual-write.jsonl"
        sh(self.repo, "git", "init", "-q", "-b", "develop")
        sh(self.repo, "git", "config", "user.name", "t")
        sh(self.repo, "git", "config", "user.email", "t@t")
        sh(self.repo, "git", "remote", "add", "origin", "git@github.com:xsosglobal/xsos-admin.git")
        (self.repo / "docs" / "wbs").mkdir(parents=True)
        (self.repo / "docs" / "wbs" / "02-wbs.md").write_text("| wp_id | t |\n|---|---|\n| WP-BE-001 | a |\n| WP-BE-002 | b |\n")
        self.commit("init")
        self.base = sh(self.repo, "git", "rev-parse", "HEAD")

    def commit(self, msg):
        (self.repo / "f").write_text(msg)
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-qm", msg)

    def run_(self, *args, key="k", wbs_key=None, wbs_url=None, extra_env=None):
        env = {k: v for k, v in os.environ.items()
               if k not in ("XSOS_RELEASE_KEY", "XSOS_WBS_KEY", "XSOS_WBS_KEY_FILE", "GITHUB_STEP_SUMMARY")}
        if key:
            env["XSOS_RELEASE_KEY"] = key
        if wbs_key:
            env["XSOS_WBS_KEY"] = wbs_key
        env["XSOS_WBS_URL"] = wbs_url or self.wbs_url
        env["XSOS_WBS_KEY_FILE"] = str(self.home / "missing.key")
        env["XSOS_DUAL_WRITE_LOG"] = str(self.log)
        env.update(extra_env or {})
        p = subprocess.run([sys.executable, str(SCRIPT), "--repo-dir", str(self.repo), "--url", self.url, *args],
                           capture_output=True, text=True, env=env)
        return p.returncode, p.stdout, p.stderr

    def log_lines(self):
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []

    def test_packages_since_last_release(self):
        """按上次登记的版本算差：尾注和 feat(WP-…) 标题都认，别的提交里提到的包号不算。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): 发布登记\n\nWork-Package: WP-BE-211")
        self.commit("fix: 修一下\n\n前端部分归 WP-FE-263\n\nWork-Package: WP-BE-209")
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 0, err)
        post = Fake.posts[-1]
        self.assertEqual(post["packages"], ["WP-BE-209", "WP-BE-211"])
        self.assertEqual(post["environment"], "test")
        self.assertEqual(post["repo"], "xsos-admin")
        self.assertEqual(post["version"], sh(self.repo, "git", "rev-parse", "HEAD"))
        self.assertEqual(post["auth"], "Bearer k")

    def test_first_release_counts_all_packages(self):
        """第一次登记：按这个版本 02-wbs 里已有的包算。"""
        code, out, err = self.run_("--env", "production")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-001", "WP-BE-002"])

    def test_failure_only_warns(self):
        """登记失败只告警、退出码 0；--strict 才失败。没有密钥也只告警。"""
        Fake.status = 503
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 0)
        self.assertIn("不影响发布", err)
        code, *_ = self.run_("--env", "test", "--strict")
        self.assertEqual(code, 1)
        Fake.status = 200
        code, out, err = self.run_("--env", "test", key="")
        self.assertEqual(code, 0)
        self.assertIn("没有发布登记密钥", err)
        self.assertEqual(Fake.posts, [])

    def test_dry_run_does_not_post(self):
        Fake.latest = {"version": self.base}
        self.commit("x\n\nWork-Package: WP-BE-300")
        code, out, err = self.run_("--env", "test", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["packages"], ["WP-BE-300"])
        self.assertEqual(Fake.posts, [])

    def test_rollback_records_version_only(self):
        """上次登记的版本不在这次的历史里（回滚），不猜包，只登记版本。"""
        self.commit("later\n\nWork-Package: WP-BE-400")
        Fake.latest = {"version": sh(self.repo, "git", "rev-parse", "HEAD")}
        code, out, err = self.run_("--env", "production", "--version", self.base)
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], [])
        self.assertIn("回滚", json.loads(out)["note"])

    def test_merge_pr_subjects_from_release_branch(self):
        """发布分支 cherry-pick -m 1 过来的合并提交：标题是 Merge pull request，包号只在分支名里。"""
        Fake.latest = {"version": self.base}
        sh(self.repo, "git", "checkout", "-qb", "feature/WP-BE-349-device-admin-enroller")
        self.commit("实现设备管理员录入")
        sh(self.repo, "git", "checkout", "-q", "develop")
        sh(self.repo, "git", "merge", "-q", "--no-ff", "feature/WP-BE-349-device-admin-enroller", "-m",
           "Merge pull request #683 from xsosglobal/feature/WP-BE-349-device-admin-enroller")
        merge = sh(self.repo, "git", "rev-parse", "HEAD")
        sh(self.repo, "git", "checkout", "-qb", "master", self.base)
        sh(self.repo, "git", "cherry-pick", "-m", "1", merge)
        self.assertEqual(sh(self.repo, "git", "log", "-1", "--format=%s"),
                         "Merge pull request #683 from xsosglobal/feature/WP-BE-349-device-admin-enroller")
        self.commit("Merge pull request #685 from xsosglobal/release/WP-BE-348-349-face-enroll")
        self.commit("Merge pull request #12 from xsosglobal/chore/sync-develop-main")
        self.commit("release(WP-BE-350,WP-FE-120): 模板说明")
        code, out, err = self.run_("--env", "production")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-348", "WP-BE-349", "WP-BE-350", "WP-FE-120"])


class DualWriteTest(RecordReleaseTest):
    """WP-REL-002：写完需求讨论后同一份登记写 WBS 中心；WBS 中心失败不挡旧台账、不改退出码。"""

    # 父类的用例不在这里重复跑
    test_packages_since_last_release = test_first_release_counts_all_packages = None
    test_failure_only_warns = test_dry_run_does_not_post = test_rollback_records_version_only = None
    test_merge_pr_subjects_from_release_branch = None

    def shipped(self):
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): 发布登记\n\nWork-Package: WP-BE-211")

    def test_dual_write_both_sides_same_record(self):
        self.shipped()
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        legacy, wbs = Fake.posts[-1], Fake.wbs_posts[-1]
        self.assertEqual(wbs["path"], "/wbs/ledger/releases")
        self.assertEqual(wbs["auth"], "Bearer wbsk_secret")
        self.assertEqual(wbs["repo"], "xsos-admin")
        self.assertEqual((wbs["environment"], wbs["version"], wbs["packages"]),
                         (legacy["environment"], legacy["version"], legacy["packages"]))
        at = datetime.datetime.strptime(legacy["deployedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        self.assertEqual(wbs["deployed_at_ms"], int(at.timestamp() * 1000))
        self.assertEqual(set(wbs) - {"path", "auth"}, {"repo", "environment", "version", "deployed_at_ms", "packages"})
        self.assertEqual(json.loads(out)["wbsCenter"]["status"], "ok")
        self.assertIn("WBS 中心：已登记", err)

    def test_wbs_unreachable_legacy_still_recorded(self):
        self.shipped()
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret", wbs_url="http://127.0.0.1:9/wbs")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-211"])
        self.assertIn("WBS 中心双写失败（不影响发布与需求讨论登记）", err)
        self.assertIn("未连上", err)

    def test_wbs_401_legacy_still_recorded(self):
        self.shipped()
        Fake.wbs_status, Fake.wbs_reply = 401, {"error": "钥匙无效"}
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(Fake.posts), 1)
        self.assertIn("WBS 中心双写失败", err)
        self.assertIn("HTTP 401", err)
        self.assertIn("钥匙无效", err)

    def test_wbs_422_lists_unknown_packages(self):
        self.shipped()
        Fake.wbs_status = 422
        Fake.wbs_reply = {"error": "这些包号还没在该仓库的快照里立包", "unknown_packages": ["WP-BE-211"]}
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertIn("HTTP 422", err)
        self.assertIn("WP-BE-211", err)
        self.assertEqual(json.loads(out)["wbsCenter"]["status"], "failed")

    def test_strict_ignores_wbs_failure(self):
        self.shipped()
        Fake.wbs_status, Fake.wbs_reply = 500, {"error": "boom"}
        code, out, err = self.run_("--env", "test", "--strict", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertIn("WBS 中心双写失败", err)

    def test_legacy_failure_rules_unchanged(self):
        """需求讨论登记失败：照旧只告警退出 0，--strict 退出 1；WBS 中心照写。"""
        Fake.latest = {"version": self.base}
        self.commit("x\n\nWork-Package: WP-BE-300")

        class LegacyPostFails(Fake):
            def do_POST(self):
                if self.path.startswith("/wbs/"):
                    return Fake.do_POST(self)
                self.rfile.read(int(self.headers["Content-Length"]))
                self.reply(503, {"error": "down"})

        server = HTTPServer(("127.0.0.1", 0), LegacyPostFails)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        env = {"XSOS_WBS_URL": base + "/wbs"}
        args = [sys.executable, str(SCRIPT), "--repo-dir", str(self.repo), "--url", base + "/api/v1/discussion", "--env", "test"]
        full = {**{k: v for k, v in os.environ.items() if k not in ("XSOS_WBS_KEY_FILE", "GITHUB_STEP_SUMMARY")}, "XSOS_RELEASE_KEY": "k", "XSOS_WBS_KEY": "wbsk_secret",
                "XSOS_DUAL_WRITE_LOG": str(self.log), **env}
        p = subprocess.run(args, capture_output=True, text=True, env=full)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("不影响发布", p.stderr)
        self.assertEqual(Fake.wbs_posts[-1]["packages"], ["WP-BE-300"])
        p = subprocess.run(args + ["--strict"], capture_output=True, text=True, env=full)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.log_lines()[-1]["legacy"]["status"], "failed")

    def test_wbs_key_missing_notice(self):
        self.shipped()
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(Fake.posts), 1)
        self.assertEqual(Fake.wbs_posts, [])
        self.assertIn("WBS 中心没配钥匙", err)
        self.assertEqual(err.count("WBS 中心没配钥匙"), 1)
        self.assertEqual(json.loads(out)["wbsCenter"]["status"], "skipped")

    def test_wbs_key_file_used(self):
        self.shipped()
        f = self.home / "xsos-admin.key"
        f.write_text("wbsk_fromfile\n")
        f.chmod(0o600)
        code, out, err = self.run_("--env", "test", extra_env={"XSOS_WBS_KEY_FILE": str(f)})
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.wbs_posts[-1]["auth"], "Bearer wbsk_fromfile")
        self.assertNotIn("wbsk_fromfile", out + err)

    def test_wbs_key_file_loose_permission_ignored(self):
        self.shipped()
        f = self.home / "xsos-admin.key"
        f.write_text("wbsk_fromfile\n")
        f.chmod(0o644)
        code, out, err = self.run_("--env", "test", extra_env={"XSOS_WBS_KEY_FILE": str(f)})
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.wbs_posts, [])
        self.assertIn("权限太宽", err)

    def test_rerun_same_version_replays_recorded_body(self):
        head = sh(self.repo, "git", "rev-parse", "HEAD")
        Fake.latest = {"version": head, "packages": ["WP-BE-500", "WP-BE-501"], "deployedAt": "2026-12-18T01:02:03Z"}
        Fake.wbs_status, Fake.wbs_reply = 200, {"release_id": 7, "existing": True}
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        wbs = Fake.wbs_posts[-1]
        self.assertEqual(wbs["packages"], ["WP-BE-500", "WP-BE-501"])
        self.assertEqual(wbs["deployed_at_ms"], 1797555723000)
        self.assertEqual(json.loads(out)["wbsCenter"]["status"], "existing")
        self.assertIn("重跑", json.loads(out)["note"])

    def test_wbs_repo_name_canonical(self):
        self.shipped()
        code, out, err = self.run_("--env", "test", "--repo", "xsos_admin", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["repo"], "xsos_admin")
        self.assertEqual(Fake.wbs_posts[-1]["repo"], "xsos-admin")

    def test_empty_packages_notice(self):
        """空包清单（回滚）：照发，WBS 中心 400 时提示等 WP-FS-005，不算告警。"""
        self.commit("later\n\nWork-Package: WP-BE-400")
        Fake.latest = {"version": sh(self.repo, "git", "rev-parse", "HEAD")}
        Fake.wbs_status, Fake.wbs_reply = 400, {"error": "packages 必须是 1～500 个包号"}
        code, out, err = self.run_("--env", "production", "--version", self.base, wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.wbs_posts[-1]["packages"], [])
        self.assertIn("WBS 中心暂不收空包清单", err)
        self.assertNotIn("::warning::WBS", err)

    def test_dual_write_log_line(self):
        self.shipped()
        summary = self.home / "summary.md"
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret", extra_env={"GITHUB_STEP_SUMMARY": str(summary)})
        self.assertEqual(code, 0, err)
        line = self.log_lines()[-1]
        self.assertEqual((line["repo"], line["canonicalRepo"], line["environment"]), ("xsos-admin", "xsos-admin", "test"))
        self.assertEqual(line["packages"], 1)
        self.assertEqual(line["legacy"]["status"], "ok")
        self.assertEqual(line["wbsCenter"]["status"], "ok")
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
        self.assertIn("WBS 中心 ok", summary.read_text(encoding="utf-8"))
        self.assertIn("wbsCenter", json.loads(out))

    def test_dry_run_sends_nothing_both_sides(self):
        self.shipped()
        code, out, err = self.run_("--env", "test", "--dry-run", key="", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts, [])
        self.assertEqual(Fake.wbs_posts, [])
        wbs = json.loads(out)["wbsCenter"]
        self.assertEqual(wbs["status"], "dry_run")
        self.assertEqual(wbs["body"]["repo"], "xsos-admin")
        self.assertFalse(self.log.exists())

    def test_keys_never_printed(self):
        self.shipped()
        for status, reply in [(201, {"release_id": 1}), (401, {"error": "钥匙无效"}), (422, {"error": "x", "unknown_packages": ["WP-BE-211"]})]:
            Fake.wbs_status, Fake.wbs_reply = status, reply
            code, out, err = self.run_("--env", "test", key="relkey_secret", wbs_key="wbsk_secret")
            for secret in ("relkey_secret", "wbsk_secret"):
                self.assertNotIn(secret, out + err)
                self.assertNotIn(secret, self.log.read_text(encoding="utf-8"))

class PackagesInSubjectTest(unittest.TestCase):
    """标题解析：只认类型前缀括号和合并 PR 标题里的分支名，其余标题和正文提到的包号都不算。"""

    def check(self, subject, expected):
        self.assertEqual(sorted(record_release.packages_in_subject(subject)), expected, subject)

    def test_existing_type_prefix_unchanged(self):
        self.check("feat(WP-BE-211): 发布登记", ["WP-BE-211"])
        self.check("fix(WP-FE-263) 修一下", ["WP-FE-263"])
        self.check("fix: 修一下 WP-BE-209", [])
        self.check("feat(portal): 提到 WP-BE-209", [])
        self.check("feat(WP-BE-211-x): 不是整段包号", [])

    def test_type_prefix_with_several_ids(self):
        self.check("release(WP-BE-348,WP-BE-349): 人脸录入", ["WP-BE-348", "WP-BE-349"])
        self.check("docs(WP-BE-348,WP-BE-349,WP-BE-350): 更新说明", ["WP-BE-348", "WP-BE-349", "WP-BE-350"])
        self.check("docs(WP-BE-348, WP-FE-120): 带空格", ["WP-BE-348", "WP-FE-120"])

    def test_merge_pr_feature_branch(self):
        self.check("Merge pull request #683 from xsosglobal/feature/WP-BE-349-device-admin-enroller", ["WP-BE-349"])
        self.check("Merge pull request #692 from xsosglobal/release/WP-BE-350-template-help", ["WP-BE-350"])
        self.check("Merge pull request #671 from xsosglobal/release/1123-WP-BE-336-continuous-print", ["WP-BE-336"])

    def test_merge_pr_release_branch_compressed_numbers(self):
        self.check("Merge pull request #685 from xsosglobal/release/WP-BE-348-349-face-enroll", ["WP-BE-348", "WP-BE-349"])
        self.check("Merge pull request #1 from o/release/WP-BE-348-349-350", ["WP-BE-348", "WP-BE-349", "WP-BE-350"])
        self.check("Merge pull request #1 from o/release/WP-BE-348-WP-FE-120-x", ["WP-BE-348", "WP-FE-120"])

    def test_compressed_numbers_stop_at_words(self):
        """压缩写法只吃完整的 3～5 位数字段：-2fa、-349x、6 位数字、单词都不当包号。"""
        self.check("Merge pull request #1 from o/feature/WP-BE-348-2fa-login", ["WP-BE-348"])
        self.check("Merge pull request #1 from o/feature/WP-BE-348-349x", ["WP-BE-348"])
        self.check("Merge pull request #1 from o/feature/WP-BE-348-123456", ["WP-BE-348"])
        self.check("Merge pull request #1 from o/feature/WP-BE-348-v2-12", ["WP-BE-348"])

    def test_merge_pr_without_package_is_empty(self):
        self.check("Merge pull request #12 from xsosglobal/chore/sync-develop-main", [])
        self.check("Merge pull request #13 from xsosglobal/develop", [])
        self.check("Merge branch 'feature/WP-BE-349-x' into develop", [])


if __name__ == "__main__":
    unittest.main()
