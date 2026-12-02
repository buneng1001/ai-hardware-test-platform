import {
  cleanup,
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { V020ReportAnalysisSection } from "./V020ReportAnalysisSection";
import {
  callsOf,
  completedAnalysis,
  factReport,
  openReportView,
  reportHistoryItem,
  stubReportApi,
} from "./test/reportHarness";
import { testGroupDetail } from "./test/testGroupFixtures";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

function baseState() {
  return {
    groups: [testGroupDetail({ id: 21, name: "EVT1 基础回归" })],
    executions: [],
    cases: [],
    batches: [],
    history: [],
    reports: {},
  };
}

test("历史 AI 建议中的内部证据键显示为真实模块和测试项目名称", async () => {
  const analysis = completedAnalysis();
  analysis.output!.regression_recommendations[0].content =
    "修复后优先回归 module:0，重点复测 record:0:0（SRC-001），并参考 stage_progress。";
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: factReport({ analysis }) },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );

  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(
    within(dialog).getAllByText(
      "修复后优先回归 采集，重点复测 录制，并参考 总体测试结论。",
    ),
  ).toHaveLength(1);
  expect(
    within(dialog).queryByText(/module:0|record:0:0|stage_progress/),
  ).toBeNull();
});

test("AI 分析未启用时展示未启用状态且事实报告仍可查看", async () => {
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: factReport() },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );

  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(within(dialog).getAllByText("AI 分析未启用").length).toBeGreaterThan(
    0,
  );
  expect(
    within(dialog).getByRole("heading", { name: "测试项目总览" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("button", { name: "重试报告分析" }),
  ).toBeEnabled();
});

test("输出截断时明确提示截断而不是格式不兼容", async () => {
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({
        analysis: {
          status: "failed",
          message: "分析未完成：模型输出被截断（finish_reason=length）",
          output: null,
          error: {
            stage: "report_analysis",
            kind: "output_truncated",
            action: "缩小单批范围或提高输出上限后重试",
          },
        },
      }),
    },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );

  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(within(dialog).getByText(/模型返回内容不完整/)).toBeVisible();
  expect(
    within(dialog).getByText("下一步：缩小单批范围或提高输出上限后重试"),
  ).toBeVisible();
});

test("AI 分析失败时展示接口原因，并支持单独重试成功", async () => {
  const fetchMock = stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({
        analysis: {
          status: "failed",
          message: "分析未完成：模型请求超时",
          output: null,
          error: {
            stage: "report_analysis",
            kind: "timeout",
            action: "检查网络或缩小请求范围后重试",
          },
        },
      }),
    },
    analysisResult: completedAnalysis(),
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(within(dialog).getByText("分析未完成")).toBeVisible();
  expect(
    within(dialog).getByText("AI 分析未完成：模型请求超时。"),
  ).toBeVisible();
  expect(
    within(dialog).getByText("下一步：检查网络或缩小请求范围后重试"),
  ).toBeVisible();

  fireEvent.click(within(dialog).getByRole("button", { name: "重试报告分析" }));

  expect(await within(dialog).findByText("分析已完成")).toBeVisible();
  expect(
    within(dialog).getByText(
      "请依据已保存事实报告补充验证后，再决定是否推进阶段。",
    ),
  ).toBeVisible();
  expect(
    within(dialog).getAllByText("优先人工复核失败与结果不一致项。").length,
  ).toBeGreaterThan(0);
  expect(within(dialog).queryByText("stage_progress")).toBeNull();
  expect(
    callsOf(fetchMock).filter(
      ([input, init]) =>
        String(input) === "/api/fact-reports/5/analysis" &&
        init?.method === "POST",
    ),
  ).toHaveLength(1);
  expect(
    callsOf(fetchMock).filter(
      ([input, init]) =>
        String(input) === "/api/test-groups/21/fact-reports" &&
        init?.method === "POST",
    ),
  ).toHaveLength(0);
});

