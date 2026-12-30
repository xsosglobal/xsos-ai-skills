# Acceptance

## AC-QA-011 打开新包所属任务检查

中文：

- 合到 main 的 PR 里新增的包没写所属任务，检查失败并指出包号（测试：人工）
- 已有的包没写所属任务，检查照样通过（测试：package-task.yml）
- 只在合到 main 的 PR 上运行，其他目标分支不触发（测试：人工）

English:

- A new package without an owning task fails the check and is named.
- Existing packages without an owning task do not fail the check.
- Pull requests to other branches do not trigger the check.

Verification:

- `.github/workflows/package-task.yml` 本包代码 PR 上运行通过
- 人工：在临时提交里加一个没写所属任务的包，本机跑检查退出 1；核对流程只对这一个目标分支触发
- 人工：2026-12-30 代码 PR #55 上「新包所属任务」检查通过并已合并；本机加一个没写所属任务的假包，检查退出 1 并点名包号，老包不报；流程只写了合到 main 的 PR 触发。

## AC-QA-003 新立的包必须写所属任务（CI 拦截）

中文：

- spec 带 task 时，需求章节多一行「- 所属任务：T-0001」，紧跟在来源后面（测试：test_task_line_written）
- 开关打开时 spec 缺 task 或格式不对，拒绝写入且文件不变（测试：test_task_required_when_enabled）
- 开关打开时，PR 新增的包没写所属任务，或只写在 02-wbs 的范围里，检查失败并给出要补的写法（测试：test_new_package_without_task_fails、test_task_only_in_scope_fails）
- 开关打开时，PR 新增的包没有可反查的来源，检查失败（测试：test_new_package_without_source_fails）
- 目标分支已有的包没写，不报错（测试：test_existing_package_ignored）
- PR 里删掉开关文件，仍然拦（测试：test_switch_removed_in_pr_still_blocks）
- 没开开关的仓库只提示，退出码 0（测试：test_disabled_only_warns）
- 范围不合法或 git 出错时检查失败，不放行（测试：test_git_error_fails）

English:

- The task line is written right after the source line.
- With the switch on, a missing or malformed task is refused and files stay unchanged.
- With the switch on, a new package without a task, or with it only in the 02-wbs scope, fails the check with the line to add.
- With the switch on, a new package without a traceable source fails the check.
- Existing packages are ignored.
- Removing the switch in the same pull request does not bypass the check.
- Without the switch the check only warns.
- Invalid ranges and git errors fail the check.

Verification:

- xsos-wbs-author/tests/test_add_work_package_task.py test_task_line_written、test_task_required_when_enabled
- xsos-wbs-pack/tests/test_check_package_task.py test_new_package_without_task_fails、test_task_only_in_scope_fails、test_new_package_without_source_fails、test_existing_package_ignored、test_switch_removed_in_pr_still_blocks、test_disabled_only_warns、test_git_error_fails
- 人工：2026-12-30 已在 22 个仓库打开，每个仓库都验证过：正常包通过，没写所属任务的假包被拦并点名。

## AC-QA-002 模块变化日志检查（改了代码必须改根目录 CHANGELOG.md）

中文：

- 开了开关、PR 改了代码文件却没改根目录 CHANGELOG.md：退出码 1，中文提示列出代码文件并写明要在根目录 CHANGELOG.md 补一行「改了什么（包号）」。反证：去掉这条判定后该测试失败。（测试：test_code_without_root_changelog_fails）
- 改了代码、同一 PR 改了根目录 CHANGELOG.md 且新增行带包号：通过。（测试：test_code_with_root_changelog_passes）
- 只改 docs/、任意目录的 .md、测试夹具目录（fixtures、__fixtures__、testdata、__snapshots__）的 PR：不要求改 CHANGELOG.md。（测试：test_non_code_paths_exempt）
- 只改了子目录里的 CHANGELOG.md、或删了根目录 CHANGELOG.md：仍失败。（测试：test_changelog_elsewhere_or_deleted_fails）
- 根目录 CHANGELOG.md 改了但新增行里没有包号：失败并提示补包号。（测试：test_changelog_lines_need_package_id）
- 没有开关文件时以上问题只提示、退出码 0；目标分支上有开关、PR 里删掉开关仍拦截。（测试：test_switch_controls_blocking）
- 改动按合并基点到 HEAD 计算，目标分支后来进的代码不算本 PR 的改动；范围写法不对或 git 出错退出码 1。（测试：test_merge_base_and_bad_range）

