#!/usr/bin/env python3
"""一个代码 PR 只关联一个本仓库包，PR 标题必须写这个包号（WP-RULE-016）。
One code PR links exactly one package of this repository, and the PR title names it (WP-RULE-016).

为什么需要：check_commit_packages.py / check_package_registered.py 都按单个提交核对，
一个 PR 里不同提交分别点名不同的包、或一个提交点名多个包时仍然全绿；PR 标题不校验，
压缩合并后进入目标分支的那一个提交可能不带包号，玄枢就认不出这个包上没上线。

规则（汇总范围内全部非合并提交的标题与 `Work-Package` 尾注，加上 PR 标题）：
  1. 只改豁免路径（默认 docs/，见 package_exempt_paths.py）的 PR 不检查：立包 PR、状态 PR
     可以一次登记或更新多个包。
  2. 发布 PR（目标分支 main，来源分支 develop 或 release/*）不检查一包一事；逐提交点名包照旧由
     check_commit_packages.py 负责。
  3. 其余是代码 PR：本仓库包号（不带「仓库名:」前缀）去重后必须恰好一个，且 PR 标题写了它。
     - 多于一个：失败，列出每个提交点名的包号；
     - PR 标题没写包号、或写的和提交里的不同：失败；
     - 只点名了其他仓库的包号（`xsos-delivery-control:WP-RULE-016`）：仓库有 WBS pack 时失败，
       没有 pack 的仓库（如规则源本身）允许。
  4. 取不到 PR 标题、范围不是 <base_ref>..HEAD、git 出错、豁免清单无效：失败，不静默通过。

PR 标题、分支名等外部输入只经参数或环境变量传入，不拼进 shell：
  env:
    PR_TITLE: ${{ github.event.pull_request.title }}
    PR_BASE: ${{ github.base_ref }}
    PR_HEAD: ${{ github.head_ref }}
  run: python3 check_pr_single_package.py "origin/$PR_BASE..HEAD" docs/wbs

用法 / Usage:
  python3 check_pr_single_package.py origin/develop..HEAD docs/wbs \\
      --pr-title "$PR_TITLE" --base-branch "$PR_BASE" --head-branch "$PR_HEAD"
  （三个参数省略时分别读环境变量 PR_TITLE、PR_BASE、PR_HEAD）
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_package_registered import local_packages  # noqa: E402
from package_exempt_paths import load_exempt_paths, needs_package  # noqa: E402

RELEASE_BASE = "main"
RELEASE_HEADS = ("develop",)
RELEASE_HEAD_PREFIX = "release/"


@dataclass
class Commit:
    sha: str
    subject: str
    paths: list[str]
    local: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)


def branch_name(ref: str | None) -> str:
    ref = (ref or "").strip()
    for prefix in ("refs/heads/", "origin/"):
        if ref.startswith(prefix):
            ref = ref[len(prefix):]
    return ref


def is_release_pr(base_branch: str | None, head_branch: str | None) -> bool:
    base, head = branch_name(base_branch), branch_name(head_branch)
    return base == RELEASE_BASE and (head in RELEASE_HEADS or head.startswith(RELEASE_HEAD_PREFIX))


def pr_problems(
    commits: list[Commit],
    title: str,
    exempt: tuple[str, ...],
    has_pack: bool,
    base_branch: str | None = None,
    head_branch: str | None = None,
) -> list[str]:
    """规则本身，不碰 git。返回问题列表（中英），空列表 = 通过。"""
    if is_release_pr(base_branch, head_branch):
        return []
    if not any(needs_package(c.paths, exempt) for c in commits):
        return []  # 纯文档 PR：立包、改状态可以一次多个包
    title_local, title_foreign = local_packages(title)
    commit_local: list[str] = []
    foreign: list[str] = list(title_foreign)
    for c in commits:
        commit_local += [wp for wp in c.local if wp not in commit_local]
        foreign += [wp for wp in c.foreign if wp not in foreign]
    union = list(dict.fromkeys(commit_local + title_local))

    if len(commit_local) == 1 and len(title_local) == 1 and commit_local != title_local:
        return [
            f"PR 标题写的是 {title_local[0]}，提交点名的是 {commit_local[0]}，两者要一致 / "
            f"the PR title names {title_local[0]} but the commits name {commit_local[0]}; they must match"
        ]
    if len(union) > 1:
        detail = "；".join(f"{c.sha} {c.subject} → {', '.join(c.local) or '无'}" for c in commits if c.local)
        if title_local:
            detail += f"；PR 标题 → {', '.join(title_local)}"
        return [
            f"一个代码 PR 只能关联一个本仓库包，这里有 {len(union)} 个：{', '.join(union)}（{detail}）；"
            f"按包拆成多个 PR / a code PR must link exactly one package of this repository, found {len(union)}: "
            f"{', '.join(union)}; split the PR by package"
        ]
    if not union:
        if foreign and not has_pack:
            return []  # 没有 WBS pack 的仓库（规则源）只能引用别的仓库的包
        if foreign:
            return [
                f"只点名了其他仓库的包（{', '.join(foreign)}），本仓库有 WBS，代码 PR 必须关联本仓库的包 / "
                f"only foreign packages are named ({', '.join(foreign)}); this repository has a WBS pack, "
                "so a code PR must link one of its own packages"
            ]
        return [
            "代码 PR 没有关联任何包：提交标题或 Work-Package 尾注、PR 标题都要写包号 / "
            "the code PR names no work package in commit subjects, Work-Package trailers or the PR title"
        ]
    wp = union[0]
    if not title_local:
        return [
            f"PR 标题没写包号：标题要写 {wp}（例：feat({wp}): …） / "
            f"the PR title names no package: put {wp} in the title, e.g. feat({wp}): …"
        ]
    return []  # 恰好一个、标题也写了它


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def collect_commits(repo: Path, rev_range: str) -> list[Commit]:
    commits = []
    for sha in git(repo, "rev-list", "--no-merges", "--reverse", rev_range).split():
        paths = [p for p in git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha).splitlines() if p]
        message = git(repo, "log", "-1", "--format=%B", sha)
        local, foreign = local_packages(message)
        subject = message.splitlines()[0] if message.strip() else ""
        commits.append(Commit(sha[:10], subject, paths, local, foreign))
    return commits


def run(
    rev_range: str,
    repo: Path,
    pack: Path,
    title: str | None,
    base_branch: str | None = None,
    head_branch: str | None = None,
) -> list[str]:
    if title is None:
        raise ValueError("取不到 PR 标题：用 --pr-title 或环境变量 PR_TITLE 传入 / PR title missing: pass --pr-title or PR_TITLE")
    if ".." not in rev_range:
        raise ValueError("范围要写成 <base_ref>..HEAD / range must look like <base_ref>..HEAD")
    base_ref = rev_range.split("..")[0]
    repo = Path(git(repo, "rev-parse", "--show-toplevel").strip())
    pack = pack if pack.is_absolute() else repo / pack
    exempt = load_exempt_paths(repo, pack, base_ref)
    has_pack = (pack / "02-wbs.md").exists()
    commits = collect_commits(repo, rev_range)
    return pr_problems(commits, title, exempt, has_pack, base_branch, head_branch)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("range", help="提交范围 <base_ref>..HEAD，例如 origin/develop..HEAD")
    parser.add_argument("pack", nargs="?", default="docs/wbs", help="WBS pack 目录（默认 docs/wbs，相对仓库根）")
    parser.add_argument("--pr-title", default=os.environ.get("PR_TITLE"), help="PR 标题（默认读环境变量 PR_TITLE）")
    parser.add_argument("--base-branch", default=os.environ.get("PR_BASE"), help="目标分支（默认读 PR_BASE）")
    parser.add_argument("--head-branch", default=os.environ.get("PR_HEAD"), help="来源分支（默认读 PR_HEAD）")
    args = parser.parse_args(argv)
    try:
        problems = run(args.range, Path.cwd(), Path(args.pack), args.pr_title, args.base_branch, args.head_branch)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or str(exc)).strip()
        print(f"一包一事检查失败：git 执行出错（{detail}）；CI 里先 fetch 目标分支 / "
              f"one-package check failed: git error ({detail}); fetch the base branch first", file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(f"一包一事检查失败 / one-package check failed：{exc}", file=sys.stderr)
        return 1
    if not problems:
        print(f"一包一事检查通过 / one-package check passed ({args.range})")
        return 0
    for problem in problems:
        print(f"一包一事检查失败 / one-package check failed：{problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