test("报告 AI 正在执行时允许就地取消，并显示正在停止状态", async () => {
  const fetchMock = stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({
        analysis: {
          status: "pending",
          message: "AI 分析正在运行",
          output: null,
        },
      }),
    },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  const cancelButton = within(dialog).getByRole("button", {
    name: "取消本次 AI 分析",
  });
  expect(cancelButton).toBeEnabled();
  fireEvent.click(cancelButton);
  expect(
    await within(dialog).findByRole("button", { name: "正在停止" }),
  ).toBeDisabled();
  expect(
    callsOf(fetchMock).filter(
      ([input, init]) =>
        String(input) === "/api/fact-reports/5/analysis/cancel" &&
        init?.method === "POST",
    ),
  ).toHaveLength(1);
  expect(
    within(dialog).getByRole("heading", { name: "测试项目总览" }),
  ).toBeVisible();
});

test("关闭报告预览后工作区持续刷新，重新查看不会停留在旧状态", async () => {
  const state = {
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({
        analysis: {
          status: "pending",
          message: "AI 分析正在运行",
          output: null,
        },
      }),
    },
  };
  const fetchMock = stubReportApi(state);
  await openReportView();
  fireEvent.click(await screen.findByRole("button", { name: "查看主报告 #5" }));
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "关闭报告预览" }));
  expect(
    screen.queryByRole("dialog", { name: "报告 #5 HTML 预览" }),
  ).toBeNull();
  state.reports[5] = { ...state.reports[5], analysis: completedAnalysis() };
  await waitFor(
    () =>
      expect(screen.getByText("AI 分析已完成，可生成回归建议")).toBeVisible(),
    { timeout: 3500 },
  );
  fireEvent.click(screen.getByRole("button", { name: "查看主报告 #5" }));
  const reopened = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(within(reopened).getByText("分析已完成")).toBeVisible();
  expect(
    callsOf(fetchMock).filter(
      ([url, init]) =>
        String(url).endsWith("/analysis/cancel") && init?.method === "POST",
    ),
  ).toHaveLength(0);
});

test("超过五分钟仍查询后端，收到终态立即停止查询", async () => {
  vi.useFakeTimers();
  try {
    const report = factReport({
      analysis: { status: "pending", message: "AI 分析正在运行", output: null },
    });
    const onRefresh = vi.fn(async () => {});
    const props = {
      busy: false,
      onRetry: vi.fn(),
      onRerun: vi.fn(),
      onCheckRepeat: async () => ({
        same_input: false,
        has_previous: false,
        running_same_operation: false,
        occupied_other: false,
      }),
      onRefresh,
      onCancel: async () => "",
    };
    const view = render(
      <V020ReportAnalysisSection {...props} report={report} />,
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(543000);
    });
    expect(onRefresh).toHaveBeenCalledTimes(181);
    expect(screen.getByText(/已等待 543 秒/)).toBeVisible();
    view.rerender(
      <V020ReportAnalysisSection
        {...props}
        report={{
          ...report,
          analysis: {
            status: "failed",
            message: "模型分析结构无效",
            output: null,
          },
        }}
      />,
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(9000);
    });
    expect(onRefresh).toHaveBeenCalledTimes(181);
    expect(screen.queryByText(/已等待/)).toBeNull();
    expect(screen.getByText("模型分析结构无效")).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

test("点击取消时后台已失败，弹窗直接刷新终态而非停留运行中", async () => {
  const state = {
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({
        analysis: {
          status: "pending",
          message: "AI 分析正在运行",
          output: null,
        },
      }),
    },
  };
  const fetchMock = stubReportApi(state);
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  state.reports[5] = {
    ...state.reports[5],
    analysis: {
      status: "failed",
      message: "分析未完成：模型分析结构无效",
      output: null,
    },
  };
  fireEvent.click(
    within(dialog).getByRole("button", { name: "取消本次 AI 分析" }),
  );
  expect(
    await within(dialog).findByText("本次分析已结束，已刷新实际结果。"),
  ).toBeVisible();
  expect(
    within(dialog).getByText("分析未完成：模型分析结构无效"),
  ).toBeVisible();
  expect(
    within(dialog).queryByRole("button", { name: "取消本次 AI 分析" }),
  ).toBeNull();
  expect(
    within(dialog).getByRole("button", { name: "重试报告分析" }),
  ).toBeEnabled();
  expect(
    callsOf(fetchMock).filter(
      ([url, init]) =>
        String(url).endsWith("/analysis/cancel") && init?.method === "POST",
    ),
  ).toHaveLength(1);
});

