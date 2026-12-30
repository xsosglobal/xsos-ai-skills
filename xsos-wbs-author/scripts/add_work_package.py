#!/usr/bin/env python3
"""把一个工作包写进 WBS Pack，并保证写完之后结构门禁仍然通过。

为什么要有这个脚本：手工往 `docs/wbs` 里加工作包，出错的从来不是想不清楚
需求，而是机械动作——插错位置、往表格中间带进一个空行(后面所有行会被
validator 静默跳过)、wp_id 撞号、`acceptance_ref` 和 `06-acceptance.md` 的
标题对不上、忘了写 `01-requirements.md` 章节导致门禁直接红。

所以这里的分工是：**理解需求交给人或模型，改文件交给这个脚本。**
脚本只做确定性的事，做完立刻跑一遍 validator；不通过就整体回滚，
绝不留下半截的 pack。

用法（优先用 stdin，写成文件没人会删它）:
    add_work_package.py <pack_dir> --spec -            # 从 stdin 读，无残留
    add_work_package.py <pack_dir> --spec - --dry-run
    add_work_package.py <pack_dir> --spec spec.json    # 需要留档时才用文件
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterable

SKILL_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = SKILL_ROOT.parent / "xsos-wbs-pack" / "scripts" / "validate_wbs_pack.py"

WP_ID_RE = re.compile(r"WP-[A-Z0-9]+(?:-[A-Z0-9]+)?-\d{3}")
REQ_REF_RE = re.compile(
    r"^(REQ-(?:[A-Z0-9]+-)*\d{3})@v([1-9]\d*)$"
)
SRC_ID_RE = re.compile(r"^SRC-(?:[A-Z0-9]+-)*\d{3}$")
RISK_ID_RE = re.compile(r"^RISK-(?:[A-Z0-9]+-)*\d{3}$")
ALLOWED_STATUS = {
    "proposed", "todo", "in_progress", "blocked", "review", "done", "cancelled",
}

# 02-wbs.md 的列序。顺序错了整张表就串位，所以写死在这里。
# type → wp_id 中段。取值来自三个仓库的实际用法：
# xsos_admin 的 WP-FS-/WP-INTEG-、xsos-auth-center 的 WP-FE-/WP-QA-/WP-DOC-、
# xsos-platform-portal 的 WP-FE-/WP-DOC-。
SERIES_BY_TYPE = {
    "backend": "BE",
    "frontend": "FE",
    "fullstack": "FS",
    "integration": "INTEG",
    "documentation": "DOC",
    "qa": "QA",
    "poc": "POC",
    "release": "REL",
}

COLUMNS = [
    "wp_id", "title_cn", "title_en", "type", "owner", "status",
    "depends_on", "scope", "non_goals", "acceptance_ref", "outputs",
]
COMMON_REQUIRED = ["title_cn", "title_en", "type", "owner", "scope", "acceptance"]

V2_REQUIRED_COLUMNS = {
    "wp_id", "title_cn", "title_en", "type", "owner", "status",
    "depends_on", "scope", "non_goals", "acceptance_ref", "outputs",
    "requirement_refs", "delivery_target", "delivery_counted", "baseline_ref",
    "planned_start", "planned_finish", "forecast_finish", "actual_start",
    "actual_finish", "change_ref", "run_ref", "release_ref",
}

SOURCE_HEADING = "## Source Register / 来源登记"
REQUIREMENT_HEADING = "## Requirement Register / 需求登记"
DELIVERY_TARGETS = {"none", "review", "production"}
ARTIFACT_TYPES = ("requirement", "page", "api", "data", "acceptance", "risk", "handoff")
ARTIFACT_DECISIONS = ("page", "api", "data")
SOURCE_REGISTER_COLUMNS = {
    "source_id", "source_type", "source_ref", "captured_at", "note",
}
REQUIREMENT_REGISTER_COLUMNS = {
    "req_id", "version", "requirement_cn", "requirement_en", "priority",
    "owner", "status", "source_refs", "acceptance_refs", "baseline_ref",
    "approved_at", "supersedes", "change_ref",
}
RISK_REGISTER_COLUMNS = {
    "risk_id", "risk_cn", "risk_en", "probability", "impact", "owner",
    "trigger", "response", "due_date", "related_wp", "residual_risk",
    "status", "accepted_by",
}


class SpecError(Exception):
    pass


def read_spec(source: str) -> dict:
    raw = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        spec = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SpecError(f"spec 不是合法 JSON: {exc}") from exc
    if not isinstance(spec, dict):
        raise SpecError("spec 顶层必须是对象")
    return spec


def split_markdown_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def is_separator_row(line: str) -> bool:
    if not line.strip().startswith("|"):
        return False
    cells = split_markdown_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def markdown_tables(text: str) -> list[tuple[list[str], int, int, list[list[str]]]]:
    """Return ``(headers, header_index, separator_index, rows)`` for tables.

    Schema v2 deliberately resolves values by header name. Column position may
    change without making the author write into the wrong field.
    """
    lines = text.splitlines()
    tables = []
    for index in range(len(lines) - 1):
        if not lines[index].strip().startswith("|") or not is_separator_row(lines[index + 1]):
            continue
        headers = [cell.lower() for cell in split_markdown_row(lines[index])]
        rows = []
        cursor = index + 2
        while cursor < len(lines) and lines[cursor].strip().startswith("|"):
            rows.append(split_markdown_row(lines[cursor]))
            cursor += 1
        tables.append((headers, index, index + 1, rows))
    return tables


def find_table(text: str, key: str, path: Path) -> tuple[list[str], int, int, list[list[str]]]:
    for table in markdown_tables(text):
        if key in table[0]:
            return table
    raise SpecError(f"{path.name} 里找不到含 `{key}` 列的 Markdown 表格")


def project_schema(pack: Path) -> int:
    """Read schema only from the 00-brief Project Control table.

    A prose mention such as ``wbs_schema: 2`` must not opt a legacy pack into
    stricter behavior. The explicit table row is the migration boundary.
    """
    brief = pack / "00-brief.md"
    if not brief.exists():
        return 1
    selected: list[str] = []
    inside = False
    for line in brief.read_text(encoding="utf-8").splitlines():
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            if "project control" in heading.group(1).lower():
                inside = True
                selected.append(line)
                continue
            if inside:
                break
        elif inside:
            selected.append(line)
    if not selected:
        return 1

    values: dict[str, str] = {}
    for headers, _, _, rows in markdown_tables("\n".join(selected)):
        if "wbs_schema" in headers:
            if len(rows) != 1:
                raise SpecError("00-brief.md Project Control 宽表必须只有一行数据")
            values.update({
                header: rows[0][index] if index < len(rows[0]) else ""
                for index, header in enumerate(headers)
            })
        elif "field" in headers and "value" in headers:
            field_index = headers.index("field")
            value_index = headers.index("value")
            for row in rows:
                if field_index < len(row):
                    key = row[field_index].strip().lower().replace("-", "_").replace(" ", "_")
                    values[key] = row[value_index].strip() if value_index < len(row) else ""
    raw = values.get("wbs_schema", "")
    if not raw:
        return 1
    try:
        schema = int(raw)
    except ValueError as exc:
        raise SpecError("00-brief.md Project Control 的 wbs_schema 必须是整数") from exc
    if schema not in (1, 2):
        raise SpecError(f"不支持 wbs_schema={schema}")
    return schema


def table_rows_by_key(text: str, key: str, path: Path) -> list[dict[str, str]]:
    headers, _, _, rows = find_table(text, key, path)
    return [
        {header: cells[index] if index < len(cells) else "" for index, header in enumerate(headers)}
        for cells in rows
    ]


# 扫「同主题的已有包」，防的是 162 那类重复：同一件事被两个时期各立一个包。
# 不做语义判重（判不准还误导），只做业务词共现——提取新包标题/范围里的中文
# 业务词，在已有包里找命中同样词的，列出来让人当场判「是不是重复/该合并」。
# 只提示，不拦：合并与否是人的判断，工具的职责是让人「看得见」已有的相关包。

# 通用词剔除表：这些词几乎每个包都有，命中它们不说明是同主题。
_SCAN_STOPWORDS = frozenset({
    "迁移", "接入", "合同", "流程", "功能", "模块", "支持", "实现", "新增", "修复",
    "优化", "调整", "补齐", "登记", "验收", "交付", "联调", "页面", "接口", "服务",
    "数据", "业务", "系统", "平台", "前端", "后端", "管理", "处理", "配置", "规则",
    "owner", "portal", "web", "api",
    # 动作/形容类通用词——它们跨模块高频出现，命中不说明同主题。
    # 注意：只加真正通用的，业务实体词（炉号、头像、密码、库位…）绝不进这里。
    "复用", "校验", "去重", "生成", "导入", "导出", "上传", "下载", "预览",
    "删除", "编辑", "查询", "列表", "详情", "保存", "提交", "确认", "取消",
    "真实", "本地", "共享", "批量", "单个", "默认", "自动", "手动", "完整",
    "Personal", "personal", "and", "profile",
})


def _scan_terms(text: str) -> set[str]:
    """从一段文字里抽候选业务词。

    中文没有词边界，又不想引分词库，所以对每个汉字连串取 2-4 字滑窗 n-gram：
    「个人中心密码」会产出「个人」「中心」「个人中心」「密码」等，两个包只要
    共用其中几个就说明可能同主题。碎片（如「础资」）靠 >=2 词共现的阈值和
    stopword 滤掉，宁可多抓几个候选也不漏——这是提示，不是判定。
    """
    terms: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        for n in (2, 3, 4):
            for i in range(len(run) - n + 1):
                gram = run[i:i + n]
                if gram not in _SCAN_STOPWORDS:
                    terms.add(gram)
    # 英文标识（如 File、MTC、SRM）也算业务词，命中往往很准
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", (text or "")):
        low = tok.lower()
        if low in _SCAN_STOPWORDS:
            continue
        terms.add(tok)
    return terms


def _condense_overlap(overlap: set[str]) -> list[str]:
    """把命中词精简到可读：丢掉被更长命中词包含的碎片（有「个人中心」就不再列
    「个人」「中心」「人中心」），只留最长的几个。匹配照用全部 n-gram，这里只
    管展示——人要看的是「哪几个业务词撞了」，不是一屏 n-gram 碎片。"""
    kept: list[str] = []
    for term in sorted(overlap, key=len, reverse=True):
        if any(term != longer and term in longer for longer in kept):
            continue
        kept.append(term)
    # 展示优先长词（更像完整业务词），最多 6 个
    kept.sort(key=lambda t: (-len(t), t))
    return kept[:6]


def scan_similar_packages(spec: dict, wbs_text: str, base_text: str) -> None:
    """建包时扫已有包，命中同主题就在 stderr 提示（不拦）。"""
    new_blob = " ".join(str(spec.get(f, "")) for f in ("title_cn", "title_en", "scope"))
    new_terms = _scan_terms(new_blob)
    if not new_terms:
        return

    # 已有包：本地 + 集成/远端分支的并集，去重按 wp_id。
    seen: dict[str, dict[str, str]] = {}
    for text in (wbs_text, base_text):
        if not text:
            continue
        try:
            rows = table_rows_by_key(text, "wp_id", Path("02-wbs.md"))
        except Exception:
            continue
        for row in rows:
            wid = str(row.get("wp_id", "")).strip()
            if wid:
                seen.setdefault(wid, row)

    hits: list[tuple[str, str, list[str]]] = []
    for wid, row in seen.items():
        blob = " ".join(str(row.get(f, "")) for f in ("title_cn", "title_en", "scope"))
        overlap = new_terms & _scan_terms(blob)
        condensed = _condense_overlap(overlap)
        # 至少 2 个「精简后」的业务词共现才提示——碎片撞一两个太容易巧合。
        if len(condensed) >= 2:
            hits.append((wid, str(row.get("title_cn", "")).strip(), condensed))

    if not hits:
        return
    hits.sort(key=lambda h: len(h[2]), reverse=True)
    print("⚠ 建包提示：以下已有包与本次涉及相同业务词——可能属于同一模块：",
          file=sys.stderr)
    for wid, title, overlap in hits[:6]:
        print(f"  - {wid} {title}  （共同词：{'、'.join(overlap)}）", file=sys.stderr)
    if len(hits) > 6:
        print(f"  …另有 {len(hits) - 6} 个也有重叠，未全列。", file=sys.stderr)
    # 引导按"交付范围+验收"判断，而不是望文生义：同模块≠同需求。
    print("  这是提醒不是拦截。**同一模块不代表同一需求**——请打开上面这些包，", file=sys.stderr)
    print("  比较它们的【交付范围(scope)】和【验收标准(acceptance)】再判断：", file=sys.stderr)
    print("    · 交付范围与已有包重叠 → 这是同一交付物的补充，改原包并保留变更记录，别新立。", file=sys.stderr)
    print("    · 范围不同、是这个模块的独立新能力 → 新建包，正常继续。", file=sys.stderr)
    print("  详见 references/module-aggregation.md。", file=sys.stderr)


def configured_owners(pack: Path) -> tuple[dict[str, str], set[str]]:
    path = pack / "OWNERS.md"
    if not path.exists():
        raise SpecError("wbs_schema=2 缺少 OWNERS.md，不能确认责任人")
    rows = table_rows_by_key(path.read_text(encoding="utf-8"), "role", path)
    roles: dict[str, str] = {}
    names: set[str] = set()
    placeholders = {"", "none", "tbd", "n/a", "-", "owner"}
    for row in rows:
        role = str(row.get("role", "")).strip()
        name = str(row.get("name", "")).strip()
        if not role or name.lower() in placeholders:
            continue
        roles[role] = name
        names.add(name)
    return roles, names


def require_configured_owner(pack: Path, value: object, field: str) -> str:
    owner = str(value or "").strip()
    roles, names = configured_owners(pack)
    if owner in roles or owner in names:
        return owner
    raise SpecError(
        f"{field}={owner or '<empty>'} 未在 OWNERS.md 解析到具体人员；"
        "先填写 owner，再生成 WBS 草案"
    )


def insert_named_table_row(
    text: str,
    key: str,
    values: dict[str, object],
    path: Path,
    *,
    default: str = "",
) -> str:
    headers, _, separator_index, _ = find_table(text, key, path)
    row = "| " + " | ".join(
        table_cell(str(values.get(header, default)), header) for header in headers
    ) + " |"
    lines = text.splitlines()
    lines.insert(separator_index + 1, row)
    return "\n".join(lines) + "\n"


def work_package_ids(text: str) -> set[str]:
    ids: set[str] = set()
    for headers, _, _, rows in markdown_tables(text):
        if "wp_id" not in headers:
            continue
        index = headers.index("wp_id")
        for cells in rows:
            if index < len(cells) and WP_ID_RE.fullmatch(cells[index].strip("` ")):
                ids.add(cells[index].strip("` "))
    return ids


def _used_numbers(text: str, prefix: str) -> list[int]:
    ids = work_package_ids(text)
    if ids:
        return [int(value[len(prefix):]) for value in ids if value.startswith(prefix)]
    # Backward-compatible fallback for small callers/tests that pass row snippets.
    return [int(m.group(1)) for m in re.finditer(rf"{re.escape(prefix)}(\d{{3}})", text)]


def remote_branch_wbs(pack: Path, limit: int = 60) -> str:
    """把所有远端分支上的 02-wbs.md 拼起来。

    只看集成分支还不够:**挂着的 PR 占了号,但那些号还没进 develop**。
    2026-08-27 我的 PR 用 080 等合并期间,并行会话把 080 也用了,两边都
    "看起来没占用"。扫远端分支能把这类冲突提前到写作时暴露,而不是等到
    合并那一刻。

    这挡不住两个会话在同一分钟各自分配的真竞态——那种只能靠门禁的重复
    wp_id 检查兜底。
    """
    repo = _repo_root(pack)
    if repo is None:
        return ""
    rel = (pack.relative_to(repo) / "02-wbs.md").as_posix()
    refs = subprocess.run(
        ["git", "-C", str(repo), "for-each-ref", "--sort=-committerdate",
         f"--count={limit}", "--format=%(refname)", "refs/remotes/origin"],
        capture_output=True, text=True).stdout.split()
    chunks = []
    for ref in refs:
        out = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{rel}"],
                             capture_output=True, text=True)
        if out.returncode == 0:
            chunks.append(out.stdout)
    return "\n".join(chunks)


def _repo_root(pack: Path) -> Path | None:
    repo = pack
    while repo != repo.parent and not (repo / ".git").exists():
        repo = repo.parent
    return repo if (repo / ".git").exists() else None


def base_ref_wbs(pack: Path, base_ref: str) -> str:
    """读集成分支上的 02-wbs.md。

    编号必须按**集成分支**取,不能只看当前工作树:功能分支往往落后 develop
    十几个提交,按本地文件算出来的号早被别人占了。2026-08-27 连着撞了两次
    ——一次是基于旧 develop 写的包,一次是 PR 挂着的期间号被并行会话抢走。
    """
    repo = _repo_root(pack)
    if repo is None:
        return ""
    rel = pack.relative_to(repo) / "02-wbs.md"
    subprocess.run(["git", "-C", str(repo), "fetch", "--quiet", "origin"],
                   capture_output=True)
    result = subprocess.run(["git", "-C", str(repo), "show", f"{base_ref}:{rel.as_posix()}"],
                            capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else ""


def next_wp_id(wbs_text: str, series: str, base_text: str = "", held: Iterable[int] = ()) -> str:
    """取该系列的最大编号 + 1,本地、集成分支与本机号段账取并集。

    编号只增不复用——复用会让历史引用指向别的包。取并集是因为几边都可能有
    别人没有的包:本地有未推的新包,集成分支有别人已合并的新包,本机账里有别的
    worktree 刚取走、还没提交的草稿。

    held 是本机账上已经占掉的号:同一台机器上另一个 worktree 的**未提交**草稿,
    在文件快照里根本不存在,只有账上看得到。2026-10-07 WP-BE-163 就是这么撞的。
    """
    prefix = f"WP-{series}-"
    used = _used_numbers(wbs_text, prefix) + _used_numbers(base_text, prefix) + list(held)
    return f"{prefix}{max(used, default=0) + 1:03d}"


# ──────────────────────────────────────────────────────────────────────────
# 本机号段账
#
# 号池的唯一事实源一直是 pack 文件,而 pack 是 **每个 worktree 一份** 的工作树副本:
# 未提交的占号行对别的 worktree、别的会话完全不可见。2026-10-07 就是这么撞的——
# 两个 worktree 各自算到 WP-BE-163,两边扫本地、扫 origin/develop、扫远端分支
# 都"看起来没占用",合并时才会发现两行同号(validate_wbs_pack.py 那时才报)。
#
# 远端分支扫描只能看见**已推送**的行,挡住的是"挂着的 PR 占号";挡不住同机并发
# 的草稿期。这里补上这一段:取号当刻把号写进工作树之外的账本并加锁,而账本在
# 本机所有 worktree、所有会话之间共享。
#
# 账本只增不改(JSONL),一个号的当前状态 = 该号最后一条记录:
#   reserved —— 已取号未落盘(草稿期),超过保留时长自动失效,免得废弃草稿把号锁死
#   written  —— 已落盘,只要那行还在它所记录的工作树里就继续占着
#   released —— 人显式释放(改号、废弃)
# ──────────────────────────────────────────────────────────────────────────

LEDGER_ENV = "XSOS_WP_ID_LEDGER"
LEDGER_HOLD_HOURS_ENV = "XSOS_WP_ID_HOLD_HOURS"
LEDGER_DEFAULT_HOLD_HOURS = 24.0


def ledger_file(repo_common_dir: str = "") -> Path:
    """账本位置:优先显式指定,否则放在 **git common dir** 里。

    common dir 是同一个 clone 的所有 worktree 共用的目录——这正是要的共享范围,
    而且它天然按仓库分账(不需要在账里再筛 repo),也一定写得进去。
    放到家目录(~/.xsos)试过,会撞上沙箱与权限:agent 环境里 `mkdir ~/.xsos`
    直接 Operation not permitted,账本写不进去就等于没有排他。
    """
    override = os.environ.get(LEDGER_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    if repo_common_dir:
        return Path(repo_common_dir) / "xsos-wp-id-ledger.jsonl"
    return Path.home() / ".xsos" / "wp-id-ledger.jsonl"


def repo_key(pack: Path) -> str:
    """同一仓库的所有 worktree 共用一把键:git common dir。

    用 common dir 而不是工作树路径,是因为要的正是"跨 worktree 可见"。
    """
    repo = _repo_root(pack)
    if repo is None:
        return ""
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip():
        return str(Path(result.stdout.strip()).resolve())
    dotgit = repo / ".git"
    return str(dotgit.resolve() if dotgit.exists() else repo.resolve())


def _git_field(pack: Path, *args: str) -> str:
    repo = _repo_root(pack)
    if repo is None:
        return ""
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


class IdLedger:
    """本机号段账:取号当刻排他,跨 worktree、跨会话立即可见。"""

    def __init__(self, pack: Path, spec: dict, path: Path | None = None):
        self.pack = pack
        self.repo = repo_key(pack)
        self.path = path or ledger_file(self.repo)
        self.worktree = _git_field(pack, "rev-parse", "--show-toplevel") or str(pack)
        self.branch = _git_field(pack, "rev-parse", "--abbrev-ref", "HEAD")
        self.owner = str(spec.get("owner", "")).strip()
        try:
            self.hold_hours = float(os.environ.get(LEDGER_HOLD_HOURS_ENV, "") or LEDGER_DEFAULT_HOLD_HOURS)
        except ValueError:
            self.hold_hours = LEDGER_DEFAULT_HOLD_HOURS
        self.series = ""
        self.degraded = False
        self.reason = "" if self.repo else "pack 不在 git 仓库里,取不到仓库键"

    @property
    def available(self) -> bool:
        if self.repo:
            return True
        return False

    def _warn_degraded(self, exc: OSError) -> None:
        """账本坏了或写不进去时只告警,绝不因此挡住取号——排他是增强,不是门禁。

        同时写 stdout:立包工具(DSH 包装层)成功时只回显 stdout,stderr 会被丢掉,
        而"没有排他"这件事必须被看见。
        """
        if not self.degraded:
            self.degraded = True
            message = f"警告: 本机号段账 {self.path} 用不了({exc})——本次取号没有跨 worktree 排他。"
            print(message, file=sys.stderr)
            print(message)

    # ---- 账本读写 ----

    def _records(self) -> list[dict]:
        try:
            if not self.path.exists():
                return []
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            self._warn_degraded(exc)
            return []
        entries: list[dict] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue  # 坏行只跳过,绝不因为账本坏掉就挡住取号
            if isinstance(record, dict) and record.get("wp_id"):
                entries.append(record)
        return entries

    def _append(self, record: dict) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            self._warn_degraded(exc)
            return False
        return True

    def _latest_by_id(self) -> dict[str, dict]:
        latest: dict[str, dict] = {}
        for record in self._records():
            if record.get("repo") != self.repo:
                continue
            latest[str(record["wp_id"])] = record
        return latest

    def _row_present(self, record: dict) -> bool | None:
        """written 记录对应的那行还在吗:True 在、False 确定没了、None 看不到。

        行确定没了(改号、废弃、回滚)就必须**立刻**释放,不能靠保留时长兜着——
        否则一次改号会把旧号锁死一整个保留期。看不到文件时才保守处理。
        """
        wbs = Path(str(record.get("wbs") or ""))
        if not wbs.is_file():
            wbs = Path(str(record.get("pack", ""))) / "02-wbs.md"
        if not wbs.is_file():
            return None
        try:
            text = wbs.read_text(encoding="utf-8")
        except OSError:
            return None
        return str(record["wp_id"]) in work_package_ids(text)

    def _expired(self, record: dict) -> bool:
        stamp = str(record.get("at", ""))
        try:
            moment = datetime.datetime.fromisoformat(stamp)
        except ValueError:
            return False
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=datetime.timezone.utc)
        age = datetime.datetime.now(datetime.timezone.utc) - moment
        return age.total_seconds() > self.hold_hours * 3600

    def held(self) -> dict[str, dict]:
        """当前还占着号的记录,按 wp_id 索引。"""
        alive: dict[str, dict] = {}
        for wp_id, record in self._latest_by_id().items():
            state = str(record.get("state", "reserved"))
            if state == "released":
                continue
            if state == "written":
                present = self._row_present(record)
                if present is True:
                    alive[wp_id] = record
                    continue
                if present is False:
                    continue  # 行没了 = 号空出来了,立即释放
            if not self._expired(record):
                alive[wp_id] = record
        return alive

    def held_elsewhere(self) -> dict[str, dict]:
        """别的 worktree 占着的号。自己占的号不在此列:草稿(wbs_draft)与落盘
        (wbs_commit)是同一份草稿的两次调用,必须复用一个号,不能被自己顶掉。"""
        return {wp_id: record for wp_id, record in self.held().items()
                if str(record.get("worktree", "")) != self.worktree}

    def held_numbers(self, series: str) -> list[int]:
        prefix = f"WP-{series}-"
        numbers = []
        for wp_id in self.held_elsewhere():
            if wp_id.startswith(prefix) and wp_id[len(prefix):].isdigit():
                numbers.append(int(wp_id[len(prefix):]))
        return numbers

    # ---- 取号 / 落盘 / 释放 ----

    def _describe(self, record: dict) -> str:
        return (f"{record.get('wp_id')} 已被 {record.get('worktree')}"
                f"(分支 {record.get('branch')},owner {record.get('owner') or '未填'},"
                f"{record.get('at')},{record.get('state')}) 占着")

    def reserve(self, wp_id: str, series: str) -> None:
        """取号当刻占号。同一 worktree 重复取同一个号是幂等的(草稿→落盘走两遍)。"""
        with self._lock():
            self.series = series
            existing = self.held().get(wp_id)
            if existing is not None:
                if str(existing.get("worktree")) == self.worktree:
                    return
                raise SpecError(
                    f"{self._describe(existing)}。换一个号,或确认那份草稿已废弃后 "
                    f"`--release-id {wp_id}` 释放。")
            self._append(self._entry(wp_id, "reserved"))

    def confirm(self, wp_id: str) -> None:
        with self._lock():
            self._append(self._entry(wp_id, "written"))

    def release(self, wp_id: str) -> None:
        with self._lock():
            self._append(self._entry(wp_id, "released"))

    def _entry(self, wp_id: str, state: str) -> dict:
        return {
            "at": datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds"),
            "repo": self.repo,
            "series": self.series or wp_id.rsplit("-", 1)[0],
            "wp_id": wp_id,
            "state": state,
            "pack": str(self.pack),
            "wbs": str(self.pack / "02-wbs.md"),
            "worktree": self.worktree,
            "branch": self.branch,
            "owner": self.owner,
            "pid": os.getpid(),
        }

    def _lock(self):
        return _LedgerLock(self.path)


class _LedgerLock:
    """账本锁:读-判断-追加必须原子,否则两个会话会同时写同一个号。"""

    def __init__(self, path: Path):
        self.lock_path = path.with_suffix(path.suffix + ".lock")
        self.handle = None

    def __enter__(self):
        try:
            import fcntl
        except ImportError:  # 非 POSIX:退化成不加锁,但仍可用
            return self
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = self.lock_path.open("a+", encoding="utf-8")
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        except OSError:
            self.handle = None
        return self

    def __exit__(self, *_exc):
        if self.handle is not None:
            try:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.handle.close()
                self.handle = None
        return False


def table_cell(value: str, field: str) -> str:
    """表格单元格不能含 | 或换行，否则整行结构被破坏。不静默替换，直接报错。"""
    if "|" in value:
        raise SpecError(f"字段 {field} 含 `|`，会把表格切断。请改写这段文字后重试。")
    if "\n" in value:
        raise SpecError(f"字段 {field} 含换行，表格行必须是一行。请改写后重试。")
    return " ".join(value.split())


# 来源门禁与 xsos-wbs-pack/scripts/validate_wbs_pack.py 的 check_sources 同一套规则：
# 行里有 BUG-/REQ- 加 12 位大写十六进制的编号，或写成「内部：<原因>」（原因至少 4 个字）。
# 两个 skill 分开安装，所以这里各存一份，改规则时两边一起改。
SOURCE_ID_RE = re.compile(r"(?<![0-9A-Za-z-])(?:BUG|REQ)-[0-9A-F]{12}(?![0-9A-Za-z])")
SOURCE_INTERNAL_RE = re.compile(r"^内部\s*[：:]\s*(.*?)\s*$")


def source_line(value) -> str:
    if not isinstance(value, str) or not value.strip() or "\n" in value:
        raise SpecError("source 必须是一行文字：BUG-<12位十六进制>、REQ-<12位十六进制>，或「内部：<原因>」")
    value = value.strip()
    internal = SOURCE_INTERNAL_RE.match(value)
    if SOURCE_ID_RE.search(value) or (internal and len(internal.group(1)) >= 4):
        return f"- 来源：{value}\n"
    raise SpecError(
        "source 没有可反查的编号。写小源反馈的 BUG-xxxxxxxxxxxx、需求讨论帖子的 REQ-xxxxxxxxxxxx，"
        "没有对应反馈或需求时写「内部：<原因>」（至少 4 个字）。不知道编号就问人，不要编。")


# 所属任务（WP-QA-003）：写进需求章节，紧跟来源。写法与 xsos-wbs-pack/scripts/check_package_task.py 一致，
# 任务清单在 xsos-wbs 仓库 docs/wbs/tasks.md。仓库放了开关文件就必填，没放只在体检里提醒。
TASK_SWITCH = "package-task.enabled"
TASK_ID_RE = re.compile(r"T-(?:0\d{3}|[1-9]\d{3,8})")
TASK_HINT = ("spec 的 task 写所属任务编号，例如 T-0004（清单在 xsos-wbs 仓库 docs/wbs/tasks.md，"
             "玄枢任务中心「按任务」也能看到）；没有合适的任务先问产品负责人，不要编")


def task_line(value, required: bool) -> str:
    if value in (None, ""):
        if required:
            raise SpecError(f"缺所属任务。{TASK_HINT}")
        return ""
    text = value.strip() if isinstance(value, str) else ""
    if not TASK_ID_RE.fullmatch(text) or not int(text[2:]):
        raise SpecError(f"task「{value}」不是任务编号。{TASK_HINT}")
    return f"- 所属任务：{text}\n"


# 与 validate_wbs_pack.py 的 check_people 同一套规则（两边一起改）：可选，
# 人名用顿号分隔，最多 3 人不重复；协作人不写负责人本人。
PEOPLE_MAX = 3


def people_line(label: str, value, owner: str) -> str:
    if value in (None, "", []):
        return ""
    names = value if isinstance(value, list) else re.split(r"[、，,/]", str(value))
    names = [str(name).strip() for name in names]
    if not names or any(not name or "\n" in name for name in names):
        raise SpecError(f"{label}要写人名，多人用数组或顿号分隔")
    if len(set(names)) != len(names) or len(names) > PEOPLE_MAX:
        raise SpecError(f"{label}最多 {PEOPLE_MAX} 人，不能重复")
    if label == "协作人" and owner in names:
        raise SpecError(f"协作人不用再写负责人 {owner}")
    return f"- {label}：{'、'.join(names)}\n"


def bullets(items, field: str) -> str:
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list) or not items:
        raise SpecError(f"{field} 必须是非空的字符串数组")
    out = []
    for item in items:
        text = str(item).strip()
        if not text:
            raise SpecError(f"{field} 里有空条目")
        out.append("- " + text if not text.startswith("-") else text)
    return "\n".join(out)


def insert_after_document_title(text: str, block: str, path: Path) -> str:
    """插在文档的一级标题之后，成为最新的一节。新东西放最上面，翻文件的人先看到。

    一级标题**之前**的内容原样保留。这里曾经有个会静默删数据的 bug：返回值是
    ``[line, "", block, ""] + rest``，把 ``lines[:index]`` 整个丢了。多数 pack 的一级标题
    就在第一行，所以看不出来；而 Portal 的 06-acceptance.md 一级标题在第 160 行
    （前面 159 行是历史上被这个 bug 删掉、后来手工贴回文件开头的章节），于是每跑一次
    就再删一次，2026-09-20 一次删掉 8 个验收章节。validator 不检查章节有没有变少，
    只有写入后 acceptance_ref 对不上时才会暴露——那已经是下一次立包的事了。

    只认「第一个一级标题」，不认标题写什么。此前 V1 路径要求逐字匹配
    `# 需求 / Requirements`，而那是 xsos_admin 一家的写法：xsos-auth-center 是
    `# Requirements`，xsos-platform-core 是 `# XSOS Platform Core Requirements`，
    于是这个脚本在那两个仓库上一律拒绝写入——工具照着一个仓库做，把那个仓库的
    写法硬编码了进去。文件路径本来就是调用方给定的，再校验一次标题文本不增加
    任何安全性，只增加脆弱性。
    """
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r"^#\s+\S", line):
            rest = lines[index + 1:]
            while rest and not rest[0].strip():
                rest.pop(0)
            return "\n".join(lines[:index] + [line, "", block.rstrip(), ""] + rest) + "\n"
    raise SpecError(f"{path.name} 里找不到一级标题")


def insert_changelog_entry(text: str, day: str, entry: str, path: Path) -> str:
    """把条目写进 CHANGELOG 当天那一节；没有就新建一节放在最上面。

    只认整行恰好是 ``## <day>`` 的标题。曾经用 ``f"## {day}" in text`` 判断，而
    xsos_admin、Portal 的 CHANGELOG 是一包一节 ``## 2026-10-14 — WP-BE-183 …``：
    子串命中、整行替换却落空，条目被静默丢弃，脚本照样报「已写入 CHANGELOG.md」
    （2026-10-14 立 WP-BE-186、WP-FE-237 时连踩两次）。这类文件也没有一级标题，
    当天还没条目时又会走到 insert_after_document_title 而整包拒绝。
    """
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == f"## {day}":
            rest = lines[index + 1:]
            while rest and not rest[0].strip():
                rest.pop(0)
            result = "\n".join(lines[:index] + [line, "", entry, ""] + rest) + "\n"
            break
    else:
        section = f"## {day}\n\n{entry}"
        if any(re.match(r"^#\s+\S", line) for line in lines):
            result = insert_after_document_title(text, section, path)
        else:
            body = text.lstrip("\n")
            result = section + "\n\n" + body if body else section + "\n"
    if entry not in result:
        raise SpecError(f"{path.name} 写入后找不到本次条目，拒绝静默丢弃")
    return re.sub(r"\n\n\n+", "\n\n", result)


def insert_wbs_row(text: str, row: str, path: Path) -> str:
    """插在分隔行的正下方。绝不引入空行——空行会把表格切成两张，
    validator 只认第一张，后面的工作包会被静默跳过。"""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r"^\|\s*-{2,}", line.replace(" ", "")) or re.match(r"^\|(\s*---+\s*\|)+$", line):
            lines.insert(index + 1, row)
            return "\n".join(lines) + "\n"
    raise SpecError(f"{path.name} 里找不到表格分隔行，文件结构和预期不符")


def insert_v2_wbs_row(text: str, values: dict[str, object], path: Path) -> str:
    headers, _, separator_index, _ = find_table(text, "wp_id", path)
    missing = sorted(V2_REQUIRED_COLUMNS - set(headers))
    if missing:
        raise SpecError(
            "wbs_schema=2 的 02-wbs.md 缺少列: " + ", ".join(missing)
        )
    row = "| " + " | ".join(
        table_cell(str(values.get(header, "")), header) for header in headers
    ) + " |"
    lines = text.splitlines()
    lines.insert(separator_index + 1, row)
    return "\n".join(lines) + "\n"


def insert_wp_requirement_section(text: str, block: str) -> str:
    """Keep v2 registers first, then insert the newest WP before older WP sections."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r"^##\s+WP-[A-Z0-9-]+\b", line):
            return "\n".join(lines[:index] + [block.rstrip(), ""] + lines[index:]) + "\n"
    return text.rstrip() + "\n\n" + block.rstrip() + "\n"


