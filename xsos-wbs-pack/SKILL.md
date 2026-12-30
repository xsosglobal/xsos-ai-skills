---
name: xsos-wbs-pack
description: Use when working with XSOS docs/wbs, work packages, requirements, page specs, API/data agreements, acceptance criteria, CHANGELOG, OWNERS, WBS-first SOP checks, AI handoffs, or module task execution.
---

# XSOS WBS Pack

## Overview

Use this skill to make AI agents read global XSOS standards and execute project work from a standard WBS Pack.

WBS Pack is the project delivery source of truth. Global rules and accepted cross-module consensus stay above local WBS Packs.

## Core Rules

1. Read the WBS Pack before coding.
2. Treat `docs/wbs` as the default pack location unless the user gives another path.
3. Do not treat chat history as stronger than the pack. If they conflict, report the conflict.
4. Do not expand scope beyond the selected work package.
5. Do not implement a task without clear acceptance criteria.
6. Keep Chinese and English together in the same files. Do not split `*-cn.md` and `*-en.md`.
7. When implementation changes behavior, update the fact spec and `CHANGELOG.md`.
8. Let the project owner have maximum authority inside their own project. Escalate only global rules or accepted cross-module consensus.
9. Read applicable global XSOS standards before executing or creating a WBS Pack.
10. Do not let project-local WBS content override global platform rules, accepted cross-module consensus, or constitution-level rules.
11. For git-backed XSOS projects, read WBS from the latest `develop` branch before analysis, planning, or implementation.
12. Do not start feature work from stale local WBS.
13. For module navigation, treat `module.yaml.nav_entries` as module-owned entry metadata. Registry/platform placement only owns `parent_key`, `sort_order`, and `status`; Portal renders the approved navigation tree.
14. Require every `wp_id` in `02-wbs.md` to be unique. A duplicate ID is a blocking ambiguity even when the titles or acceptance references differ.
15. Require every `acceptance_ref` to resolve to one unique heading in `06-acceptance.md`.
16. Bare local `depends_on` IDs must exist and the local dependency graph must be acyclic. Qualify cross-project dependencies with the project name.
17. In v1, require every `wp_id` in `02-wbs.md` to have a matching `## <wp_id> …` section in `01-requirements.md`. A work package with no recorded requirement has no basis to be built. Packages predating this rule may be listed in `requirements-baseline.txt`; that list is a one-way ratchet — entries are removed as requirements are backfilled, never added. V2 instead resolves `requirement_refs` through the Requirement Register.
17b. `owner` names exactly one accountable person. Who found or raised the work, and who else builds or accepts it, go in the requirements section as optional `提出人：` and `协作人：` lines (names separated by 「、」, at most three, no duplicates; 协作人 must not repeat the owner). This mirrors Xuanshu's online "owner + collaborators". The proposer does not need to be listed in `OWNERS.md`. The validator checks the format whenever a line is present.
17a. In v1, every work package's requirements section carries a `来源：` line bound to an id that can be looked up later: `BUG-<12 hex>` (Xiaoyuan feedback), `REQ-<12 hex>` (requirement discussion topic), or `内部：<reason>` when neither exists (reason at least four characters). The id may sit inside a sentence; repository-local ids such as `REQ-001` do not count. Without it, a fixed bug cannot be traced back to the package that fixed it. The gate is opt-in per repository: without `source-baseline.txt` it only warns; with it, packages not listed are blocked. The list is a one-way ratchet.
17b. Every commit that touches files outside `docs/` names at least one of this repository's work packages in its message, e.g. `feat(WP-BE-123): …`. Xuanshu marks a package as on test / in production by finding its id in commits on those branches; a commit without one leaves the status to be changed by hand. A commit that fixes a Xiaoyuan bug also carries both trailers, so Xuanshu lists the package as a certain fix for that bug:
    ```
    fix(WP-BE-123): 投产时物料号不存在返回专用错误

    Bug-Fix: BUG-60F08645390F
    Work-Package: WP-BE-123
    ```
    `Bug-Fix` takes `BUG-<12 upper hex>` (several may be comma-separated) and is never written without `Work-Package`. A package whose source (its `## WP-…` section in 01-requirements.md, or else its 02-wbs.md row) names BUG ids is a bug fix: every code commit naming it must carry `Bug-Fix:` listing all of those ids plus `Work-Package:` naming it (rule 3, WP-QA-001). Mentioning another repository's package is fine but does not count. `scripts/check_commit_packages.py <base>..HEAD` checks this; like the source gate it only warns until the repository adds `docs/wbs/commit-check.enabled`.
