---
name: xsos-package-plan
description: Turn a development conversation into a package plan (one-sentence requirement plus tasks split by repository × frontend/backend, each with an owner and a baseline whose acceptance items name their tests), check it for missing fields, submit it through the XSOS MCP server (submit_plan), list my tasks (my_tasks), start work on a submitted task (reserve a global package number, isolated worktree, copy the baseline into a WBS package, draft PR), report package progress (update_progress / get_progress), and record which packages a deploy shipped. Use when the user says "立包 / 把这次聊的整理成方案 / 提交方案 / 我的任务 / 开工 / 落包 / 更新进度 / 把某个包改成… / 发布登记", or when Xuanshu calls draft_package_plan. Do not use it to approve baselines, write implementation code, merge, or deploy.
---

# XSOS 立包（会话立包 · 开工落包 · 发布登记）

一套规则、三个脚本，所有 AI（玄枢小源、Claude Code、Codex）都用这一份，不各写一套。
玄枢只做界面（方案卡片、看板按钮），规则和机械动作都在这里。

| 做什么 | 用什么 |
|---|---|
| 把这次会话聊清楚的问题整理成方案 | 本文「出方案」一节 + `references/plan-format.md` |
| 检查方案缺什么 | `scripts/plan_check.py` |
| 提交方案（拿 REQ 编号，任务进看板） | XSOS MCP 工具 `submit_plan`（玄枢里是方案卡片的「提交」） |
| 看分给我的任务 | XSOS MCP 工具 `my_tasks` |
| 更新 / 查看包进度 | XSOS MCP 工具 `update_progress` / `get_progress` |
| 负责人开工：取号、建分支、写包、草稿 PR | `scripts/start_package.py` |
| 发布后登记发出去了哪些包 | `scripts/record_release.py` |
| 称呼仓库 | `scripts/repo_names.py`（仓库中文名表 `references/repo-names.json`） |

## 边界（先读）

- **只起草，不替人拍板。** 方案由发起人在卡片上改完点「提交」才生效；开工由负责人点「开工」并确认预演才执行。不要声称已提交、已开工。
- **依据只用这次会话里有的**：对话、截图、查询结果、代码位置、同事回复。没有出处的不写；拿不准的写进 `questions`，不要自己定。
- **不改基线、不写业务代码、不合并、不发布。** 开工落包照抄已提交的基线；要改基线由发起人改方案重新提交。
- 来源必须是可反查的编号：`REQ-` / `BUG-` 加 12 位十六进制。不知道就问人，不许编。

## 出方案

1. 一句话需求（`title`）、问题（`problem`）、依据（`evidence`，每条写出处）。
2. **按「项目 × 前端/后端」拆任务**，一个任务只做一件事；同一仓库前后端是两个任务。
3. 每个任务写：
   - `project`：仓库名（称呼时用中文名，`repo_names.py xsos_admin` → 「业务后端 · xsos_admin」）
   - `layer`：`frontend` 或 `backend`
   - `title`、`why`（为什么改这个项目：引用代码位置或讨论原话）
   - `owner` + `ownerReason`：只从同公司开发人员里选（看最近谁改这段代码、谁在会话里回答过），没把握就留空
   - 基线：`scenario`（从用户场景写）、`items`（验收条目，**每条配一个测试名**）、`nonGoals`（不做什么）
4. 跑 `plan_check.py` 看缺什么；缺的在卡片上标红，填完才能提交。

方案 JSON 的完整格式见 [references/plan-format.md](references/plan-format.md)。

## 在 Codex / Claude Code 里用（XSOS 插件）

装了 XSOS 插件的同事，这几件事通过插件自带的 `xsos` MCP 服务以**本人身份**完成，不需要玄枢：

1. **先确认身份**：调 `whoami`。报「请先登录 XSOS / 登录已失效」或看不到 `xsos` 的工具时，**不要自己想办法绕过**，告诉用户登录：
   - Codex 桌面版：插件 → XSOS → 连接（弹出浏览器登录 XSOS）；Codex 命令行：`codex mcp login xsos`
   - Claude Code：输入 `/mcp`，选 xsos → Authenticate
   `developer` 为 false 时立包、报进度都会被拒，直接告诉用户需要开通开发平台。
2. **提交方案**：按上面「出方案」整理好，先跑 `plan_check.py` 补齐缺项，**把方案给用户看、用户说提交再调 `submit_plan`**（提交即生效，不能替人拍板）。负责人不知道 ID 时填 `ownerName`（必须是本公司开发人员）。返回的 REQ 编号告诉用户。
3. **我的任务**：`my_tasks`（默认分给我的；`as=creator` 看我发起的）。
4. **开工落包**：仍在本机跑下面的 `start_package.py`（要在用户电脑上建分支、写包、开草稿 PR，MCP 做不了）；任务文件的 `source` 用提交返回的 REQ 编号。
5. **更新进度**：要仓库名（GitHub 仓库名，如 xsos-admin）、包号、状态（todo 待开始 / in_progress 进行中 / review 待验收 / done 已完成 / blocked 阻塞）和一句说明，缺哪个就问，**不要编**；调 `update_progress`，再 `get_progress` 给用户看。进度只记「谁在什么时候说了什么」，不改仓库 02-wbs；包真的做完仍按上生产时的基线比对判 done。

