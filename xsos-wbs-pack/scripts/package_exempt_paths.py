#!/usr/bin/env python3
"""哪些路径不算代码：三个提交检查共用的豁免路径清单（WP-RULE-016）。
Which paths are not code: the exempt-path list shared by the three commit checks (WP-RULE-016).

规则：
  - 清单文件是 WBS pack 目录下的 `package-exempt-paths.txt`（通常 docs/wbs/package-exempt-paths.txt）。
  - 没有清单文件时豁免路径是 `docs/`：改了 docs/ 以外任何文件就是代码改动，要点名包号。
  - 清单只能收窄、不能放宽：每一条都必须是 `docs/` 本身或 `docs/` 之下的路径，否则整份清单无效，
    调用方一律失败退出（不静默退回默认值）。
  - 以 `/` 结尾的条目是目录（含其下所有文件），否则是单个文件。`#` 起注释，空行忽略。
  - 清单以目标分支（提交范围起点）上的版本为准：PR 里改清单要合并后才生效，防止 PR 自己放宽豁免。

格式示例（规则仓库）：
    # 只有 WBS 本身不算代码；规则、模板、交接文档都要关联包
    docs/wbs/
"""
from __future__ import annotations

import subprocess
from pathlib import Path

EXEMPT_FILE = "package-exempt-paths.txt"
DEFAULT_EXEMPT: tuple[str, ...] = ("docs/",)


def parse_exempt_paths(text: str) -> tuple[str, ...]:
    """解析清单正文；有任何一条不在 docs/ 之下就抛 ValueError（中英说明）。"""
    entries: list[str] = []
    bad: list[str] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.rstrip("/").split("/")
        inside_docs = (
            not line.startswith("/")
            and "\\" not in line
            and parts[0] == "docs"
            and all(p not in ("", ".", "..") for p in parts)
        )
        if not inside_docs:
            bad.append(line)
        elif line not in entries:
            entries.append(line)
    if bad:
        raise ValueError(
            f"{EXEMPT_FILE} 只能列 docs/ 之下的路径（只能收窄、不能放宽），以下条目无效：{', '.join(bad)} / "
            f"{EXEMPT_FILE} may only list paths under docs/ (narrow, never widen); invalid entries: {', '.join(bad)}"
        )
    return tuple(entries)


def is_exempt(path: str, exempt: tuple[str, ...]) -> bool:
    for entry in exempt:
        if entry.endswith("/"):
            if path.startswith(entry):
                return True
        elif path == entry:
            return True
    return False


def needs_package(paths: list[str], exempt: tuple[str, ...] = DEFAULT_EXEMPT) -> bool:
    """改了豁免路径以外的任何文件就是代码改动；空提交不需要。"""
    return any(not is_exempt(p, exempt) for p in paths)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")


def load_exempt_paths(repo: Path, pack: Path, base_ref: str | None) -> tuple[str, ...]:
    """读目标分支上的清单；base_ref 为空时读工作树。没有清单返回默认 docs/；清单无效抛 ValueError。"""
    target = pack / EXEMPT_FILE
    if base_ref:
        try:
            relative = target.resolve().relative_to(repo.resolve()).as_posix()
        except ValueError:
            return DEFAULT_EXEMPT
        shown = _git(repo, "show", f"{base_ref}:{relative}")
        if shown.returncode != 0:
            # 区分「目标分支上没有这个文件」和「目标分支本身取不到」：后者要失败，不当作没有清单。
            if _git(repo, "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}").returncode != 0:
                raise ValueError(f"取不到目标分支 {base_ref} / cannot resolve base ref {base_ref}")
            return DEFAULT_EXEMPT
        return parse_exempt_paths(shown.stdout)
    if not target.exists():
        return DEFAULT_EXEMPT
    return parse_exempt_paths(target.read_text(encoding="utf-8"))