17a-1. A newly added package also carries exactly one `- 所属任务：T-0001` line (the owning task, listed in xsos-wbs `docs/wbs/tasks.md`) in its `## WP-…` section of 01-requirements.md; a task written only in the 02-wbs.md scope does not count. Opt-in per repository through `docs/wbs/package-task.enabled`; packages already on the target branch are never checked.
18. Keep the work-package table as one unbroken Markdown table. A blank line inside it splits the table, and every row after the break is silently skipped by the uniqueness, dependency and cycle checks.
19. Keep v1 packs compatible. A pack becomes v2 only when the `Project Control` table in `00-brief.md` explicitly sets `wbs_schema` to `2`.
20. In an executable v2 project, execute only work packages inside the one current approved baseline. An AI run does not gain authority to expand that baseline.
21. In v2, preserve baseline history. A post-baseline scope or schedule change uses an approved `CR-*` and a new `BL-*`; do not overwrite an old baseline or rewrite a completed work package.
22. V2 baseline versions are contiguous. `v2+` resolves one approved/implemented CR, immediately supersedes the prior BL, and uses the configured baseline/change approvers.
23. The current baseline excludes proposed/cancelled work and retains every non-cancelled, non-proposed `delivery_counted=yes` WP, including already delivered work.
24. A WP has at most one active RUN. A verified REL resolves that WP's closed/completed RUN, approved/superseded BL, acceptance owner, stable evidence locator, and an ordered verification time.

## Schema Compatibility and V2 Activation

Packs without a v2 marker continue to use the v1 rules and files. Do not infer v2 from the presence of a lifecycle file.

Activate v2 with a header-driven field/value table under a heading containing `Project Control`:

```md
## 项目控制 / Project Control

| field | value |
|---|---|
| wbs_schema | 2 |
| project_status | planning |
| current_baseline | none |
| planned_start | TBD |
| planned_finish | TBD |
| forecast_finish | TBD |
| actual_start | none |
| actual_finish | none |
```

V2 additionally requires:

- `09-baselines.md`: immutable baseline register and approved scope membership.
- `10-handoff.md`: AI `RUN-*` records and `REL-*` release evidence.
- `11-change-requests.md`: `CR-*` decisions and baseline transitions.

Project, baseline, change-request, and release dates use `YYYY-MM-DD`; RUN actual times may also use ISO 8601 datetimes with offsets. Planning placeholders use `none` or `TBD`. `project_status` is `draft`, `planning`, `active`, `on_hold`, `closing`, `closed`, or `cancelled`. `draft` and `planning` may have zero current baselines and only `proposed`/`cancelled` work. `active`, `on_hold`, `closing`, and `closed` require exactly one current approved baseline.

V2 `01-requirements.md` uses a Source Register (`SRC-*`) and a Requirement Register. The validator composes `req_id=REQ-001` plus `version=v1` into `REQ-001@v1`, requires every `source_refs` value to resolve, and allows only `approved` or `baselined` requirement versions in the current baseline. Early `## REQ-001@v1` headings remain a compatibility fallback.

Baseline, change, run, and release IDs use `BL-001`, `CR-001`, `RUN-001`, and `REL-001` respectively; domain segments may appear before the final three digits.

## Global Standards

Global standards define cross-project rules. WBS Packs define project-local delivery work.

Read standards in this order when they exist:

1. Project root `AGENTS.md`.
2. Current repo `standards/README.md`.
3. Current repo `docs/standards/README.md`.
4. Global delivery-control repo resolved from `XSOS_DELIVERY_CONTROL_ROOT`, a sibling of the `xsos-ai-skills` checkout, or `$HOME/work/gitee/xsos-delivery-control`; then read `standards/README.md`.
5. Project-instance fallback `$HOME/work/gitee/xsos-platform/docs/standards/README.md`.
6. Task-relevant standard files referenced by the entrypoint, such as:
   - `rules/constitution.md`
   - `rules/wbs-rule.md`
   - `rules/module-rule.md`
   - `rules/file-service-rule.md`
   - `rules/operation-trace-rule.md`
   - `rules/qa-rule.md`
   - `rules/ai-agent-rule.md`
   - `rules/api-rule.md`

Only read standards relevant to the requested work package. Do not load every standard file by default.

Time rule: whenever the work stores, returns, receives, filters or displays a time (database columns, API fields, messages, logs, pages, exports), read the `## Time` section of `rules/api-rule.md` first, even if the package is not about APIs. In short: store UTC; new API fields are Unix milliseconds named `*_at_ms` (durations `*_ms`); show times in the company time zone, defaulting to Beijing, never the browser's or computer's zone; front ends format through one shared formatter, never slice date strings, and test under a non-Beijing `TZ`. 时间规则：凡是存、传、筛选或显示时间的工作，先读 `rules/api-rule.md` 的「时间」一节：存 UTC；新接口字段用 Unix 毫秒、以 `_at_ms` 结尾；按公司时区（默认北京时间）显示，不跟浏览器或电脑；前端只走统一格式化函数、不截日期字符串，并在非北京时区下测试。

If no global standards are found, continue with the local WBS Pack and report that the global standards entrypoint is missing.