def ensure_v2_registers(text: str, path: Path) -> str:
    source_block = (
        f"{SOURCE_HEADING}\n\n"
        "| source_id | source_type | source_ref | captured_at | note |\n"
        "|---|---|---|---|---|"
    )
    requirement_block = (
        f"{REQUIREMENT_HEADING}\n\n"
        "| req_id | version | requirement_cn | requirement_en | priority | owner | status | baseline_ref | change_ref | acceptance_refs | source_refs | approved_at | supersedes |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    keys = {header for headers, _, _, _ in markdown_tables(text) for header in headers}
    # Detect by identifier columns, not translated heading order. Existing packs
    # may use either English-first or Chinese-first headings.
    if "req_id" not in keys:
        text = insert_after_document_title(text, requirement_block, path)
    keys = {header for headers, _, _, _ in markdown_tables(text) for header in headers}
    if "source_id" not in keys:
        text = insert_after_document_title(text, source_block, path)
    source_headers, _, _, _ = find_table(text, "source_id", path)
    requirement_headers, _, _, _ = find_table(text, "req_id", path)
    source_missing = sorted(SOURCE_REGISTER_COLUMNS - set(source_headers))
    requirement_missing = sorted(REQUIREMENT_REGISTER_COLUMNS - set(requirement_headers))
    if source_missing:
        raise SpecError("Source Register 缺少列: " + ", ".join(source_missing))
    if requirement_missing:
        raise SpecError("Requirement Register 缺少列: " + ", ".join(requirement_missing))
    return text


def next_source_id(text: str) -> str:
    used = [
        int(match.group(1))
        for match in re.finditer(r"\bSRC-(\d{3})\b", text)
    ]
    return f"SRC-{max(used, default=0) + 1:03d}"


def normalize_source_refs(
    req_text: str, raw_sources: object, req_path: Path, day: str,
) -> tuple[str, list[str]]:
    if isinstance(raw_sources, (str, dict)):
        raw_sources = [raw_sources]
    if not isinstance(raw_sources, list) or not raw_sources:
        raise SpecError("wbs_schema=2 的 source_refs 必须是非空数组")

    refs: list[str] = []
    for raw in raw_sources:
        rows = table_rows_by_key(req_text, "source_id", req_path)
        by_id = {row.get("source_id", ""): row for row in rows}
        by_ref = {row.get("source_ref", ""): row for row in rows if row.get("source_ref")}

        if isinstance(raw, str):
            raw = raw.strip()
            if SRC_ID_RE.fullmatch(raw):
                if raw not in by_id:
                    raise SpecError(f"source_refs 引用了未登记的 {raw}")
                refs.append(raw)
                continue
            source_id = by_ref.get(raw, {}).get("source_id") or next_source_id(req_text)
            source_type = "other"
            source_ref = raw
            captured_at = day
            note = "raw requirement source"
        elif isinstance(raw, dict):
            source_id = str(raw.get("source_id") or "").strip()
            source_ref = str(raw.get("source_ref") or raw.get("ref") or "").strip()
            if source_id and not SRC_ID_RE.fullmatch(source_id):
                raise SpecError(f"source_id 格式不合法: {source_id}")
            if source_id in by_id:
                recorded = by_id[source_id].get("source_ref", "")
                if source_ref and recorded and source_ref != recorded:
                    raise SpecError(f"{source_id} 已登记为另一个来源，不能原地改写")
                refs.append(source_id)
                continue
            if source_ref in by_ref:
                refs.append(by_ref[source_ref]["source_id"])
                continue
            if not source_ref:
                raise SpecError("新 source_refs 条目必须包含 source_ref")
            source_id = source_id or next_source_id(req_text)
            source_type = str(raw.get("source_type") or raw.get("type") or "other").strip()
            captured_at = str(raw.get("captured_at") or day).strip()
            note = str(raw.get("note") or "raw requirement source").strip()
        else:
            raise SpecError("source_refs 条目必须是来源字符串或对象")

        if not source_ref:
            raise SpecError("source_ref 不能为空")
        req_text = insert_named_table_row(req_text, "source_id", {
            "source_id": source_id,
            "source_type": source_type,
            "source_ref": source_ref,
            "captured_at": captured_at,
            "note": note,
        }, req_path)
        refs.append(source_id)

    return req_text, list(dict.fromkeys(refs))


def normalize_requirement_refs(value: object, wp_id: str) -> list[str]:
    if value is None:
        values = ["REQ-" + wp_id[len("WP-"):] + "@v1"]
    elif isinstance(value, str):
        values = [value]
    elif isinstance(value, list) and value:
        values = [str(item) for item in value]
    else:
        raise SpecError("requirement_refs 必须是非空字符串或数组")
    result = []
    for raw in values:
        req_ref = raw.strip()
        if not REQ_REF_RE.fullmatch(req_ref):
            raise SpecError(f"requirement_refs 格式不合法: {req_ref}(应形如 REQ-001@v1)")
        result.append(req_ref)
    if len(result) != len(set(result)):
        raise SpecError("requirement_refs 里有重复项")
    return result


def requirement_statement(items: object) -> str:
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list) or not items:
        raise SpecError("创建新 REQ 时 requirements 必须是非空字符串数组")
    values = [str(item).strip().removeprefix("-").strip() for item in items]
    if any(not value for value in values):
        raise SpecError("requirements 里有空条目")
    return "；".join(values)


