# Acceptance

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
- 多应用按应用算（回归例子二）：多应用仓库里区间内同时有偏差单、图库、知识库三个应用目录下的提交与一个未开始的包，用 --app 偏差单应用时包清单只含改了该应用目录文件的包，登记带应用名；--app 指向不存在的 apps/<应用名>/ 时退出 1 并说明。（测试：test_regression_multi_app_counts_only_own_app、test_app_name_in_payload、test_unknown_app_fails）
- 第一次登记只记版本（回归例子三）：没有上次登记时包清单为空、只记版本，不再按 02-wbs 全部算；上次登记的版本不在这次历史里时仍只记版本。（测试：test_regression_first_record_version_only、test_rollback_records_version_only）
- --deployed-at 接受带时区的时间并换成 UTC 写进登记；非流水线运行（没有 GITHUB_ACTIONS 环境变量）不传则退出 1 并提示必填；流水线里不传则取运行时刻并打印提示；晚于当前时间 5 分钟以上退出 1。（测试：test_deployed_at_converted_to_utc、test_deployed_at_required_when_manual、test_deployed_at_defaults_in_ci、test_deployed_at_future_rejected）
- 仓库名统一为 GitHub 仓库名：经仓库名对照表把别名（xsos_admin、本机目录名等）换成标准名（xsos-admin）再写两边；对照表查不到时按 git 远端的 GitHub 仓库名，仍得不到则退出 1。（测试：test_repo_alias_normalized、test_repo_name_from_git_remote、test_repo_name_unresolved_fails）
- 双写：配了 WBS 中心地址与钥匙时同一份登记同时写需求讨论与 WBS 中心；任一边失败都只告警、另一边照写，加 --strict 才退出非 0；没配 WBS 中心的环境变量时只写需求讨论并提示一行。（测试：test_dual_write_both_called、test_one_side_failure_warns_other_still_written、test_strict_fails_on_either_side、test_wbs_center_unconfigured_notice）
- --dry-run 两边都只打印要写的内容，不发任何请求，不需要密钥。（测试：test_dry_run_sends_nothing_both_sides）
- 钥匙只从环境变量读取，不出现在输出、告警和错误信息里；测试不联网。（测试：test_keys_never_printed、test_tests_offline）

English:

- A package counts for a release only if the range has commits naming it and at least one touches files outside docs/wbs; regression one registers only BE-063 when the other packages were merely registered.
- For a multi-app repository, `--app` counts only commits touching apps/<app>/ and the payload carries the app name; an unknown app exits 1.
- A first registration records only the version; a rollback also records only the version.
- `--deployed-at` is converted to UTC; it is required for manual runs, defaults to now with a notice in CI, and a time more than five minutes ahead exits 1.
- Repository names are normalized to the GitHub repository name through the name table, falling back to the git remote.
- Dual write sends one registration to both the discussion service and the WBS center; one side failing warns and the other is still written; `--strict` fails on either; without WBS center settings only the discussion service is written, with a notice.
- `--dry-run` prints for both sides and sends nothing.
- Keys are read from the environment only and never printed; tests run offline.

Verification:

- python3 -m unittest discover -s xsos-package-plan/tests -v（本仓库，CI「Skill scripts」）中以上各测试名。
- 人工：xsos-package-plan/SKILL.md「发布登记」一节同步写明新规则、新参数、新环境变量与三条回归说明，对照检查；双写依赖 xsos-wbs WP-FS-003 的写接口，联调前用假服务器验证。
