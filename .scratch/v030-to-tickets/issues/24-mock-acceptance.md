# 24 — 完整 Mock、迁移和 V0.2.0 回归保护验收

**Ticket ID:** V030-T24
**Status:** implemented-local-acceptance-passed（T24 Mock 验收已通过，待补充分支 CI 与合并）
**Priority:** P0
**Spec items:** 01–08、10、11（09 保护）
**Spec chapters:** 最终审计 §2–3、§6；各详细 Spec 验收矩阵
**Baseline:** `main@49c4666d1216fb82a6d34cf85e7bd9f76f237a53`
**Blocked by:** V030-T07、V030-T08、V030-T09、V030-T10、V030-T12、V030-T16、V030-T21、V030-T23
**Spec files:**
- `docs/plans/v0.3.0-to-spec-final-audit.md`
- `docs/plans/v0.3.0-ai-risk-and-cases.md`
- `.scratch/ai-task-management/spec.md`
- `.scratch/product-profile/spec.md`
- `.scratch/requirement-analysis-ui/spec.md`
- `.scratch/ai-risk-review-placeholder/spec.md`
- `.scratch/intelligent-case-recommendation-placeholder/spec.md`
- `.scratch/recommended-case-review-placeholder/spec.md`
- `.scratch/ai-recommendation-publish-placeholder/spec.md`
- `.scratch/intelligent-regression-recommendations/spec.md`
- `.scratch/source-automation-case-linkage/spec.md`
- `.scratch/requirement-import-placeholder/spec.md`
- `docs/plans/v0.3.0-open-decisions.md`（09 取消、DEC-08-30）

## What to build（目标与实施范围）

用固定夹具把 V0.3.0 规格与已实现行为逐项对照，并保留独立自动化/UI/故障证据；不把设计称为测试通过。

## 预期涉及模块/文件（实施前再核对）

backend/tests/、frontend/src/*.test.tsx、现有 CI/安全检查脚本与验收记录

## 实施步骤和技术注意事项

覆盖 A01–A30、P01–P16、R03-01～15、R08-01～20、R10-01～12、R04～07/I11；核验 DB 迁移/报告/用例及组关系；回归旧人工结果附件上传、查看下载及历史证据能力。

## 明确非目标

不实现 09 附件继承、不用 Mock 替代真实模型、不新增需求分析业务。

## 可验证验收标准

- [ ] 所有矩阵项有运行结果或明确阻塞，不能预填已通过
- [ ] CSV/XLSX、人工测试、规则转换、事实报告、自动化转换、测试组与原附件可用
- [ ] 迁移、取消、并发、幂等、失败保留旧结果可复现

## 自动化、集成与 UI 测试证据

真实运行 Pytest、前端测试/类型检查/构建、安全扫描；按结果记录 PASS/FAIL/SKIP。

## Definition of Done

- [ ] 依赖项已完成并重新核实实际代码落点，未擅自扩展 Spec 边界。
- [ ] 实施与上述验收条件逐项一致，自动化/集成/UI 测试真实执行并留存可复查结果。
- [ ] 既有 V0.2.0 功能回归确认，敏感配置、输入和报告证据不被泄露。
- [ ] 完成改动审查、失败与限制记录；未执行项目绝不声明通过。

## Comments

- 2026-11-17：To Tickets 已确认，尚未进入 Implement；按独立 Issue 分支开发并接受 G01–G07 阶段验收。


- 2026-12-02：本机 Runner 执行基线后端全量测试 360 passed，新增证据生成器测试 2 passed；前端 49 个文件、254 passed、3 skipped；类型检查、生产构建、Ruff、Prettier 通过。构建有 chunk > 500 KB 警告。
- 实际 JUnit 生成 134 项矩阵：58 PASS、76 SKIP、0 FAIL；4 项 LEGACY 保护均 PASS。76 项 SKIP 为明确覆盖缺口或人工验收项，不计为通过。证据产物安全扫描通过。CI 会重新生成矩阵并上传安全筛查后的 JSON/Markdown。
- 本轮仅实施验收机制，不修改业务逻辑。规格全项验收、真实模型及双设备验收尚未完成，不能以 CI 绿色代替 G07 人工验收。可按矩阵的 gap 字段逐项补测。


## 2026-12-02 补充验收（独立分支）

- 实际证据矩阵：134 项，120 PASS、14 SKIP、0 FAIL；相较首次 58 PASS / 76 SKIP，新增闭环 62 项。
- 本轮执行矩阵关联后端测试 58 项及验收器测试 3 项，全部通过；前端全量 258 PASS / 3 SKIP，类型检查、构建、Ruff、Prettier、安全扫描通过。未重新执行全部后端测试，完整 CI 尚待确认。
- T24 尚未闭环 12 项：A15、A16、A23、A24、A25、A30、R08-01、R08-08、R08-16、R08-17、R08-20、R10-06。
- R08-19、R10-11 属于 T25 双设备人工验收，仍标记 SKIP，不计入 T24 准入。
- 已发现 G05 规格与现行测试契约不一致：旧有效建议存在且增量模型输出无效时，test_failed_save_keeps_current_and_invalid_ai_falls_back_to_inherited_result 当前断言继承兜底结果替换旧结果；规格要求保留旧有效结果。涉及 A30、R08-08、R08-16、R08-20，待明确产品口径，不擅自修改行为或标记 PASS。
- 验收器新增 --require-t24-complete 严格准入模式，T24 未闭环时非零退出；常规 CI 仍生成真实证据，不将跳过视为通过。


## 2026-12-02 最终补充验收：方案 A

- 用户确认已有有效建议时，必要增量 AI 失败必须保留旧建议及正式资产；仅完整成功的新结果才替换。同步修订 08 Spec §8.9.7。无旧有效建议时仍可展示明确标记待确认的继承结果，不发布不完整新用例。旧发布策略的检查点计划不兼容，避免复用曾被视为完成的失败单元。
- 本机后端全量 374 项通过；另执行 8 项补充测试（含 3 项复测），合并实际 JUnit 后共 379 个不同测试项通过；前端全量 266 通过 / 3 原有跳过。真实 Chrome 独立配置 Mock 浏览器验收通过（刷新、跨项目、返回原项目、准确取消，无重复生成）。Ruff、Prettier、类型检查、生产构建、安全扫描通过。构建仍有 chunk > 500 KB 的既有警告。
- 严格准入实际结果：132 PASS / 0 FAIL / 2 SKIP，t24_ready=true、t24_open=[]。唯一剩余 R08-19 与 R10-11 是 T25 双设备人工验收，不属于 T24 Mock。CI 新增实际 Chromium JUnit 证据及严格准入，缺少任何 T24 证据均不能通过。
- 本轮补充分支尚未合并，CI 仍需在 GitHub 核实；真实模型/双设备属于 T25，不声称 G07 或 V0.3.0 已最终结项。
