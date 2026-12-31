# CHANGELOG

## 2026-12-30 — WP-REL-003 发布登记只写 WBS 中心（实现），todo → review

- 来源：内部：产品负责人 2026-12-18 定，双写之后删掉旧逻辑。
- record_release.py 不再请求需求讨论；「上次版本」用仓库钥匙从 WBS 中心读，多应用仓库按应用分开，两个应用交替发布时不再少算。
- 登记失败（没有钥匙、读不到上次、连不上、4xx、5xx）告警、退出 0，--strict 退出 1；读不到上次时不登记。
- 删除双写本机记录、旧地址与旧密钥的读取，以及指向旧接口的 --url 参数。
- 退回到以前登记过的版本时，WBS 中心返回 409、已有记录不改，按登记失败告警。
- 合并即对取 main 的流水线生效；Mac 本机仓库更新后，本机发布脚本才生效。各仓库的发布脚本仍以旧密钥作前置判断，改完之前不能删旧密钥。
- English: The release recorder now reads and writes only the WBS center; the discussion ledger path and dual-write log are gone.

## 2026-12-30 — 核对证据后转 done：WP-QA-003、WP-QA-011

- 来源：内部：产品负责人 2026-12-30 同意，已上线的包逐个核对，证据齐的改成完成。
- 证据写在 06-acceptance.md 各包验收末尾。
- English: Moved verified, released packages from review to done.

## 2026-12-30 — WP-QA-011 打开新包所属任务检查：代码完成，todo → review

- 新增 .github/workflows/package-task.yml 和开关文件 package-task.enabled；只查合到 main 的 PR 里新增的包。
- English: WP-QA-011 turns on the owning-task check for new packages.

## 2026-12-30

- `WP-QA-011` WP-QA-011 立包（todo）：打开新包所属任务检查，老包不受影响。

## 2026-12-30 — WP-QA-003 新立的包必须写所属任务（实现），todo → review

- 立包脚本 spec 加 task，写进需求章节「来源」后面；开工脚本的任务文件加 owningTask，缺了在取号前停。
- 新增 check_package_task.py：只查这次新增的包，要有需求章节、来源和一个所属任务，写在 02-wbs 范围里不算。
- 仓库放了 docs/wbs/package-task.enabled 才拦；各仓库的开关和 CI 另外逐个启用。
- English: New packages must name their source and owning task in the requirements section; opt-in per repository.

## 2026-12-29 — 没做完的包补写所属任务，状态不变

- 来源：内部：产品负责人 2026-12-29 定，包要挂到任务上（xsos-wbs WP-DATA-002，任务清单见 xsos-wbs docs/wbs/tasks.md）。
- WP-QA-003 归 T-0004；WP-REL-003 归 T-0005。
- English: Named the owning task for unfinished packages; no status change.

## 2026-12-29 — WP-QA-003 立包：新立的包必须写所属任务，状态 todo

- 来源：内部：产品负责人 2026-12-29 定「按任务」要做，先把包和任务关联起来。
- 替代已取消的 dsh-delivery WP-INTEG-044；开关等任务清单上生产后逐个仓库启用。
- English: Register WP-QA-003: new packages must name their task.

## 2026-12-25 — WP-REL-007 review → done

- #49 已合并生效；用它把助手 v0.0.42～v0.0.61 漏记的 29 个包按真实上线时间补登进两本生产账本，逐条核对一致。
- English: WP-REL-007 is in effect; 29 missed device agent packages were backfilled and verified.

## 2026-12-25 — WP-REL-007 从不同分支出版本时不再漏记（实现），in_progress → review

- 两个版本各在一条分支上时，算出这次多发的包；回滚仍记 0 个包；没有共同历史时告警。
- English: Diverged releases now record their new packages; rollbacks still record none.

## 2026-12-25 — 立包 WP-REL-007 发布登记：从不同分支出版本时不再漏记

- 上次版本不在这次历史里时，区分回滚和分支分叉；分叉时算出多发的包。
- English: Registered WP-REL-007; diverged releases will no longer be recorded with zero packages.

## 2026-12-25 — WP-REL-006 review → done

- #46 已合并到 main，助手流水线每次发布都取 main 上的脚本，合并即生效。
- 用助手仓库 origin/master 演练：能取到 master 快照（44 个文件）；从发布分支出的版本不推快照，照常登记，包清单靠定时补快照。
- English: WP-REL-006 is merged and in effect; dry run against the device agent repository produces a master snapshot.