English:

- With `<pack>/module-changelog-check.enabled` on the base branch or HEAD, a PR whose merge-base diff touches a code file (outside `docs/`, not `*.md`, not under a fixtures/testdata/snapshots directory) must add or modify the root `CHANGELOG.md` with at least one package id in the added lines; otherwise it fails with a Chinese hint. Without the switch it only reports. Bad ranges and git errors fail.

Verification:

- `xsos-wbs-pack/tests/test_check_module_changelog.py`：test_code_without_root_changelog_fails、test_code_with_root_changelog_passes、test_non_code_paths_exempt、test_changelog_elsewhere_or_deleted_fails、test_changelog_lines_need_package_id、test_switch_controls_blocking、test_merge_base_and_bad_range

## AC-QA-001 修 BUG 的包，代码提交必须带 Bug-Fix 尾注

中文：

- 包的来源有 BUG 编号、提交改了代码却没有 Bug-Fix 尾注：报错，写明包号和应补的「Bug-Fix: BUG-…」「Work-Package: WP-…」原文。（测试：test_bug_sourced_package_requires_trailer）
- 来源有两个 BUG 编号、尾注只写了一个：报错并列出缺的编号；两个都写则通过。（测试：test_bug_trailer_must_list_all_sources）
- 有 Bug-Fix 尾注但缺点名该包的 Work-Package 尾注：报错。（测试：test_bug_trailer_needs_matching_work_package）
- 来源是「内部」或其他非 BUG 来源的包、只改豁免路径（立包、改状态）的提交：不要求尾注。（测试：test_non_bug_or_docs_only_commits_unaffected）
- 来源优先读 01-requirements.md 小节，没有小节时读 02-wbs.md 该行；两处都没有来源行不报错。（测试：test_source_lookup_order）
- 没有 commit-check.enabled 时以上问题只警告、退出码 0；有则退出码 1。反证：去掉规则 3 后前三条测试失败。（测试：test_rule3_respects_enable_file）

English:

- Code commits naming a package whose source lists BUG ids must carry Bug-Fix trailers listing all of them plus a matching Work-Package trailer; non-bug packages and docs-only commits are unaffected; blocking follows commit-check.enabled.

## AC-OPS-001 xsos-ai-skills 工作包打底

中文：

- docs/wbs 校验通过：validate_wbs_pack.py 对 docs/wbs 退出 0。
- CI 含五项独立检查（工作包文件校验、撞号、提交包号、已立项、一包一事），各自单独显示；脚本取仓库内相对路径，不 clone 本仓库自己。
- 提交包号检查已开启：docs/wbs/commit-check.enabled 存在；豁免路径收窄为 docs/wbs/（docs/wbs/package-exempt-paths.txt）。
- 保留 ref：refs/xsos/wp/WP-OPS-001 已推送到远端。
- 分支保护（合并后由平台配置，不在本 PR 代码里）：main 开启分支保护，必需检查全绿且须产品负责人审批，管理员不可绕过必需检查。

English:

- docs/wbs passes validate_wbs_pack.py.
- CI runs the five independent checks, each shown separately, using in-repository script paths without cloning itself.
- The commit package check is enabled and the exempt path is narrowed to docs/wbs/.
- refs/xsos/wp/WP-OPS-001 is reserved on the remote.
- Branch protection (configured by the platform after merge, not by code in this PR): required checks must pass, product owner approval is required, and administrators cannot bypass required checks.

Verification:

- 人工：本地运行 validate_wbs_pack.py、check_wbs_id_collision.py、check_commit_packages.py、check_package_registered.py、check_pr_single_package.py 全部通过；PR 上五项检查全绿。
- 人工：分支保护由平台在合并后配置，合并后核对设置页，此部分未在本 PR 内完成。

## AC-REL-001 发布登记脚本改规则并双写

中文：

