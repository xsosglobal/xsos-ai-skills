# Requirements

## WP-QA-001 修 BUG 的包，代码提交必须带 Bug-Fix 尾注（CI 拦截）

- 来源：内部：产品负责人 2026-12-21 定。门户 WP-FE-388 的来源写了 BUG-504831A9907E，WP-FE-389 实际来自 BUG-FCC1FFA0F90E，但两个包的提交都没有 Bug-Fix 尾注，CI 全绿合入，两条反馈都没有关联修复包。
- 提出人：产品负责人
- 问题：check_commit_packages.py 只校验「写了 Bug-Fix 尾注时格式对不对」，不校验「来源是 BUG 的包，代码提交有没有写尾注」。规则（delivery-control WP-DOC-003「Bug-Fix 列全」）只靠自觉，没人守。
- 范围：给检查脚本加规则 3——代码提交点名的本仓库包，若来源里有 BUG 编号，提交必须带 Bug-Fix 尾注并列全这些编号，同时带 Work-Package 尾注。来源先读 01-requirements.md 该包小节的「来源：」行，没有小节再读 02-wbs.md 该行。
- 生效：各仓库 CI 取本仓库 main 的脚本，合入 main 即对开了 commit-check.enabled 的仓库生效；只检查 PR 范围内的新提交。

## WP-OPS-001 xsos-ai-skills 工作包打底

- 来源：内部：产品负责人 2026-12-17 决定：xsos-ai-skills 记自己的工作包。
- 提出人：产品负责人
- 范围：建立本仓库 docs/wbs（简介、需求、工作包表、验收、变更记录、负责人）；在 CI 中加入与其他仓库一致的五项包检查（工作包文件校验、撞号、提交包号、已立项、一包一事）；脚本使用仓库内相对路径，不再从别处获取规则源。
- 影响：此后改动代码、脚本、技能的 PR 必须点名本仓库已立项的包；只改 docs/wbs 的 PR 不受限。
- 待确认事项：无。

## WP-REL-001 发布登记脚本改规则并双写

- 来源：内部：原立于 xsos-delivery-control PR #50（原包号 WP-RULE-018），2026-12-17 迁至本仓库；产品负责人 2026-12-17 拍板。缘起：2026-12-17 补登发布台账时暴露三个算法问题，见下。
- 提出人：产品负责人
- 范围：只改登记脚本 record_release.py（本仓库）及其测试与 SKILL.md 说明。2026-12-18 起双写从本包移出，由 WP-REL-002 单独做；本包只管计入规则、多应用、上线时间、首次登记与仓库名。
- 迁移位置：双写见 WP-REL-002；读取方切换的条件改为「真实发布两边对上约十次、连续无差异」（产品负责人 2026-12-18 定），不再定死一周。
- 影响：脚本是所有仓库发布流水线的最后一步，改动对所有已接入登记的仓库生效；脚本的调用方式保持兼容（新增参数都有缺省行为），登记失败仍只告警、不让发布失败。
- 应用名（2026-12-21 产品负责人确认）：WBS 中心带 app；需求讨论接口不收 app，旧台账不带，每日比对按快照归应用（旧台账要退役，不为它改接口）。
- 上线时间：「流水线」认定范围：GITHUB_ACTIONS=true、XSOS_RELEASE_PIPELINE=1、父进程是门户 scripts/record_release.sh 或玄枢 scripts/record-release.sh，这三种不传 --deployed-at 取运行时刻并提示；其余（人手动运行）必填。
- 已知局限：需求讨论不分应用，带 --app 时「上次」取最近一条不同版本的登记，两个应用交替发布时中间只发了另一个应用的那段会少算（只少不多），WP-REL-003 改从 WBS 中心按应用读上次后消除。
- 待确认事项：①WBS 中心地址与钥匙的新环境变量名（建议 XSOS_WBS_URL、XSOS_WBS_KEY，每个仓库一把钥匙）；②流水线没传 --deployed-at 时的缺省（建议取脚本运行时刻并打印提示，手动运行则必填）；③多应用仓库公共目录（tools/、.github/）的改动本包不登记，是否单独登「平台」另议。

## WP-REL-002 发布登记双写 WBS 中心

