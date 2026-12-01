# 20 — 回归建议指定测试组的混合写入和确认

**Ticket ID:** V030-T20
**Status:** implemented（独立开发分支，未创建 PR）
**Priority:** P1
**Spec items:** 08
**Spec chapters:** 08 §2.4；R08-11/13/14
**Baseline:** `main@49c4666d1216fb82a6d34cf85e7bd9f76f237a53`
**Blocked by:** V030-T18、V030-T19
**Spec files:**
- `.scratch/intelligent-regression-recommendations/spec.md`

## What to build（目标与实施范围）

按选定目标测试组推导版本；人工建议按组写入；自动化建议需一次授权、技术校验通过再入组。

## 预期涉及模块/文件（实施前再核对）

backend/app/test_groups.py、test_group_queries.py、回归应用 API；前端目标组/确认弹窗

## 实施步骤和技术注意事项

校验目标组及项目归属；有自动化建议时弹直接加入/暂不加入；暂不加入仍处理人工建议；自动化确认后校验，失败留表待校验，后来通过时按原授权入组。

## 明确非目标

不自动建组/复制组、不默认来源报告组、不额外要求第二次审核。

## 可验证验收标准

- [x] 目标组失效或不匹配在写入前拒绝；按测试组所属项目和产品版本校验，目标版本由测试组推导
- [x] 人工与自动化建议支持一次混合应用；重复应用幂等，不重复创建资产或组成员
- [x] 暂不加入自动化时人工可正常入组，自动化建议不创建来源用例/自动化资产
- [x] 确认加入自动化后执行技术校验；校验失败保留资产、失败原因和原始授权，但不入组
- [x] 后续技术校验通过后按原授权自动加入原目标测试组，不要求二次确认

## 自动化、集成与 UI 测试证据

R08-11/13/14；新增 `backend/tests/test_t20_apply_regression_to_test_group.py` 覆盖目标组不存在/跨项目拒绝、人工与自动化混合应用、暂缓自动化、校验失败后保留授权并在后续通过时自动入组、重复应用幂等。前端 `V030RegressionResult.test.tsx` 新增两项交互测试，覆盖直接加入与暂缓自动化。

## Definition of Done

- [x] T18、T19 依赖已完成并核实实际代码落点；未修改冻结 Spec，未扩大 T20 范围。
- [x] 实施与验收条件逐项一致；新增后端和 UI 测试均真实执行。
- [x] 后端全量测试：356 passed；前端全量测试：49 files、252 passed、3 skipped。
- [x] 前端 TypeScript 类型检查、生产构建、Prettier 检查通过；后端 Ruff 检查通过。
- [x] 改动审查及 `git diff --check` 通过；测试数据使用隔离 fixtures，未操作正式业务数据。

## Comments

- 2026-11-17：To Tickets 已确认，尚未进入 Implement；按独立 Issue 分支开发并接受 G01–G07 阶段验收。
- 2026-12-01：T20 已在 `feat/v030-t20-apply-test-group` 实施并完成全量技术验证；本分支尚未创建 PR、未合并 main。