Conflict order:

```text
global constitution / standards
> accepted cross-module consensus
> project WBS Pack
> chat history
```

## Start-of-Work WBS Sync

For git-backed XSOS projects, `origin/develop` is the default WBS reading entrypoint.
Never switch, clean, or overwrite the user's active worktree merely to read WBS.

Fetch the integration ref, then inspect it from an existing clean integration worktree or a short detached worktree:

```bash
git fetch origin develop
git worktree add --detach <temporary-worktree> origin/develop
cd <temporary-worktree>
python3 <xsos-wbs-pack-dir>/scripts/validate_wbs_pack.py docs/wbs
# return to the original directory, then:
git worktree remove <temporary-worktree>
```

Rules:

- Read `docs/wbs` from latest `origin/develop`, not stale `main`, old feature branches, screenshots, or chat history.
- Before creating `feature/*`, confirm the target `wp_id` exists in latest `origin/develop` `docs/wbs/02-wbs.md`.
- If fetch fails, stop and report the sync issue before doing WBS-based work; do not silently fall back to a stale ref.
- Remove only the exact temporary worktree created for this check. Preserve every pre-existing worktree and uncommitted file.
- If the project is not a git repository yet, explicitly report "no develop branch" and read current-directory `docs/wbs`.

## Fact Spec and Plan Loop

Plan loop is temporary. Fact spec is durable.

Use plan loop for exploration:

```text
expectation
> implementation attempt
> verification
> correction
> accepted fact
```

Do not keep temporary plans as long-term truth unless the user explicitly asks for a plan document.

When a behavior, API agreement, data shape, workflow, or acceptance rule becomes the current truth, update the relevant fact spec:

- Requirement truth: `01-requirements.md`
- Work package truth: `02-wbs.md`
- Page or interaction truth: `03-page-spec.md`
- API agreement truth: `04-api-contract.md`
- Data agreement truth: `05-data-contract.md`
- Acceptance truth: `06-acceptance.md`
- Risk truth: `07-risks.md`
- Implementation rule truth: `08-implementation-rules.md`
- Baseline truth: `09-baselines.md` in v2
- AI run, handoff, and release truth: `10-handoff.md` in v2
- Formal change truth: `11-change-requests.md` in v2
- Change truth: `CHANGELOG.md`

At minimum, every accepted behavior change must update `CHANGELOG.md`.

Temporary scripts, local experiments, and one-off planning notes should be deleted or explicitly marked temporary after use.

## WBS-First Change Gate

Behavior, API, data, workflow, UI, or acceptance changes must pass this gate before implementation review:

1. Confirm the work is covered by an existing `wp_id` in latest `develop`. If not, add or update the work package first.
2. Every new work package must update `02-wbs.md`, add or reference `06-acceptance.md`, and record the decision in `CHANGELOG.md` before or in the same change as implementation.
3. Update all affected fact specs, not only `CHANGELOG.md`. Common files are `03-page-spec.md`, `04-api-contract.md`, `05-data-contract.md`, `07-risks.md`, and `08-implementation-rules.md`.
4. For large or risky work, prefer two commits: WBS contract first, implementation second. A single commit is acceptable only when the final artifact contains the complete WBS, acceptance, fact-spec, and changelog updates.
5. If one change touches multiple work packages, either split the commits or document the acceptance impact for every affected `wp_id`.

Review red flags:

- Code or UI behavior changed without a matching `wp_id`, acceptance reference, and `CHANGELOG.md` entry.
- `CHANGELOG.md` claims verification that is not listed in the referenced acceptance criteria.
- `WP-*`, `AC-*`, or `RISK-*` references point to the wrong package.
- One commit mixes unrelated work packages without an explicit reason.
- Verification wording depends on stale state, such as "before syncing latest develop".

## Verification Gate

Testing is progressive during early platform construction. Do not block all work on perfect test coverage.

Minimum verification:

1. Run available automated tests when the repo already has them.
2. If automated tests do not exist or are not mature, run a smoke check or manual verification and record it.
3. If verification is skipped or incomplete, record the reason and remaining risk in the final response or `07-risks.md`.

Higher-risk work needs stronger verification:

- Auth, token, permission, scope, and session changes.
- Registry, module manifest, app launch, and navigation changes.
- File storage, upload, download, delete, preview, and OSS changes.
- Audit, trace, operation history, and cross-module calls.
- Data writes, migrations, and destructive operations.

For higher-risk work, add automated tests or negative tests when feasible. If not feasible in the current phase, state the gap clearly and update risk or acceptance notes.

## Required Read Order

For any execution task:

1. Read applicable global standards using the `Global Standards` order.
2. Sync and validate latest `develop` WBS using `Start-of-Work WBS Sync`.
3. Read `00-brief.md` and detect the schema from its `Project Control` table.
4. For v2, read the current approved baseline in `09-baselines.md` and confirm the target `wp_id` is a member.
5. Read `01-requirements.md`, then resolve the target work package's versioned `requirement_refs` in v2.
6. Read `02-wbs.md` and find the requested `wp_id`.
7. Read `06-acceptance.md`.
8. Read task-specific files:
   - Frontend: `03-page-spec.md`, `04-api-contract.md`, `08-implementation-rules.md`
   - Backend: `04-api-contract.md`, `05-data-contract.md`, `08-implementation-rules.md`
   - Test/QA: `06-acceptance.md`, `07-risks.md`
   - Documentation: `00-brief.md`, `01-requirements.md`, `CHANGELOG.md`
9. In v2, read relevant `CR-*`, prior `RUN-*`, and `REL-*` records from `11-change-requests.md` and `10-handoff.md`.
10. Check `Non-goals / 非目标`, dependencies, owner, acceptance references, and global-standard constraints.
11. Execute only the selected work package.
12. Verify acceptance using the `Verification Gate`.
13. Update the relevant fact spec and `CHANGELOG.md` if behavior, API agreement, workflow, or acceptance changed.

If a required file is missing, stop and create or request the missing pack file before implementing.

## Work Package Fields

Each row or block in `02-wbs.md` should expose these fields:

- `wp_id`
- `title_cn`
- `title_en`
- `type`
- `owner`
- `status`
- `depends_on`
- `scope`
- `non_goals`
- `acceptance_ref`
- `outputs`

V2 additionally requires these non-empty columns:

- `requirement_refs`: comma-separated versioned requirement references such as `REQ-001@v1`
- `scope`
- `non_goals`
- `delivery_target`: `none`, `review`, or `production`
- `delivery_counted`: `yes` or `no`; `yes` means this WP is in the current baseline's **production delivery rate** denominator and therefore requires `delivery_target=production`
- `baseline_ref`
- `planned_start`
- `planned_finish`
- `forecast_finish`
- `actual_start`
- `actual_finish`
- `change_ref`
- `run_ref`
- `release_ref`

Lifecycle values are state-dependent:

- `proposed` and `cancelled` may use `none` or `TBD` for unresolved lifecycle values.
- `todo`, `blocked`, `review`, and `in_progress` require the current `baseline_ref` plus ISO `planned_start`, `planned_finish`, and `forecast_finish`.
- `in_progress` requires ISO `actual_start` and exactly one matching active `RUN-*`.
- production-target `done` requires ISO `actual_finish`, exactly one closed/completed `RUN-*`, and exactly one verified `REL-*`.

An `in_progress` package must point to its only active run with `actual_start` under the current baseline. A production-target `done` package must point to a closed run with `outcome=completed` and `actual_finish`, plus a release that resolves the same RUN/baseline, `verified_by=acceptance_owner`, `status=verified`, ordered `verified_at`, `environment=production`, and a stable evidence locator. Conversely, a verified production REL requires the WP to be `done`.

Production delivery rate is calculated only inside the current approved baseline:

```text
verified production deliveries where delivery_counted=yes
----------------------------------------------------------
all non-cancelled work packages where delivery_counted=yes
```

`review` and `none` targets may still have lifecycle status, but they never enter this production metric.

## Artifact Readiness / 七类交付物就绪度

Every newly authored or currently managed v2 work package has exactly one row for each artifact in the Artifact Readiness Register:
`requirement`, `page`, `api`, `data`, `acceptance`, `risk`, and `handoff`.

Migration exception: an untouched historical WP with `status=done` and `delivery_target=none`
may retain its legacy AC shape and omit these rows only while `change_ref=none`. The board
displays it as missing legacy readiness, and the exception does not create delivery evidence.
Reopening the WP or attaching a change request removes the exemption and requires the managed
AC metadata plus all seven rows before execution.

- `applicability`: `required` or `not_applicable`.
- `readiness`: `not_applicable`, `not_started`, `draft`, `ready`, `verified`,
  `change_pending`, or `superseded`.
- `verified` requires stable evidence/reference IDs. `change_pending` requires a resolving `CR-*`.
- Page/API/data refs resolve to their canonical contract tables; handoff refs resolve to RUN/REL. Verified readiness requires the referenced fact itself to be verified or closed.
- `not_applicable` is an explicit scope decision with a concrete reason, not a missing artifact.
- Artifact readiness describes contract/evidence completeness. It is not WP lifecycle progress and is never used as the production-delivery-rate numerator or denominator.

Allowed status values:

- `proposed`
- `todo`
- `in_progress`
- `blocked`
- `review`
- `done`
- `cancelled`

## v1 生命周期（当前所有仓库都用这一套）

上面的 RUN/REL/基线门禁只对 v2 pack 生效；`00-brief.md` 没有 `wbs_schema | 2` 的 pack
（截至 2026-10 全部 28 个仓库）按下面的 v1 规则走。状态只记事实，谁在什么时候改都是固定的：