def create_or_reuse_requirements(
    req_text: str,
    requirement_refs: list[str],
    source_refs: list[str],
    spec: dict,
    req_path: Path,
) -> tuple[str, bool]:
    rows = table_rows_by_key(req_text, "req_id", req_path)
    existing = {
        f"{row.get('req_id')}@{row.get('version')}": row
        for row in rows if row.get("req_id") and row.get("version")
    }
    missing = [req_ref for req_ref in requirement_refs if req_ref not in existing]
    if len(missing) > 1:
        raise SpecError("一次转换最多创建一个新 REQ；其余 requirement_refs 必须已登记")
    if not missing:
        if not spec.get("requirements"):
            return req_text, False
        statement = requirement_statement(spec["requirements"])
        if len(requirement_refs) == 1:
            recorded = existing[requirement_refs[0]].get("requirement_cn", "")
            if recorded and recorded != statement:
                raise SpecError(
                    f"{requirement_refs[0]} 已存在且内容不同；需求变化应创建新版本，不能原地改写"
                )
        return req_text, False

    req_ref = missing[0]
    match = REQ_REF_RE.fullmatch(req_ref)
    assert match is not None
    req_id = match.group(1)
    version_number = int(match.group(2))
    explicit_supersedes = str(spec.get("supersedes", "none")).strip()
    if version_number == 1:
        if explicit_supersedes.lower() not in {"", "none", "tbd", "n/a", "-"}:
            raise SpecError(f"{req_ref} 是 v1，supersedes 必须为 none")
        supersedes = "none"
    else:
        prior_ref = f"{req_id}@v{version_number - 1}"
        if prior_ref not in existing:
            raise SpecError(
                f"{req_ref} 必须紧接已登记的 {prior_ref}；需求版本不能跳号"
            )
        if explicit_supersedes.lower() not in {"", "none", "tbd", "n/a", "-"} \
                and explicit_supersedes != prior_ref:
            raise SpecError(f"{req_ref} 的 supersedes 必须是 {prior_ref}")
        supersedes = prior_ref
    statement = requirement_statement(spec.get("requirements"))
    requirement_en = str(spec.get("requirement_en") or "").strip()
    if not requirement_en:
        raise SpecError("创建新 REQ 时 requirement_en 不能为空")
    req_text = insert_named_table_row(req_text, "req_id", {
        **spec,
        "req_id": req_id,
        "version": f"v{match.group(2)}",
        "title_cn": spec["title_cn"],
        "title_en": spec["title_en"],
        "requirement_cn": statement,
        "requirement_en": requirement_en,
        "priority": spec.get("priority", "none"),
        "owner": spec["owner"],
        "status": "draft",
        "baseline_ref": "none",
        "change_ref": spec.get("change_ref", "none"),
        "acceptance_refs": spec.get("acceptance_refs", "none"),
        "source_refs": ", ".join(source_refs),
        "approved_at": "none",
        "supersedes": supersedes,
    }, req_path, default="none")
    return req_text, True