## 2026-12-25 — WP-REL-006 推快照支持分目录的包清单和 master 分支（实现），todo → review

- 没有根目录清单、清单在 docs/wbs 子目录的仓库也推快照；远端没有 develop、main 时才认 master；校验按目录分别跑。其他仓库行为不变。
- English: The recorder pushes snapshots for split packs and for repositories whose only mainline is master.

## 2026-12-25 — WP-REL-006 立包：推快照支持分目录的包清单和 master 分支，状态 todo

- 来源：内部：产品负责人 2026-12-25 同意（「把自动登记做好」）。占号 refs/xsos/wp/WP-REL-006。
- English: Opened WP-REL-006 so the recorder can push snapshots for split packs on master-only repositories.

## 2026-12-23 — 状态校准：6 个包改为 done

- 来源：内部：产品负责人 2026-12-23 同意按真实上线情况改准状态；只改状态，不补发布登记，不代表验收条件逐条通过。
- WP-QA-002 模块变化日志检查（改了代码必须改根目录 CHANGELOG.md）：review → done。合入 main 后即生效，没有对应线上服务。
- WP-OPS-001 xsos-ai-skills 工作包打底：review → done。合入 main 后即生效，没有对应线上服务。
- WP-REL-001 发布登记脚本改规则并双写：review → done。合入 main 后即生效，没有对应线上服务。
- WP-REL-002 发布登记双写 WBS 中心：review → done。合入 main 后即生效，没有对应线上服务。
- WP-REL-004 发布登记双写目标缺省改 WBS 中心生产：review → done。合入 main 后即生效，没有对应线上服务。2026-12-23 10:10 已切到生产账本。
- WP-REL-005 发布登记写 WBS 中心前先推本次提交的 docs/wbs 快照：review → done。合入 main 后即生效，没有对应线上服务。
- English: Status-only calibration.

## 2026-12-21 — WP-REL-004 实现：双写目标缺省改 WBS 中心生产（review）

- record_release.py 的 DEFAULT_WBS_URL 改为 https://platform.szsyforging.com/api/v1/discussion/wbs-center，XSOS_WBS_URL 仍可覆盖；脚本说明与 SKILL.md 同步。测试 DefaultWbsUrlTest（只看拼出的地址，不联网）。
- 合并即切换：须在各仓库生产钥匙放好后、于切换窗口合并。

## 2026-12-21 — WP-REL-004 立包（todo）

- 来源：内部：产品负责人 2026-12-21 弹框定。登记脚本双写 WBS 中心的缺省地址由测试站改为生产（xsos-wbs WP-OPS-004 第二部分的前置），XSOS_WBS_URL 仍可覆盖；合并即切换，须在各仓库生产钥匙放好之后于切换窗口合并。只改 docs/wbs。

## 2026-12-22 — WP-QA-002 实现：模块变化日志检查（review）

- 新增 xsos-wbs-pack/scripts/check_module_changelog.py：按合并基点到 HEAD 取 PR 改动；docs/ 之外、非 .md、不在 fixtures、__fixtures__、testdata、__snapshots__ 目录里的文件算代码；有代码文件时根目录 CHANGELOG.md 必须新增或修改（删除、只改子目录 CHANGELOG.md 都不算），且新增行里至少一个包号，否则失败并给中文提示；开关 module-changelog-check.enabled 在目标分支或 HEAD 任一处有即拦截，都没有只提示、退出码 0；范围不对、git 出错退出 1。
- 测试 test_check_module_changelog.py 7 条全过；反证四项：去掉缺日志判定、去掉包号判定、开关只看 HEAD、改成两点 diff，对应测试变红。SKILL.md 资源一节加用法。不改任何仓库的 CI 与开关，各仓库启用另立包。

## 2026-12-22 — WP-QA-002 立包：模块变化日志检查（todo）

- 来源：内部：产品负责人 2026-12-22 弹框定「每个功能变化都记进所属模块的变化日志」，规则文本见 xsos-delivery-control WP-RULE-020。新增 check_module_changelog.py：PR 改了代码文件却没改根目录 CHANGELOG.md 就失败；开关 module-changelog-check.enabled 逐仓库启用。
- 取号：本仓库 02-wbs、各远端分支、开着的 PR 与 refs/xsos/wp 中 QA 只用到 001，取 WP-QA-002，已推 refs/xsos/wp/WP-QA-002 占号。本次只立包，不写代码。

