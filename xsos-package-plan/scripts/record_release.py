#!/usr/bin/env python3
"""发布登记（xsos-package-plan）：每次发到测试或生产后，登记这次发出去了哪些工作包。

为什么要有这个脚本：02-wbs 的状态靠手填，总是落后于真实发布；看板想知道一个包是不是
已经发到测试、发到生产，只能猜分支。这里在每次发布的最后一步，按提交里的
`Work-Package: WP-…` 尾注、`feat(WP-…)` / `release(WP-…,WP-…)` 标题，以及
`Merge pull request #N from owner/feature/WP-…` 合并标题里分支名带的包号，算出
「这次比上次多发出去的包」，登记到需求讨论（POST /releases），所有人的看板、会话卡片、
需求与 BUG 都读这一份。

计入规则（WP-REL-001）：
- 一个包算「这次上线」，要区间里有带它包号的提交，且这些提交改了 docs/wbs 以外的文件；
  只改 docs/wbs 的立包、改状态提交不算。合并提交按它对第一个父提交的改动算。
- 多应用仓库（仓库名表里 multiApp，如 xsos-apps）必须带 --app <应用名>，只算改了 apps/<应用名>/ 下文件的提交；
  不带 --app、应用目录不存在都退出 1，两边都不写。
- 上线时间用 --deployed-at（带时区，换成 UTC）；手动登记必填；流水线（GitHub Actions、XSOS_RELEASE_PIPELINE=1、
  门户与玄枢的发布脚本）不传就取运行时刻并提示；晚于当前 5 分钟以上退出 1。
- 第一次登记（需求讨论里没有上次）只记版本，包清单为空。
- 仓库名统一为 GitHub 仓库名：先查仓库名表（别名 → 标准名），查不到按 git 远端，仍得不到退出 1。

只说明「发到哪了」，不改 02-wbs 的 status、不判 done（done 仍按上生产时的基线比对）。
登记失败只告警、退出码 0，不让发布失败（加 --strict 才会失败）。参数不对（见上）退出 1，两边都不写。

双写（WP-REL-002）：需求讨论写完后，把同一份登记（版本、包清单、上线时间）再写 WBS 中心
POST /ledger/releases。WBS 中心是新账本，双写期间只做核对：它的任何失败都只醒目告警、
不挡需求讨论登记、不改退出码（--strict 只管需求讨论）。每次结果追加一行到本机记录供比对。
退出码：0 发布照常；1 加了 --strict 且需求讨论登记失败，或参数不对（两边都没写）；2 参数格式错。

用法:
    record_release.py --repo-dir . --env test --version $(git rev-parse HEAD)
    record_release.py --repo-dir . --env production --version <sha> --deployed-at 2026-12-17T10:30:00+08:00
    record_release.py --repo-dir ~/work/gitee/xsos-apps --app deviation-request --env test --version <sha> --deployed-at …
    record_release.py --repo-dir . --env production --version <sha> --dry-run
环境变量:
    XSOS_DISCUSSION_URL   需求讨论接口根地址，默认 https://platform.szsyforging.com/api/v1/discussion
    XSOS_RELEASE_KEY      发布登记密钥（Bearer），由产品负责人配置到各仓库 CI secret / 发布机
    XSOS_WBS_URL          WBS 中心接口根地址，默认生产 https://platform.szsyforging.com/api/v1/discussion/wbs-center
                          （写测试站时设为 https://platform-test.szsyforging.com/api/v1/discussion/wbs-center）
    XSOS_WBS_KEY          WBS 中心写入钥匙（每个仓库一把）；没有就读 XSOS_WBS_KEY_FILE，
                          默认 ~/.xsos/wbs-center/<仓库标准名>.key（权限必须 600）
    XSOS_DUAL_WRITE_LOG   双写本机记录，默认 ~/.xsos/wbs-center/dual-write.jsonl
    XSOS_RELEASE_PIPELINE 设为 1 表示由发布流水线调用（不传 --deployed-at 时取运行时刻）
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
# 双写目标缺省是 WBS 中心生产账本（xsos-wbs WP-OPS-004 已上生产；WP-REL-004 改）；要写测试站时设 XSOS_WBS_URL。
DEFAULT_WBS_URL = "https://platform.szsyforging.com/api/v1/discussion/wbs-center"
WBS_TIMEOUT = 10
WBS_DIR = Path.home() / ".xsos" / "wbs-center"
WBS_FAIL = "::warning::WBS 中心双写失败（不影响发布与需求讨论登记）"
TRAILER_RE = re.compile(r"^Work-Package:\s*(WP-[A-Z]+-\d{3,5})\s*$", re.M)
WBS_DOCS = "docs/wbs/"
APP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
FUTURE_SLACK = datetime.timedelta(minutes=5)
# 门户 scripts/record_release.sh、玄枢 scripts/record-release.sh：在发布结束时调用，算流水线（不改调用方也能跑）。
PIPELINE_WRAPPERS = ("record_release.sh", "record-release.sh")
GITHUB_REMOTE_RE = re.compile(r"github\.com(?::\d+)?[:/]+[^/\s]+/([^/\s]+?)(?:\.git)?/?$")


class LedgerError(Exception):
    """登记没做成：只告警、退出 0（--strict 退出 1）。"""


class ConfigError(Exception):
    """参数或环境不对（仓库名、应用、上线时间）：两边都不写，退出 1。"""


def git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if p.returncode != 0:
        raise LedgerError(f"git {' '.join(args[:2])} 失败：{p.stderr.strip()[:300]}")
    return p.stdout


def github_remote_name(repo: Path) -> str:
    """origin 是 GitHub 仓库时返回仓库名，否则空串。"""
    p = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=repo, capture_output=True, text=True)
    m = GITHUB_REMOTE_RE.search(p.stdout.strip()) if p.returncode == 0 else None
    return m.group(1) if m else ""


def resolve_repo(repo: Path, given: str | None) -> tuple[str, str]:
    """(GitHub 仓库名, 提示)。先查仓库名表（别名 → 标准名），查不到按 git 远端，仍得不到抛 ConfigError。"""
    try:
        table = repo_names.load()
    except Exception:  # 名称表坏了：退回只看 git 远端
        table = {}
    if given:
        hit = repo_names.canonical(given, table)
        if hit:
            return hit, (f"仓库名 {given} 按仓库名表登记为 {hit}" if hit != given else "")
    remote = github_remote_name(repo)
    if remote:
        name = repo_names.canonical(remote, table) or remote
        return name, (f"--repo {given} 不在仓库名表里，按 git 远端登记为 {name}" if given and given != name else "")
    raise ConfigError(f"认不出 GitHub 仓库名：{('--repo ' + given + ' 不在仓库名表里，') if given else ''}"
                      "git 远端 origin 也不是 GitHub 仓库；在 xsos-package-plan/references/repo-names.json 补一行，或修好 origin")


def list_apps(repo: Path, version: str) -> list[str]:
    p = subprocess.run(["git", "ls-tree", "-d", "--name-only", f"{version}:apps"], cwd=repo, capture_output=True, text=True)
    return sorted(p.stdout.split()) if p.returncode == 0 else []


def check_app(repo: Path, version: str, name: str, app: str | None) -> str:
    """多应用仓库必须带 --app 且 apps/<应用>/ 在这个版本里存在；单应用仓库不收 --app。返回应用名或空串。"""
    multi = repo_names.is_multi_app(name)
    if multi and not app:
        apps = list_apps(repo, version)
        raise ConfigError(f"{name} 是多应用仓库，要带 --app <应用名>（apps/ 下的目录：{'、'.join(apps) or '无'}）")
    if not app:
        return ""
    if not multi:
        raise ConfigError(f"{name} 不是多应用仓库，不用 --app（多应用仓库在仓库名表里标 multiApp）")
    apps = list_apps(repo, version)
    if not APP_RE.match(app) or app not in apps:
        raise ConfigError(f"apps/{app}/ 在 {version[:8]} 里不存在（现有：{'、'.join(apps) or '无'}）")
    return app


def pipeline_caller() -> str:
    """由发布流水线调用时返回来源说明，否则空串。"""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return "GitHub Actions"
    if os.environ.get("XSOS_RELEASE_PIPELINE", "").strip().lower() in ("1", "true", "yes"):
        return "XSOS_RELEASE_PIPELINE"
    try:
        p = subprocess.run(["ps", "-o", "command=", "-p", str(os.getppid())], capture_output=True, text=True, timeout=5)
        parent = p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        parent = ""
    for w in PIPELINE_WRAPPERS:
        if re.search(rf"(^|[\s/]){re.escape(w)}(\s|$)", parent):
            return f"发布脚本 {w}"
    return ""


def parse_time(text: str) -> datetime.datetime:
    raw = text.strip()
    s = raw[:-1] + "+00:00" if raw[-1:] in ("Z", "z") else raw
    try:
        at = datetime.datetime.fromisoformat(s)
    except ValueError:
        raise ConfigError(f"--deployed-at {raw} 格式不对，要 ISO 8601 带时区，如 2026-12-17T10:30:00+08:00 或 …Z")
    if at.tzinfo is None:
        raise ConfigError(f"--deployed-at {raw} 没带时区，要写 +08:00 或 Z")
    return at.astimezone(datetime.timezone.utc)


def deployed_at(args, now: datetime.datetime) -> tuple[str, str]:
    """(上线时间 UTC 字符串, 提示)。手动登记必填；流水线不传取运行时刻；不许晚于当前 5 分钟以上。"""
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    if args.deployed_at:
        at = parse_time(args.deployed_at)
        if at > now + FUTURE_SLACK:
            raise ConfigError(f"--deployed-at {args.deployed_at} 晚于当前时间 5 分钟以上，上线时间不能在将来")
        return at.strftime(fmt), ""
    caller = pipeline_caller()
    if caller:
        return now.strftime(fmt), f"没传 --deployed-at，上线时间取运行时刻（{caller}）；流水线最好传切换完成时间"
    if args.dry_run:
        return now.strftime(fmt), "没传 --deployed-at，预演按运行时刻；真登记时手动运行必须给"
    raise ConfigError("手动登记要给 --deployed-at（真实切换完成时间，带时区，如 2026-12-17T10:30:00+08:00）；"
                      "流水线里（GitHub Actions 或 XSOS_RELEASE_PIPELINE=1）不传才取运行时刻")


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


def counts_as_shipped(path: str, app: str) -> bool:
    """这个文件的改动算不算「真上线」：docs/wbs 以外；多应用仓库还要在 apps/<应用>/ 下。"""
    if path.startswith(WBS_DOCS):
        return False
    return not app or path.startswith(f"apps/{app}/")


def commits_between(repo: Path, previous: str, version: str) -> list[tuple[str, str, list[str]]]:
    """previous..version 的每个提交：(标题, 正文, 改动的文件)。合并提交按对第一个父提交的改动算。"""
    out = git(repo, "-c", "core.quotePath=false", "log", "--format=%x1e%s%x1f%b%x1f", "--name-only",
              "--diff-merges=first-parent", f"{previous}..{version}")
    commits = []
    for chunk in out.split("\x1e")[1:]:
        subject, body, files = (chunk.split("\x1f", 2) + ["", ""])[:3]
        commits.append((subject, body, [f for f in files.splitlines() if f.strip()]))
    return commits


def packages_between(repo: Path, previous: str, version: str, app: str = "") -> list[str]:
    """previous..version 之间真上线的包。包号认 Work-Package 尾注、标题里 feat(WP-…) / release(WP-…,WP-…) 这类写法，
    以及 `Merge pull request #N from owner/feature/WP-…` 这类合并标题里分支名带的包号（正文只认尾注）；
    但只有改了 docs/wbs 以外文件（多应用仓库：apps/<应用>/ 下文件）的提交才算，纯立包、改状态提交不算。"""
    found: set[str] = set()
    for subject, body, files in commits_between(repo, previous, version):
        if any(counts_as_shipped(f, app) for f in files):
            found |= set(TRAILER_RE.findall(body)) | packages_in_subject(subject)
    return sorted(found)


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


def previous_releases(base: str, key: str, repo: str, env: str) -> list[dict]:
    """需求讨论里这个仓库这个环境最近的登记，新的在前（没有返回空列表）。"""
    q = urllib.parse.urlencode({"repo": repo, "environment": env})
    return [i for i in (http("GET", f"{base}/releases?{q}", key).get("items") or []) if isinstance(i, dict)]


def plan(args) -> tuple[dict, str, str, str, str, list[str]]:
    """算出这次要登记的内容：(需求讨论请求体, 应用名, 说明, 需求讨论地址, 发布密钥, 提示)。
    参数不对抛 ConfigError（两边都不写、退出 1）；算不出来抛 LedgerError。"""
    repo = Path(args.repo_dir).resolve()
    version = git(repo, "rev-parse", args.version).strip()
    notices: list[str] = []
    name, hint = resolve_repo(repo, args.repo)
    notices += [hint] if hint else []
    app = check_app(repo, version, name, args.app)
    deployed, hint = deployed_at(args, datetime.datetime.now(datetime.timezone.utc))
    notices += [hint] if hint else []
    base = (args.url or os.environ.get("XSOS_DISCUSSION_URL") or DEFAULT_URL).rstrip("/")
    key = os.environ.get("XSOS_RELEASE_KEY", "")
    if not key and not args.dry_run:
        raise LedgerError("没有发布登记密钥（XSOS_RELEASE_KEY）")
    items = [] if args.dry_run and not key else previous_releases(base, key, name, args.env)
    if app:
        # 需求讨论不分应用：同一版本可能是别的应用刚登记的，往前找一条不同版本的当「上次」。
        items = [i for i in items if str(i.get("version", "")) != version]
    last = items[0] if items else {}
    prev = str(last.get("version", ""))
    if prev and prev == version:
        # 同一版本重跑：沿用已登记的包清单与上线时间，两边都是幂等重放。
        packages = sorted(str(p) for p in (last.get("packages") or []))
        deployed = str(last.get("deployedAt") or deployed)
        note = f"{version[:8]} 已登记过，沿用当时的包清单与上线时间（重跑）"
    elif prev and subprocess.run(["git", "merge-base", "--is-ancestor", prev, version], cwd=repo).returncode != 0:
        # 回滚或换了历史：上一次不在这次的祖先里，没法算差，不登记包，只登记版本。
        packages, note = [], f"上次登记的 {prev[:8]} 不在这次版本的历史里（回滚？），只登记版本"
    elif prev:
        packages = packages_between(repo, prev, version, app)
        note = f"比上次 {prev[:8]} 多发出去的包" + (f"（只算 apps/{app}/）" if app else "")
    else:
        packages, note = [], "第一次登记，只记版本（不按 02-wbs 全部算）"
    # 需求讨论接口不收 app 字段（未知字段一律 400），应用名只写 WBS 中心、标准输出与本机记录。
    body = {"repo": name, "environment": args.env, "version": version, "packages": packages, "deployedAt": deployed}
    return body, app, note, base, key, notices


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


def wbs_body(body: dict, app: str = "") -> dict:
    at = datetime.datetime.strptime(body["deployedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    out = {"repo": canonical_repo(body["repo"]), "environment": body["environment"], "version": body["version"],
           "deployed_at_ms": int(at.timestamp() * 1000), "packages": body["packages"]}
    if app:  # 多应用仓库带应用名；单应用仓库不带（WBS 中心对单应用仓库带 app 会 400）
        out["app"] = app
    return out


def wbs_reason(code: int, data: dict) -> str:
    reason = str(data.get("error") or data.get("message") or f"HTTP {code}")[:200]
    if data.get("unknown_packages"):
        reason += "：" + "、".join(map(str, data["unknown_packages"]))[:300]
    if data.get("canonical"):
        reason += f"（标准名 {data['canonical']}）"
    if data.get("apps"):
        reason += "（要带应用名：" + "、".join(map(str, data["apps"]))[:200] + "）"
    return reason


def write_wbs(body: dict, dry_run: bool, app: str = "") -> dict:
    """把同一份登记写 WBS 中心。从不抛异常：结果放在返回值里（status=ok/existing/skipped/failed/dry_run）。"""
    out: dict = {"repo": canonical_repo(body["repo"])}
    try:
        payload = wbs_body(body, app)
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
    ap.add_argument("--repo", help="仓库名或别名，经仓库名表换成 GitHub 仓库名；不给或表里没有就按 git 远端")
    ap.add_argument("--app", help="多应用仓库（如 xsos-apps）的应用名，即 apps/<应用名>/；多应用仓库必填")
    ap.add_argument("--deployed-at", help="上线（切换完成）时间，ISO 8601 带时区，如 2026-12-17T10:30:00+08:00；"
                    "手动登记必填，流水线不传取运行时刻")
    ap.add_argument("--env", required=True, choices=["test", "production"])
    ap.add_argument("--version", default="HEAD", help="这次发布的提交（默认 HEAD）")
    ap.add_argument("--url", help=f"需求讨论接口根地址（默认 {DEFAULT_URL}）")
    ap.add_argument("--dry-run", action="store_true", help="只算出这次的包，两边都不登记")
    ap.add_argument("--strict", action="store_true", help="需求讨论登记失败时退出码非 0（默认只告警；WBS 中心失败从不改退出码）")
    args = ap.parse_args(argv)
    ran_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        body, app, note, base, key, notices = plan(args)
    except ConfigError as e:
        # 参数不对：不猜、两边都不写，退出 1（不论 --strict）。
        print(f"::error::发布登记没做（参数不对，需求讨论与 WBS 中心都没写）：{e}", file=sys.stderr)
        return 1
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
    wbs = write_wbs(body, args.dry_run, app)
    print(json.dumps({**body, **({"app": app} if app else {}), "note": note, "dryRun": args.dry_run, "wbsCenter": wbs},
                     ensure_ascii=False))
    for n in notices:
        print(n, file=sys.stderr)
    if legacy["status"] == "failed":
        print(f"::warning::发布登记失败（不影响发布）：{legacy['reason']}", file=sys.stderr)
    else:
        print(f"发布登记：{body['repo']}{'/' + app if app else ''} {args.env} {body['version'][:8]} · "
              f"{len(body['packages'])} 个包（{note}）",
              file=sys.stderr)
    report_wbs(wbs)
    if not args.dry_run:
        append_log({"ranAt": ran_at, "repo": body["repo"], "canonicalRepo": wbs["repo"], **({"app": app} if app else {}),
                    "environment": args.env,
                    "version": body["version"], "packages": len(body["packages"]), "deployedAt": body["deployedAt"],
                    "legacy": legacy, "wbsCenter": {k: v for k, v in wbs.items() if k != "body"}})
    return 1 if legacy["status"] == "failed" and args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
