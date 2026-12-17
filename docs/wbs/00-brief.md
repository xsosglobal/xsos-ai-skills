# XSOS AI Skills WBS Brief

## 项目目标 / Goal

xsos-ai-skills 是全公司立包与检查规则的来源：立包技能、WBS 校验脚本、撞号检查、提交包号检查、已立项检查、一包一事检查，以及各类 AI 技能，均由本仓库提供。本仓库自 2026-12-17 起记录自己的工作包。

xsos-ai-skills is the source of the company-wide package registration and check rules: the registration skill, WBS validator, collision check, commit package check, registered-package check, one-package-per-PR check and the AI skills all live here. From 2026-12-17 this repository keeps its own work packages.

## 背景 / Context

2026-12-17 之前对本仓库的改动（如 WP-RULE-015、WP-RULE-016 等）记在 xsos-delivery-control 的 WBS 中，不搬迁、不重编号。自 2026-12-17 起新增的工作包记在本仓库 docs/wbs。

Changes made to this repository before 2026-12-17 (for example WP-RULE-015 and WP-RULE-016) are recorded in the WBS of xsos-delivery-control. They are not migrated or renumbered. Work packages created from 2026-12-17 on are recorded in this repository's docs/wbs.

## 非目标 / Non-goals

- 不迁移 2026-12-17 之前记在 xsos-delivery-control 的包。
- 不在本仓库保存全局规则正文（规则正文仍在 xsos-delivery-control 的 rules/）。
- 不做运行时服务与页面。

- Do not migrate packages recorded in xsos-delivery-control before 2026-12-17.
- Do not hold global rule text here (it stays in rules/ of xsos-delivery-control).
- No runtime service and no UI.

## 范围 / Scope

- 技能与脚本的立包、验收与发布记录。
- 本仓库自己的 CI 包检查（与各业务仓库同一套五项检查，脚本取仓库内相对路径）。
- 分支保护要求：main 必需检查全绿，且须产品负责人审批，管理员不可绕过必需检查。该配置由平台在合并后设置，见 WP-OPS-001 验收。
