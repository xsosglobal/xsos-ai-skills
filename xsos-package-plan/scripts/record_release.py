#!/usr/bin/env python3
"""发布登记（xsos-package-plan）：每次发到测试或生产后，登记这次发出去了哪些工作包。

为什么要有这个脚本：02-wbs 的状态靠手填，总是落后于真实发布；看板想知道一个包是不是
已经发到测试、发到生产，只能猜分支。这里在每次发布的最后一步，按提交里的
`Work-Package: WP-…` 尾注、`feat(WP-…)` / `release(WP-…,WP-…)` 标题，以及
`Merge pull request #N from owner/feature/WP-…` 合并标题里分支名带的包号，算出
「这次比上次多发出去的包」，登记到需求讨论（POST /releases），所有人的看板、会话卡片、
需求与 BUG 都读这一份。

只说明「发到哪了」，不改 02-wbs 的 status、不判 done（done 仍按上生产时的基线比对）。
登记失败只告警、退出码 0，不让发布失败（加 --strict 才会失败）。

双写（WP-REL-002）：需求讨论写完后，把同一份登记（版本、包清单、上线时间）再写 WBS 中心
POST /ledger/releases。WBS 中心是新账本，双写期间只做核对：它的任何失败都只醒目告警、
不挡需求讨论登记、不改退出码（--strict 只管需求讨论）。每次结果追加一行到本机记录供比对。
退出码：0 发布照常；1 加了 --strict 且需求讨论登记失败；2 参数错。

用法:
    record_release.py --repo-dir . --env test --version $(git rev-parse HEAD)
    record_release.py --repo-dir . --env production --version <sha> --dry-run
环境变量:
    XSOS_DISCUSSION_URL   需求讨论接口根地址，默认 https://platform.szsyforging.com/api/v1/discussion
    XSOS_RELEASE_KEY      发布登记密钥（Bearer），由产品负责人配置到各仓库 CI secret / 发布机
    XSOS_WBS_URL          WBS 中心接口根地址，默认测试站（WBS 中心还没上生产）
    XSOS_WBS_KEY          WBS 中心写入钥匙（每个仓库一把）；没有就读 XSOS_WBS_KEY_FILE，
                          默认 ~/.xsos/wbs-center/<仓库标准名>.key（权限必须 600）
    XSOS_DUAL_WRITE_LOG   双写本机记录，默认 ~/.xsos/wbs-center/dual-write.jsonl
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repo_names  # noqa: E402  同目录的仓库名表

DEFAULT_URL = "https://platform.szsyforging.com/api/v1/discussion"
# WBS 中心还没上生产，双写先写测试站账本（xsos-wbs WP-OPS-001）；上生产后改这里（xsos-wbs WP-OPS-004）。
DEFAULT_WBS_URL = "https://platform-test.szsyforging.com/api/v1/discussion/wbs-center"
WBS_TIMEOUT = 10
WBS_DIR = Path.home() / ".xsos" / "wbs-center"
WBS_FAIL = "::warning::WBS 中心双写失败（不影响发布与需求讨论登记）"
WP_RE = re.compile(r"\bWP-[A-Z]+-\d{3,5}\b")
TRAILER_RE = re.compile(r"^Work-Package:\s*(WP-[A-Z]+-\d{3,5})\s*$", re.M)


class LedgerError(Exception):
    pass


def git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if p.returncode != 0:
        raise LedgerError(f"git {' '.join(args[:2])} 失败：{p.stderr.strip()[:300]}")
    return p.stdout


def repo_name(repo: Path) -> str:
    url = git(repo, "config", "--get", "remote.origin.url").strip()
    return re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1].split(":")[-1])


# 标题里的类型前缀：feat(WP-BE-211)、release(WP-BE-348,WP-BE-349)。括号里按逗号拆，只认整段是包号的。
TYPE_SCOPE_RE = re.compile(r"^\w+\(([^)]*)\)")
SCOPE_ID_RE = re.compile(r"WP-[A-Z]+-\d{3,5}")
# GitHub 合并 PR 的标题（发布分支 cherry-pick -m 1 过来的也是这个标题）：包号写在分支名里。
MERGE_PR_RE = re.compile(r"^Merge pull request #\d+ from [^/\s]+/(\S+)")
# 分支名里的包号：feature/WP-BE-349-device…；压缩写法 release/WP-BE-348-349-face 表示同前缀的 348 和 349。
# 包号后面接着的 -NNN 只在它是完整的 3～5 位数字（后面不再连字母数字）时才算，遇到 -face、-2fa 就停。
BRANCH_ID_RE = re.compile(r"(?<![A-Za-z0-9])WP-([A-Z]+)-(\d{3,5}(?:-\d{3,5}(?![A-Za-z0-9]))*)(?![A-Za-z0-9])")


def _branch_ids(branch: str) -> set[str]:
    return {f"WP-{m.group(1)}-{n}" for m in BRANCH_ID_RE.finditer(branch) for n in m.group(2).split("-")}


def packages_in_subject(subject: str) -> set[str]:
    """一条提交标题里写明的包：类型前缀括号里的包号，或合并 PR 标题里分支名带的包号。不看正文。"""
    m = TYPE_SCOPE_RE.match(subject)
    if m:
        return {p.strip() for p in m.group(1).split(",") if SCOPE_ID_RE.fullmatch(p.strip())}
    m = MERGE_PR_RE.match(subject)
    if m:
        return _branch_ids(m.group(1))
    return set()


def packages_between(repo: Path, previous: str, version: str) -> list[str]:
    """previous..version 之间提交里的包：Work-Package 尾注，标题里 feat(WP-…) / release(WP-…,WP-…) 这类写法，
    以及 `Merge pull request #N from owner/feature/WP-…` 这类合并标题里分支名带的包号。正文只认尾注。"""
    rng = f"{previous}..{version}" if previous else version
    log = git(repo, "log", "--format=%s%n%b%n--", rng)
    found = set(TRAILER_RE.findall(log))
    for subject in git(repo, "log", "--format=%s", rng).splitlines():
        found |= packages_in_subject(subject)
    return sorted(found)


def packages_in_pack(repo: Path, version: str) -> list[str]:
    """第一次登记：没有上一次可比，按这个版本 02-wbs 里已有的全部包算。"""
    p = subprocess.run(["git", "show", f"{version}:docs/wbs/02-wbs.md"], cwd=repo, capture_output=True, text=True)
    if p.returncode != 0:
        return []
    return sorted({m for line in p.stdout.splitlines() if line.startswith("| WP-") for m in WP_RE.findall(line.split("|")[1])})


def http(method: str, url: str, key: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", "Authorization": f"Bearer {key}",
        **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise LedgerError(f"需求讨论返回 {e.code}：{e.read()[:200].decode(errors='replace')}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise LedgerError(f"连不上需求讨论：{e}")


def previous_release(base: str, key: str, repo: str, env: str) -> dict:
    """需求讨论里这个仓库这个环境最近一次登记（没有返回空字典）。"""
    q = urllib.parse.urlencode({"repo": repo, "environment": env})
    items = http("GET", f"{base}/releases?{q}", key).get("items") or []
    return items[0] if items else {}


def plan(args) -> tuple[dict, str, str, str]:
    """算出这次要登记的内容：(请求体, 说明, 需求讨论地址, 发布密钥)。算不出来抛 LedgerError。"""
    repo = Path(args.repo_dir).resolve()
    version = git(repo, "rev-parse", args.version).strip()
    name = args.repo or repo_name(repo)
    base = (args.url or os.environ.get("XSOS_DISCUSSION_URL") or DEFAULT_URL).rstrip("/")
    key = os.environ.get("XSOS_RELEASE_KEY", "")
    if not key and not args.dry_run:
        raise LedgerError("没有发布登记密钥（XSOS_RELEASE_KEY）")
    last = {} if args.dry_run and not key else previous_release(base, key, name, args.env)
    prev = str(last.get("version", ""))
    deployed = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if prev and prev == version:
        # 同一版本重跑：沿用已登记的包清单与上线时间，两边都是幂等重放。
        packages = sorted(str(p) for p in (last.get("packages") or []))
        deployed = str(last.get("deployedAt") or deployed)
        note = f"{version[:8]} 已登记过，沿用当时的包清单与上线时间（重跑）"
    elif prev and subprocess.run(["git", "merge-base", "--is-ancestor", prev, version], cwd=repo).returncode != 0:
        # 回滚或换了历史：上一次不在这次的祖先里，没法算差，不登记包，只登记版本。
        packages, note = [], f"上次登记的 {prev[:8]} 不在这次版本的历史里（回滚？），只登记版本"
    elif prev:
        packages, note = packages_between(repo, prev, version), f"比上次 {prev[:8]} 多发出去的包"
    else:
        packages, note = packages_in_pack(repo, version), "第一次登记，按这个版本 02-wbs 里已有的包算"
    body = {"repo": name, "environment": args.env, "version": version, "packages": packages, "deployedAt": deployed}
    return body, note, base, key


# ---------- WBS 中心（双写，WP-REL-002） ----------

def canonical_repo(name: str) -> str:
    """WBS 中心只认 GitHub 仓库名：经仓库名表把别名（xsos_admin 等）换成标准名，表里没有的原样。"""
    try:
        return repo_names.lookup(name)["repo"]
    except Exception:  # 名称表坏了不该挡登记
        return name


def wbs_key(repo: str) -> tuple[str, str]:
    """(钥匙, 没有钥匙时的原因)。先环境变量，再本机 600 文件；钥匙本身不进任何输出。"""
    key = os.environ.get("XSOS_WBS_KEY", "").strip()
    if key:
        return key, ""
    path = Path(os.environ.get("XSOS_WBS_KEY_FILE") or WBS_DIR / f"{repo}.key").expanduser()
    if not path.is_file():
        return "", f"WBS 中心没配钥匙（XSOS_WBS_KEY 或 {path}），本次只写需求讨论"
    if path.stat().st_mode & 0o077:
        return "", f"WBS 中心钥匙文件 {path} 权限太宽（要 600），没读，本次只写需求讨论"
    try:
        key = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        return "", f"WBS 中心钥匙文件 {path} 读不了（{e.strerror}），本次只写需求讨论"
    return key, "" if key else f"WBS 中心钥匙文件 {path} 是空的，本次只写需求讨论"


def wbs_body(body: dict) -> dict:
    at = datetime.datetime.strptime(body["deployedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    return {"repo": canonical_repo(body["repo"]), "environment": body["environment"], "version": body["version"],
            "deployed_at_ms": int(at.timestamp() * 1000), "packages": body["packages"]}


def wbs_reason(code: int, data: dict) -> str:
    reason = str(data.get("error") or data.get("message") or f"HTTP {code}")[:200]
    if data.get("unknown_packages"):
        reason += "：" + "、".join(map(str, data["unknown_packages"]))[:300]
    if data.get("canonical"):
        reason += f"（标准名 {data['canonical']}）"
    if data.get("apps"):
        reason += "（要带应用名：" + "、".join(map(str, data["apps"]))[:200] + "）"
    return reason


def write_wbs(body: dict, dry_run: bool) -> dict:
    """把同一份登记写 WBS 中心。从不抛异常：结果放在返回值里（status=ok/existing/skipped/failed/dry_run）。"""
    out: dict = {"repo": canonical_repo(body["repo"])}
    try:
        payload = wbs_body(body)
    except (ValueError, KeyError) as e:
        return {**out, "status": "failed", "code": 0, "reason": f"上线时间格式不对：{e}"}
    if dry_run:
        return {**out, "status": "dry_run", "body": payload}
    key, why = wbs_key(out["repo"])
    if not key:
        return {**out, "status": "skipped", "reason": why}
    url = (os.environ.get("XSOS_WBS_URL") or DEFAULT_WBS_URL).rstrip("/") + "/ledger/releases"
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), method="POST", headers={
        "Accept": "application/json", "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=WBS_TIMEOUT) as r:
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {**out, "status": "failed", "code": 0, "reason": f"连不上 WBS 中心：{getattr(e, 'reason', e)}"[:300]}
    try:
        data = json.loads(raw or b"{}")
        data = data if isinstance(data, dict) else {}
    except ValueError:
        data = {}
    if code == 201:
        return {**out, "status": "ok", "code": code}
    if code == 200 and data.get("existing"):
        return {**out, "status": "existing", "code": code}
    result = {**out, "status": "failed", "code": code, "reason": wbs_reason(code, data)}
    if code == 400 and not body["packages"]:
        result["emptyPackages"] = True
    return result


def report_wbs(result: dict) -> None:
    status = result["status"]
    if status in ("ok", "existing"):
        print(f"WBS 中心：已登记（{'重放，已有' if status == 'existing' else '新记录'}）", file=sys.stderr)
    elif status == "skipped":
        print(result["reason"], file=sys.stderr)
    elif status == "failed" and result.get("emptyPackages"):
        print(f"WBS 中心暂不收空包清单（等 xsos-wbs WP-FS-005），本次只记在需求讨论：{result['reason']}", file=sys.stderr)
    elif status == "failed":
        code = f"HTTP {result['code']}" if result["code"] else "未连上"
        print(f"{WBS_FAIL}：{code} {result['reason']}", file=sys.stderr)


def append_log(entry: dict) -> None:
    """双写本机记录：一次运行一行 JSON（600），不含钥匙；GitHub Actions 里另写一行步骤摘要。"""
    path = Path(os.environ.get("XSOS_DUAL_WRITE_LOG") or WBS_DIR / "dual-write.jsonl").expanduser()
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError as e:
        print(f"双写本机记录没写成（{path}：{e.strerror}），不影响登记", file=sys.stderr)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        w = entry["wbsCenter"]
        try:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(f"- 发布登记 {entry['repo']} {entry['environment']} {str(entry['version'])[:8]}："
                        f"需求讨论 {entry['legacy']['status']}，WBS 中心 {w['status']}"
                        f"{'（' + w['reason'] + '）' if w.get('reason') else ''}\n")
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--repo", help="仓库名，默认取 origin 地址最后一段")
    ap.add_argument("--env", required=True, choices=["test", "production"])
    ap.add_argument("--version", default="HEAD", help="这次发布的提交（默认 HEAD）")
    ap.add_argument("--url", help=f"需求讨论接口根地址（默认 {DEFAULT_URL}）")
    ap.add_argument("--dry-run", action="store_true", help="只算出这次的包，两边都不登记")
    ap.add_argument("--strict", action="store_true", help="需求讨论登记失败时退出码非 0（默认只告警；WBS 中心失败从不改退出码）")
    args = ap.parse_args(argv)
    ran_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        body, note, base, key = plan(args)
    except LedgerError as e:
        # 包清单都算不出来：两边都不写（WBS 中心不能凭空登记），记一行供比对。
        print(f"::warning::发布登记失败（不影响发布）：{e}", file=sys.stderr)
        append_log({"ranAt": ran_at, "repo": args.repo or "", "environment": args.env, "version": args.version,
                    "legacy": {"status": "failed", "reason": str(e)[:300]},
                    "wbsCenter": {"status": "skipped", "reason": "包清单没算出来，WBS 中心也不写"}})
        return 1 if args.strict else 0
    legacy: dict = {"status": "dry_run" if args.dry_run else "ok"}
    if not args.dry_run:
        try:
            http("POST", f"{base}/releases", key, body)
        except LedgerError as e:
            legacy = {"status": "failed", "reason": str(e)[:300]}
    wbs = write_wbs(body, args.dry_run)
    print(json.dumps({**body, "note": note, "dryRun": args.dry_run, "wbsCenter": wbs}, ensure_ascii=False))
    if legacy["status"] == "failed":
        print(f"::warning::发布登记失败（不影响发布）：{legacy['reason']}", file=sys.stderr)
    else:
        print(f"发布登记：{body['repo']} {args.env} {body['version'][:8]} · {len(body['packages'])} 个包（{note}）",
              file=sys.stderr)
    report_wbs(wbs)
    if not args.dry_run:
        append_log({"ranAt": ran_at, "repo": body["repo"], "canonicalRepo": wbs["repo"], "environment": args.env,
                    "version": body["version"], "packages": len(body["packages"]), "deployedAt": body["deployedAt"],
                    "legacy": legacy, "wbsCenter": {k: v for k, v in wbs.items() if k != "body"}})
    return 1 if legacy["status"] == "failed" and args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
