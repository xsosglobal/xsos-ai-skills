#!/usr/bin/env python3
"""发布登记（xsos-package-plan）：每次发到测试或生产后，登记这次发出去了哪些工作包。

为什么要有这个脚本：02-wbs 的状态靠手填，总是落后于真实发布；看板想知道一个包是不是
已经发到测试、发到生产，只能猜分支。这里在每次发布的最后一步，按提交里的
`Work-Package: WP-…` 尾注、`feat(WP-…)` / `release(WP-…,WP-…)` 标题，以及
`Merge pull request #N from owner/feature/WP-…` 合并标题里分支名带的包号，算出
「这次比上次多发出去的包」，登记到 WBS 中心（POST /ledger/releases），看板与任务中心都读这一份。
「上次」用同一把钥匙从 WBS 中心读（GET /ledger/releases/latest，多应用仓库按应用分开）。

计入规则（WP-REL-001）：
- 一个包算「这次上线」，要区间里有带它包号的提交，且这些提交改了 docs/wbs 以外的文件；
  只改 docs/wbs 的立包、改状态提交不算。合并提交按它对第一个父提交的改动算。
- 多应用仓库（仓库名表里 multiApp，如 xsos-apps）必须带 --app <应用名>，只算改了 apps/<应用名>/ 下文件的提交；
  不带 --app、应用目录不存在都退出 1，不登记。
- 上线时间用 --deployed-at（带时区，换成 UTC）；手动登记必填；流水线（GitHub Actions、XSOS_RELEASE_PIPELINE=1、
  门户与玄枢的发布脚本）不传就取运行时刻并提示；晚于当前 5 分钟以上退出 1。
- 第一次登记（WBS 中心里没有上次）只记版本，包清单为空。
- 仓库名统一为 GitHub 仓库名：先查仓库名表（别名 → 标准名），查不到按 git 远端，仍得不到退出 1。

只说明「发到哪了」，不改 02-wbs 的 status、不判 done（done 仍按上生产时的基线比对）。
登记失败（没有钥匙、读不到上次、连不上、4xx、5xx）只告警、退出码 0，不让发布失败；加 --strict 才退出 1。
同一版本重跑时沿用已登记的包清单与上线时间，WBS 中心幂等重放。退回到以前登记过的版本时，WBS 中心不改已有记录、
返回 409，按登记失败告警。
退出码：0 发布照常；1 加了 --strict 且登记失败，或参数不对（没登记）；2 参数格式错。

先推快照（WP-REL-005）：写 WBS 中心发布之前，用同一把钥匙把本次发布提交的 docs/wbs 推成快照
POST /ledger/snapshots，刚立的包马上发布也不会因「快照里还没立包」被 422。只在提交位于本机
origin/develop 或 origin/main 上时推（WBS 中心只收这两个分支）；提交落后于分支头时推分支头，
不把 WBS 中心「最近快照」倒回旧提交。files 取法与宿主机快照补齐一致，validation 如实写
validate_wbs_pack.py 的结果。推快照的任何失败只告警，照样写发布，不改退出码。

用法:
    record_release.py --repo-dir . --env test --version $(git rev-parse HEAD)
    record_release.py --repo-dir . --env production --version <sha> --deployed-at 2026-12-17T10:30:00+08:00
    record_release.py --repo-dir ~/work/gitee/xsos-apps --app deviation-request --env test --version <sha> --deployed-at …
    record_release.py --repo-dir . --env production --version <sha> --dry-run
环境变量:
    XSOS_WBS_URL          WBS 中心接口根地址，默认生产 https://platform.szsyforging.com/api/v1/discussion/wbs-center
                          （写测试站时设为 https://platform-test.szsyforging.com/api/v1/discussion/wbs-center）
    XSOS_WBS_KEY          WBS 中心写入钥匙（每个仓库一把）；没有就读 XSOS_WBS_KEY_FILE，
                          默认 ~/.xsos/wbs-center/<仓库标准名>.key（权限必须 600）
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
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repo_names  # noqa: E402  同目录的仓库名表

# 缺省是 WBS 中心生产账本；要写测试站时设 XSOS_WBS_URL。
DEFAULT_WBS_URL = "https://platform.szsyforging.com/api/v1/discussion/wbs-center"
WBS_TIMEOUT = 20
WBS_DIR = Path.home() / ".xsos" / "wbs-center"
REC_FAIL = "::warning::发布登记失败（不影响发布）"
SNAP_FAIL = "::warning::WBS 中心推快照失败（不影响发布）"
# WBS 中心「这个仓库这个环境还没有发布」的 404 说明；地址配错也是 404，要靠它分开，免得误当第一次登记。
NO_RELEASE = "还没有发布记录"
SNAPSHOT_TIMEOUT = 30
SNAPSHOT_BRANCHES = ("develop", "main")  # 同时在两个上时 develop 优先
SNAPSHOT_FALLBACK = ("master",)  # 远端既没有 develop 也没有 main 时才认（WP-REL-006，如 xsos-iot-agent）
VALIDATOR = Path(__file__).resolve().parents[2] / "xsos-wbs-pack" / "scripts" / "validate_wbs_pack.py"
VALIDATOR_TIMEOUT = 300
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
    """参数或环境不对（仓库名、应用、上线时间）：不登记，退出 1。"""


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


def deployed_at(args, now: datetime.datetime) -> tuple[int, str]:
    """(上线时间 UTC 毫秒，精确到秒, 提示)。手动登记必填；流水线不传取运行时刻；不许晚于当前 5 分钟以上。"""
    if args.deployed_at:
        at = parse_time(args.deployed_at)
        if at > now + FUTURE_SLACK:
            raise ConfigError(f"--deployed-at {args.deployed_at} 晚于当前时间 5 分钟以上，上线时间不能在将来")
        return int(at.timestamp()) * 1000, ""
    caller = pipeline_caller()
    if caller:
        return int(now.timestamp()) * 1000, f"没传 --deployed-at，上线时间取运行时刻（{caller}）；流水线最好传切换完成时间"
    if args.dry_run:
        return int(now.timestamp()) * 1000, "没传 --deployed-at，预演按运行时刻；真登记时手动运行必须给"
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


def packages_since(repo: Path, prev: str, version: str, app: str) -> tuple[list[str], str, str]:
    """比上次登记的版本多发出去的包：(包清单, 说明, 告警)。"""
    def ancestor(a: str, b: str) -> bool:
        return _git_ok(repo, "merge-base", "--is-ancestor", a, b).returncode == 0

    suffix = f"（只算 apps/{app}/）" if app else ""
    if ancestor(prev, version):
        return packages_between(repo, prev, version, app), f"比上次 {prev[:8]} 多发出去的包{suffix}", ""
    if ancestor(version, prev):
        return [], f"上次登记的 {prev[:8]} 不在这次版本的历史里（回滚），只登记版本", ""
    if _git_ok(repo, "merge-base", prev, version).returncode != 0:
        note = f"上次登记的 {prev[:8]} 本机没有、或和这次版本没有共同历史，算不出包，只登记版本"
        return [], note, f"::warning::{note}；请人工核对这次上线了哪些包"
    # 两个版本各在一条分支上（从发布分支出版本，WP-REL-007）：记这次有、上次没有的，
    # 去掉上次那条分支上已发过的包号（摘过去的提交编号不同、包号相同）。
    ours = set(packages_between(repo, prev, version, app)) - set(packages_between(repo, version, prev, app))
    return sorted(ours), f"比上次 {prev[:8]} 多发出去的包（两个版本不在同一条分支上）{suffix}", ""


def plan(args) -> tuple[dict, str, str, list[str]]:
    """算出这次要登记的内容：(WBS 中心请求体, 钥匙, 说明, 提示)。
    参数不对抛 ConfigError（退出 1）；没有钥匙、读不到上次、算不出来抛 LedgerError。都不登记。"""
    repo = Path(args.repo_dir).resolve()
    version = git(repo, "rev-parse", args.version).strip()
    notices: list[str] = []
    name, hint = resolve_repo(repo, args.repo)
    notices += [hint] if hint else []
    app = check_app(repo, version, name, args.app)
    deployed, hint = deployed_at(args, datetime.datetime.now(datetime.timezone.utc))
    notices += [hint] if hint else []
    key, why = wbs_key(name)
    if key:
        last = previous_release(key, name, app, args.env)
    elif args.dry_run:
        last = {}
        notices.append(f"{why}，预演查不到上次登记，包清单按第一次算")
    else:
        raise LedgerError(why)
    prev = last.get("version", "")
    if prev and prev == version:
        # 同一版本重跑：沿用已登记的包清单与上线时间，幂等重放。历史导入的底子（baseline）不是一次真实上线，只记版本。
        packages = [] if last.get("baseline") else sorted(last["packages"])
        deployed = last["deployed_at_ms"]
        note = f"{version[:8]} 已登记过，沿用当时的包清单与上线时间（重跑）"
    elif prev:
        packages, note, hint = packages_since(repo, prev, version, app)
        notices += [hint] if hint else []
    else:
        packages, note = [], "第一次登记，只记版本（不按 02-wbs 全部算）"
    body = {"repo": name, "environment": args.env, "version": version, "deployed_at_ms": deployed, "packages": packages}
    if app:  # 多应用仓库带应用名；单应用仓库不带（WBS 中心对单应用仓库带 app 会 400）
        body["app"] = app
    return body, key, note, notices


# ---------- WBS 中心 ----------

def wbs_key(repo: str) -> tuple[str, str]:
    """(钥匙, 没有钥匙时的原因)。先环境变量，再本机 600 文件；钥匙本身不进任何输出。"""
    key = os.environ.get("XSOS_WBS_KEY", "").strip()
    if key:
        return key, ""
    path = Path(os.environ.get("XSOS_WBS_KEY_FILE") or WBS_DIR / f"{repo}.key").expanduser()
    if not path.is_file():
        return "", f"没有 WBS 中心钥匙（XSOS_WBS_KEY 或 {path}）"
    if path.stat().st_mode & 0o077:
        return "", f"WBS 中心钥匙文件 {path} 权限太宽（要 600），没读"
    try:
        key = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        return "", f"WBS 中心钥匙文件 {path} 读不了（{e.strerror}）"
    return key, "" if key else f"WBS 中心钥匙文件 {path} 是空的"


def wbs_reason(code: int, data: dict) -> str:
    reason = str(data.get("error") or data.get("message") or f"HTTP {code}")[:200]
    if data.get("unknown_packages"):
        reason += "：" + "、".join(map(str, data["unknown_packages"]))[:300]
    if data.get("canonical"):
        reason += f"（标准名 {data['canonical']}）"
    if data.get("apps"):
        reason += "（要带应用名：" + "、".join(map(str, data["apps"]))[:200] + "）"
    return reason


def wbs_request(method: str, path: str, key: str, timeout: int, payload: dict | None = None) -> tuple[int, dict, str]:
    """请求 WBS 中心：(状态码, 返回体, 连不上时的原因)。从不抛异常，钥匙不进返回值。"""
    url = (os.environ.get("XSOS_WBS_URL") or DEFAULT_WBS_URL).rstrip("/") + path
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    try:
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Accept": "application/json", "Authorization": f"Bearer {key}",
            **({"Content-Type": "application/json"} if data else {})})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return 0, {}, f"连不上 WBS 中心：{getattr(e, 'reason', e)}"[:300]
    try:
        data = json.loads(raw or b"{}")
        data = data if isinstance(data, dict) else {}
    except ValueError:
        data = {}
    return code, data, ""


def previous_release(key: str, repo: str, app: str, env: str) -> dict:
    """WBS 中心里这个仓库（多应用仓库：这个应用）这个环境最近一次发布；还没有发布返回空字典。
    读不到抛 LedgerError：不知道上次就算不出包，不能当成第一次登记。"""
    q = urllib.parse.urlencode({"repo": repo, "environment": env, **({"app": app} if app else {})})
    code, data, err = wbs_request("GET", f"/ledger/releases/latest?{q}", key, WBS_TIMEOUT)
    if err:
        raise LedgerError(f"读不到上次登记：{err}")
    if code == 404 and NO_RELEASE in str(data.get("error", "")):
        return {}
    if code != 200:
        raise LedgerError(f"读不到上次登记：HTTP {code} {wbs_reason(code, data)}")
    if not (isinstance(data.get("version"), str) and data["version"] and isinstance(data.get("packages"), list)
            and isinstance(data.get("deployed_at_ms"), int)):
        raise LedgerError("读不到上次登记：WBS 中心返回格式不对")
    return data


# ---------- 先推快照（WP-REL-005） ----------

def _git_ok(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


def snapshot_source(repo: Path, version: str) -> tuple[str, str, str]:
    """(分支, 要推的提交, 提示)。分支为空表示不推，提示写原因。
    只看本机远端跟踪分支 origin/develop、origin/main（不 fetch）：提交就是分支头时推它；
    在分支上但落后（回退、发布期间又合了提交）时推分支头，不把 WBS 中心「最近快照」倒回旧提交。"""
    def tips(names: tuple[str, ...]) -> list[tuple[str, str]]:
        found = [(b, _git_ok(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{b}^{{commit}}")) for b in names]
        return [(b, p.stdout.strip()) for b, p in found if p.returncode == 0 and p.stdout.strip()]

    behind: tuple[str, str] | None = None
    for branch, tip in tips(SNAPSHOT_BRANCHES) or tips(SNAPSHOT_FALLBACK):
        if tip == version:
            return branch, version, ""
        if behind is None and _git_ok(repo, "merge-base", "--is-ancestor", version, tip).returncode == 0:
            behind = (branch, tip)
    if behind:
        branch, tip = behind
        return branch, tip, (f"本次发布 {version[:8]} 在 {branch} 上但不是最新头，推 {branch} 最新头 {tip[:8]} 的快照"
                             "（含本次的包，不把 WBS 中心最近快照倒回旧提交）")
    return "", "", (f"本次发布 {version[:8]} 不在 origin/develop、origin/main 上（WBS 中心只收这两个分支的快照），"
                    "没推快照，照常写发布")


def _extract(repo: Path, commit: str, dest: Path, *paths: str) -> bool:
    """git archive 流式解到 dest（大仓库不整个读进内存）。"""
    arch = subprocess.Popen(["git", "archive", commit, *paths], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    tar = subprocess.run(["tar", "-x", "-C", str(dest)], stdin=arch.stdout, capture_output=True)
    arch.stdout.close()
    return arch.wait() == 0 and tar.returncode == 0


def run_validator(pack: Path) -> tuple[str, str]:
    """(passed / failed / 空, 提示)。如实记 validate_wbs_pack.py 的结果；校验器不在或跑崩了返回空，不冒充结果。"""
    if not VALIDATOR.is_file():
        return "", f"找不到校验器 {VALIDATOR}，快照不带 validation"
    try:
        p = subprocess.run([sys.executable, str(VALIDATOR), str(pack)], capture_output=True, text=True,
                           timeout=VALIDATOR_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return "", f"校验器没跑完（{type(e).__name__}），快照不带 validation"
    if p.returncode != 0 and "Traceback" in p.stderr:
        return "", "校验器运行出错（不是校验不通过），快照不带 validation"
    return ("passed" if p.returncode == 0 else "failed"), ""


def pack_dirs(repo: Path, commit: str) -> list[str]:
    """包清单所在目录：有 docs/wbs/02-wbs.md 只认它；没有才认 docs/wbs/<目录>/02-wbs.md（一层，WP-REL-006）。
    与 WBS 中心（xsos-wbs cmd/server/packdirs.go）一致。"""
    p = _git_ok(repo, "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", commit, "--", "docs/wbs")
    names = p.stdout.splitlines() if p.returncode == 0 else []
    if "docs/wbs/02-wbs.md" in names:
        return ["docs/wbs"]
    return sorted(n.rsplit("/", 1)[0] for n in names if n.count("/") == 3 and n.endswith("/02-wbs.md"))


def build_snapshot(repo: Path, name: str, branch: str, commit: str) -> tuple[dict | None, str]:
    """(快照请求体, 提示)。files 与宿主机快照补齐（snapshot_sync.py）同一取法：该提交 docs/wbs 下全部 .md
    （含子目录），路径带 docs/wbs/ 前缀，按文本读，同一提交两边内容相同、互为幂等。不带 app（多应用仓库快照整仓）。"""
    dirs = pack_dirs(repo, commit)
    if not dirs:
        return None, f"{commit[:8]} 没有 docs/wbs/02-wbs.md，没推快照"
    with tempfile.TemporaryDirectory(prefix="xsos-snapshot-") as td:
        src = Path(td)
        # 整仓取出：校验器要核对验收证据指向的代码与测试文件是否存在（与宿主机补齐一致）。
        if not _extract(repo, commit, src):
            return None, f"取不出 {commit[:8]} 的文件，没推快照"
        wbs = src / "docs" / "wbs"
        try:
            files = {p.relative_to(src).as_posix(): p.read_text(encoding="utf-8") for p in sorted(wbs.rglob("*.md"))}
        except (OSError, UnicodeDecodeError) as e:
            return None, f"读 {commit[:8]} 的 docs/wbs 失败（{type(e).__name__}），没推快照"
        results = [run_validator(src / d) for d in dirs]
    hint = next((h for _, h in results if h), "")
    states = {v for v, _ in results}
    validation = "" if "" in states else "failed" if "failed" in states else "passed"  # 有一份没跑成就不写结果
    body = {"repo": name, "branch": branch, "commit": commit, "files": files}
    if validation:
        body["validation"] = validation
    return body, hint


def push_snapshot(repo_dir: str, body: dict, key: str, dry_run: bool) -> dict:
    """写发布之前把本次发布提交的 docs/wbs 推成快照。从不抛异常：结果在返回值里
    （status=ok/existing/skipped/failed/dry_run）。"""
    repo, name, version = Path(repo_dir).resolve(), body["repo"], body["version"]
    out: dict = {"repo": name}
    branch, commit, note = snapshot_source(repo, version)
    out.update({"branch": branch, "commit": commit} if branch else {})
    if note:
        out["note"] = note
    if not branch:
        return {**out, "status": "skipped", "reason": note}
    if dry_run:
        p = _git_ok(repo, "ls-tree", "-r", "--name-only", commit, "--", "docs/wbs")
        return {**out, "status": "dry_run", "files": sum(1 for f in p.stdout.splitlines() if f.endswith(".md"))}
    snap, hint = build_snapshot(repo, name, branch, commit)
    if hint:
        out["hint"] = hint
    if snap is None:
        return {**out, "status": "skipped", "reason": hint}
    out.update({"files": len(snap["files"]), "validation": snap.get("validation", "")})
    code, data, err = wbs_request("POST", "/ledger/snapshots", key, SNAPSHOT_TIMEOUT, snap)
    if err:
        return {**out, "status": "failed", "code": 0, "reason": err}
    if code == 201:
        return {**out, "status": "ok", "code": code}
    if code == 200 and data.get("existing"):
        return {**out, "status": "existing", "code": code}
    return {**out, "status": "failed", "code": code, "reason": wbs_reason(code, data)}


def report_snapshot(result: dict) -> None:
    status = result["status"]
    for k in ("note", "hint"):
        if result.get(k) and result.get(k) != result.get("reason"):
            print(result[k], file=sys.stderr)
    if status in ("ok", "existing"):
        print(f"WBS 中心：已推快照 {result['branch']} {result['commit'][:8]}"
              f"（{'已有，幂等' if status == 'existing' else '新快照'}，{result['files']} 个文件，"
              f"校验 {result.get('validation') or '未记'}）", file=sys.stderr)
    elif status == "skipped":
        print(result["reason"], file=sys.stderr)
    elif status == "failed":
        code = f"HTTP {result['code']}" if result["code"] else "未连上"
        print(f"{SNAP_FAIL}：{code} {result['reason']}；照样写发布", file=sys.stderr)


def write_release(body: dict, key: str) -> dict:
    """写一条发布登记。从不抛异常：结果放在返回值里（status=ok/existing/failed）。"""
    code, data, err = wbs_request("POST", "/ledger/releases", key, WBS_TIMEOUT, body)
    if err:
        return {"status": "failed", "code": 0, "reason": err}
    if code == 201:
        return {"status": "ok", "code": code}
    if code == 200 and data.get("existing"):
        return {"status": "existing", "code": code}
    return {"status": "failed", "code": code, "reason": f"HTTP {code} {wbs_reason(code, data)}"}


def write_summary(args, result: dict, snapshot: dict | None = None) -> None:
    """GitHub Actions 里写一行步骤摘要；别处不写。"""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    def part(r: dict) -> str:
        return r["status"] + (f"（{r['reason']}）" if r.get("reason") else "")
    target = f"{args.repo or ''}{'/' + args.app if args.app else ''} {args.env} {args.version[:8]}".strip()
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"- 发布登记 {target}：WBS 中心 {part(result)}{'，快照 ' + part(snapshot) if snapshot else ''}\n")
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
    ap.add_argument("--dry-run", action="store_true", help="只算出这次的包，不登记（有钥匙时会读上次登记）")
    ap.add_argument("--strict", action="store_true", help="登记失败时退出码 1（默认只告警；推快照失败从不改退出码）")
    args = ap.parse_args(argv)
    try:
        body, key, note, notices = plan(args)
    except ConfigError as e:
        # 参数不对：不猜、不登记，退出 1（不论 --strict）。
        print(f"::error::发布登记没做（参数不对，没有登记）：{e}", file=sys.stderr)
        return 1
    except LedgerError as e:
        print(f"{REC_FAIL}：{e}", file=sys.stderr)
        write_summary(args, {"status": "failed", "reason": str(e)[:300]})
        return 1 if args.strict else 0
    # 先推快照再写发布（WP-REL-005）：快照失败只告警，照样写发布。
    snap = push_snapshot(args.repo_dir, body, key, args.dry_run)
    result = {"status": "dry_run"} if args.dry_run else write_release(body, key)
    print(json.dumps({**body, "note": note, "dryRun": args.dry_run, "wbsSnapshot": snap, "wbsCenter": result},
                     ensure_ascii=False))
    for n in notices:
        print(n, file=sys.stderr)
    report_snapshot(snap)
    failed = result["status"] == "failed"
    if failed:
        print(f"{REC_FAIL}：{result['reason']}", file=sys.stderr)
    else:
        done = {"ok": "新记录", "existing": "重放，已有", "dry_run": "预演，没登记"}[result["status"]]
        print(f"发布登记：{body['repo']}{'/' + args.app if args.app else ''} {args.env} {body['version'][:8]} · "
              f"{len(body['packages'])} 个包（{note}）· WBS 中心{done}", file=sys.stderr)
    if not args.dry_run:
        write_summary(args, result, snap)
    return 1 if failed and args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