- 计入条件：一个包算「这次上线」，须同时满足版本区间内有带它包号的提交（Work-Package 尾注、标题括号、合并标题的分支名，沿用现有识别），且这些提交里至少有一个改了 docs/wbs 以外的文件，只改 docs/wbs 的立包提交、状态提交不算；回归例子一：区间内一个提交带 BE-063 且改了代码，另有若干提交只立了 BE-058～062、FE-012～014 的包，登记的包清单只有 BE-063。（测试：test_counts_package_with_non_docs_wbs_change、test_setup_commit_only_not_counted、test_status_commit_only_not_counted、test_regression_registry_only_shipped_package_counted）
- 多应用按应用算（回归例子二）：多应用仓库里区间内同时有偏差单、图库、知识库三个应用目录下的提交与一个未开始的包，用 --app 偏差单应用时包清单只含改了该应用目录文件的包，登记带应用名（WBS 中心带 app；需求讨论接口不收 app，旧台账不带，每日比对按快照归应用，2026-12-21 产品负责人确认）；已知局限：需求讨论不分应用，带 --app 时「上次」取最近一条不同版本的登记，两个应用交替发布时中间只发了另一个应用的那段会少算（只少不多），WP-REL-003 改从 WBS 中心按应用读上次后消除；--app 指向不存在的 apps/<应用名>/ 时退出 1 并说明。（测试：test_regression_multi_app_counts_only_own_app、test_app_name_in_payload、test_unknown_app_fails）
- 双写带应用名（2026-12-21 补）：多应用仓库带 --app 时，写 WBS 中心的请求体带 app（需求讨论请求体不带）；单应用仓库请求体不带 app；多应用仓库不带 --app 时退出 1，需求讨论与 WBS 中心都不写。（测试：test_wbs_payload_carries_app、test_wbs_payload_single_app_has_no_app、test_multi_app_without_app_fails）
- 第一次登记只记版本（回归例子三）：没有上次登记时包清单为空、只记版本，不再按 02-wbs 全部算；上次登记的版本不在这次历史里时仍只记版本。（测试：test_regression_first_record_version_only、test_rollback_records_version_only）
- --deployed-at 接受带时区的时间并换成 UTC 写进登记；非流水线运行不传则退出 1 并提示必填（「流水线」认定范围：GITHUB_ACTIONS=true、XSOS_RELEASE_PIPELINE=1、父进程是门户 scripts/record_release.sh 或玄枢 scripts/record-release.sh）；流水线里不传则取运行时刻并打印提示；晚于当前时间 5 分钟以上退出 1。（测试：test_deployed_at_converted_to_utc、test_deployed_at_required_when_manual、test_deployed_at_defaults_in_ci、test_deployed_at_future_rejected）
- 仓库名统一为 GitHub 仓库名：经仓库名对照表把别名（xsos_admin、本机目录名等）换成标准名（xsos-admin）再写两边；对照表查不到时按 git 远端的 GitHub 仓库名，仍得不到则退出 1。（测试：test_repo_alias_normalized、test_repo_name_from_git_remote、test_repo_name_unresolved_fails）
- 双写：2026-12-18 移到 WP-REL-002（见 AC-REL-002），本包不验收。
- --dry-run 不发任何请求，不需要密钥。（测试：test_dry_run_does_not_post）
- 钥匙只从环境变量读取，不出现在输出、告警和错误信息里；测试不联网。（测试：test_keys_never_printed、test_tests_offline）

English:

- A package counts for a release only if the range has commits naming it and at least one touches files outside docs/wbs; regression one registers only BE-063 when the other packages were merely registered.
- For a multi-app repository, `--app` counts only commits touching apps/<app>/; the WBS center payload carries the app name, the legacy discussion payload does not (its API rejects unknown fields; the daily comparison maps apps by snapshot). An unknown app exits 1.
- The WBS center dual-write payload carries the same app for multi-app repositories and none for single-app ones; a multi-app repository without `--app` exits 1 and writes nothing.
- A first registration records only the version; a rollback also records only the version.
- `--deployed-at` is converted to UTC; it is required for manual runs, defaults to now with a notice in pipelines (GITHUB_ACTIONS, XSOS_RELEASE_PIPELINE=1, or the portal / Xuanshu release scripts as the parent process), and a time more than five minutes ahead exits 1.
- Repository names are normalized to the GitHub repository name through the name table, falling back to the git remote.
- Dual write moved to WP-REL-002 on 2026-12-18.
- `--dry-run` sends nothing and needs no key.
- Keys are read from the environment only and never printed; tests run offline.

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v（本仓库，CI「Skill scripts」）中以上各测试名。
- 人工：xsos-package-plan/SKILL.md「发布登记」一节同步写明新规则、新参数、新环境变量与三条回归说明，对照检查；双写见 AC-REL-002。

## AC-REL-002 发布登记双写 WBS 中心

中文：

