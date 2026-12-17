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
