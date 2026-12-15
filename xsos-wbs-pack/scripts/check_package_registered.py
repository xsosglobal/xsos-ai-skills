#!/usr/bin/env python3
"""代码提交点名的包必须先立包、先占号：立包在前，代码在后（WP-RULE-015）。
Code commits must name packages that were registered first (WP-RULE-015).

背景（2026-12-15 偏差单事故）：立包和代码放在同一分支，包状态直接 in_progress，
包号也没占（refs/xsos/wp/<包号> 不存在），CI 全绿。产品负责人决定：先立包再写代码，
立包不需要负责人批准，一个包只做一件事，CI 必须拦，不能只提示。

规则（逐个非合并提交检查）：
  1. 改了豁免路径（默认 docs/）以外文件的提交，必须点名本仓库的包：`Work-Package:` 尾注或标题里的 WP-XX-NNN
     （标题口径与 check_commit_packages.py 一致；正文里随口提到的包号不算）。
  2. 点名的每个本仓库包号，必须已出现在 <base_ref> 版本的 02-wbs.md 里，且状态不是
     proposed / cancelled。立包提交与代码提交在同一个 PR 里时，<base_ref> 上还没有这个包，所以会被拦：
     立包 PR 先合并，再开代码 PR。
  3. --check-refs：`git ls-remote origin refs/xsos/wp/<包号>` 必须存在（已占号）。
  4. 带仓库名前缀的包号（如 `xsos-delivery-control:WP-RULE-015`）是跨仓库引用，跳过本仓库校验；
     一个提交只点名了跨仓库包号时也跳过。
  5. 只改豁免路径的提交（立包提交）不要求。豁免路径默认 docs/，仓库可用
     <pack>/package-exempt-paths.txt 收窄（只能收窄；以 <base_ref> 上的版本为准，见 package_exempt_paths.py）。

失败退出 1，给中文和英文说明；没有开关文件，调用即阻断。

用法 / Usage:
  python3 check_package_registered.py origin/develop..HEAD docs/wbs --check-refs
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_exempt_paths import DEFAULT_EXEMPT, load_exempt_paths, needs_package as _needs_package  # noqa: E402

# 与 check_commit_packages.py 的 WP_RE 同形：前后不能贴着编号字符。可选的「仓库名:」前缀单独捕获。
REF_RE = re.compile(r"(?:(?P<repo>[A-Za-z][\w.-]*)[:/])?(?<![A-Z0-9-])(?P<wp>WP-[A-Z]+-\d{1,5})(?![0-9])")
TRAILER_RE = re.compile(r"^Work-Package:\s*(.*)$", re.M)
BLOCKED_STATUS = {"proposed", "cancelled"}
WP_REF_PREFIX = "refs/xsos/wp/"


def split_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_wbs_statuses(wbs_text: str) -> dict[str, str]:
    """包号 -> 状态（小写）。按表头找 wp_id / status 列，表头不全就当没有包。"""
    statuses: dict[str, str] = {}
    wp_col = status_col = None
    for line in (wbs_text or "").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = split_cells(line)
        if wp_col is None:
            lowered = [c.lower() for c in cells]
            if "wp_id" in lowered and "status" in lowered:
                wp_col, status_col = lowered.index("wp_id"), lowered.index("status")
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        if len(cells) <= max(wp_col, status_col):
            continue
        wp = cells[wp_col].strip("` ")
        if re.fullmatch(r"WP-[A-Z]+-\d+", wp):
            statuses[wp] = cells[status_col].strip("` ").lower()
    return statuses


def local_packages(message: str) -> tuple[list[str], list[str]]:
    """(本仓库包号, 跨仓库包号)。只认 Work-Package 尾注和标题。"""
    subject = message.splitlines()[0] if message.strip() else ""
    texts = [subject] + [v for v in TRAILER_RE.findall(message)]
    local: list[str] = []
    foreign: list[str] = []
    for text in texts:
        for m in REF_RE.finditer(text):
            bucket = foreign if m.group("repo") else local
            ref = f"{m.group('repo')}:{m.group('wp')}" if m.group("repo") else m.group("wp")
            if ref not in bucket:
                bucket.append(ref)
    return local, foreign


def needs_package(paths: list[str], exempt: tuple[str, ...] = DEFAULT_EXEMPT) -> bool:
    return _needs_package(paths, exempt)


def commit_problems(
    message: str,
    paths: list[str],
    statuses: dict[str, str],
    base_ref: str,
    check_refs: bool = False,
    has_ref: Callable[[str], bool] | None = None,
    exempt: tuple[str, ...] = DEFAULT_EXEMPT,
) -> list[str]:
    if not needs_package(paths, exempt):
        return []
    local, foreign = local_packages(message)
    if not local:
        if foreign:
            return []  # 只点名了别的仓库的包：本仓库不校验
        return [
            "改了豁免路径以外的文件，但标题和 Work-Package 尾注都没点名包号 / "
            "touches files outside the exempt paths but names no work package in subject or Work-Package trailer"
        ]
    problems: list[str] = []
    for wp in local:
        status = statuses.get(wp)
        if status is None:
            problems.append(
                f"{wp} 在 {base_ref} 的 02-wbs.md 里还没有：先单独开立包 PR（只改 docs/wbs）并合并，再提代码 PR；"
                f"立包与代码不得在同一个 PR / {wp} is not in 02-wbs.md of {base_ref}: "
                "register the package in its own docs-only PR and merge it before the code PR"
            )
        elif status in BLOCKED_STATUS:
            problems.append(
                f"{wp} 在 {base_ref} 上状态是 {status}，不能开工：立包人直接写 todo，不需要负责人批准 / "
                f"{wp} is {status} on {base_ref} and cannot be implemented: the author sets it to todo, no owner approval needed"
            )
        if check_refs and has_ref is not None and not has_ref(wp):
            problems.append(
                f"{wp} 没有占号：远端缺 {WP_REF_PREFIX}{wp}，先推这个 ref 占号 / "
                f"{wp} is not reserved: remote ref {WP_REF_PREFIX}{wp} is missing, push it first"
            )
    return problems


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def remote_has_ref(repo: Path, wp: str) -> bool:
    """git ls-remote origin refs/xsos/wp/<包号>；查不到远端按失败处理，不当作「存在」。"""
    out = git(repo, "ls-remote", "origin", f"{WP_REF_PREFIX}{wp}")
    return any(line.split("\t")[-1].strip() == f"{WP_REF_PREFIX}{wp}" for line in out.splitlines())


def run(
    rev_range: str,
    pack: Path,
    check_refs: bool = False,
    ls_remote: Callable[[str], bool] | None = None,
) -> list[tuple[str, str, list[str]]]:
    if ".." not in rev_range:
        raise ValueError("范围要写成 <base_ref>..HEAD / range must look like <base_ref>..HEAD")
    base_ref = rev_range.split("..")[0]
    repo = Path(git(pack, "rev-parse", "--show-toplevel").strip())
    relative = (pack.resolve() / "02-wbs.md").relative_to(repo.resolve()).as_posix()
    statuses = parse_wbs_statuses(git(repo, "show", f"{base_ref}:{relative}"))
    exempt = load_exempt_paths(repo, pack, base_ref)
    has_ref = ls_remote or (lambda wp: remote_has_ref(repo, wp))
    failures = []
    for sha in git(repo, "rev-list", "--no-merges", "--reverse", rev_range).split():
        paths = [p for p in git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha).splitlines() if p]
        message = git(repo, "log", "-1", "--format=%B", sha)
        problems = commit_problems(message, paths, statuses, base_ref, check_refs, has_ref, exempt)
        if problems:
            failures.append((sha[:10], message.splitlines()[0] if message.strip() else "", problems))
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("range", help="提交范围 <base_ref>..HEAD，例如 origin/develop..HEAD")
    parser.add_argument("pack", nargs="?", default="docs/wbs", help="WBS pack 目录（默认 docs/wbs）")
    parser.add_argument("--check-refs", action="store_true", help="还要核对远端 refs/xsos/wp/<包号> 已占号")
    args = parser.parse_args(argv)
    pack = Path(args.pack).resolve()
    try:
        failures = run(args.range, pack, args.check_refs)
    except (subprocess.CalledProcessError, ValueError, OSError) as exc:
        detail = (getattr(exc, "stderr", "") or str(exc)).strip()
        print(
            f"包已立项检查失败：git 执行出错或参数不对（{detail}）；CI 里先 fetch 对比分支和 {WP_REF_PREFIX}* / "
            f"package-registered check failed: git error or bad arguments ({detail})",
            file=sys.stderr,
        )
        return 1
    if not failures:
        print(f"包已立项检查通过 / package-registered check passed ({args.range})")
        return 0
    for sha, subject, problems in failures:
        for problem in problems:
            print(f"包已立项检查失败 / package-registered check failed: {sha} {subject} —— {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
