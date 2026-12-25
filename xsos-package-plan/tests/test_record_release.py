"""发布登记脚本（record_release.py）的测试——对应基线 S9、WP-REL-002 双写与 WP-REL-001 计入规则。
用本地假的需求讨论与 WBS 中心接口，不联网。"""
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
import re
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "record_release.py"
_spec = importlib.util.spec_from_file_location("record_release", SCRIPT)
record_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(record_release)


class Fake(BaseHTTPRequestHandler):
    posts, latest, status, gets = [], {}, 200, []
    # WBS 中心（路径前缀 /wbs）：收到的请求、返回码与返回体
    wbs_posts, wbs_status, wbs_reply = [], 201, {"release_id": 1, "existing": False}
    # WBS 中心快照（WP-REL-005）：收到的快照、返回码与返回体；known 不为 None 时照真实规则判发布——
    # 包号要在某个快照的 02-wbs 里出现过，否则 422（known 是镜像补齐已有快照里的包）。order 记两类请求的先后。
    snap_posts, snap_status, snap_reply, known, order = [], 201, {"snapshot_id": 1, "existing": False}, None, []

    def log_message(self, *a):
        pass

    def reply(self, code, value):
        data = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        Fake.gets.append(self.path)
        if Fake.status != 200:
            return self.reply(Fake.status, {"error": "down"})
        v = Fake.latest.get("version")
        self.reply(200, {"items": [{**Fake.latest}] if v else []})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/wbs/ledger/snapshots"):
            Fake.order.append("snapshot")
            Fake.snap_posts.append({"path": self.path, "auth": self.headers.get("Authorization"), **body})
            if Fake.known is not None and Fake.snap_status in (200, 201):
                Fake.known |= set(re.findall(r"WP-[A-Z]+-\d+", body["files"].get("docs/wbs/02-wbs.md", "")))
            return self.reply(Fake.snap_status, Fake.snap_reply)
        if self.path.startswith("/wbs/"):
            Fake.order.append("release")
            Fake.wbs_posts.append({"path": self.path, "auth": self.headers.get("Authorization"), **body})
            unknown = [p for p in body.get("packages", []) if Fake.known is not None and p not in Fake.known]
            if unknown:
                return self.reply(422, {"error": "这些包号还没在该仓库的快照里立包", "unknown_packages": unknown})
            return self.reply(Fake.wbs_status, Fake.wbs_reply)
        Fake.posts.append({"auth": self.headers.get("Authorization"), **body})
        self.reply(Fake.status, {"ok": True})


