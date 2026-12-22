#!/usr/bin/env python3
"""改了代码必须改根目录 CHANGELOG.md：每个功能变化都记进所属模块的变化日志（WP-QA-002）。
A PR that changes code must also update the root CHANGELOG.md, the module changelog (WP-QA-002).

为什么需要：docs/wbs/CHANGELOG.md 是按包的开发流水，给人看不出一个模块到底变了什么；根目录
CHANGELOG.md（模块变化日志）给人看，和代码在同一个 PR 里写。规则见 xsos-delivery-control
rules/wbs-rule.md「模块变化日志」（WP-RULE-020），从 2026-12-22 开始记。

判定（整个 PR 一起看，不按单个提交）：
  1. 改动文件取 `<base>...<head>`：目标分支与 HEAD 的合并基点到 HEAD。目标分支后来进的提交、
     从目标分支合并进来的改动都不算本 PR 的改动。
  2. 「代码文件」= 不属于下面任何一类的文件（增、删、改都算）：
       - `docs/` 之下的文件；
       - 扩展名是 `.md` 的文件（任意目录，不分大小写）；
       - 测试夹具：路径里有一级目录名是 fixtures、__fixtures__、testdata、__snapshots__。
     口径固定写在本脚本里，仓库不能自己放宽。
  3. 没有代码文件：不要求改 CHANGELOG.md，通过。
  4. 有代码文件：根目录 `CHANGELOG.md` 必须在本 PR 中新增或修改（删除不算；子目录里的
     CHANGELOG.md 不算），且新增的行里至少有一个包号 `WP-XX-NNN`（可带「仓库名:」前缀）。
     否则失败，列出代码文件并给出要补的写法。
  5. 范围不是 `<base>..<head>` 写法、git 出错（取不到目标分支等）：失败，不静默通过。

按仓库开启：`<pack>/module-changelog-check.enabled`（通常 docs/wbs/module-changelog-check.enabled）
在目标分支或 HEAD 任一处存在就拦截（退出码 1）——PR 里删掉开关不能绕过；两处都没有只打印提示、
退出码 0，没开的仓库不受影响。

用法 / Usage:
  python3 check_module_changelog.py origin/develop..HEAD [--pack docs/wbs]
  CI：env BASE: ${{ github.base_ref }}；run: python3 check_module_changelog.py "origin/$BASE..HEAD"
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ENABLE_FILE = "module-changelog-check.enabled"
ROOT_CHANGELOG = "CHANGELOG.md"
FIXTURE_DIRS = frozenset({"fixtures", "__fixtures__", "testdata", "__snapshots__"})
WP_RE = re.compile(r"(?<![A-Z0-9-])WP-[A-Z]+-\d{1,5}(?![0-9])")
SHOW_FILES = 10


def is_code(path: str) -> bool:
    """docs/ 之下、.md 文件、测试夹具目录里的文件不算代码；其余都算。"""
    if path.startswith("docs/"):
        return False
    pure = PurePosixPath(path)
    if pure.suffix.lower() == ".md":
        return False
    if any(part in FIXTURE_DIRS for part in pure.parts[:-1]):
        return False
    return True


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout


def split_range(rev_range: str) -> tuple[str, str]:
    if "..." in rev_range or rev_range.count("..") != 1:
        raise ValueError(f"范围要写成 <base>..<head>，例如 origin/develop..HEAD：{rev_range}")
    base, head = rev_range.split("..")
    if not base:
        raise ValueError(f"范围缺目标分支：{rev_range}")
    return base, head or "HEAD"


def changed_files(repo: Path, base: str, head: str) -> list[tuple[str, str]]:
    """(状态, 路径)；不认改名，改名记成删旧加新。"""
    # -z：中文等非 ASCII 路径不被转义加引号。输出是「状态\0路径\0」交替。
    parts = git(repo, "diff", "-z", "--name-status", "--no-renames", f"{base}...{head}").split("\0")
    return [(parts[i][:1], parts[i + 1]) for i in range(0, len(parts) - 1, 2) if parts[i]]


def changelog_added_lines(repo: Path, base: str, head: str) -> list[str]:
    out = git(repo, "diff", "--unified=0", f"{base}...{head}", "--", ROOT_CHANGELOG)
    return [l[1:] for l in out.splitlines() if l.startswith("+") and not l.startswith("+++")]


def exists_at(repo: Path, rev: str, path: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{rev}:{path}"], cwd=repo,
                          capture_output=True).returncode == 0


def problems_for(repo: Path, base: str, head: str) -> list[str]:
    files = changed_files(repo, base, head)
    code = [p for _, p in files if is_code(p)]
    if not code:
        return []
    shown = "、".join(code[:SHOW_FILES]) + (f" 等 {len(code)} 个" if len(code) > SHOW_FILES else "")
    root = [s for s, p in files if p == ROOT_CHANGELOG]
    if not root or root[0] == "D":
        what = "删了根目录 CHANGELOG.md" if root else "没改根目录 CHANGELOG.md"
        return [f"改了代码文件（{shown}），但{what}。请在同一个 PR 里给根目录 CHANGELOG.md 加一行，"
                f"用大白话写改了什么并带包号，例如「- 材料对照表可以按牌号筛选。（WP-BE-123）」；"
                f"文件还没有就新建，开头写一句「2026-12-22 之前的记录见 docs/wbs/CHANGELOG.md」。"
                f"docs/wbs/CHANGELOG.md 是开发流水，不能代替。"]
    added = changelog_added_lines(repo, base, head)
    if not any(WP_RE.search(line) for line in added):
        return ["根目录 CHANGELOG.md 改了，但新增的行里没有包号。每条写改了什么并带包号，"
                "例如「- 材料对照表可以按牌号筛选。（WP-BE-123）」。"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("range", help="PR 范围 <base>..<head>，例如 origin/develop..HEAD")
    parser.add_argument("--pack", default="docs/wbs", help="WBS pack 目录（默认 docs/wbs，相对仓库根），开关文件放这里")
    args = parser.parse_args(argv)
    try:
        base, head = split_range(args.range)
        repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        git(repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
        git(repo, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}")
        switch = (PurePosixPath(args.pack) / ENABLE_FILE).as_posix()
        enforce = exists_at(repo, base, switch) or exists_at(repo, head, switch)
        problems = problems_for(repo, base, head)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or str(exc)).strip() or "取不到提交"
        print(f"模块变化日志检查失败：git 执行出错（{detail}）；CI 里先 fetch 目标分支（fetch-depth: 0） / "
              f"module changelog check failed: git error", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"模块变化日志检查失败 / module changelog check failed：{exc}", file=sys.stderr)
        return 1
    if not problems:
        print(f"模块变化日志检查通过 / module changelog check passed ({args.range})")
        return 0
    if enforce:
        for problem in problems:
            print(f"模块变化日志检查失败 / module changelog check failed：{problem}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"模块变化日志检查（提示，不失败；仓库未放 {switch}）：{problem}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