- 两边都写：配了钥匙时，同一次登记先写需求讨论、再写 WBS 中心，两边的版本、包清单、上线时间一致；WBS 中心收到 deployed_at_ms（毫秒）与 GitHub 标准仓库名，带 Bearer 钥匙。（测试：test_dual_write_both_sides_same_record）
- WBS 中心失败不挡旧台账：WBS 中心连不上、返回 401、422 时，需求讨论照常登记成功，退出码 0，标准错误有「WBS 中心双写失败（不影响发布与需求讨论登记）」与状态码，422 时列出未立包的包号；加 --strict 退出码仍为 0。（测试：test_wbs_unreachable_legacy_still_recorded、test_wbs_401_legacy_still_recorded、test_wbs_422_lists_unknown_packages、test_strict_ignores_wbs_failure）
- 需求讨论失败照旧：需求讨论返回 5xx 时退出码 0、加 --strict 退出码 1，WBS 中心仍被写入。（测试：test_legacy_failure_rules_unchanged）
- 没配钥匙只写旧台账：没有 XSOS_WBS_KEY 也没有钥匙文件时不请求 WBS 中心，提示一行；钥匙文件权限宽于 600 时不读并提示。（测试：test_wbs_key_missing_notice、test_wbs_key_file_used、test_wbs_key_file_loose_permission_ignored）
- 幂等：需求讨论最近一条就是本版本时，WBS 中心收到那一条的包清单与上线时间；WBS 中心返回 200 existing 算成功。（测试：test_rerun_same_version_replays_recorded_body）
- 仓库名：--repo xsos_admin 时 WBS 中心收到 xsos-admin，需求讨论仍收到 xsos_admin。（测试：test_wbs_repo_name_canonical）
- 本机记录与钥匙：每次追加一行 JSON，含两边结果，文件权限 600；标准输出 JSON 有 wbsCenter 字段；钥匙不出现在标准输出、标准错误、本机记录里。（测试：test_dual_write_log_line、test_keys_never_printed）
- --dry-run 两边都不发写请求，输出含 WBS 中心请求体。（测试：test_dry_run_sends_nothing_both_sides）

English:

- One registration is written to the discussion service first and then to the WBS center with the same version, packages and deployment time (milliseconds), using the canonical GitHub repository name and a Bearer key.
- WBS center failures (unreachable, 401, 422) never block the legacy registration and never change the exit code, even with `--strict`; 422 lists the unknown packages.
- Legacy failure handling is unchanged; the WBS center is still written.
- Without a WBS key (environment or a 600 key file) only the legacy ledger is written, with a one-line notice.
- Re-running the same version replays the recorded body; an idempotent 200 counts as success.
- Each run appends one JSON line with both outcomes to a 600 local log without keys.
- `--dry-run` sends no write request to either side.
- Keys never appear in output or logs.

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v（CI「Skill scripts」）中以上各测试名；测试用本地假服务器，不联网。
- 人工：对 WBS 中心测试站做一次只读健康检查（/wbs-center/healthz 200；不带钥匙 POST 401），不登记任何发布。

## AC-REL-003 发布登记只写 WBS 中心

中文：

- 脚本不再请求需求讨论：登记与「上次版本」都只走 WBS 中心，代码里不再出现 XSOS_RELEASE_KEY、XSOS_DISCUSSION_URL。（测试：test_no_legacy_requests）
- WBS 中心失败按原规则：告警、退出 0，--strict 退出 1。（测试：test_wbs_failure_rules）
- 上次版本从 WBS 中心读，算差与回滚判断与原先一致。（测试：test_previous_version_from_wbs_center）

English:

- The recorder no longer calls the discussion service; failures follow the old rules; the previous version comes from the WBS center.

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v 中以上各测试名。

## AC-REL-004 发布登记双写目标缺省改 WBS 中心生产

中文：

- 不设 XSOS_WBS_URL 时，WBS 中心的请求发往 https://platform.szsyforging.com/api/v1/discussion/wbs-center/ledger/releases。（测试：test_default_wbs_url_is_production）
- 设了 XSOS_WBS_URL 时照旧用它（可指回测试站）。（测试：test_wbs_url_override）
- 原有双写测试全部照过（写需求讨论、失败处理、本机记录不变）。

English:

- Without XSOS_WBS_URL the WBS center request goes to the production base URL; XSOS_WBS_URL still overrides it. Existing dual-write behaviour is unchanged.

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v（CI「Skill scripts」）中以上测试名；测试只检查拼出的地址或用本地假服务器，不联网。
- 人工：脚本说明与 SKILL.md 发布登记一节写明缺省为生产、XSOS_WBS_URL 可覆盖。

