#!/usr/bin/env python3
"""新立的包必须在需求章节写清来源和所属任务（WP-QA-003）。
New packages must state their source and owning task in 01-requirements.md (WP-QA-003).

背景（2026-12-30）：立包有模板，但能绕过——直接手改 02-wbs.md 也算立了包。有两个包没写需求章节，
来源和所属任务全塞在 02-wbs 的范围里，统计时漏掉了。模板拦不住手写的，所以在合并前按改动检查。

规则（只看 <base_ref>..HEAD 里新出现的包；<base_ref> 上已有的包一律不查，不用建豁免清单）：
  1. 01-requirements.md 必须有这个包的 `## WP-…` 章节；
  2. 章节里要有可反查的「- 来源：…」（口径同 validate_wbs_pack.py；wbs_schema 2 写 `- source_refs:` 也算）；
  3. 章节里要有且只有一个「- 所属任务：T-0001」。写在 02-wbs 的范围里不算。
任务编号是否真的存在不在这里核对：清单在 xsos-wbs 仓库 docs/wbs/tasks.md，WBS 中心会标出不存在的编号。

开关：<pack>/package-task.enabled 在 <base_ref> 或 HEAD 任一处存在就拦；都没有只提示、退出 0。
两处都看，是为了 PR 里顺手删掉开关也绕不过去。只读提交里的内容，不读工作目录。

用法 / Usage:
  python3 check_package_task.py origin/develop..HEAD docs/wbs
发布 PR（develop → main）不要跑：那时 <base_ref> 上缺的是一批老包。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_wbs_pack import SOURCE_LINE_RE, WP_ID, source_problem  # noqa: E402

SWITCH = "package-task.enabled"
ROW_RE = re.compile(rf"^\s*\|(?P<cells>.*)\|\s*$")
HEADING_RE = re.compile(r"^(#{1,2})\s+(.*)$")
# 行的写法与 WBS 中心认归属的写法一致（xsos-wbs cmd/server/package_task.go）。
TASK_LINE_RE = re.compile(r"^\s*[-*]\s*所属任务\s*[：:]\s*(.*?)\s*$")
TASK_ANYWHERE_RE = re.compile(r"所属任务\s*[：:]")
TASK_ID_RE = re.compile(r"T-(?:0\d{3}|[1-9]\d{3,8})")
SOURCE_REFS_RE = re.compile(r"^\s*[-*]\s*source_refs\s*[：:]\s*`?\s*[^`\s]")


def package_rows(wbs_text: str) -> dict[str, str]:
    """包号 -> 整行。按表头找 wp_id 列；同一文件里别的带 wp_id 的表（交付物就绪度）不会多出包号。"""
    rows: dict[str, str] = {}
    column = None
    for line in wbs_text.splitlines():
        match = ROW_RE.match(line)
        if not match:
            continue
        cells = [cell.strip().strip("`") for cell in match.group("cells").split("|")]
        if "wp_id" in cells:
            column = cells.index("wp_id")
        elif column is not None and len(cells) > column and re.fullmatch(WP_ID, cells[column]):
            rows.setdefault(cells[column], line)
    return rows


def package_sections(req_text: str) -> dict[str, list[str]]:
    """包号 -> `## <包号>` 章节的各行，到下一个一、二级标题为止。"""
    sections: dict[str, list[str]] = {}
    current = None
    for line in req_text.splitlines():
        heading = HEADING_RE.match(line)
        if heading:
            match = re.match(rf"`?({WP_ID})\b", heading.group(2)) if heading.group(1) == "##" else None
            current = match.group(1) if match else None
            if current:
                sections.setdefault(current, [])
        elif current:
            sections[current].append(line)
    return sections


def task_problem(values: list[str]) -> str | None:
    if len(values) > 1:
        return "写了多行「所属任务」，一个包只归一个任务，留一行"
    ids = re.findall(r"(?<![0-9A-Za-z-])T-\d+(?![0-9A-Za-z-])", values[0])
    if len(set(ids)) > 1:
        return f"写了多个任务（{'、'.join(ids)}），一个包只归一个任务"
    if not ids or not values[0].startswith(ids[0]) or not TASK_ID_RE.fullmatch(ids[0]) or not int(ids[0][2:]):
        return f"「{values[0]}」不是任务编号，写成 T-0001 这样（T- 加至少 4 位数字）"
    return None


def package_problems(wp_id: str, row: str, section: list[str] | None) -> list[str]:
    misplaced = "（写在 02-wbs 的范围里不算）" if TASK_ANYWHERE_RE.search(row) else ""
    if section is None:
        return [f"01-requirements.md 没有「## {wp_id} 标题」这一节，来源和所属任务要写在那里{misplaced}"]
    problems = []
    sources = [m.group(1) for m in map(SOURCE_LINE_RE.match, section) if m]
    if sources:
        problems += [f"来源无法反查：{p}" for p in map(source_problem, sources) if p]
    elif not any(map(SOURCE_REFS_RE.match, section)):
        problems.append("需求章节缺来源，加一行「- 来源：BUG-… / REQ-… / 内部：<原因>」")
    tasks = [m.group(1) for m in map(TASK_LINE_RE.match, section) if m]
    if tasks:
        problem = task_problem(tasks)
        if problem:
            problems.append(problem)
    else:
        problems.append(f"需求章节缺所属任务，加一行「- 所属任务：T-0001」{misplaced}")
    return problems


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def read_at(repo: Path, ref: str, path: str) -> str | None:
    """某个提交里的文件；没有这个文件返回 None，提交取不到或 git 出错照样抛错。"""
    if not git(repo, "ls-tree", "--name-only", ref, "--", path).strip():
        return None
    return git(repo, "show", f"{ref}:{path}")


def run(rev_range: str, pack: Path) -> tuple[bool, dict[str, list[str]], int]:
    """(开关是否打开, {包号: 问题}, 新包数)。"""
    match = re.fullmatch(r"([^.\s-][^\s]*?)\.\.([^.\s][^\s]*)", rev_range)
    if not match:
        raise ValueError("范围要写成 <base_ref>..HEAD / range must look like <base_ref>..HEAD")
    base, head = match.groups()
    repo = Path(git(pack, "rev-parse", "--show-toplevel").strip())
    relative = pack.resolve().relative_to(repo.resolve()).as_posix()
    for ref in (base, head):
        git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    head_wbs = read_at(repo, head, f"{relative}/02-wbs.md")
    if head_wbs is None:
        raise ValueError(f"{head} 里没有 {relative}/02-wbs.md")
    enabled = any(read_at(repo, ref, f"{relative}/{SWITCH}") is not None for ref in (base, head))
    known = package_rows(read_at(repo, base, f"{relative}/02-wbs.md") or "")
    added = {wp: row for wp, row in package_rows(head_wbs).items() if wp not in known}
    sections = package_sections(read_at(repo, head, f"{relative}/01-requirements.md") or "")
    problems = {wp: package_problems(wp, row, sections.get(wp)) for wp, row in added.items()}
    return enabled, {wp: found for wp, found in problems.items() if found}, len(added)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("range", help="提交范围 <base_ref>..HEAD，例如 origin/develop..HEAD")
    parser.add_argument("pack", nargs="?", default="docs/wbs", help="WBS pack 目录（默认 docs/wbs）")
    args = parser.parse_args(argv)
    try:
        enabled, failures, added = run(args.range, Path(args.pack).resolve())
    except (subprocess.CalledProcessError, ValueError, OSError) as exc:
        detail = (getattr(exc, "stderr", "") or str(exc)).strip()
        print(f"新包所属任务检查失败：git 执行出错或参数不对（{detail}） / "
              f"package-task check failed: git error or bad arguments ({detail})", file=sys.stderr)
        return 1
    label = "失败 / failed" if enabled else f"提示（没有 {SWITCH}，不拦） / warning only"
    for wp_id, problems in failures.items():
        for problem in problems:
            print(f"新包所属任务检查{label}: {wp_id} —— {problem}", file=sys.stderr)
    if failures:
        print("任务清单 / task list: https://github.com/xsosglobal/xsos-wbs/blob/develop/docs/wbs/tasks.md"
              "；没有合适的任务先问产品负责人，不要编编号", file=sys.stderr)
        return 1 if enabled else 0
    print(f"新包所属任务检查通过 / package-task check passed ({args.range}，新包 {added} 个)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