- 来源：内部：产品负责人 2026-12-18 定：发布登记先双写（需求讨论旧台账 + WBS 中心新账本），后面一定要把旧逻辑删掉；双写不定死一周，真实发布两边对上约十次、连续无差异即可切读取方。
- 提出人：产品负责人
- 缘起：WBS 中心账本已上测试站（xsos-wbs WP-OPS-001），历史台账已导入（xsos-wbs WP-OPS-002，排除 baseline 后 0 不一致）。之后的新发布只有登记脚本写需求讨论，WBS 中心没有新数据。WBS 中心还没上生产，双写先只写测试站账本。
- 范围：
  - 写入顺序：先按现有逻辑写需求讨论（不改它的成功、失败、退出码），再把同一份登记写 WBS 中心 POST /ledger/releases：repo、environment、version、packages、deployed_at_ms（与写需求讨论的 deployedAt 同一时刻）。需求讨论失败时 WBS 中心照写，方便比对发现。
  - 配置：地址 XSOS_WBS_URL，缺省为测试站 https://platform-test.szsyforging.com/api/v1/discussion/wbs-center；钥匙按仓库发，先读环境变量 XSOS_WBS_KEY（CI 用仓库机密），没有再读本机文件 ~/.xsos/wbs-center/<仓库标准名>.key（门户、玄枢和手动登记在 Mac 上用；文件权限必须是 600，宽了不读并提示；XSOS_WBS_KEY_FILE 可改路径）；都没有时只写需求讨论，提示一行「WBS 中心没配钥匙，本次只写需求讨论」。
  - 失败处理：连不上、超时（10 秒）、401/403、400（仓库名、应用、格式）、409（同一版本内容不同）、422（包没在快照里立包，列出 unknown_packages）、5xx，一律以 `::warning::WBS 中心双写失败（不影响发布与需求讨论登记）` 开头写到标准错误，附状态码与服务返回的原因；不自动重试（幂等，可整条重跑）。空包清单（回滚、首次只记版本）WBS 中心目前不收（400），照发不跳过，提示「WBS 中心暂不收空包清单」，等 xsos-wbs WP-FS-005 后自然变成功。
  - 退出码：0＝发布照常（含 WBS 中心任何失败、需求讨论失败但没加 --strict）；1＝加了 --strict 且需求讨论登记失败；2＝参数错。WBS 中心的结果不改变退出码。
  - 幂等：需求讨论最近一条就是本版本（同一版本重跑）时，WBS 中心沿用那一条的包清单与上线时间，服务端按仓库+应用+环境+版本重放 200；返回 existing:true 算成功。
  - 仓库名：写 WBS 中心时经 references/repo-names.json 别名表换成 GitHub 标准名（xsos_admin→xsos-admin）；表里没有的原样发，服务端 400 带 canonical 时提示改哪个名字。需求讨论仍写原名（统一改名归 WP-REL-001）。多应用仓库 xsos-apps 要带应用名，本包不加 --app（WP-REL-001），没带时服务端 400 带 apps，按失败记录。
  - 记录：每次运行追加一行 JSON 到 XSOS_DUAL_WRITE_LOG（缺省 ~/.xsos/wbs-center/dual-write.jsonl，文件 600）：运行时刻、仓库、标准名、环境、版本、包数、两边结果（ok / existing / skipped / failed，状态码与原因摘要），不含钥匙；GITHUB_STEP_SUMMARY 存在时另写一行。标准输出的 JSON 加 wbsCenter 字段。
  - --dry-run：两边都不发写请求，打印 WBS 中心将收到的请求体。
- 调用方不用改：门户 scripts/record_release.sh、玄枢 scripts/record-release.sh 都调用 Mac 本机 ~/work/gitee/xsos-ai-skills 的脚本，本包合并后更新本机仓库、放好钥匙文件即开始双写；手动登记（注册中心、xsos-apps 等）同理。xsos-admin 的 GitHub Actions 要把 XSOS_WBS_KEY 机密传进登记步骤，另包（xsos-admin WP-OPS-005）。
- 待确认事项：无（钥匙由产品负责人本人在服务器签发）。

## WP-REL-003 发布登记只写 WBS 中心（删除写需求讨论的旧逻辑）

- 来源：内部：产品负责人 2026-12-18 定：双写之后一定要把旧逻辑删掉。
- 提出人：产品负责人
- 前置：WP-REL-002 双写达标（真实发布两边对上约十次、连续无差异，见 xsos-wbs WP-FS-004 每日比对）；WBS 中心已上生产（xsos-wbs WP-OPS-004）；WBS 中心提供钥匙查本仓库最近一次发布（xsos-wbs WP-FS-006）；玄枢等读取方已改读 WBS 中心（另包）。
- 范围：删除脚本里写需求讨论与读需求讨论「上次版本」的代码；上次版本改从 WBS 中心读；不再读 XSOS_RELEASE_KEY、XSOS_DISCUSSION_URL；缺省地址改为 WBS 中心生产；WBS 中心失败的处理改为原需求讨论的规则（告警、退出 0，--strict 退出 1）；删除双写本机记录；SKILL.md 同步。
- 顺序：本包上线（并更新 Mac 本机仓库）之后，xsos-discussion WP-FS-112 才停需求讨论的写接口，避免每次发布都报旧台账写失败。