## 开工落包

负责人在任务看板点「开工」后，玄枢调用；不走玄枢时也可以直接跑：

```bash
python3 scripts/start_package.py --repo-dir ~/work/gitee/xsos_admin --task task.json --dry-run   # 先预演
python3 scripts/start_package.py --repo-dir ~/work/gitee/xsos_admin --task task.json             # 确认后执行
```

- 取号查五处：集成分支 WBS、远端分支名、远端预留标记 `refs/xsos/wp/*`、PR 标题、本机已有的包；任何一处查不到就停。
- 往远端推预留标记 `refs/xsos/wp/<包号>` 当全局锁，只有第一个推得上去；被占就顺延。推送前再核对一次锁还是自己的，被抢就换号重写（最多 3 次）。
- 在独立工作树（默认 `~/.xsos/worktrees/<仓库>-<包号>`）建分支 `feat/<包号>-<简称>`，**主工作目录不动**。
- 任务文件的 `owningTask` 写这个包归哪个任务（`T-0001`，和方案里的 `task` 不是一回事）；仓库有 `docs/wbs/package-task.enabled` 时必填，缺了在取号之前就停。
- 写包调用 `xsos-wbs-author/scripts/add_work_package.py`，体检不过整体回滚；来源行写「REQ-… 任务 n」，看板靠它把任务和包对上。
- 提交、推送、开**草稿 PR** 占号；代码写完再转正式 PR。
- 每步输出一行 JSON；失败停在那一步，**再跑一次从断处继续**，不会重复建包（状态在 `~/.xsos/package-start/`）。
- 玄枢那类每个 PR 要带交付说明的仓库，自动补一份 `docs/wbs/changes/<包号>-package.json`。

## 发布登记

每次发到测试或生产的**最后一步**调用（CI 和手动发布脚本都一样）：

```bash
XSOS_RELEASE_KEY=*** python3 scripts/record_release.py --repo-dir . --env test --version "$GITHUB_SHA"
# 手动补登必须给真实切换完成时间；多应用仓库（xsos-apps）必须给 --app
python3 scripts/record_release.py --repo-dir ~/work/gitee/xsos-apps --app deviation-request --env production \
  --version <sha> --deployed-at 2026-12-17T10:30:00+08:00
```

- 按提交里的 `Work-Package: WP-…` 尾注、`feat(WP-…)` / `release(WP-…,WP-…)` 标题，以及 `Merge pull request #N from owner/feature/WP-…` 合并标题里分支名带的包号（`release/WP-BE-348-349-…` 这种压缩写法算 348 和 349），算出这次比上次多发出去的包，登记到需求讨论 `POST /releases`。正文里顺手提到的包号不算；分支名不带 `WP-` 前缀的（如 `release/1120-label-337-338`）也不猜。
- **计入规则（WP-REL-001）**：区间里带包号的提交还要改了 `docs/wbs/` 以外的文件，这个包才算这次上线；只改 docs/wbs 的立包、改状态、补证据提交不算（纯文档包改 `docs/` 其他目录照算）。合并提交按它对第一个父提交的改动算。
- **多应用仓库**（仓库名表 `references/repo-names.json` 里标 `multiApp`，现为 xsos-apps）必须带 `--app <应用名>`，只算改了 `apps/<应用名>/` 下文件的提交；`tools/`、`.github/` 等公共目录本包不登记。不带 `--app`、`apps/<应用名>/` 不存在、单应用仓库带了 `--app`，都退出 1，需求讨论与 WBS 中心都不写。应用名写进 WBS 中心请求体（`app`）、标准输出与本机记录；需求讨论接口不收 `app` 字段，请求体不变。
  - 需求讨论不分应用：「上次」取该仓库该环境最近一条不同版本的登记（可能是别的应用的），两个应用交替发布时，中间只发了另一个应用的那段提交会漏算；WP-REL-003 改从 WBS 中心按应用读上次后消除。