## 2026-12-21 — WP-REL-005 实现：写 WBS 中心发布前先推本次提交的 docs/wbs 快照（review）

- record_release.py：需求讨论写完后，先用同一把钥匙推 POST /ledger/snapshots，再写 POST /ledger/releases。提交是 origin/develop 或 origin/main 的头时推它；在分支上但落后时推分支头；不在这两个分支上跳过并提示。files 取该提交 docs/wbs 下全部 .md（与宿主机快照补齐一致），validation 为 validate_wbs_pack.py 实际结果，不带 app。推快照任何失败只告警，照样写发布、不改退出码；200 existing 算成功。结果进标准输出 wbsSnapshot、本机记录与步骤摘要。
- 测试 SnapshotFirstTest 11 条（假服务器照真实规则：包号不在任何快照里 422）；反证两项：去掉先推快照，test_new_package_registered_right_away 等变红；非 develop/main 提交仍推，test_snapshot_skipped_off_develop_main 变红。SKILL.md 发布登记一节同步。不推任何真实快照、不登记任何真实发布。

## 2026-12-21 — WP-REL-005 立包：发布登记写 WBS 中心前先推本次提交的 docs/wbs 快照（todo）

- 来源：内部：产品负责人 2026-12-21 弹框定。xsos-admin 测试站发布 e961e82 写 WBS 中心 422（WP-QA-010 还没进快照），快照靠宿主机补齐最多晚 15 分钟。
- 取号：本仓库 02-wbs、各远端分支、开着的 PR（#38/#39 为 WP-REL-004）与 refs/xsos/wp 中 REL 已用到 004，取 WP-REL-005，已推 refs/xsos/wp/WP-REL-005 占号。本次只立包，不写代码。

## 2026-12-21 — WP-QA-001 转 done

- 实现 #35 已合入 main（8e3daff2），各仓库 CI 取 main 的 check_commit_packages.py，规则 3 当即生效。门户 WP-QA-171（#499）、xsos-admin WP-QA-010（#887）已打开 commit-check.enabled，连同原已开启的 xsos-apps、xsos-wbs、本仓库，来源是 BUG 的包，代码提交缺 Bug-Fix 尾注即被拦。纯 CI 规则类包，合入 main 即 done。

## 2026-12-21 — WP-REL-001 范围按实现确认（review）

- 来源：内部：2026-12-21 产品负责人确认：应用名只写 WBS 中心，需求讨论旧台账不带（旧台账要退役，不为它改接口）。
- 01/02/06 中「两边都带 app」改为「WBS 中心带 app；需求讨论接口不收 app，旧台账不带，每日比对按快照归应用」；写明「流水线」认定范围：GITHUB_ACTIONS=true、XSOS_RELEASE_PIPELINE=1、父进程是门户 scripts/record_release.sh 或玄枢 scripts/record-release.sh；写明已知局限：需求讨论不分应用，带 --app 时「上次」取最近一条不同版本的登记，两个应用交替发布时中间只发了另一个应用的那段会少算（只少不多），WP-REL-003 改从 WBS 中心按应用读上次后消除。
- 只改 docs/wbs，没有代码。

## 2026-12-21 — WP-REL-001 实现：发布登记脚本改计入规则（review）

- record_release.py：带包号的提交要改了 docs/wbs 以外的文件才算上线，纯立包、改状态提交不算；多应用仓库（仓库名表 multiApp，现为 xsos-apps）必须带 --app，只算 apps/<应用>/ 下的改动，WBS 中心请求体带 app，不带 --app 退出 1、两边都不写；--deployed-at 带时区换 UTC，手动登记必填，流水线（GitHub Actions、XSOS_RELEASE_PIPELINE=1、门户与玄枢发布脚本）不传取运行时刻并提示，晚于当前 5 分钟以上退出 1；第一次登记只记版本；仓库名经仓库名表换成 GitHub 名、查不到按 git 远端、仍得不到退出 1，两边都用标准名。
- 需求讨论接口不收 app 字段（未知字段 400，本包不改需求讨论接口），应用名写 WBS 中心、标准输出与本机记录，需求讨论请求体不变。
- 测试按 AC-REL-001 测试名新增，含 2026-12-17 三条回归；反证三项（去掉排除纯 docs/wbs、去掉按应用过滤、首登全算）对应测试变红。SKILL.md 发布登记一节同步。不登记任何真实发布。