| 状态 | 什么时候进入 | 谁改 | 同时要做的事 |
|---|---|---|---|
| `proposed` | 仅用于尚未想清楚、还不能开工的草稿；立包人想清楚后自己改 `todo`，不等负责人批准（2026-12-15 起） | 立包人 | `proposed` 的包不能被代码 PR 引用，CI 会拦 |
| `todo` | 立包完成：任何人立包都直接写 `todo`，不需要负责人批准；包号已占号 `refs/xsos/wp/<包号>` | 立包人 | **先立包再写代码**：立包 PR（只改 `docs/`）先合并，代码 PR 才能引用该包；立包与代码不得在同一个 PR |
| `in_progress` | 开始写代码 | 实现人 | — |
| `blocked` | 被外部条件卡住（等别的仓库、等业务口径、等权限） | 实现人 | 在 `01-requirements.md` 该包一节写清卡在哪、等谁 |
| `review` | 实现完成、测试通过、`06-acceptance.md` 的 `Verification:`（立包时写下的完成标准）全部落地，但还没发布到生产 | 实现人，随实现 PR 一起改 | 证据写法：``- `路径` 测试名``；人工证据 `- 人工：…`，写清没做的部分 |
| `done` | 声明的范围全部完成、基线测试齐全（`check_release_baseline.py` 核对通过），**并随发布合入生产分支** | 发布人，**在发布 PR 里一起改** | 补一条人工证据：发布时间、版本/提交、自检结果；业务与现场验证不阻塞 `done`，但要写进验收证据或风险 |
| `cancelled` | 负责人不同意该包（事后裁决）或 owner 裁决不做 | owner 或按其裁决改 | 在 `01-requirements.md` 该包一节记裁决人、日期、原因；不删行、不复用编号 |

几条容易错的：

- **`done` 的口径是「范围完整 + 已发布生产」**（2026-08-31 起，见 xsos_admin `02-wbs.md` 表头说明，
  它用于统计生产交付率）。只上了测试环境的还是 `review`。
  pack 自己的 `02-wbs.md` 若写了更严的口径，以 pack 为准。
- **范围只交付了一部分（例如 fullstack 包只上了后端）不挂着等，拆包**：已交付部分收窄为原包、随发布标 `done`；
  剩余拆成新包，「来源：」写同一个 BUG/REQ 编号并注明拆自哪个包。
- `done` 由发布时按基线核对决定（见下文「One Work Package, One Thing; Release Against the Baseline」）；`check_status_drift.py` 只把漏改的推到 `review`，不替你判断 `done`。
- **只有立包、没有实现的提交不算进入 `review`**（`docs(...)` 提交不算实现）。
- 范围变了先改包（`scope`/`non_goals`/验收）再改代码；已 `done` 的包有新需求另立新包，不改回旧状态。
- **上过生产的包不再长验收**（2026-11-07）：哪怕状态还是 `review`，只要生产分支已有带它包号的代码提交，新增验收条目就是新需求，另立新包；不要写 `### <包号> xxx（日期）` 增量小节续命（CI 里 `check_shipped_package_growth.py` 与 validator 的增量检查会拦，见下文）。
- 撤回或拆分时保留原包，在需求一节写清去向，不要直接删。

## Adding Work Packages

When adding a work package (rule changed 2026-12-15 by the product owner: register first, then code; registering needs no owner approval; one package does one thing; CI blocks, it does not just warn):

1. Anyone may add a work package directly as `todo`; no owner approval is needed. If the owner disagrees, the owner changes it to `cancelled` and records the reason in `01-requirements.md`.
2. Register before coding. The package must be in `02-wbs.md` on the target branch (status not `proposed`/`cancelled`) and reserved as `refs/xsos/wp/<wp_id>` before any code PR names it. Registration and code must not be in the same PR: open a docs-only registration PR first, merge it, then the code PR. `scripts/check_package_registered.py <base>..HEAD docs/wbs --check-refs` enforces this in CI.
3. `proposed` is only a scratch status for work that is not yet thought through; a `proposed` package cannot be implemented. Change it to `todo` yourself once it is clear.
4. One package does one thing, with at most 8 acceptance items; never squash several acceptance items into one line. Split by function; one package doing front end and back end together (fullstack) is fine.
   One code PR links exactly one package of the repository, and the PR title names that id (`scripts/check_pr_single_package.py`, WP-RULE-016). A code PR is any PR that touches a file outside the exempt paths: `docs/` by default, narrowed per repository by `docs/wbs/package-exempt-paths.txt` (entries must stay under `docs/`; the base-branch copy counts). Docs-only PRs need no id and may register or update several packages. Release PRs (base `main`, head `develop` or `release/*`) skip the one-package check. Urgent fixes have one path only: merge the registration PR, then the fix PR; there is no skip switch and no administrator bypass.