- **上线时间 `--deployed-at`**：ISO 8601 带时区（`+08:00` 或 `Z`），换成 UTC 写两边。手动登记必填，不传退出 1；流水线不传就取运行时刻并提示一行——流水线指 GitHub Actions（`GITHUB_ACTIONS=true`）、`XSOS_RELEASE_PIPELINE=1`，以及门户 `scripts/record_release.sh`、玄枢 `scripts/record-release.sh` 这两个发布脚本调用。晚于当前 5 分钟以上退出 1。`--dry-run` 不传按运行时刻预演。
- **推快照的清单位置与分支**：先认 `docs/wbs/02-wbs.md`，没有才认 `docs/wbs/<目录>/02-wbs.md`（一层）；分支认 origin/develop、origin/main，两个都没有才认 origin/master。发布提交不在这些分支上（从发布分支出版本）时不推，靠宿主机每 10 分钟补快照。
- **第一次登记只记版本**（需求讨论里该仓库该环境没有上次）：包清单为空，不再按 02-wbs 全部算。退回到旧版本（回滚）也只登记版本。上次和这次的版本在两条分支上时（从发布分支出版本），记这次多出来的包，上次那条分支已发过的不重复记；两个版本没有共同历史、或本机没有上次的提交，只登记版本并告警。
- **仓库名统一为 GitHub 仓库名**：`--repo` 先查仓库名表（`xsos_admin` → `xsos-admin`、本机目录名 → 标准名），表里没有就按 git 远端 origin 的 GitHub 仓库名，仍得不到退出 1。两边（含查上次登记）都用标准名。
- 退出码：0 发布照常；1 参数不对（上面几条，两边都没写，不论 `--strict`）或加了 `--strict` 且需求讨论登记失败；2 参数格式错。
- 三条回归（2026-12-17 补登台账时暴露）：注册中心 54ecb59 区间里只有 BE-063 改了代码，只登 BE-063；xsos-apps 只发偏差单、首登算出 225 包，现在只记版本且按应用算；立包提交被算成上线，现在不算。测试见 `tests/test_record_release.py` 的 `CountingRulesTest`。
- **登记失败只告警，不让发布失败**；只说明「发到哪了」，不改 02-wbs status、不判 done（done 仍按上生产时的基线比对）。
- **双写 WBS 中心（WP-REL-002，迁移期）**：需求讨论写完后，同一份登记（版本、包清单、上线时间）再写 WBS 中心 `POST /ledger/releases`，仓库名用 GitHub 标准名（WP-REL-001 起需求讨论也用标准名）。
  - 地址 `XSOS_WBS_URL`，缺省是 WBS 中心生产 `https://platform.szsyforging.com/api/v1/discussion/wbs-center`（WP-REL-004；要写测试站时设为 `https://platform-test.szsyforging.com/api/v1/discussion/wbs-center`）。钥匙每个仓库一把：先读 `XSOS_WBS_KEY`（CI 用仓库机密），没有再读本机 `~/.xsos/wbs-center/<仓库标准名>.key`（必须 600，`XSOS_WBS_KEY_FILE` 可改路径）；都没有就只写需求讨论，提示一行。
  - WBS 中心任何失败（连不上、401、422 未立包、409 等）都以 `::warning::WBS 中心双写失败（不影响发布与需求讨论登记）` 告警，**不挡需求讨论、不改退出码**；`--strict` 只管需求讨论。空包清单（回滚）WBS 中心暂不收，只提示。
  - 同一版本重跑时沿用需求讨论已登记的包清单与上线时间，WBS 中心幂等重放。
  - 每次结果追加一行到 `~/.xsos/wbs-center/dual-write.jsonl`（`XSOS_DUAL_WRITE_LOG`，600，不含钥匙）；GitHub Actions 里另写进步骤摘要。两边每天由 WBS 中心比对（xsos-wbs WP-FS-004）。
  - 多应用仓库的请求体带 `app`，单应用仓库不带。
- **先推快照再写发布（WP-REL-005）**：写 WBS 中心发布之前，用同一把钥匙把本次发布提交的 docs/wbs 推成快照 `POST /ledger/snapshots`，刚立的包马上发布也不会被 422「还没在快照里立包」（以前要等宿主机补齐，最多晚 15 分钟）。
  - 只在提交位于本机 `origin/develop` 或 `origin/main` 上时推（WBS 中心只收这两个分支，develop 优先）；不在时跳过并提示一行，照常写发布。只看本机远端跟踪分支，不 fetch。
  - 提交在分支上但不是分支头（回退、发布期间又合了提交）时，推分支头的快照，不把 WBS 中心「最近快照」倒回旧提交。
  - files 为该提交 docs/wbs 下全部 `.md`（含子目录），与宿主机快照补齐同一取法，同一提交两边互为幂等；`validation` 如实写 `xsos-wbs-pack/scripts/validate_wbs_pack.py` 对该提交整仓文件的结果（passed / failed），校验器跑不起来就不带；不带 `app`（xsos-apps 快照整仓）。
  - 201 新快照、200 已有都算成功；任何失败以 `::warning::WBS 中心推快照失败（不影响发布与需求讨论登记）` 告警，照样写发布，不改退出码。结果写进标准输出 JSON 的 `wbsSnapshot`、本机记录与 Actions 步骤摘要；`--dry-run` 不推，只打印将推的分支、提交与文件数。