test("AI 分析完成后按结论、成果、问题和风险分层展示，并区分验证未达标与产品缺陷", async () => {
  const analysis = completedAnalysis();
  analysis.output!.quality_status = "undetermined";
  analysis.output!.overall_evaluation = {
    main_issues: [
      {
        content: "自动化模拟失败尚待实机核实。",
        evidence_refs: ["record:0:0"],
      },
    ],
    quality_risks: [
      {
        content: "当前证据不足以确认实机图像质量。",
        evidence_refs: ["record:0:0"],
      },
    ],
    next_steps: [
      {
        content: "先核对判定口径，再完成实机复测。",
        evidence_refs: ["record:0:0"],
      },
    ],
  };
  analysis.output!.stage_recommendation.content =
    "本轮纳入报告的执行记录共 2 项：通过 0 项、失败 1 项、阻塞 0 项、未执行 1 项。自动化记录包含模拟执行，不能单独作为实机质量结论。";
  analysis.output!.test_directions = [
    {
      dimension: "functional",
      priority: "high",
      title: "强光环境解析力",
      coverage_gap: "缺少强光环境下的稳定性复测。",
      risk: "强光场景下可能出现解析力下降。",
      direction: "补充实机强光场景复测。",
      evidence_refs: ["record:0:0"],
    },
    {
      dimension: "performance",
      priority: "medium",
      title: "长时间运行画质",
      coverage_gap: "缺少长时间运行验证。",
      risk: "长时间运行后可能出现画质累积损失。",
      direction: "补充长时间运行验证。",
      evidence_refs: ["module:0"],
    },
  ];
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: factReport({ analysis }) },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );

  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(within(dialog).getByText("分析已完成")).toBeVisible();
  expect(within(dialog).getByText("本轮验证未达标")).toBeVisible();
  expect(
    within(dialog).getByText(/不代表已经确认产品质量不合格/),
  ).toBeVisible();
  expect(
    within(dialog).getByText("自动化模拟失败尚待实机核实。"),
  ).toBeVisible();
  expect(
    within(dialog).getByText(
      "自动化记录包含模拟执行，不能单独作为实机质量结论。",
    ),
  ).toBeVisible();
  expect(within(dialog).queryByText(/本轮纳入报告的执行记录共/)).toBeNull();
  const executionTable = dialog.querySelector(
    "table.v030-analysis-execution-table",
  ) as HTMLTableElement;
  expect(executionTable).not.toBeNull();
  expect(
    within(executionTable).getByRole("columnheader", { name: "记录总数" }),
  ).toBeVisible();
  expect(
    within(executionTable).getByRole("row", { name: /合计 2 0 1 0 1/ }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "重点测试方向（2 项）" }),
  ).toBeVisible();
  const highPriority = within(dialog)
    .getByText("高优先级（1 项）")
    .closest("details");
  const mediumPriority = within(dialog)
    .getByText("中优先级（1 项）")
    .closest("details");
  expect(highPriority).toHaveAttribute("open");
  expect(mediumPriority).not.toHaveAttribute("open");
  expect(
    within(dialog).getAllByText(/不构成强制质量门禁/).length,
  ).toBeGreaterThan(0);
  expect(
    within(dialog).getByRole("heading", { name: "主要问题" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "质量风险" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "后续验证重点" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "条件式回归建议" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "测试项目总览" }),
  ).toBeVisible();
  expect(within(dialog).getAllByText("不通过").length).toBeGreaterThan(0);
});

