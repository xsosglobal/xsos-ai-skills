# CHANGELOG

## 2026-12-17 — WP-REL-001 立包（todo）

- 来源：原立于 xsos-delivery-control PR #50（原包号 WP-RULE-018），2026-12-17 迁至本仓库。
- 登记发布登记脚本改规则并双写：只算真改动的包、多应用按应用、真实上线时间、第一次只记版本、仓库名统一、同时写需求讨论与 WBS 中心。依赖 xsos-wbs WP-FS-003 的写接口。
- 只改 docs/wbs，不写代码、不部署。各仓库流水线调用、历史迁移、读取方切换各另立包。

## 2026-12-17 — WP-OPS-001 立包（todo）

- 来源：内部：产品负责人 2026-12-17 决定：xsos-ai-skills 记自己的工作包。
- 本仓库建立自己的 docs/wbs，并在 CI 接入五项包检查。2026-12-17 之前的改动（WP-RULE-015、WP-RULE-016 等）仍记在 xsos-delivery-control，不搬迁。
- 只改 docs/wbs 与 CI 配置，不写技能或脚本业务代码。