def delivery_counted(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    normalized = str(value).strip().lower()
    if normalized in {"yes", "true", "1"}:
        return "yes"
    if normalized in {"no", "false", "0"}:
        return "no"
    raise SpecError("delivery_counted 必须是 yes/no")


def add_v2_risks(
    pack: Path,
    risk_text: str,
    risks: object,
    wp_id: str,
    default_owner: str,
    risk_path: Path,
) -> tuple[str, list[str]]:
    if not isinstance(risks, list) or not risks:
        return risk_text, []
    headers, _, _, _ = find_table(risk_text, "risk_id", risk_path)
    missing = sorted(RISK_REGISTER_COLUMNS - set(headers))
    if missing:
        raise SpecError("wbs_schema=2 的 07-risks.md 缺少列: " + ", ".join(missing))

    existing = {
        row.get("risk_id", "")
        for row in table_rows_by_key(risk_text, "risk_id", risk_path)
    }
    risk_ids: list[str] = []
    for index, risk in enumerate(risks, start=1):
        if not isinstance(risk, dict):
            raise SpecError("v2 risks 条目必须是对象")
        risk_id = str(
            risk.get("risk_id") or risk.get("id")
            or f"RISK-{wp_id[len('WP-'):]}-{index:03d}"
        ).strip()
        if not RISK_ID_RE.fullmatch(risk_id):
            raise SpecError(f"risk_id 格式不合法: {risk_id}")
        if risk_id in existing or risk_id in risk_ids:
            raise SpecError(f"{risk_id} 在 07-risks.md 里已存在")

        risk_cn = str(risk.get("risk_cn") or risk.get("title") or "").strip()
        risk_en = str(risk.get("risk_en") or risk.get("title_en") or "").strip()
        probability = str(risk.get("probability") or "").strip().lower()
        impact = str(risk.get("impact") or "").strip().lower()
        trigger = str(risk.get("trigger") or "").strip()
        response = str(risk.get("response") or risk.get("body") or "").strip()
        missing_fields = [
            name for name, value in (
                ("risk_cn/title", risk_cn), ("risk_en/title_en", risk_en),
                ("probability", probability), ("impact", impact),
                ("trigger", trigger), ("response/body", response),
            ) if not value
        ]
        if missing_fields:
            raise SpecError(
                f"{risk_id} 缺少可管理的风险字段: " + ", ".join(missing_fields)
            )
        if probability not in {"low", "medium", "high"}:
            raise SpecError(f"{risk_id} probability 必须是 low/medium/high")
        if impact not in {"low", "medium", "high"}:
            raise SpecError(f"{risk_id} impact 必须是 low/medium/high")
        owner = require_configured_owner(
            pack, risk.get("owner") or default_owner, f"{risk_id}.owner"
        )
        status = str(risk.get("status") or "open").strip().lower()
        if status != "open":
            raise SpecError("Author 只能登记 status=open 的未审批风险")

        risk_text = insert_named_table_row(risk_text, "risk_id", {
            "risk_id": risk_id,
            "risk_cn": risk_cn,
            "risk_en": risk_en,
            "probability": probability,
            "impact": impact,
            "owner": owner,
            "trigger": trigger,
            "response": response,
            "due_date": risk.get("due_date", "TBD"),
            "related_wp": wp_id,
            "residual_risk": risk.get("residual_risk", "TBD"),
            "status": "open",
            "accepted_by": "none",
        }, risk_path, default="none")
        risk_ids.append(risk_id)
    return risk_text, risk_ids


def proposed_artifact_rows(
    spec: dict,
    wp_id: str,
    requirement_refs: list[str],
    ac_id: str,
    acceptance_owner: str,
    risk_ids: list[str],
) -> list[dict[str, str]]:
    raw = spec.get("artifact_applicability")
    if not isinstance(raw, dict):
        raise SpecError("artifact_applicability 必须明确包含 page/api/data 决策")
    decisions: dict[str, tuple[str, str]] = {}
    for artifact in ARTIFACT_DECISIONS:
        decision = raw.get(artifact)
        if isinstance(decision, str):
            applicability = decision.strip().lower()
            reason = "explicit authoring decision"
        elif isinstance(decision, dict):
            applicability = str(decision.get("applicability") or "").strip().lower()
            reason = str(decision.get("reason") or "").strip()
        else:
            raise SpecError(f"artifact_applicability.{artifact} 缺失")
        if applicability not in {"required", "not_applicable"}:
            raise SpecError(
                f"artifact_applicability.{artifact}.applicability 必须是 required/not_applicable"
            )
        if not reason:
            raise SpecError(f"artifact_applicability.{artifact}.reason 不能为空")
        decisions[artifact] = applicability, reason

    owner = str(spec["owner"])
    change_ref = str(spec.get("change_ref", "none"))
    rows = [{
        "wp_id": wp_id,
        "artifact": "requirement",
        "applicability": "required",
        "readiness": "draft",
        "owner": owner,
        "refs": ", ".join(requirement_refs),
        "reason": "Requirement version drafted from registered source evidence",
        "change_ref": change_ref,
    }]
    for artifact in ARTIFACT_DECISIONS:
        applicability, reason = decisions[artifact]
        rows.append({
            "wp_id": wp_id,
            "artifact": artifact,
            "applicability": applicability,
            "readiness": "not_started" if applicability == "required" else "not_applicable",
            "owner": owner,
            "refs": "none",
            "reason": reason,
            "change_ref": change_ref,
        })
    rows.extend([
        {
            "wp_id": wp_id,
            "artifact": "acceptance",
            "applicability": "required",
            "readiness": "draft",
            "owner": acceptance_owner,
            "refs": ac_id,
            "reason": "Observable acceptance drafted; owner decision pending",
            "change_ref": change_ref,
        },
        {
            "wp_id": wp_id,
            "artifact": "risk",
            "applicability": "required",
            "readiness": "draft" if risk_ids else "ready",
            "owner": owner,
            "refs": ", ".join(risk_ids) or "none",
            "reason": (
                "Risk details require review in 07-risks.md"
                if risk_ids else "Risk assessment completed; no identified risk"
            ),
            "change_ref": change_ref,
        },
        {
            "wp_id": wp_id,
            "artifact": "handoff",
            "applicability": "required",
            "readiness": "not_started",
            "owner": owner,
            "refs": "none",
            "reason": "RUN and handoff start only after baseline approval",
            "change_ref": change_ref,
        },
    ])
    return rows


def reject_approval_mutation(spec: dict) -> None:
    for key in ("approve_baseline", "baseline_approved", "approve_cr", "cr_approved"):
        if spec.get(key):
            raise SpecError("本脚本只生成 proposed WP，不能批准 BL 或 CR")
    for key in ("baseline_status", "cr_status"):
        if str(spec.get(key, "")).strip().lower() in {
            "approved", "implemented", "closed",
        }:
            raise SpecError("本脚本只生成 proposed WP，不能批准 BL 或 CR")


def schema1_acceptance(ac_id: str, title: str, spec: dict) -> str:
    """Render one schema-1 acceptance section.

    Emits the 中文 / English / Verification shape whenever the caller supplied the
    English half, and the bare bullet list otherwise.

    Why the branch exists: ``acceptance_en`` and ``verification`` used to be read
    only by the schema-2 renderer, while every real pack is schema 1 — so callers
    could pass them, get exit code 0, and quietly receive a Chinese-only section
    that does not match its own siblings. A parameter that silently does nothing
    is worse than no parameter.

    ``Verification`` is emitted only when explicitly supplied. Inventing a
    verification step would put a made-up claim into an acceptance record; the
    evidence gate is what later forces a real test to be named.
    """
    body = "中文：\n\n" if spec.get("acceptance_en") else ""
    body += bullets(spec["acceptance"], "acceptance")
    if spec.get("acceptance_en"):
        body += "\n\nEnglish:\n\n" + bullets(spec["acceptance_en"], "acceptance_en")
    if spec.get("verification"):
        body += "\n\nVerification:\n\n" + bullets(spec["verification"], "verification")
    return f"## {ac_id} {title}\n\n" + body


def build(pack: Path, spec: dict, ledger: "IdLedger | None" = None) -> tuple[dict[Path, str], str]:
    wbs_path = pack / "02-wbs.md"
    req_path = pack / "01-requirements.md"
    acc_path = pack / "06-acceptance.md"
    for path in (wbs_path, req_path, acc_path):
        if not path.exists():
            raise SpecError(f"缺少 {path.name}，这不像一个 WBS Pack")

    schema = project_schema(pack)
    missing = [field for field in COMMON_REQUIRED if not spec.get(field)]
    if schema == 1 and not spec.get("requirements"):
        missing.append("requirements")
    if schema == 1 and not spec.get("source"):
        missing.append("source")
    if schema == 2:
        reject_approval_mutation(spec)
        for field in (
            "source_refs", "delivery_target", "delivery_counted", "changelog",
            "acceptance_en", "artifact_applicability",
        ):
            if spec.get(field) in (None, "", []):
                missing.append(field)
    if missing:
        raise SpecError("spec 缺字段: " + ", ".join(missing))
    owning_task = task_line(spec.get("task"), (pack / TASK_SWITCH).exists())

    acceptance_owner = str(spec.get("acceptance_owner") or spec.get("owner") or "").strip()
    if schema == 2:
        require_configured_owner(pack, spec.get("owner"), "owner")
        require_configured_owner(pack, acceptance_owner, "acceptance_owner")

    wbs_text = wbs_path.read_text(encoding="utf-8")
    # series 决定 wp_id 的中段。默认从 type 推，而不是一律 "BE"：
    # 实测在 xsos-platform-portal（全是 WP-FE-）建一个 type=frontend 的包，
    # 拿到的是 WP-BE-001——编号看着合法、前缀全错，而且它不会被任何门禁拦下来。
    # spec 里显式写 series 仍然优先，仓库用别的中段时照旧能覆盖。
    series = str(spec.get("series") or SERIES_BY_TYPE.get(str(spec.get("type", "")).lower(), "BE")).upper()
    base_ref = str(spec.get("base_ref", "origin/develop"))
    base_text = base_ref_wbs(pack, base_ref)
    if spec.get("scan_remote_branches", True):
        base_text += "\n" + remote_branch_wbs(pack)
    if base_text:
        prefix = f"WP-{series}-"
        local_max = max(_used_numbers(wbs_text, prefix), default=0)
        base_max = max(_used_numbers(base_text, prefix), default=0)
        if base_max > local_max:
            print(f"提示: {base_ref} 上的 {prefix.rstrip('-')} 已到 {base_max:03d},当前工作树只到 "
                  f"{local_max:03d}(落后)。编号按两边的并集取。", file=sys.stderr)
    else:
        print(f"警告: 读不到 {base_ref} 的 02-wbs.md,编号只能按本地取——"
              f"当前分支若落后集成分支,这个号很可能已被占用。", file=sys.stderr)
    # 本机号段账:同一台机器上别的 worktree 取走、还没提交的号。
    held: list[int] = []
    if ledger is not None and ledger.available:
        occupied = ledger.held_elsewhere()
        held = ledger.held_numbers(series)
        local_held = sorted(wp for wp in occupied if wp.startswith(f"WP-{series}-"))
        if local_held:
            print(f"提示: 本机号段账里 WP-{series}-* 已被别的 worktree 占: {', '.join(local_held)}"
                  f"(含未提交的草稿)。取号按并集跳开。", file=sys.stderr)
    scan_similar_packages(spec, wbs_text, base_text)
    wp_id = str(spec.get("wp_id") or next_wp_id(wbs_text, series, base_text, held)).strip()
    if not WP_ID_RE.fullmatch(wp_id):
        raise SpecError(f"wp_id 格式不合法: {wp_id}(应形如 WP-BE-079)")
    if wp_id in work_package_ids(wbs_text):
        raise SpecError(f"{wp_id} 在 02-wbs.md 里已存在。编号只增不复用，换一个。")
    if base_text and wp_id in work_package_ids(base_text):
        raise SpecError(f"{wp_id} 已存在于 {base_ref}(当前分支还没取回)。"
                        f"合并时必然冲突,换一个号。")
    # 本机号段账上的占用:别的 worktree 那份未提交的草稿在这里才看得见。
    # 同一个 worktree 自己占的号不算冲突——草稿(wbs_draft)和落盘(wbs_commit)
    # 是两次调用,各取一次号。
    if ledger is not None and ledger.available:
        ledger.reserve(wp_id, series)

    ac_id = "AC-" + wp_id[len("WP-"):]
    acc_text = acc_path.read_text(encoding="utf-8")
    if re.search(rf"^## {re.escape(ac_id)}\b", acc_text, re.M):
        raise SpecError(f"{ac_id} 在 06-acceptance.md 里已存在")

    status = str(spec.get("status", "proposed" if schema == 2 else "todo")).strip()
    if status not in ALLOWED_STATUS:
        raise SpecError(f"status 不合法: {status}(可选 {sorted(ALLOWED_STATUS)})")
    if schema == 2 and status != "proposed":
        raise SpecError(
            "wbs_schema=2 的需求转换只能创建 proposed WP；"
            "owner 批准基线后再由批准流程改为 todo"
        )

    depends = spec.get("depends_on") or "none"
    if isinstance(depends, list):
        depends = ", ".join(str(d).strip() for d in depends) or "none"
    known_wp_ids = work_package_ids(wbs_text)
    for dep in WP_ID_RE.findall(str(depends)):
        if dep not in known_wp_ids:
            raise SpecError(f"depends_on 里的 {dep} 不在 02-wbs.md 中，依赖会悬空")

    day = str(spec.get("date") or datetime.date.today().isoformat())
    values = {
        **spec,
        "wp_id": wp_id,
        "title_cn": spec["title_cn"],
        "title_en": spec["title_en"],
        "type": spec["type"],
        "owner": spec["owner"],
        "status": status,
        "depends_on": depends,
        "scope": spec["scope"],
        "non_goals": spec.get("non_goals", "无"),
        "acceptance_ref": ac_id,
        "outputs": spec.get("outputs", "代码, 测试, WBS facts"),
    }

    title = table_cell(str(spec["title_cn"]), "title_cn")
    v2_risk_path: Path | None = None
    v2_risk_text: str | None = None
    risk_ids: list[str] = []
    if schema == 1:
        # 按目标表的**真实表头**生成，不按写死的 COLUMNS。
        #
        # COLUMNS 是 11 列的形状（带 scope/non_goals），而 xsos-platform-portal 的
        # 02-wbs.md 还是 9 列的老形状。照 COLUMNS 生成会往 9 列的表里塞 11 个单元格，
        # 后面所有列整体错位 —— 实测生成出来的行把 scope 的文字塞进了 acceptance_ref。
        wbs_headers = find_table(wbs_text, "wp_id", wbs_path)[0]
        dropped = [c for c in ("scope", "non_goals")
                   if c not in wbs_headers and str(values.get(c, "")).strip() not in ("", "none")]
        if dropped:
            raise SpecError(
                "02-wbs.md 没有 %s 列，spec 里写的边界会被静默丢掉。"
                "先给这张表补上这两列（其余行留空即可），再写工作包 —— "
                "边界是注入上下文、context-pack 与接手判断三个下游共同依赖的东西，"
                "丢了不会有人发现。" % "、".join(dropped))
        row = "| " + " | ".join(
            table_cell(str(values.get(column, "")), column) for column in wbs_headers) + " |"
        new_wbs_text = insert_wbs_row(wbs_text, row, wbs_path)
        new_req_text = insert_after_document_title(
            req_path.read_text(encoding="utf-8"),
            f"## {wp_id} {title}\n\n" + source_line(spec["source"]) + owning_task
            + people_line("提出人", spec.get("proposer"), str(spec["owner"]).strip())
            + people_line("协作人", spec.get("collaborators"), str(spec["owner"]).strip())
            + bullets(spec["requirements"], "requirements"), req_path)
    else:
        req_text = ensure_v2_registers(req_path.read_text(encoding="utf-8"), req_path)
        req_text, source_ids = normalize_source_refs(
            req_text, spec["source_refs"], req_path, day,
        )
        requirement_refs = normalize_requirement_refs(spec.get("requirement_refs"), wp_id)
        req_text, requirement_created = create_or_reuse_requirements(
            req_text, requirement_refs, source_ids,
            {**spec, "acceptance_refs": ac_id}, req_path,
        )
        if requirement_created:
            req_text = insert_wp_requirement_section(
                req_text,
                f"## {requirement_refs[0]}: {title}\n\n"
                "中文：\n\n" + bullets(spec["requirements"], "requirements")
                + "\n\nEnglish:\n\n"
                + bullets(spec["requirement_en"], "requirement_en"),
            )
        target = str(spec["delivery_target"]).strip()
        if target not in DELIVERY_TARGETS:
            raise SpecError("delivery_target 必须是 none/review/production")
        counted = delivery_counted(spec["delivery_counted"])
        if counted == "yes" and target != "production":
            raise SpecError(
                "delivery_counted=yes 只用于生产交付率，delivery_target 必须是 production"
            )
        values.update({
            "requirement_refs": ", ".join(requirement_refs),
            "delivery_target": target,
            "delivery_counted": counted,
            "baseline_ref": "none",
            "planned_start": spec.get("planned_start", "TBD"),
            "planned_finish": spec.get("planned_finish", "TBD"),
            "forecast_finish": spec.get("forecast_finish", "TBD"),
            "actual_start": "none",
            "actual_finish": "none",
            "change_ref": spec.get("change_ref", "none"),
            "run_ref": "none",
            "release_ref": "none",
        })
        if spec.get("risks"):
            v2_risk_path = pack / "07-risks.md"
            if not v2_risk_path.exists():
                raise SpecError("spec 里有 risks，但 pack 里没有 07-risks.md")
            v2_risk_text, risk_ids = add_v2_risks(
                pack,
                v2_risk_path.read_text(encoding="utf-8"),
                spec["risks"],
                wp_id,
                str(spec["owner"]),
                v2_risk_path,
            )
        new_wbs_text = insert_v2_wbs_row(wbs_text, values, wbs_path)
        artifact_rows = proposed_artifact_rows(
            spec, wp_id, requirement_refs, ac_id, acceptance_owner, risk_ids,
        )
        # insert_named_table_row always inserts directly after the separator;
        # reverse iteration preserves the canonical artifact order in the file.
        for artifact_row in reversed(artifact_rows):
            new_wbs_text = insert_named_table_row(
                new_wbs_text, "artifact", artifact_row, wbs_path, default="none",
            )
        requirement_lines = (
            bullets(spec["requirements"], "requirements")
            if spec.get("requirements")
            else "- 业务约束复用上述 requirement_refs；本工作包不改写需求版本。"
        )
        new_req_text = insert_wp_requirement_section(
            req_text,
            f"## {wp_id} {title}\n\n"
            f"- requirement_refs: `{', '.join(requirement_refs)}`\n"
            f"- source_refs: `{', '.join(source_ids)}`\n"
            f"{owning_task}"
            f"- delivery_target: `{target}`\n"
            f"- delivery_counted: `{counted}`\n\n"
            f"### 需求约束 / Requirement Constraints\n\n{requirement_lines}",
        )

    writes: dict[Path, str] = {
        wbs_path: new_wbs_text,
        req_path: new_req_text,
        acc_path: (
            insert_after_document_title(
                acc_text,
                f"## {ac_id} {title}\n\n"
                + "Requirement refs:\n\n"
                + bullets([f"`{ref}`" for ref in requirement_refs], "requirement_refs")
                + "\n\nBaseline:\n\n- `none` (proposed; owner approval required)"
                + f"\n\nAcceptance owner:\n\n- `{acceptance_owner}`"
                + f"\n\nDelivery target:\n\n- `{target}`"
                + "\n\n中文：\n\n"
                + bullets(spec["acceptance"], "acceptance")
                + "\n\nEnglish:\n\n"
                + bullets(spec["acceptance_en"], "acceptance_en")
                + "\n\nVerification:\n\n"
                + bullets(
                    spec.get("verification", ["逐条验证上述可观察验收标准并保留证据。"]),
                    "verification",
                )
                + "\n\nRequired evidence:\n\n"
                + bullets(
                    spec.get("required_evidence", [
                        "Verification output.",
                        "For production delivery, a verified production REL.",
                    ]),
                    "required_evidence",
                )
                + "\n\nDecision:\n\n- `pending`",
                acc_path,
            )
            if schema == 2
            else insert_after_document_title(acc_text, schema1_acceptance(ac_id, title, spec), acc_path)
        ),
    }

    if v2_risk_path is not None and v2_risk_text is not None:
        writes[v2_risk_path] = v2_risk_text

    if schema == 1 and spec.get("risks"):
        risk_path = pack / "07-risks.md"
        if not risk_path.exists():
            raise SpecError("spec 里有 risks，但 pack 里没有 07-risks.md")
        blocks = []
        for index, risk in enumerate(spec["risks"], start=1):
            rid = risk.get("id") or f"RISK-{wp_id[len('WP-'):]}-{index:03d}"
            blocks.append(f"## {rid} {risk['title']}\n\n{risk['body'].strip()}")
        writes[risk_path] = insert_after_document_title(
            risk_path.read_text(encoding="utf-8"),
            "\n\n".join(blocks), risk_path)

    if spec.get("changelog"):
        log_path = pack / "CHANGELOG.md"
        if not log_path.exists():
            raise SpecError("spec 里有 changelog，但 pack 里没有 CHANGELOG.md")
        text = log_path.read_text(encoding="utf-8")
        if schema == 2:
            entry = "\n".join([
                f"- Requirement: `{', '.join(requirement_refs)}`.",
                f"- Work package: `{wp_id}` (`proposed`).",
                f"- Baseline / CR: `none` / `{spec.get('change_ref', 'none')}`.",
                f"- Change: {spec['changelog'].strip()}",
                "- Verification: canonical validator passed; author transaction commits only after this check.",
                f"- Delivery evidence: `pending` (`delivery_target={target}`).",
                "- Remaining risk: " + str(spec.get(
                    "remaining_risk",
                    "owner baseline approval and target-stage verification pending.",
                )).strip(),
            ])
        else:
            entry = f"- `{wp_id}` {spec['changelog'].strip()}"
        writes[log_path] = insert_changelog_entry(text, day, entry, log_path)

    return writes, wp_id


def run_validator(pack: Path, evidence_root: Path | None = None) -> subprocess.CompletedProcess:
    """跑 canonical validator。

    候选校验时 pack 被复制到临时目录，那里没有源码，证据门禁会把每一条验收都
    报成「文件不存在」。所以要把真实仓库根显式传给它——校验的是 pack 的结构，
    证据存不存在得按真实仓库算。
    """
    env = dict(os.environ)
    if evidence_root is not None:
        env["XSOS_WBS_EVIDENCE_ROOT"] = str(evidence_root)
    return subprocess.run(
        [sys.executable, str(VALIDATOR), str(pack)], capture_output=True, text=True, env=env)


# 错误行里的行号会随着插入一行而整体后移，比对前必须抹掉，
# 否则「插了一行」会让所有存量错误看起来都是新的。
_LINE_REF_RE = re.compile(r"\s*\(lines?\s+[\d,\s]+\)")


def error_lines(output: str) -> list[str]:
    """从 validator 输出里取出错误行（`- ` 开头的那些），抹掉行号。"""
    lines = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            lines.append(_LINE_REF_RE.sub("", stripped[2:]).strip())
    return lines


def added_errors(before: str, after: str) -> list[str]:
    """写入之后新出现的错误。

    为什么不是「必须全绿」：那样只要仓库有一条存量错误，这个脚本就完全不能用，
    而存量错误恰恰是最常见的状态——xsos-platform-portal 的 develop 上有 242 条，
    全部早于任何一次使用。要求先修完 242 条历史债才准建新包，这种门禁现实里
    只会被绕过，或者让人退回手工改 docs/wbs，而手工改正是这个脚本要消灭的东西。

    你只该为自己新增的东西负责。存量错误照旧在输出里逐条可见，不会被藏起来。
    """
    baseline = list(before and error_lines(before) or [])
    extra = []
    for line in error_lines(after):
        if line in baseline:
            baseline.remove(line)   # 按出现次数扣减，同一条错误出现两次要算两次
        else:
            extra.append(line)
    return extra


def validate_candidate(pack: Path, writes: dict[Path, str]) -> subprocess.CompletedProcess:
    temp_root = Path(tempfile.mkdtemp(prefix="wbs-author-candidate-"))
    candidate = temp_root / pack.name
    try:
        shutil.copytree(pack, candidate)
        for path, content in writes.items():
            relative = path.relative_to(pack)
            target = candidate / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return run_validator(candidate, evidence_root=pack.parent.parent)
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


# 一个工作包只做一件事（顾昊 2026-10-16）。与 validate_wbs_pack.py 的 check_one_thing /
# check_granularity 同一口径；这里只在立包时提前提醒，不拒绝写入——拆不拆由人决定。
ONE_THING_SEPARATORS = ("、", "；", ";", "以及", "和", "及", "与")
ONE_THING_FALSE_WORDS = ("参与", "与否", "给与", "涉及", "及时", "及格", "普及", "和谐")
ONE_THING_MAX_ACCEPTANCE = 8


def one_thing_hints(spec: dict) -> list[str]:
    hints: list[str] = []
    title = re.sub(r"「[^」]*」|“[^”]*”|\"[^\"]*\"|《[^》]*》|（[^）]*）|\([^)]*\)", "", str(spec.get("title_cn", "")))
    for word in ONE_THING_FALSE_WORDS:
        title = title.replace(word, " ")
    for separator in ONE_THING_SEPARATORS:
        head, found, tail = title.partition(separator)
        if found and head.strip() and tail.strip():
            hints.append(f"标题用「{separator}」并列了几部分")
            break
    acceptance = spec.get("acceptance")
    if isinstance(acceptance, list) and len(acceptance) > ONE_THING_MAX_ACCEPTANCE:
        hints.append(f"验收有 {len(acceptance)} 条（上限 {ONE_THING_MAX_ACCEPTANCE}）")
    return hints


# ---- 建包体检：只提醒，不拦 ----
# validator 拦得住形式（结构、悬空引用、条数上限），拦不住内容：字段漏填、非目标写成「无」、
# 验收写成「显示正常」，形式上全合法，落盘后才发现这个包跟仓库里其他包不是一回事。
# 阈值与词表与玄枢 `/wbs new` 的建包体检（dsh-delivery lib/wbs-new.js reviewSpec）一致，
# 是拿 19 个仓库、188 条 scope、4194 条验收标定的；刻意不收「正确/稳定/有效/相关/优化」，
# 它们常是合法复合词。提醒一旦误报就会被忽略，加词前先在真实语料上量命中率。
REVIEW_PLACEHOLDERS = {"无", "暂无", "没有", "待定", "-", "—", "n/a", "N/A", "TBD", "tbd"}
REVIEW_VAGUE = ("良好", "完善", "若干", "等等", "尽量", "友好", "适当", "及时", "合理", "清晰", "正常")
REVIEW_MIN_SCOPE = 15
REVIEW_MIN_AC = 12
# 每条验收末尾标「（测试：名称）」，名称要出现在 verification 里；或 verification 行写「（验收 1、3）」。
# 与玄枢修复对话的逐条核对（dsh-delivery lib/feedback-context.js acceptanceCoverage）同一口径（顾昊 2026-10-22）。
REVIEW_AC_TEST = re.compile(r"[（(]\s*测试\s*[:：]\s*([^）)]+)[）)]\s*$")
REVIEW_VERIFICATION_REFS = re.compile(r"[（(]\s*(?:验收|AC)\s*([\d、,，\s]+)[）)]", re.I)


def review_spec(spec: dict) -> list[str]:
    """返回建包体检提醒；空列表表示没发现问题。"""
    def text(key: str) -> str:
        value = spec.get(key)
        if isinstance(value, list):
            return "\n".join(str(v).strip() for v in value).strip()
        return str(value or "").strip()

    def items(key: str) -> list[str]:
        value = spec.get(key)
        if isinstance(value, str):
            value = [value]
        return [str(v).strip() for v in value] if isinstance(value, list) else []

    notes = []
    if not text("non_goals"):
        notes.append("`non_goals` 没填，会写成「无」——不做什么就是越界判据，边界写清楚。")
    elif text("non_goals") in REVIEW_PLACEHOLDERS:
        notes.append(f"`non_goals` 是「{text('non_goals')}」这样的占位，等于没有边界。")
    if not text("changelog"):
        notes.append("`changelog` 没填——CHANGELOG.md 不会有这次立包的登记（xsos-wbs-pack 要求加包时记原因）。")
    if not items("acceptance_en"):
        notes.append("`acceptance_en` 没填——验收只有中文，而仓库里其他包都是 中文 / English / Verification 三段。")
    if not text("outputs"):
        notes.append("`outputs` 没填，会写成默认的「代码, 测试, WBS facts」——确认产出物就是这些。")
    if not text("task"):
        notes.append(f"`task` 没填——包不会归到任何任务，任务中心里显示「未归任务」。{TASK_HINT}")
    if not items("requirements"):
        notes.append("`requirements` 没填——01-requirements.md 里不会有这个包的需求段（来源、口径）。")
    if text("depends_on").lower() in ("", "none", "无"):
        notes.append("`depends_on` 是 none——确认真的没有前置工作包；跨仓库的依赖写进 scope，不写进 depends_on。")
    scope = text("scope")
    if scope and len(scope) < REVIEW_MIN_SCOPE:
        notes.append(f"`scope` 只有 {len(scope)} 个字，说不清这个包做什么。")
    acceptance = items("acceptance")
    if acceptance and not items("verification"):
        notes.append("`verification` 没填——立包时就要写好每条验收对应的测试（完成标准），"
                     "发布时 check_release_baseline.py 按它核对能否标 done；确实测不了的写明人工验收方式。")
    verification = items("verification")
    if acceptance and verification:
        by_number = {int(n) for v in verification for m in REVIEW_VERIFICATION_REFS.finditer(v)
                     for n in re.split(r"[、,，\s]+", m.group(1)) if n.isdigit()}
        for index, item in enumerate(acceptance, 1):
            if index in by_number:
                continue
            match = REVIEW_AC_TEST.search(item)
            if not match:
                notes.append(f"验收第 {index} 条末尾没标「（测试：测试名）」——每条验收都要对上 verification 里的一个测试"
                             f"（人工验收写「（测试：人工）」并在 verification 写「- 人工：…」）：「{item[:40]}」")
                continue
            names = [n for n in re.split(r"[、,，\s]+", match.group(1)) if n]
            unlisted = [n for n in names if not any(n in v for v in verification)]
            if unlisted:
                notes.append(f"验收第 {index} 条标注的测试 {'、'.join(unlisted)} 不在 verification 里。")
    if len(acceptance) == 1:
        notes.append("只有 1 条验收——一个包通常不止一个能判定真假的结果，确认没漏。")
    for index, item in enumerate(acceptance, 1):
        if len(item) < REVIEW_MIN_AC:
            notes.append(f"验收第 {index} 条只有 {len(item)} 个字，多半不可判定：「{item}」")
        hits = [word for word in REVIEW_VAGUE if word in item]
        if hits:
            notes.append(f"验收第 {index} 条有含糊词「{'、'.join(hits)}」，换成能判定真假的说法：「{item[:40]}」")
    for hint in one_thing_hints(spec):
        notes.append(f"一个工作包只做一件事：{hint}。几件事就拆成几个包，来源行写同一个 BUG-/REQ- 编号。")
    return notes


UPDATE_CHECK_ENV = "XSOS_SKILLS_SKIP_UPDATE_CHECK"
FETCH_FRESH_SECONDS = 600
UPDATE_COMMAND = "curl -fsSL https://raw.githubusercontent.com/xsosglobal/xsos-ai-skills/main/install.sh | bash"


def check_skills_up_to_date(repo: Path = SKILL_ROOT.parent, timeout: float = 5.0) -> int | None:
    """立包前看本机这份 skills 是否落后 GitHub main，落后就提示更新命令。

    同事按本机 skill 立包：本机是旧版，就不知道新规则（来源、一包一事、先写完成标准），
    要等 PR 被 CI 打回才发现。这里只提示、不自动拉，离线或出错一律静默跳过，绝不挡立包。
    返回落后的提交数；没检查成功返回 None。
    """
    if os.environ.get(UPDATE_CHECK_ENV) == "1":
        return None
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True,
            timeout=timeout, check=True, env=env,
        ).stdout.strip()

    try:
        git_dir = Path(git("rev-parse", "--absolute-git-dir"))
        # 玄枢一次立包会连跑好几次脚本：十分钟内 fetch 过就直接用已有的远端记录。
        try:
            fresh = time.time() - (git_dir / "FETCH_HEAD").stat().st_mtime < FETCH_FRESH_SECONDS
        except OSError:
            fresh = False
        if not fresh:
            git("fetch", "--quiet", "origin", "main")
        behind = int(git("rev-list", "--count", "HEAD..origin/main") or "0")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if behind > 0:
        installer = repo / "install.sh"
        command = f"bash {installer}" if installer.exists() else UPDATE_COMMAND
        print(
            f"提醒：本机 xsos skills 落后 GitHub main {behind} 个提交，立包规则可能已更新。"
            f"\n      更新：{command}",
            file=sys.stderr,
        )
    return behind


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack_dir")
    parser.add_argument("--spec", help="JSON 文件路径，或 - 表示 stdin")
    parser.add_argument("--dry-run", action="store_true", help="只打印将写入的内容，不落盘")
    parser.add_argument("--id-ledger", help=f"本机号段账路径(默认放在 git common dir，可用 {LEDGER_ENV} 覆盖)")
    parser.add_argument("--no-id-ledger", action="store_true", help="本次不查也不写本机号段账")
    parser.add_argument("--list-ids", action="store_true", help="列出本仓库号段账上的占用后退出")
    parser.add_argument("--release-id", metavar="WP-BE-165", help="释放一个号(人确认草稿废弃或已改号)")
    args = parser.parse_args()
    check_skills_up_to_date()

    pack = Path(args.pack_dir).expanduser().resolve()

    if args.list_ids or args.release_id:
        ledger = IdLedger(pack, {})
        if not ledger.available:
            print(f"本机号段账不可用: {ledger.reason}", file=sys.stderr)
            return 2
        print(f"号段账 {ledger.path}(仓库 {ledger.repo})")
        for wp_id, record in sorted(ledger.held().items()):
            print(f"  {wp_id}  {record.get('state')}  {record.get('worktree')}"
                  f"  {record.get('branch')}  {record.get('owner')}  {record.get('at')}")
        if args.release_id:
            ledger.release(args.release_id)
            print(f"已释放 {args.release_id}(该号可以重新取用)")
        return 0

    if not args.spec:
        print("拒绝写入: 缺 --spec(只有 --list-ids / --release-id 可以不带)", file=sys.stderr)
        return 2
    spec = read_spec(args.spec)
    notes = review_spec(spec) if isinstance(spec, dict) else []
    if notes:
        # 走 stdout：包装层只回显 stdout，提醒必须被看见。
        print("建包体检（只提醒，不拦；改 spec 后重跑 dry-run）:")
        for note in notes:
            print(f"  - {note}")
    ledger = None
    if not args.no_id_ledger:
        ledger = IdLedger(pack, spec, Path(args.id_ledger).expanduser() if args.id_ledger else None)
        if ledger.available:
            print(f"本机号段账: {ledger.path}", file=sys.stderr)
        else:
            warning = (f"警告: {ledger.reason}——本次取号只看文件快照,"
                       f"同机别的 worktree 未提交的草稿看不见。")
            print(warning, file=sys.stderr)
            print(warning)  # 包装层成功时只回显 stdout:没有排他这件事必须被看见
            ledger = None
    try:
        writes, wp_id = build(pack, spec, ledger)
    except SpecError as exc:
        print(f"拒绝写入: {exc}", file=sys.stderr)
        return 2

    baseline = run_validator(pack, evidence_root=pack.parent.parent)
    baseline_errors = error_lines(baseline.stdout + baseline.stderr)

    if args.dry_run:
        result = validate_candidate(pack, writes)
        extra = added_errors(baseline.stdout + baseline.stderr, result.stdout + result.stderr)
        if extra:
            if ledger is not None:
                ledger.release(wp_id)
            print("[dry-run] 这次写入会引入新的门禁错误:", file=sys.stderr)
            for line in extra:
                print(f"  - {line}", file=sys.stderr)
            return 1
        if baseline_errors:
            print(f"[dry-run] 注意：本仓已有 {len(baseline_errors)} 条存量门禁错误，"
                  f"与本次写入无关，但它们一直在。", file=sys.stderr)
        print(f"[dry-run] {wp_id} 将写入 {len(writes)} 个文件:")
        for path, content in writes.items():
            print(f"  - {path.name}")
            diff = difflib.unified_diff(
                path.read_text(encoding="utf-8").splitlines(),
                content.splitlines(),
                fromfile=str(path),
                tofile=f"{path} (candidate)",
                lineterm="",
            )
            for line in diff:
                print(line)
        print(result.stdout.strip())
        return 0

    backup = Path(tempfile.mkdtemp(prefix="wbs-author-"))
    for path in writes:
        shutil.copy2(path, backup / path.name)
    try:
        for path, text in writes.items():
            path.write_text(text, encoding="utf-8")
        result = run_validator(pack, evidence_root=pack.parent.parent)
        extra = added_errors(baseline.stdout + baseline.stderr, result.stdout + result.stderr)
        if extra:
            for path in writes:
                shutil.copy2(backup / path.name, path)
            if ledger is not None:
                ledger.release(wp_id)
            print("这次写入引入了新的门禁错误，已整体回滚:", file=sys.stderr)
            for line in extra:
                print(f"  - {line}", file=sys.stderr)
            return 1
        if baseline_errors:
            print(f"注意：本仓已有 {len(baseline_errors)} 条存量门禁错误，与本次写入无关。",
                  file=sys.stderr)
        if ledger is not None:
            ledger.confirm(wp_id)
    finally:
        shutil.rmtree(backup, ignore_errors=True)

    print(f"已写入 {wp_id}: " + ", ".join(sorted(p.name for p in writes)))
    print(result.stdout.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