test("专业测试分析按优先级合并缺口风险和测试方向，历史格式保持兼容", async () => {
  const legacy = completedAnalysis();
  const analysis = {
    ...legacy,
    output: {
      ...legacy.output!,
      test_directions: [
        {
          dimension: "performance",
          priority: "medium" as const,
          title: "录像性能",
          coverage_gap: "缺少性能证据",
          risk: "可能存在资源瓶颈",
          direction: "关注吞吐与延迟",
          evidence_refs: ["product_profile"],
        },
        {
          dimension: "functional",
          priority: "high" as const,
          title: "实机功能覆盖",
          coverage_gap: "仅有模拟证据",
          risk: "实机可靠性未证实",
          direction: "补齐实机功能验证",
          evidence_refs: ["execution_context"],
        },
      ],
    },
  };
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: factReport({ analysis }) },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(
    within(dialog).getByRole("heading", { name: "整体测试评价" }),
  ).toBeVisible();
  expect(
    within(dialog).queryByRole("heading", { name: "改进建议及后续验证方向" }),
  ).toBeNull();
  const keyIssues = within(dialog)
    .getByRole("heading", { name: "主要问题" })
    .closest(".v030-analysis-block") as HTMLElement;
  const high = within(keyIssues)
    .getByText(/实机功能覆盖：仅有模拟证据/)
    .closest("li")!;
  const medium = within(keyIssues)
    .getByText(/录像性能：缺少性能证据/)
    .closest("li")!;
  expect(
    high.compareDocumentPosition(medium) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  const nextSteps = within(dialog)
    .getByRole("heading", { name: "后续验证重点" })
    .closest(".v030-analysis-block") as HTMLElement;
  expect(
    within(nextSteps).getByText("实机功能覆盖：补齐实机功能验证"),
  ).toBeVisible();
  expect(within(dialog).queryByText("product_profile")).toBeNull();
  expect(within(dialog).queryByText("execution_context")).toBeNull();
  expect(
    within(dialog).queryByRole("heading", { name: "重点测试方向" }),
  ).toBeNull();
  expect(
    within(dialog).getByRole("heading", { name: "测试项目总览" }),
  ).toBeVisible();
});

test("跨模块关联分析只展示具有两个不同模块证据的分析方向", async () => {
  const baseReport = factReport();
  const analysis = completedAnalysis();
  analysis.output!.test_directions = [
    {
      dimension: "functional",
      priority: "high",
      title: "采集与通信链路协同",
      coverage_gap: "缺少采集到传输的端到端验证。",
      risk: "采集状态与通信状态切换可能互相影响。",
      direction: "增加采集、传输连续切换和中断恢复验证。",
      evidence_refs: ["module:0", "module:1"],
    },
    {
      dimension: "functional",
      priority: "medium",
      title: "单模块录制边界",
      coverage_gap: "缺少单模块边界条件。",
      risk: "录制状态异常可能影响当前模块。",
      direction: "补充录制边界条件验证。",
      evidence_refs: ["module:0", "record:0:0"],
    },
  ];
  const secondRecord = {
    ...baseReport.snapshot.modules[0].records[0],
    case_number: "SRC-003",
    title: "蓝牙连接",
    module: "通信",
    test_item: "蓝牙连接",
    status: "passed" as const,
    message: "连接成功并保持稳定。",
    result_consistency: undefined,
  };
  const report = factReport({
    analysis,
    snapshot: {
      ...baseReport.snapshot,
      modules: [
        ...baseReport.snapshot.modules,
        {
          ...baseReport.snapshot.modules[0],
          name: "通信",
          conclusion: "通过",
          records: [secondRecord],
        },
      ],
    },
  });
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: report },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  const crossModule = within(dialog)
    .getByRole("heading", { name: "跨模块关联" })
    .closest(".v030-analysis-block") as HTMLElement;
  expect(within(crossModule).getByText(/采集与通信链路协同/)).toBeVisible();
  expect(within(crossModule).getByText("采集、通信")).toBeVisible();
  expect(within(crossModule).queryByText(/单模块录制边界/)).toBeNull();
  expect(
    within(dialog).getByRole("heading", { name: "重点测试方向（2 项）" }),
  ).toBeVisible();
  const priorityDetails = dialog.querySelectorAll(
    ".v030-analysis-priority-details",
  );
  const highPriority = priorityDetails[0] as HTMLDetailsElement;
  const mediumPriority = priorityDetails[1] as HTMLDetailsElement;
  expect(highPriority.open).toBe(true);
  expect(mediumPriority.open).toBe(false);
  const singleModuleDirection =
    within(mediumPriority).getByText(/单模块录制边界/);
  expect(singleModuleDirection).not.toBeVisible();
  fireEvent.click(within(mediumPriority).getByText("中优先级（1 项）"));
  expect(singleModuleDirection).toBeVisible();
  expect(
    within(mediumPriority).queryByText("补充验证录制中断后的文件完整性。"),
  ).toBeNull();
  const regressionDetails = dialog.querySelector(
    ".v030-analysis-regression-details",
  ) as HTMLDetailsElement;
  expect(regressionDetails.open).toBe(false);
  fireEvent.click(within(regressionDetails).getByText("展开 1 条回归建议"));
  expect(
    within(regressionDetails).getByText("下一版本回归录制恢复用例。"),
  ).toBeVisible();
});