## AC-REL-005 发布登记写 WBS 中心前先推快照

中文：

- 新立包立即登记（回归 e961e82 / WP-QA-010）：假 WBS 中心照真实规则（包号不在任何快照里 422），本次提交在 origin/develop 上且刚立了新包时，脚本先推快照、再写发布，发布 201；两次请求用同一把钥匙，快照在前。反证：去掉先推快照，本测试变红（422）。（测试：test_new_package_registered_right_away）
- 请求体：POST /ledger/snapshots 只含 repo（GitHub 标准名）、branch、commit（40 位）、files（该提交 docs/wbs 下全部 .md，含子目录，路径带 docs/wbs/ 前缀）、validation；validation 是 validate_wbs_pack.py 的实际结果，校验通过为 passed、不通过为 failed。（测试：test_snapshot_body_matches_contract、test_snapshot_validation_reports_validator_result）
- 分支：提交在 origin/main（不在 origin/develop）上时 branch 为 main；不在 origin/develop、origin/main 上时不推快照、提示一行、照常写发布。反证：非 develop/main 提交仍推，test_snapshot_skipped_off_develop_main 变红。（测试：test_snapshot_on_main、test_snapshot_skipped_off_develop_main）
- 不是最新头：本次提交在 origin/develop 上但落后于它（回退）时，推 origin/develop 最新头的快照并提示，不推旧提交。（测试：test_snapshot_uses_branch_tip_when_behind）
- 失败只告警：快照连不上、401、500 时需求讨论照常登记、发布照常写、退出码 0（加 --strict 也是 0），标准错误有「WBS 中心推快照失败（不影响发布与需求讨论登记）」与状态码。（测试：test_snapshot_failure_only_warns）
- 幂等：快照返回 200 existing 算成功，不告警。（测试：test_snapshot_existing_is_ok）
- 多应用仓库：xsos-apps 带 --app 时快照请求体不带 app，files 是整仓 docs/wbs。（测试：test_multi_app_snapshot_whole_repo）
- 预演、没钥匙与记录：--dry-run 不发快照请求、输出将推的分支与提交；没钥匙不推；本机记录与标准输出带快照结果，钥匙不出现在任何输出与记录里。（测试：test_snapshot_dry_run_and_no_key、test_snapshot_logged_keys_never_printed）

English:

- Before writing the release to the WBS center, the recorder pushes the docs/wbs snapshot of the released commit with the same repository key, so a package registered moments ago no longer gets a 422.
- The snapshot is pushed only when the commit is on origin/develop or origin/main (develop first); otherwise it is skipped with a notice. When the commit is behind the branch tip, the tip is pushed instead so the latest snapshot never moves backwards.
- Files are every .md under docs/wbs (recursive), matching the host-side snapshot sync; validation is the real validate_wbs_pack.py result; no app field; 200 existing counts as success.
- Any snapshot failure only warns and never blocks the legacy registration, the release write or the exit code; `--dry-run` sends nothing; keys are never printed.

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v（CI「Skill scripts」）中以上各测试名；测试用本地假服务器，不联网。
- 人工：对 WBS 中心测试站做一次只读健康检查，不推任何快照、不登记任何发布。

## AC-REL-006 发布登记推快照：支持分目录的包清单和 master 分支

- 清单只在子目录、只有 origin/master 时，先推快照再写发布，branch 为 master，files 含各目录全部 .md。（测试：test_split_pack_on_master）
- 有 develop 或 main 时不认 master，行为与改前一致。（测试：test_snapshot_skipped_off_develop_main）
- 各目录都通过校验才写 passed，任一不过写 failed。（测试：test_split_pack_validation）
- 根目录和子目录都没有清单时不推、提示一行，照常写发布。（测试：test_no_pack_skips_snapshot）

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v。

## AC-REL-007 发布登记：从不同分支出版本时不再漏记

- 上次版本在发布分支、这次版本在主线时，登记这次多出来的包，不记 0 个。（测试：test_diverged_release_counts_new_packages）
- 上次分支上已发过的包（摘过去的提交）不重复登记。（测试：test_diverged_release_skips_already_shipped）
- 退回到旧版本仍记 0 个包，包括退回到另一条分支上以前登记过的版本。（测试：test_rollback_records_version_only、test_rollback_to_diverged_known_version）
- 没有共同历史或本机没有上次的提交时，只登记版本并告警。（测试：test_unrelated_history_warns）

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v。
