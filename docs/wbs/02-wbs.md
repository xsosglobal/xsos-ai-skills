# WBS

| wp_id | title_cn | title_en | scope | non_goals | type | owner | status | depends_on | acceptance_ref | outputs |
|---|---|---|---|---|---|---|---|---|---|---|
| WP-OPS-001 | xsos-ai-skills 工作包打底 | Bootstrap the WBS for xsos-ai-skills | 建 docs/wbs 全套文件；随后在同一包下另开 PR 新增 .github/workflows/wbs.yml，含工作包文件校验、撞号、提交包号、已立项、一包一事五项检查，脚本取仓库内相对路径；docs/wbs/commit-check.enabled 开启提交包号检查；docs/wbs/package-exempt-paths.txt 把豁免路径收窄为 docs/wbs/（规则、技能、脚本改动都要点名包） | 不迁移 2026-12-17 之前记在 xsos-delivery-control 的包；不写任何技能或脚本业务代码；不在代码里配置分支保护（合并后由平台配置） | integration | 产品负责人 | todo | none | AC-OPS-001 | docs/wbs/、.github/workflows/wbs.yml |