test("整体评价明确展示本轮质量状态和已验证成果，不把总结误放进后续计划", async () => {
  const baseSnapshot = factReport().snapshot;
  const passedRate = {
    tested: 1,
    passed: 1,
    failed: 0,
    blocked: 0,
    not_executed: 0,
    total: 1,
    rate: 100,
  };
  const emptyRate = {
    tested: 0,
    passed: 0,
    failed: 0,
    blocked: 0,
    not_executed: 0,
    total: 0,
    rate: null,
  };
  const passedSnapshot = {
    ...baseSnapshot,
    basic_information: {
      ...baseSnapshot.basic_information,
      automation_execution: baseSnapshot.basic_information.automation_execution
        ? {
            ...baseSnapshot.basic_information.automation_execution,
            execution_mode: "real",
          }
        : null,
    },
    scope_overview: {
      ...baseSnapshot.scope_overview,
      original_case_count: 1,
      automation_case_count: 1,
      manual_case_count: 0,
      counts: { passed: 1, failed: 0, blocked: 0, not_executed: 0 },
    },
    pass_rate: {
      overall: passedRate,
      automation: passedRate,
      manual: emptyRate,
    },
    issues: { failed: [], blocked: [], not_executed: [] },
    module_summary: baseSnapshot.module_summary.map((module) => ({
      ...module,
      conclusion: "通过",
      counts: { passed: 1, failed: 0, blocked: 0, not_executed: 0 },
      pass_rate: passedRate,
    })),
    modules: baseSnapshot.modules.map((module) => ({
      ...module,
      conclusion: "通过",
      counts: { passed: 1, failed: 0, blocked: 0, not_executed: 0 },
      records: module.records.map((record) => ({
        ...record,
        status: "passed" as const,
        message: "设备连接与录制基础能力验证通过。",
      })),
    })),
  };
  const analysis = completedAnalysis();
  analysis.output!.quality_status = "met";
  analysis.output!.stage_recommendation.suggestion =
    "本轮选定范围内的有效执行记录全部通过；该结论不外推至未覆盖能力。";
  analysis.output!.stage_recommendation.content =
    "本轮范围仅覆盖当前选定的自动化记录，结论不外推至未覆盖能力。";
  analysis.output!.overall_evaluation = {
    main_issues: [],
    quality_risks: [],
    next_steps: [],
  };
  analysis.output!.verified_strengths = [
    {
      content: "设备连接与录制基础能力已通过本轮验证。",
      evidence_refs: ["record:0:0"],
    },
  ];
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: factReport({ analysis, snapshot: passedSnapshot }) },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });

  expect(within(dialog).getByText("本轮范围达标")).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "已验证成果" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "主要问题" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "质量风险" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "后续验证重点" }),
  ).toBeVisible();
  expect(
    within(dialog).getByText("设备连接与录制基础能力已通过本轮验证。"),
  ).toBeVisible();
  const executionTable = dialog.querySelector(
    "table.v030-analysis-execution-table",
  ) as HTMLTableElement;
  expect(executionTable).not.toBeNull();
  expect(
    within(executionTable).getByRole("row", { name: /合计 1 1 0 0 0/ }),
  ).toBeVisible();
  expect(
    within(dialog).getByText(
      "本轮范围仅覆盖当前选定的自动化记录，结论不外推至未覆盖能力。",
    ),
  ).toBeVisible();
  expect(
    within(dialog).queryByRole("heading", { name: "后续验证计划" }),
  ).toBeNull();
});