## 2026-12-21 — WP-QA-001 立包：修 BUG 的包，代码提交必须带 Bug-Fix 尾注（todo）

- 来源：内部：产品负责人 2026-12-21 定。门户 WP-FE-388（BUG-504831A9907E）与 WP-FE-389（BUG-FCC1FFA0F90E）的提交都没有 Bug-Fix 尾注，CI 未拦，反馈没有关联修复包。
- 取号：本仓库 02-wbs、各远端分支、开着的 PR 与 refs/xsos/wp 中没有 QA 前缀，取 WP-QA-001，已推 refs/xsos/wp/WP-QA-001 占号。本次只立包，不写代码。

## 2026-12-21 — WP-REL-001 改范围：双写写 WBS 中心同样带 app（todo）

- 来源：内部：产品负责人 2026-12-21 定。WBS 中心测试站每日双写比对（xsos-wbs WP-FS-004、WP-OPS-003）发现：record_release.py 写 WBS 中心不带 app，多应用仓库 xsos-apps 必然 400。
- 范围②补「需求讨论与 WBS 中心两边都带 app」「多应用仓库不带 --app 退出 1」；不做项「不做双写」改为「不改双写的失败处理、钥匙读取与本机双写记录（WP-REL-002）」；AC-REL-001 加 3 个测试名。
- 只改 docs/wbs，没有代码。

## 2026-12-18 — WP-REL-002 实现：发布登记双写 WBS 中心（review）

- record_release.py：写完需求讨论后同一份登记写 WBS 中心 POST /ledger/releases（仓库标准名、deployed_at_ms）；WBS 中心任何失败只告警、不挡旧台账、不改退出码；钥匙从 XSOS_WBS_KEY 或本机 600 文件读；同一版本重跑沿用已登记内容；每次一行本机记录（dual-write.jsonl）与 Actions 步骤摘要。
- 测试 15 条（假服务器，不联网）；SKILL.md 发布登记一节同步。WBS 中心测试站只读健康检查 200，未登记任何发布。

## 2026-12-18 — 状态校准：1 个包按代码与发布证据改状态

- 来源：内部：产品负责人 2026-12-18 定，按 WBS 包进度核对（02-wbs 状态对照默认分支提交、PR 与 WBS 中心账本真实发布，排除首次登记底子）校准状态；只改状态格。
- 改 done 0 个、改 review 1 个；每条证据如下。
- WP-OPS-001 xsos-ai-skills 工作包打底：todo → review。状态未开工但代码已合并：提交 c9598a3；已合 PR #29（12-17）

## 2026-12-18 — WP-REL-002、WP-REL-003 立包（todo）

- 来源：内部：产品负责人 2026-12-18 定：发布登记先双写，后面一定要删旧逻辑；真实发布两边对上约十次、连续无差异即可切读取方。
- WP-REL-002：登记脚本在写需求讨论之后同一份登记写 WBS 中心；WBS 中心失败只告警、不挡旧台账、不改退出码；钥匙从环境变量或本机 600 文件读；留本机记录供比对。
- WP-REL-003：双写达标、WBS 中心上生产、读取方切换后，脚本只写 WBS 中心，删除写需求讨论的旧逻辑。
- WP-REL-001 的双写一项（⑥）移到 WP-REL-002，其余不变。只改 docs/wbs。

## 2026-12-17 — WP-REL-001 立包（todo）

- 来源：原立于 xsos-delivery-control PR #50（原包号 WP-RULE-018），2026-12-17 迁至本仓库。
- 登记发布登记脚本改规则并双写：只算真改动的包、多应用按应用、真实上线时间、第一次只记版本、仓库名统一、同时写需求讨论与 WBS 中心。依赖 xsos-wbs WP-FS-003 的写接口。
- 只改 docs/wbs，不写代码、不部署。各仓库流水线调用、历史迁移、读取方切换各另立包。

## 2026-12-17 — WP-OPS-001 立包（todo）

- 来源：内部：产品负责人 2026-12-17 决定：xsos-ai-skills 记自己的工作包。
- 本仓库建立自己的 docs/wbs，并在 CI 接入五项包检查。2026-12-17 之前的改动（WP-RULE-015、WP-RULE-016 等）仍记在 xsos-delivery-control，不搬迁。
- 只改 docs/wbs 与 CI 配置，不写技能或脚本业务代码。