def sh(cwd, *args):
    return subprocess.run(list(args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    """公共夹具：临时仓库（远端 xsos-admin）、本地假服务器；默认按流水线调用（GITHUB_ACTIONS=true）。"""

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
        Fake.posts, Fake.latest, Fake.status, Fake.gets = [], {}, 200, []
        Fake.wbs_posts, Fake.wbs_status, Fake.wbs_reply = [], 201, {"release_id": 1, "existing": False}
        Fake.snap_posts, Fake.snap_status, Fake.snap_reply = [], 201, {"snapshot_id": 1, "existing": False}
        Fake.known, Fake.order = None, []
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

    def commit(self, msg, files=None):
        """提交一次；files 给 {路径: 内容}，不给就改根目录的 f（算代码改动）。"""
        for path, text in (files or {"f": msg}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        sh(self.repo, "git", "add", ".")
        sh(self.repo, "git", "commit", "-qm", msg)
        return sh(self.repo, "git", "rev-parse", "HEAD")

    def run_(self, *args, key="k", wbs_key=None, wbs_url=None, extra_env=None, pipeline=True):
        env = {k: v for k, v in os.environ.items()
               if k not in ("XSOS_RELEASE_KEY", "XSOS_WBS_KEY", "XSOS_WBS_KEY_FILE", "GITHUB_STEP_SUMMARY",
                            "GITHUB_ACTIONS", "XSOS_RELEASE_PIPELINE", "XSOS_DISCUSSION_URL")}
        if pipeline:
            env["GITHUB_ACTIONS"] = "true"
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


class RecordReleaseTest(Base):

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

    def diverge(self):
        """主线发过 BE-400；发布分支摘走 BE-401 出了版本；主线又合了 BE-401、BE-402。返回 (发布分支版本, 主线版本)。"""
        start = self.commit("feat(WP-BE-400): a", {"a": "1"})
        pick = self.commit("feat(WP-BE-401): b", {"b": "1"})
        main = self.commit("feat(WP-BE-402): c", {"c": "1"})
        sh(self.repo, "git", "checkout", "-qb", "release/x", start)
        self.commit("chore: 版本号", {"v": "1"})
        sh(self.repo, "git", "cherry-pick", pick)
        return sh(self.repo, "git", "rev-parse", "HEAD"), main

    def test_diverged_release_counts_new_packages(self):
        side, main = self.diverge()
        Fake.latest = {"version": side}
        code, out, err = self.run_("--env", "production", "--version", main)
        self.assertEqual(code, 0, err)
        self.assertIn("WP-BE-402", Fake.posts[-1]["packages"])
        self.assertIn("不在同一条分支", json.loads(out)["note"])

    def test_diverged_release_skips_already_shipped(self):
        """BE-400 在共同历史里、BE-401 已从发布分支发过，都不再记。"""
        side, main = self.diverge()
        Fake.latest = {"version": side}
        self.run_("--env", "production", "--version", main)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-402"])

    def test_rollback_to_diverged_known_version(self):
        side, main = self.diverge()
        packages, note, warning = record_release.packages_since(self.repo, side, main, "", {side, main})
        self.assertEqual((packages, warning), ([], ""))
        self.assertIn("回滚", note)

    def test_unrelated_history_warns(self):
        main = self.commit("feat(WP-BE-400): a", {"a": "1"})
        sh(self.repo, "git", "checkout", "-q", "--orphan", "other")
        other = self.commit("feat(WP-BE-401): b", {"b": "1"})
        for prev in (other, "0" * 40):
            with self.subTest(prev=prev):
                Fake.latest = {"version": prev}
                code, out, err = self.run_("--env", "production", "--version", main)
                self.assertEqual(code, 0, err)
                self.assertEqual(Fake.posts[-1]["packages"], [])
                self.assertIn("::warning::", err)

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


class DualWriteTest(Base):
    """WP-REL-002：写完需求讨论后同一份登记写 WBS 中心；WBS 中心失败不挡旧台账、不改退出码。"""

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
                "GITHUB_ACTIONS": "true",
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
        """WP-REL-001 起两边都写 GitHub 标准名（WP-REL-002 时需求讨论仍写原名）。"""
        self.shipped()
        code, out, err = self.run_("--env", "test", "--repo", "xsos_admin", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["repo"], "xsos-admin")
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

# 校验通过的最小 docs/wbs（同 CI「Self-check」），用来验 validation=passed。
VALID_PACK = {
    "docs/wbs/00-brief.md": "# Brief\n\n## Goal\nsmoke.\n\n## Non-goals\nnone.\n",
    "docs/wbs/01-requirements.md": "# Requirements\n\n## WP-BE-001 smoke\n\n- item.\n",
    "docs/wbs/02-wbs.md": ("# WBS\n\n| wp_id | title_cn | title_en | type | owner | status | depends_on | acceptance_ref | outputs |\n"
                           "|---|---|---|---|---|---|---|---|---|\n"
                           "| WP-BE-001 | 冒烟 | Smoke | backend | owner | todo | none | AC-BE-001 | code |\n"),
    "docs/wbs/06-acceptance.md": "# Acceptance\n\n## AC-BE-001: Smoke\n\nVerification: test.\n",
    **{f"docs/wbs/{f}.md": f"# {f}\n" for f in ("03-page-spec", "04-api-contract", "05-data-contract", "07-risks",
                                                "08-implementation-rules")},
    "docs/wbs/CHANGELOG.md": "# Changelog\n",
    "docs/wbs/OWNERS.md": "# Owners\n",
}


class SnapshotFirstTest(Base):
    """WP-REL-005：写 WBS 中心发布之前，先用同一把钥匙推本次发布提交的 docs/wbs 快照。"""

    def track(self, branch="develop", rev="HEAD"):
        """模拟检出后的远端跟踪分支 origin/<branch>。"""
        sh(self.repo, "git", "update-ref", f"refs/remotes/origin/{branch}", sh(self.repo, "git", "rev-parse", rev))

    def register_and_ship(self, wp="WP-QA-010"):
        """立一个新包（只改 docs/wbs）再提交它的代码，回归 e961e82：WBS 中心已有快照里还没有这个包。"""
        Fake.latest = {"version": self.base}
        Fake.known = {"WP-BE-001", "WP-BE-002"}
        self.commit(f"docs({wp}): 立包", {"docs/wbs/02-wbs.md": f"| wp_id | t |\n|---|---|\n| WP-BE-001 | a |\n"
                                                              f"| WP-BE-002 | b |\n| {wp} | c |\n"})
        return self.commit(f"feat({wp}): 实现\n\nWork-Package: {wp}", {"cmd/x.go": "x"})

    def test_new_package_registered_right_away(self):
        head = self.register_and_ship()
        self.track()
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.order, ["snapshot", "release"])
        snap, rel = Fake.snap_posts[-1], Fake.wbs_posts[-1]
        self.assertEqual((snap["commit"], rel["version"]), (head, head))
        self.assertEqual(snap["auth"], rel["auth"])
        self.assertEqual(snap["auth"], "Bearer wbsk_secret")
        self.assertEqual(rel["packages"], ["WP-QA-010"])
        result = json.loads(out)
        self.assertEqual(result["wbsSnapshot"]["status"], "ok")
        self.assertEqual(result["wbsCenter"]["status"], "ok")
        self.assertIn("WBS 中心：已推快照 develop", err)
        self.assertNotIn("422", err)

    def test_snapshot_body_matches_contract(self):
        Fake.latest = {"version": self.base}
        head = self.commit("feat(WP-BE-001): x\n\nWork-Package: WP-BE-001",
                           {"cmd/x.go": "x", "docs/wbs/initiatives/pur/02-wbs.md": "子包\n",
                            "docs/wbs/notes.txt": "不是 md\n", "docs/other.md": "不在 docs/wbs\n"})
        self.track()
        code, out, err = self.run_("--env", "test", "--repo", "xsos_admin", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        snap = Fake.snap_posts[-1]
        self.assertEqual(snap["path"], "/wbs/ledger/snapshots")
        self.assertEqual(set(snap) - {"path", "auth"}, {"repo", "branch", "commit", "files", "validation"})
        self.assertEqual((snap["repo"], snap["branch"], snap["commit"]), ("xsos-admin", "develop", head))
        self.assertRegex(snap["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(sorted(snap["files"]), ["docs/wbs/02-wbs.md", "docs/wbs/initiatives/pur/02-wbs.md"])
        self.assertEqual(snap["files"]["docs/wbs/02-wbs.md"], (self.repo / "docs/wbs/02-wbs.md").read_text())

    def test_snapshot_validation_reports_validator_result(self):
        """夹具的 docs/wbs 不合规 → failed；换成合规的最小包 → passed。都是校验器的真实结果。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-001): x\n\nWork-Package: WP-BE-001", {"cmd/x.go": "x"})
        self.track()
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts[-1]["validation"], "failed")
        self.commit("feat(WP-BE-001): 合规的包\n\nWork-Package: WP-BE-001", {"cmd/y.go": "y", **VALID_PACK})
        self.track()
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts[-1]["validation"], "passed")
        self.assertEqual(json.loads(out)["wbsSnapshot"]["validation"], "passed")

    def test_snapshot_on_main(self):
        Fake.latest = {"version": self.base}
        head = self.commit("feat(WP-BE-001): x\n\nWork-Package: WP-BE-001", {"cmd/x.go": "x"})
        self.track("main")
        self.track("develop", self.base)  # develop 没有这个提交
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual((Fake.snap_posts[-1]["branch"], Fake.snap_posts[-1]["commit"]), ("main", head))

    def test_snapshot_skipped_off_develop_main(self):
        """本次提交不在 origin/develop、origin/main 上（如 xsos-admin 的 master 发布、门户本机发布分支）：不推、提示、照常写发布。"""
        head = self.register_and_ship()
        self.track("develop", self.base)
        sh(self.repo, "git", "update-ref", "refs/remotes/origin/master", head)
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts, [])
        self.assertIn("不在 origin/develop、origin/main 上", err)
        self.assertEqual(json.loads(out)["wbsSnapshot"]["status"], "skipped")
        self.assertEqual(Fake.order, ["release"])
        self.assertEqual(len(Fake.posts), 1)

    def split_pack(self, bad=False):
        """清单分在两个目录、没有根目录那份，远端只有 master（xsos-iot-agent 的样子）。"""
        sh(self.repo, "git", "rm", "-q", "-r", "docs/wbs")
        files = {f"docs/wbs/{d}/{k.rsplit('/', 1)[1]}": v.replace("BE-001", f"BE-00{n}")
                 for n, d in ((1, "label"), (2, "print")) for k, v in VALID_PACK.items()}
        if bad:
            del files["docs/wbs/print/00-brief.md"]
        head = self.commit("feat(WP-BE-002): 打印\n\nWork-Package: WP-BE-002", {"cmd/x.go": "x", **files})
        Fake.latest = {"version": self.base}
        Fake.known = None
        self.track("master")
        return head, files

    def test_split_pack_on_master(self):
        head, files = self.split_pack()
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.order, ["snapshot", "release"])
        snap = Fake.snap_posts[-1]
        self.assertEqual((snap["branch"], snap["commit"]), ("master", head))
        self.assertEqual(sorted(snap["files"]), sorted(files))
        self.assertEqual(Fake.wbs_posts[-1]["packages"], ["WP-BE-002"])

    def test_split_pack_validation(self):
        for bad, want in ((False, "passed"), (True, "failed")):
            with self.subTest(bad=bad):
                sh(self.repo, "git", "checkout", "-q", "-f", "--detach", self.base)
                self.split_pack(bad)
                code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
                self.assertEqual(code, 0, err)
                self.assertEqual(Fake.snap_posts[-1]["validation"], want)

    def test_no_pack_skips_snapshot(self):
        sh(self.repo, "git", "rm", "-q", "-r", "docs/wbs")
        self.commit("feat(WP-BE-001): x\n\nWork-Package: WP-BE-001", {"cmd/x.go": "x", "docs/wbs/a/b/02-wbs.md": "太深不认\n"})
        Fake.latest = {"version": self.base}
        self.track("master")
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts, [])
        self.assertIn("没有 docs/wbs/02-wbs.md", err)
        self.assertEqual(Fake.order, ["release"])

    def test_snapshot_uses_branch_tip_when_behind(self):
        """回退到旧提交（或发布期间 develop 又合了提交）：推 develop 最新头，不推旧提交，免得最近快照倒回去。"""
        old = self.commit("feat(WP-BE-001): x\n\nWork-Package: WP-BE-001", {"cmd/x.go": "x"})
        tip = self.commit("feat(WP-BE-002): y\n\nWork-Package: WP-BE-002", {"cmd/y.go": "y"})
        self.track()
        Fake.latest = {"version": tip}
        code, out, err = self.run_("--env", "test", "--version", old, wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts[-1]["commit"], tip)
        self.assertEqual(Fake.wbs_posts[-1]["version"], old)
        self.assertIn("不是最新头", err)

    def test_snapshot_failure_only_warns(self):
        self.register_and_ship()
        self.track()
        Fake.known = None
        for status, reply in [(401, {"error": "钥匙无效"}), (500, {"error": "boom"})]:
            Fake.snap_status, Fake.snap_reply = status, reply
            for extra in ([], ["--strict"]):
                code, out, err = self.run_("--env", "test", *extra, wbs_key="wbsk_secret")
                self.assertEqual(code, 0, err)
                self.assertIn("WBS 中心推快照失败（不影响发布与需求讨论登记）", err)
                self.assertIn(f"HTTP {status}", err)
                self.assertEqual(json.loads(out)["wbsCenter"]["status"], "ok")
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret", wbs_url="http://127.0.0.1:9/wbs")
        self.assertEqual(code, 0, err)
        self.assertIn("WBS 中心推快照失败", err)
        self.assertIn("未连上", err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-QA-010"])  # 需求讨论照常登记
        self.assertEqual(Fake.order.count("release"), 4)  # 快照失败也照样写发布

    def test_snapshot_existing_is_ok(self):
        self.register_and_ship()
        self.track()
        Fake.known = None
        Fake.snap_status, Fake.snap_reply = 200, {"snapshot_id": 3, "existing": True}
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["wbsSnapshot"]["status"], "existing")
        self.assertNotIn("推快照失败", err)
        self.assertIn("已有，幂等", err)

    def test_multi_app_snapshot_whole_repo(self):
        self.use_remote_apps()
        self.commit("feat(WP-BE-064): 图库\n\nWork-Package: WP-BE-064", {"apps/gallery/x.go": "x",
                                                                        "docs/wbs/02-wbs.md": "| wp_id | t |\n|---|---|\n| WP-BE-064 | g |\n"})
        self.track()
        code, out, err = self.run_("--env", "test", "--app", "gallery", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        snap = Fake.snap_posts[-1]
        self.assertNotIn("app", snap)
        self.assertEqual(snap["repo"], "xsos-apps")
        self.assertIn("docs/wbs/02-wbs.md", snap["files"])
        self.assertEqual(Fake.wbs_posts[-1]["app"], "gallery")

    def use_remote_apps(self):
        sh(self.repo, "git", "remote", "set-url", "origin", "git@github.com:xsosglobal/xsos-apps.git")
        Fake.latest = {"version": self.commit("init apps", {"apps/gallery/README.md": "g"})}

    def test_snapshot_dry_run_and_no_key(self):
        self.register_and_ship()
        self.track()
        code, out, err = self.run_("--env", "test", "--dry-run", key="", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts, [])
        snap = json.loads(out)["wbsSnapshot"]
        self.assertEqual((snap["status"], snap["branch"]), ("dry_run", "develop"))
        self.assertEqual(snap["files"], 1)
        code, out, err = self.run_("--env", "test")  # 没钥匙：不推，「没配钥匙」只提示一次
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.snap_posts, [])
        self.assertEqual(err.count("WBS 中心没配钥匙"), 1)
        self.assertEqual(json.loads(out)["wbsSnapshot"]["status"], "skipped")

    def test_snapshot_logged_keys_never_printed(self):
        self.register_and_ship()
        self.track()
        summary = self.home / "summary.md"
        for status, reply in [(201, {"snapshot_id": 1}), (401, {"error": "钥匙无效"})]:
            Fake.snap_status, Fake.snap_reply = status, reply
            code, out, err = self.run_("--env", "test", key="relkey_secret", wbs_key="wbsk_secret",
                                       extra_env={"GITHUB_STEP_SUMMARY": str(summary)})
            self.assertEqual(code, 0, err)
            for secret in ("relkey_secret", "wbsk_secret"):
                self.assertNotIn(secret, out + err)
                self.assertNotIn(secret, self.log.read_text(encoding="utf-8"))
                self.assertNotIn(secret, summary.read_text(encoding="utf-8"))
        lines = self.log_lines()
        self.assertEqual([l["wbsSnapshot"]["status"] for l in lines], ["ok", "failed"])
        self.assertIn("WBS 中心快照 ok", summary.read_text(encoding="utf-8"))


WBS_ONLY = {"docs/wbs/02-wbs.md": "立包\n", "docs/wbs/01-requirements.md": "需求\n"}


class DefaultWbsUrlTest(unittest.TestCase):
    """WP-REL-004：双写目标缺省是 WBS 中心生产，XSOS_WBS_URL 可覆盖。只看拼出的地址，不联网。"""

    BODY = {"repo": "xsos-wbs", "environment": "test", "version": "a" * 40, "packages": [], "deployedAt": "2026-12-21T07:00:00Z"}

    def capture(self, env):
        seen = []

        class Resp:
            status = 201

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"release_id": 1, "existing": false}'

        def fake_urlopen(req, timeout=None):
            seen.append(req.full_url)
            return Resp()

        old = record_release.urllib.request.urlopen
        saved = {k: os.environ.get(k) for k in ("XSOS_WBS_URL", "XSOS_WBS_KEY")}
        try:
            record_release.urllib.request.urlopen = fake_urlopen
            os.environ.pop("XSOS_WBS_URL", None)
            os.environ.update(env)
            out = record_release.write_wbs(dict(self.BODY), dry_run=False)
        finally:
            record_release.urllib.request.urlopen = old
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(out["status"], "ok", out)
        return seen

    def test_default_wbs_url_is_production(self):
        self.assertEqual(record_release.DEFAULT_WBS_URL, "https://platform.szsyforging.com/api/v1/discussion/wbs-center")
        seen = self.capture({"XSOS_WBS_KEY": "wbsk_test"})
        self.assertEqual(seen, ["https://platform.szsyforging.com/api/v1/discussion/wbs-center/ledger/releases"])

    def test_wbs_url_override(self):
        seen = self.capture({"XSOS_WBS_KEY": "wbsk_test", "XSOS_WBS_URL": "https://platform-test.szsyforging.com/api/v1/discussion/wbs-center/"})
        self.assertEqual(seen, ["https://platform-test.szsyforging.com/api/v1/discussion/wbs-center/ledger/releases"])


class CountingRulesTest(Base):
    """WP-REL-001：只算真改动的包、多应用按应用、上线时间、第一次只记版本、仓库名统一。"""

    def wbs_only(self, tag):
        return {k: v + tag for k, v in WBS_ONLY.items()}

    def merge_branch(self, branch, msg, files):
        sh(self.repo, "git", "checkout", "-qb", branch)
        self.commit(msg, files)
        sh(self.repo, "git", "checkout", "-q", "develop")
        sh(self.repo, "git", "merge", "-q", "--no-ff", branch, "-m", f"Merge pull request #1 from xsosglobal/{branch}")

    def use_remote(self, name):
        sh(self.repo, "git", "remote", "set-url", "origin", f"git@github.com:xsosglobal/{name}.git")

    def apps_repo(self):
        """多应用仓库 xsos-apps：三个应用目录，上次登记就是这个版本。"""
        self.use_remote("xsos-apps")
        Fake.latest = {"version": self.commit("init apps", {f"apps/{a}/README.md": a for a in
                                                            ("deviation-request", "gallery", "knowledge")})}

    # ---------- ① 计入条件 ----------

    def test_counts_package_with_non_docs_wbs_change(self):
        """改了 docs/wbs 以外文件的提交才算；同一提交顺手改 docs/wbs 不影响；纯文档包改 docs/ 其他目录照算。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): 发布登记\n\nWork-Package: WP-BE-211",
                    {"cmd/server/release.go": "x", "docs/wbs/02-wbs.md": "状态 review"})
        self.commit("docs(WP-DOC-016): 使用手册\n\nWork-Package: WP-DOC-016", {"docs/manual/guide.md": "手册"})
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-211", "WP-DOC-016"])

    def test_setup_commit_only_not_counted(self):
        """只改 docs/wbs 的立包提交（含合并 PR 标题、标题括号、尾注三种写法）都不算上线。
        素材：账本里疑似「立包算成上线」的 auth-center OPS-001/002、门户 FE-269/342。"""
        Fake.latest = {"version": self.base}
        self.commit("docs(WP-OPS-001,WP-OPS-002): 立包", self.wbs_only("ops"))
        self.commit("docs(wbs): 立包\n\nWork-Package: WP-FE-342", self.wbs_only("342"))
        self.merge_branch("docs/WP-FE-269-register", "docs: 立包 FE-269", self.wbs_only("269"))
        code, out, err = self.run_("--env", "production")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], [])

    def test_status_commit_only_not_counted(self):
        """改状态、补证据的纯 docs/wbs 提交不算（素材：玄枢 UI-213）；同区间真改代码的包照算。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): 发布登记\n\nWork-Package: WP-BE-211")
        self.commit("docs(wbs): WP-UI-213 状态改 done\n\nWork-Package: WP-UI-213", {"docs/wbs/02-wbs.md": "done"})
        self.merge_branch("docs/WP-UI-213-evidence", "docs(WP-UI-213): 补证据", {"docs/wbs/CHANGELOG.md": "证据"})
        code, out, err = self.run_("--env", "production")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-211"])

    def test_regression_registry_only_shipped_package_counted(self):
        """回归例子一（2026-12-17 注册中心 54ecb59）：区间里只有 BE-063 改了代码，
        BE-058～062、FE-012～014 只是立包，登记的包清单只有 BE-063。"""
        self.use_remote("xsos-platform-registry")
        Fake.latest = {"version": self.base}
        self.commit("docs(WP-BE-058,WP-BE-059,WP-BE-060,WP-BE-061,WP-BE-062): 立包", self.wbs_only("be"))
        self.commit("docs(wbs): 立包 FE-012～014\n\nWork-Package: WP-FE-012", self.wbs_only("fe12"))
        self.merge_branch("docs/WP-FE-013-014-register", "docs: 立包", self.wbs_only("fe13"))
        self.merge_branch("feature/WP-BE-063-sidebar", "feat(WP-BE-063): 菜单挂任意层\n\nWork-Package: WP-BE-063",
                          {"internal/nav/tree.go": "x", "docs/wbs/02-wbs.md": "review"})
        code, out, err = self.run_("--env", "production", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], ["WP-BE-063"])
        self.assertEqual(Fake.posts[-1]["repo"], "xsos-platform-registry")
        self.assertEqual(Fake.wbs_posts[-1]["packages"], ["WP-BE-063"])

    # ---------- ② 多应用 ----------

    def shipped_apps(self):
        self.apps_repo()
        self.commit("feat(WP-BE-063): 偏差单\n\nWork-Package: WP-BE-063", {"apps/deviation-request/api.go": "x"})
        self.commit("feat(WP-BE-064): 图库\n\nWork-Package: WP-BE-064", {"apps/gallery/api.go": "x"})
        self.merge_branch("feature/WP-FE-090-kb", "feat(WP-FE-090): 知识库", {"apps/knowledge/page.vue": "x"})
        self.commit("docs(WP-BE-068): 立包（未开始）", {"docs/wbs/02-wbs.md": "todo"})
        self.commit("ci(WP-OPS-031): 公共脚本\n\nWork-Package: WP-OPS-031", {"tools/check.sh": "x", ".github/ci.yml": "x"})

    def test_regression_multi_app_counts_only_own_app(self):
        """回归例子二（xsos-apps）：三个应用目录与一个未开始的包，--app 只算改了该应用目录的包；公共目录不算。"""
        self.shipped_apps()
        for app, expected in [("deviation-request", ["WP-BE-063"]), ("gallery", ["WP-BE-064"]),
                              ("knowledge", ["WP-FE-090"])]:
            code, out, err = self.run_("--env", "test", "--app", app)
            self.assertEqual(code, 0, err)
            self.assertEqual(Fake.posts[-1]["packages"], expected, app)

    def test_app_name_in_payload(self):
        """登记带应用名：标准输出、WBS 中心、本机记录都带 app。需求讨论接口不收 app 字段（未知字段 400），
        请求体保持原样，靠仓库 + 版本与 WBS 中心对上。"""
        self.shipped_apps()
        code, out, err = self.run_("--env", "test", "--app", "deviation-request", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["app"], "deviation-request")
        self.assertEqual(self.log_lines()[-1]["app"], "deviation-request")
        self.assertEqual(Fake.posts[-1]["repo"], "xsos-apps")
        self.assertNotIn("app", Fake.posts[-1])
        self.assertIn("xsos-apps/deviation-request", err)

    def test_unknown_app_fails(self):
        self.shipped_apps()
        code, out, err = self.run_("--env", "test", "--app", "nope", wbs_key="wbsk_secret")
        self.assertEqual(code, 1)
        self.assertIn("apps/nope/", err)
        self.assertIn("deviation-request", err)
        self.assertEqual((Fake.posts, Fake.wbs_posts), ([], []))

    def test_wbs_payload_carries_app(self):
        self.shipped_apps()
        code, out, err = self.run_("--env", "production", "--app", "gallery", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        wbs = Fake.wbs_posts[-1]
        self.assertEqual((wbs["repo"], wbs["app"], wbs["packages"]), ("xsos-apps", "gallery", ["WP-BE-064"]))

    def test_wbs_payload_single_app_has_no_app(self):
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertNotIn("app", Fake.wbs_posts[-1])
        self.assertNotIn("app", json.loads(out))

    def test_multi_app_without_app_fails(self):
        """多应用仓库不带 --app：退出 1，需求讨论与 WBS 中心都不写（不论 --strict）。"""
        self.shipped_apps()
        for extra in ([], ["--strict"]):
            code, out, err = self.run_("--env", "test", *extra, wbs_key="wbsk_secret")
            self.assertEqual(code, 1)
            self.assertIn("--app", err)
            self.assertEqual((Fake.posts, Fake.wbs_posts), ([], []))

    def test_single_app_repo_rejects_app(self):
        code, out, err = self.run_("--env", "test", "--app", "gallery")
        self.assertEqual(code, 1)
        self.assertEqual(Fake.posts, [])

    # ---------- ④ 第一次登记 ----------

    def test_regression_first_record_version_only(self):
        """回归例子三（2026-12-17 xsos-apps 只发偏差单首登算出 225 包）：没有上次登记时只记版本。"""
        rows = "".join(f"| WP-BE-{n:03d} | 包 |\n" for n in range(1, 226))
        self.commit("docs: 225 个包", {"docs/wbs/02-wbs.md": "| wp_id | t |\n|---|---|\n" + rows,
                                     "apps/deviation-request/README.md": "x"})
        code, out, err = self.run_("--env", "production")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], [])
        self.assertIn("只记版本", json.loads(out)["note"])
        self.use_remote("xsos-apps")
        code, out, err = self.run_("--env", "production", "--app", "deviation-request")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["packages"], [])

    # ---------- ③ 上线时间 ----------

    def test_deployed_at_converted_to_utc(self):
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        code, out, err = self.run_("--env", "test", "--deployed-at", "2026-12-17T10:30:00+08:00",
                                   wbs_key="wbsk_secret", pipeline=False)
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["deployedAt"], "2026-12-17T02:30:00Z")
        self.assertEqual(Fake.wbs_posts[-1]["deployed_at_ms"], 1797474600000)
        code, out, err = self.run_("--env", "production", "--deployed-at", "2026-12-17T02:30:00.250Z", pipeline=False)
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["deployedAt"], "2026-12-17T02:30:00Z")

    def test_deployed_at_required_when_manual(self):
        """非流水线（没有 GITHUB_ACTIONS）不传 --deployed-at：退出 1，两边都不写；没带时区也一样。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret", pipeline=False)
        self.assertEqual(code, 1)
        self.assertIn("--deployed-at", err)
        code, out, err = self.run_("--env", "test", "--deployed-at", "2026-12-17T10:30:00", pipeline=False)
        self.assertEqual(code, 1)
        self.assertIn("时区", err)
        self.assertEqual((Fake.posts, Fake.wbs_posts), ([], []))

    def test_deployed_at_defaults_in_ci(self):
        """流水线里不传：取运行时刻并提示。门户、玄枢的发布脚本（record_release.sh / record-release.sh）
        与 XSOS_RELEASE_PIPELINE=1 也算流水线，现有调用方不改也能登记。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        before = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 0, err)
        at = datetime.datetime.strptime(Fake.posts[-1]["deployedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        self.assertLessEqual(abs((at - before).total_seconds()), 60)
        self.assertIn("取运行时刻", err)
        code, out, err = self.run_("--env", "production", pipeline=False, extra_env={"XSOS_RELEASE_PIPELINE": "1"})
        self.assertEqual(code, 0, err)
        wrapper = self.home / "record_release.sh"
        wrapper.write_text('#!/usr/bin/env bash\n"$@"\nrc=$?\nexit $rc\n')
        wrapper.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "XSOS_RELEASE_PIPELINE", "XSOS_WBS_KEY")}
        env.update({"XSOS_RELEASE_KEY": "k", "XSOS_WBS_URL": self.wbs_url, "XSOS_DUAL_WRITE_LOG": str(self.log),
                    "XSOS_WBS_KEY_FILE": str(self.home / "missing.key")})
        p = subprocess.run(["bash", str(wrapper), sys.executable, str(SCRIPT), "--repo-dir", str(self.repo),
                            "--url", self.url, "--env", "production", "--version", self.base],
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("发布脚本 record_release.sh", p.stderr)

    def test_deployed_at_future_rejected(self):
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        now = datetime.datetime.now(datetime.timezone.utc)
        late = (now + datetime.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        code, out, err = self.run_("--env", "test", "--deployed-at", late, wbs_key="wbsk_secret")
        self.assertEqual(code, 1)
        self.assertIn("将来", err)
        self.assertEqual((Fake.posts, Fake.wbs_posts), ([], []))
        soon = (now + datetime.timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        code, out, err = self.run_("--env", "test", "--deployed-at", soon)
        self.assertEqual(code, 0, err)

    # ---------- ⑤ 仓库名 ----------

    def test_repo_alias_normalized(self):
        """别名（xsos_admin、本机目录名）换成 GitHub 名再写两边，查上次登记也用标准名。"""
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        code, out, err = self.run_("--env", "test", "--repo", "xsos_admin", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual((Fake.posts[-1]["repo"], Fake.wbs_posts[-1]["repo"]), ("xsos-admin", "xsos-admin"))
        self.assertIn("repo=xsos-admin", Fake.gets[-1])
        code, out, err = self.run_("--env", "test", "--repo", "base_connection")
        self.assertEqual(Fake.posts[-1]["repo"], "laowuniupi")

    def test_repo_name_from_git_remote(self):
        """不给 --repo 或给了表里没有的名字：按 git 远端的 GitHub 仓库名（https、ssh 写法都认）。"""
        self.use_remote("xsos-new-module")
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["repo"], "xsos-new-module")
        sh(self.repo, "git", "remote", "set-url", "origin", "https://github.com/xsosglobal/xsos-new-module.git")
        code, out, err = self.run_("--env", "test", "--repo", "my-local-dir")
        self.assertEqual(code, 0, err)
        self.assertEqual(Fake.posts[-1]["repo"], "xsos-new-module")
        self.assertIn("按 git 远端", err)

    def test_repo_name_unresolved_fails(self):
        sh(self.repo, "git", "remote", "set-url", "origin", "https://gitee.com/someone/thing.git")
        code, out, err = self.run_("--env", "test", "--repo", "not-in-table", wbs_key="wbsk_secret")
        self.assertEqual(code, 1)
        self.assertIn("认不出 GitHub 仓库名", err)
        sh(self.repo, "git", "remote", "remove", "origin")
        code, out, err = self.run_("--env", "test")
        self.assertEqual(code, 1)
        self.assertEqual((Fake.posts, Fake.wbs_posts), ([], []))

    # ---------- 其他 ----------

    def test_tests_offline(self):
        """测试只连本地假服务器：两个地址都是 127.0.0.1，且请求确实落在假服务器上。"""
        for url in (self.url, self.wbs_url):
            self.assertTrue(url.startswith("http://127.0.0.1:"), url)
        Fake.latest = {"version": self.base}
        self.commit("feat(WP-BE-211): x\n\nWork-Package: WP-BE-211")
        code, out, err = self.run_("--env", "test", wbs_key="wbsk_secret")
        self.assertEqual(code, 0, err)
        self.assertEqual((len(Fake.gets), len(Fake.posts), len(Fake.wbs_posts)), (1, 1, 1))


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