test("T07 同输入报告再运行先确认，默认保留旧结果", async () => {
  const onRerun = vi.fn();
  render(
    <V020ReportAnalysisSection
      report={factReport({ analysis: completedAnalysis() })}
      busy={false}
      onRetry={() => {}}
      onRerun={onRerun}
      onCheckRepeat={async () => ({
        same_input: true,
        has_previous: true,
        running_same_operation: false,
        occupied_other: false,
      })}
      onRefresh={async () => {}}
      onCancel={async () => ""}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "重新运行分析" }));
  const confirm = await screen.findByRole("dialog", {
    name: "确认重复报告分析",
  });
  expect(
    within(confirm).getByRole("checkbox", { name: "覆盖上一次结果" }),
  ).not.toBeChecked();
  expect(onRerun).not.toHaveBeenCalled();
  fireEvent.click(within(confirm).getByRole("button", { name: "重新执行" }));
  await waitFor(() => expect(onRerun).toHaveBeenCalledWith(false));
});

test("T24 running report repeat cancellation leaves active operation untouched", async () => {
  const onRerun = vi.fn();
  const onCancel = vi.fn();
  render(
    <V020ReportAnalysisSection
      report={factReport({
        analysis: {
          status: "pending",
          message: "AI 分析正在运行",
          output: null,
        },
      })}
      busy={false}
      onRetry={() => {}}
      onRerun={onRerun}
      onCheckRepeat={async () => ({
        same_input: true,
        has_previous: true,
        running_same_operation: true,
        occupied_other: false,
      })}
      onRefresh={async () => {}}
      onCancel={onCancel}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "重新运行分析" }));
  const dialog = await screen.findByRole("dialog", {
    name: "确认重复报告分析",
  });
  expect(
    within(dialog).getByRole("checkbox", { name: "覆盖上一次结果" }),
  ).not.toBeChecked();
  fireEvent.click(within(dialog).getByRole("button", { name: "取消" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(onRerun).not.toHaveBeenCalled();
  expect(onCancel).not.toHaveBeenCalled();
  expect(screen.getByText("AI 分析正在运行")).toBeVisible();
});

test("T24 report rerun waits for the exact old invocation before starting with overwrite off", async () => {
  const state = {
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({
        analysis: {
          status: "pending",
          message: "AI 分析正在运行",
          output: null,
        },
      }),
    },
  };
  const mock = stubReportApi(state);
  const original = mock.getMockImplementation()!;
  let cancelled = false;
  let released = false;
  let restarted = false;
  mock.mockImplementation(async (input, init) => {
    const url = String(input);
    const response = (value: unknown) => new Response(JSON.stringify(value));
    if (url.endsWith("/active-invocation"))
      return response({
        active: released
          ? null
          : {
              invocation_id: "old-report",
              operation_type: "report_analysis",
              resource_id: 5,
              project_id: 1,
              status: "running",
              stopping: cancelled,
            },
      });
    if (url.endsWith("/analysis/repeat-info"))
      return response({
        same_input: true,
        has_previous: true,
        running_same_operation: true,
        occupied_other: false,
      });
    if (url.endsWith("/invocations/old-report/cancel")) {
      cancelled = true;
      return response({ stopping: true });
    }
    if (url.endsWith("/analysis?force=true&overwrite_previous=false")) {
      expect(cancelled && released).toBe(true);
      restarted = true;
      state.reports[5] = { ...state.reports[5], analysis: completedAnalysis() };
      return response(completedAnalysis());
    }
    return original(input, init);
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const preview = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  fireEvent.click(
    within(preview).getByRole("button", { name: "重新运行分析" }),
  );
  const repeat = await screen.findByRole("dialog", {
    name: "确认重复报告分析",
  });
  expect(
    within(repeat).getByRole("checkbox", { name: "覆盖上一次结果" }),
  ).not.toBeChecked();
  fireEvent.click(within(repeat).getByRole("button", { name: "重新执行" }));
  await waitFor(() => expect(cancelled).toBe(true));
  expect(restarted).toBe(false);
  released = true;
  await waitFor(() => expect(restarted).toBe(true));
});