5. Every new work package must include `acceptance_ref`, `depends_on`, and `outputs`.
6. Every new work package must add or reference acceptance criteria in `06-acceptance.md`.
7. Record the reason in `CHANGELOG.md`.
8. In v2, link at least one current `REQ-*@vN`, state `scope` and `non_goals`, classify delivery, and place approved work in the current baseline before execution.
9. In v2, post-baseline additions require an approved `CR-*` and a new approved baseline; proposed work stays outside executable scope.
10. In v2, register all seven artifact rows. Decide page/API/data applicability explicitly; do not infer applicability from the WP type.

Use this default:

```text
Any registered work -> status=todo (register in a docs-only PR first, reserve refs/xsos/wp/<wp_id>)
Not yet clear enough to start -> status=proposed (cannot be named by code commits)
Owner disagrees -> status=cancelled with the reason recorded
```

中文：任何人立包都直接写 `todo`，不需要负责人批准（负责人不同意时改 `cancelled` 并记原因）；必须先立包（只改 `docs/` 的 PR 先合并并占号），代码 PR 才能引用；立包与代码不得在同一个 PR；一个包只做一件事、验收不超过 8 条，不得把多条验收压成一行，按功能拆、前后端一起做不算违规；一个代码 PR 只关联一个本仓库包、PR 标题必须写该包号（`check_pr_single_package.py`）；改了豁免路径（默认 `docs/`，可用 `docs/wbs/package-exempt-paths.txt` 收窄、不能放宽）以外的文件即为代码 PR；纯文档 PR 不要求包号；发布 PR（develop 或 release/* 合到 main）不查一包一事；紧急修复只能先合立包 PR、再合修复 PR，不设跳过开关、不允许管理员绕过；以上由 CI（`check_package_registered.py`、`check_pr_single_package.py` + 颗粒度检查）拦截。

## Bilingual Format

Use Chinese for business clarity and English for machine-readable structure.

Preferred style:

```md
## 项目目标 / Goal

建设 XSOS Portal 前端 V1。

Build XSOS Portal frontend V1.
```

For tables, keep field names in English and values bilingual when useful.

## Creating A New WBS Pack

When asked to create a pack:

1. Read applicable global standards using the `Global Standards` order.
2. Read `references/wbs-pack-schema.md`.
3. Create `docs/wbs/` if it does not exist.
4. Create the required files with concise content.
   - V1: the original 00-08 fact files, `CHANGELOG.md`, and `OWNERS.md`.
   - V2: the v1 files plus `09-baselines.md`, `10-handoff.md`, and `11-change-requests.md`.
5. Use stable IDs:
   - Work package: `WP-FE-001`, `WP-BE-001`, `WP-QA-001`
   - Acceptance: `AC-FE-001`, `AC-BE-001`
   - Risk: `RISK-001`
6. Reference applicable standards in `08-implementation-rules.md`.
7. Run `scripts/validate_wbs_pack.py <pack-dir>`.
8. Fix validation errors before reporting completion.

## Executing A Work Package

When asked to implement a work package:

1. Sync latest `develop` and validate `docs/wbs`.
2. Confirm the selected `wp_id` exists in latest `develop` and is not `done`.
3. Confirm dependencies are done or explicitly waived.
4. Read the referenced acceptance criteria.
5. In v2, confirm the package and its requirement versions belong to the current approved baseline.
6. In v2, create or select the WP's only active `RUN-*`, record `actual_start`, and keep its `baseline_ref` on the current baseline.
7. Create feature work from `develop`, not from stale local branches.
8. Implement the smallest change that satisfies the work package.
9. Run relevant tests, smoke checks, or manual verification.
10. If work crosses the approved boundary, stop with `outcome=change_required`, record `next_action`, and create a proposed `CR-*`; do not implement the extra scope.
11. Keep applicable artifact rows current. Use `change_pending` plus a `CR-*` when the artifact contract must change; use `verified` only with stable refs/evidence.
12. For a production-target completion, record a closed completed run, `actual_finish`, and a verified `REL-*` before setting the work package to `done`.
13. Update relevant fact spec files when implementation changes current truth.
14. Add a concise `CHANGELOG.md` entry.
15. Report changed files, checks run, and any remaining risk.

## Review Checklist

Before final response, check:

- Did the answer follow the requested `wp_id`?
- Did the agent read WBS from latest `develop`, or clearly report the non-git/no-develop exception?
- Did implementation stay inside scope?
- Did non-goals remain untouched?
- For v2, was the work package inside the current approved baseline?
- For v2, did `in_progress` and production `done` satisfy the RUN/REL evidence gates?
- For v2, did any baseline change resolve through an approved `CR-*` and a new baseline?
- For v2, are BL/CR approvers configured, versions contiguous, and the current counted scope complete?
- For v2, does each verified REL resolve the same WP/RUN/BL, acceptance owner, stable evidence locator, and ordered timestamps?
- For v2, are all seven artifact rows present, with explicit applicability and evidence-backed readiness?
- Did applicable global standards get read or reported as missing?
- Did local WBS content respect global rules and accepted cross-module consensus?
- Did accepted behavior changes update the relevant fact spec?
- Did `CHANGELOG.md` record the accepted change?
- Did tests, smoke checks, or manual verification run or get clearly reported as incomplete?
- Did unverified or partially verified work get recorded as risk?

## Resources

- Read `references/wbs-pack-schema.md` when creating or auditing pack structure.
- Read `references/acceptance-rules.md` when writing acceptance criteria.
- Run `scripts/validate_wbs_pack.py <pack-dir>` for deterministic structure checks.
- Run `scripts/check_commit_packages.py <base>..HEAD [--pack docs/wbs]` before pushing, and in CI on every pull request, to check rule 17b (commit names a package; Bug-Fix needs Work-Package; code commits of bug-sourced packages carry all their Bug-Fix ids). It blocks only when `<pack-dir>/commit-check.enabled` exists.
- Run `scripts/check_package_registered.py <base>..HEAD docs/wbs --check-refs` in CI on every pull request: every commit touching files outside `docs/` must name (subject or `Work-Package:` trailer) a package that is already in `02-wbs.md` of `<base>` with status other than `proposed`/`cancelled`, and (with `--check-refs`) already reserved as `refs/xsos/wp/<wp_id>`. Prefixed cross-repo ids (`repo:WP-XX-NNN`) and docs-only commits are skipped. It always blocks (exit 1), with Chinese and English messages. 中文：代码提交点名的包必须已在目标分支立包且已占号，立包与代码不得同 PR。
- Run `scripts/check_pr_single_package.py origin/$PR_BASE..HEAD docs/wbs` in CI on every pull request, passing the PR title, base and head branch only through the environment (`PR_TITLE`, `PR_BASE`, `PR_HEAD`) or the `--pr-title/--base-branch/--head-branch` options, never interpolated into the shell. Across all non-merge commit subjects, `Work-Package:` trailers and the PR title, a code PR must name exactly one repository package and the title must carry it; foreign-only ids fail when the repository has a WBS pack. Docs-only PRs and release PRs (`main` <- `develop` / `release/*`) pass. Missing title, bad range, git errors or an invalid exempt list exit 1. 中文：一个代码 PR 只关联一个本仓库包，PR 标题必须写这个包号。
- Run `scripts/check_module_changelog.py origin/$BASE..HEAD [--pack docs/wbs]` in CI on every pull request (WP-QA-002; rule: delivery-control `rules/wbs-rule.md` Module Changelog, WP-RULE-020). It diffs `<base>...HEAD` (from the merge base). A code file is any changed file not under `docs/`, not `*.md`, and not inside a `fixtures`/`__fixtures__`/`testdata`/`__snapshots__` directory; this definition is fixed in the script. When the PR touches a code file, the root `CHANGELOG.md` must be added or modified (deleting it or only editing a sub-directory `CHANGELOG.md` fails) and its added lines must name at least one package id. It blocks only when `<pack>/module-changelog-check.enabled` exists on the base branch or at HEAD (removing the switch in the PR does not bypass it); otherwise it only prints a hint and exits 0. Bad ranges and git errors exit 1. 中文：改了代码却没改根目录 `CHANGELOG.md`（模块变化日志，大白话写改了什么、带包号）就失败；`docs/wbs/CHANGELOG.md` 是开发流水，不能代替；仓库放 `module-changelog-check.enabled` 才拦截。
- Run `scripts/check_package_task.py <base>..HEAD docs/wbs` in CI on pull requests to the integration branch (not on develop → main release PRs): every package new in this range needs its own requirements section with a traceable source and one owning task. Blocks when `docs/wbs/package-task.enabled` exists on either side, otherwise only warns. 中文：新立的包必须在需求章节写来源和所属任务，老包不查；PR 里删掉开关照样拦。
- `docs/wbs/package-exempt-paths.txt` (optional) is shared by `check_commit_packages.py`, `check_package_registered.py` and `check_pr_single_package.py`: one path per line under `docs/` (`dir/` or a single file, `#` comments); without it the exempt path is `docs/`; any entry outside `docs/` makes all three fail. The copy on the base branch is used, so a PR cannot widen its own exemption.
- Run `scripts/check_shipped_package_growth.py <base>..HEAD --prod <prod-ref> [--pack docs/wbs]` in CI on every pull request into the integration branch: a package already in production must not gain acceptance items. It blocks only when `<pack-dir>/granularity-baseline.txt` exists.
- Run `scripts/render_wbs_board.py <pack-dir> [output.html]` for the read-only board. In v2 it reads the header-driven WP table, the seven-row Artifact Readiness Register, the current approved baseline, and verified production REL evidence as separate layers; v1 keeps the legacy heading-based coverage fallback.

## One Work Package, One Thing; Release Against the Baseline

Decided by 顾昊 on 2026-10-16 after WP-BE-177 reached production while `02-wbs.md` on master still said `todo`.

- **One work package does one thing.** A requirement or BUG that contains several things becomes several packages whose `来源：` lines name the **same** `BUG-`/`REQ-` id. The validator warns (never blocks) when an unfinished package's `title_cn` lists several parts with 「、/和/及/与/以及/；」; oversized acceptance is already covered by the granularity check.
- **A shipped package does not grow** (顾昊 2026-11-07, after Portal WP-FE-266 kept every tool-management change since 11-03 as `### WP-FE-266 xxx（日期）` sections — 26 in `06-acceptance.md` — and stayed `review` forever). Once a package has reached production (the production branch has a commit naming its id that changes files outside `docs/`):
  - adding acceptance items to it is a **new requirement** → open a new package whose `来源：` names the same `BUG-`/`REQ-` id, or says which package it is split from;
  - the same package only takes fixes **inside its existing acceptance**;
  - never keep a package alive with `### <wp_id> …` increment sections in `02-wbs.md` / `06-acceptance.md`. If the scope really changed, edit that package's `02-wbs.md` row (`scope`/`non_goals`) and its own `## AC-…` section instead.
  - **Before writing code for a request, decide first: "a fix within this package's acceptance" or "a new requirement".** The latter gets a package first.
  - 中文：包里已有内容上过生产（生产分支有带该包号、改了 docs 以外文件的提交）之后，再加验收条目就是新需求，必须另立新包（来源写同一个 BUG/REQ，或注明拆自哪个包）；同一包只修本包已有验收范围内的问题；禁止用「### <包号> 增量小节」给包续命，范围变了就改 02-wbs 表格该行 scope/non_goals 与该包 AC 节。AI 接到需求先判断是「本包验收内的修补」还是「新需求」，后者先立包。
- **Gates for it** (all opt-in per repository through one file, `granularity-baseline.txt`; without it they only warn):
  - `validate_wbs_pack.py` counts a package's acceptance items including increment sections: the `###` sections inside its AC section, and any `##`/`###` section whose heading starts with its `wp_id`, its AC id, or its AC id plus a `-suffix` (e.g. `AC-FE-266-V9`). Only the Chinese half counts; a prose-only increment section counts as at least one item. Over `8` → error unless listed.
  - `validate_wbs_pack.py` reports increment sections: a `##`/`###` heading starting with a `wp_id` in `06-acceptance.md`, or in `02-wbs.md` when it carries a date or 增量/续齐/追加/increment/follow-up. Not listed → error. (A single undated `### WP-xxx 执行边界` note in `02-wbs.md` is not an increment.)
  - `check_shipped_package_growth.py <base>..<head> --prod <prod-ref> [--pack docs/wbs]` on every PR: a package whose acceptance item count grows in the range and that already shipped on `<prod-ref>` → error. Skipped when `<base>` is the production branch (release PR). Listed packages get no exemption here.
  - `granularity-baseline.txt` is the one whitelist for oversize **and** existing increment sections: one `WP-xxx  reason` per line, entries only removed, never added (`2026-11-07 开启门禁时存量` for the backlog). Oversize exemptions die when the package is reopened (not `done`/`review`/`cancelled`), except entries whose reason starts with `未完工存量` — packages already unfinished when the gate was switched on; write that mark only in the commit that switches the gate on. Increment exemptions do not die (the sections are history), but such a package still cannot grow after shipping. `--only granularity,increments` runs just these two checks for repositories with their own structure validator.
- **The baseline** of a package is its acceptance items in `06-acceptance.md` plus the tests listed under `Verification:` at the time it was confirmed.
- **At release** (the PR into the production branch), run
  `python3 scripts/check_release_baseline.py origin/<prod>..HEAD [--pack docs/wbs]`.
  It reads `docs/wbs` from the range end (not the working tree), finds this repo's package ids in the subjects of non-merge commits that change files outside `docs/` (subjects starting with `docs` are skipped), and for each package checks that every baseline test file and test function exists in the release.
  - all tests present and status `done` → ok;
  - all tests present but not `done` → set it to `done` in the same release PR;
  - a baseline test missing while marked `done` → error;
  - acceptance with no test and no `人工:`/`Manual:` mark → listed for manual confirmation item by item.
- **Partial delivery is a split, not a status.** Narrow the package to what shipped and mark it `done`; move the rest into a new package whose `来源：` line names the same BUG/REQ id and says which package it was split from.
- The script only checks existence. Whether the tests pass is the repository's own CI test step.
- Per-repository opt-in: `<pack>/release-check.enabled` present at the range end makes errors exit non-zero; otherwise it only reports.

