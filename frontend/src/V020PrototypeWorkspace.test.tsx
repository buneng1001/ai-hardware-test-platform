import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { FrontendRoot } from "./FrontendRoot";
import { installFixedSampleApi } from "./test/fixedSampleApi";

beforeEach(() => {
  installFixedSampleApi();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

async function renderWorkspace() {
  render(<FrontendRoot />);
  fireEvent.click(screen.getByRole("button", { name: "开启平台" }));
  fireEvent.click(await screen.findByRole("button", { name: /IRIS 头环/ }));
  await screen.findByTestId("prototype-workspace-shell");
}

test("工作区侧边栏可以折叠并在前端保存状态", async () => {
  await renderWorkspace();

  fireEvent.click(screen.getByRole("button", { name: "收起侧边栏" }));
  expect(screen.getByTestId("prototype-workspace-shell")).toHaveClass(
    "prototype-shell--collapsed",
  );
  expect(window.localStorage.getItem("iris-test-sidebar-collapsed")).toBe(
    "true",
  );
  expect(screen.getByRole("button", { name: "展开侧边栏" })).toBeVisible();
});

test("浏览器存储不可用时侧边栏仍可进入和折叠", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new DOMException("storage blocked", "SecurityError");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("storage blocked", "SecurityError");
  });

  await renderWorkspace();
  fireEvent.click(screen.getByRole("button", { name: "收起侧边栏" }));

  expect(screen.getByTestId("prototype-workspace-shell")).toHaveClass(
    "prototype-shell--collapsed",
  );
});
test("测试用例表读取真实原始用例并支持模块筛选与加入测试组", async () => {
  await renderWorkspace();

  fireEvent.click(screen.getByRole("button", { name: "需求 / 测试用例" }));
  fireEvent.click(screen.getByRole("button", { name: "测试用例表" }));

  expect(
    await screen.findByRole("columnheader", { name: "操作步骤" }),
  ).toBeVisible();
  expect(screen.getByText("确认设备处于待机状态")).toBeVisible();
  expect(screen.getByText("短按录制键，确认开始录制")).toBeVisible();
  expect(screen.getByRole("button", { name: /加入测试组/ })).toBeVisible();
  expect(screen.getByRole("button", { name: "导入用例表" })).toBeVisible();
  expect(screen.queryByRole("button", { name: /Beta/i })).toBeNull();

  const moduleFilter = screen.getByRole("combobox", { name: "模块筛选" });
  fireEvent.change(moduleFilter, { target: { value: "电源管理" } });
  expect(await screen.findByText("设备断电后数据保存状态")).toBeVisible();
  expect(screen.queryByText("短按录制键，确认开始录制")).toBeNull();

  // 现在“加入测试组”在原地弹窗选择测试组，不再跳页。
  // 没有勾选用例时给出明确提示，而不是静默无反应。
  fireEvent.click(screen.getByRole("button", { name: /加入测试组/ }));
  expect(await screen.findByText("请先勾选要加入测试组的用例。")).toBeVisible();
});

test("测试数据支持复制编号且测试组数据包可输入或下拉选择", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(window.navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  await renderWorkspace();

  fireEvent.click(screen.getByRole("button", { name: "测试数据" }));
  const copyButton = await screen.findByRole("button", {
    name: "复制数据编号 DP-000007",
  });
  expect(copyButton).toHaveAttribute("title", "复制编号");
  fireEvent.click(copyButton);
  expect(writeText).toHaveBeenCalledWith("DP-000007");

  fireEvent.click(screen.getByRole("button", { name: "测试组设置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑设置" }));
  // 数据包改成表内单行下拉：一次一条用例，选项来自已校验数据包。
  const packageSelect = await screen.findByLabelText("AUTO-000001 数据包");
  expect(
    await within(packageSelect).findByRole("option", { name: "DP-000007" }),
  ).toBeInTheDocument();
});

test("测试组名称仅在创建时填写且重新进入页签回到列表", async () => {
  await renderWorkspace();

  fireEvent.click(screen.getByRole("button", { name: "测试组设置" }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑设置" }));
  // 列表卡片和详情顶部都有执行入口，这里只确认详情已打开。
  await screen.findByRole("button", { name: "返回设置列表" });
  expect(
    screen.getAllByRole("button", { name: "执行自动化测试" }).length,
  ).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: "测试数据" }));
  fireEvent.click(screen.getByRole("button", { name: "测试组设置" }));
  expect(screen.queryByLabelText("测试组用例分页")).toBeNull();
  expect(
    await screen.findByRole("button", { name: "＋ 新建测试组" }),
  ).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "＋ 新建测试组" }));
  expect(
    screen.getByText(/测试组名称仅可在创建时修改，创建后不支持修改/),
  ).toBeVisible();
  const nameInput = screen.getByRole("textbox", { name: "测试组名称" });
  fireEvent.change(nameInput, { target: { value: "EVT1 综合回归" } });
  fireEvent.click(screen.getByRole("button", { name: "创建测试组" }));

  expect(await screen.findByText("EVT1 综合回归")).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "测试组名称" })).toBeNull();
  // 列表卡片和详情顶部都有执行入口，这里只确认详情已打开。
  await screen.findByRole("button", { name: "返回设置列表" });
  expect(
    screen.getAllByRole("button", { name: "执行自动化测试" }).length,
  ).toBeGreaterThan(0);
});

test("人工测试结果使用统一表格录入", async () => {
  await renderWorkspace();

  fireEvent.click(screen.getByRole("button", { name: "执行与结果" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "进入人工结果录入" }),
  );

  expect(await screen.findByRole("table")).toHaveClass(
    "prototype-manual-table",
  );
  expect(screen.getByRole("columnheader", { name: "用例编号" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "测试结果" })).toBeVisible();
  expect(
    await screen.findByRole("combobox", { name: "SRC-001 测试结果" }),
  ).toBeVisible();
  expect(
    screen.getByRole("textbox", { name: "SRC-001 实际结果" }),
  ).toBeVisible();
});

test("执行与结果左侧导航提供四个子入口并定位到对应区域", async () => {
  const scrollIntoView = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: scrollIntoView,
  });

  await renderWorkspace();
  fireEvent.click(screen.getByRole("button", { name: "执行与结果" }));
  await screen.findByText("当前在线报告");

  const navigation = screen.getByRole("group", { name: "执行与结果导航" });
  const labels = ["执行结果", "最终报告生成", "回归总览", "回归用例"];
  for (const label of labels) {
    expect(
      within(navigation).getByRole("button", { name: label }),
    ).toBeVisible();
  }
  expect(navigation).not.toHaveTextContent(/\b0[1-4]\b/);

  fireEvent.click(within(navigation).getByRole("button", { name: "执行结果" }));
  expect(scrollIntoView).toHaveBeenLastCalledWith({
    behavior: "smooth",
    block: "start",
  });
  expect(document.getElementById("v030-execution-results")).not.toBeNull();

  fireEvent.click(
    within(navigation).getByRole("button", { name: "最终报告生成" }),
  );
  expect(
    document.getElementById("v030-final-report-generation"),
  ).not.toBeNull();

  fireEvent.click(within(navigation).getByRole("button", { name: "回归总览" }));
  expect(document.getElementById("v030-regression-area")).not.toBeNull();

  fireEvent.click(within(navigation).getByRole("button", { name: "回归用例" }));
  expect(document.getElementById("v030-regression-area")).not.toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "收起侧边栏" }));
  expect(navigation).not.toBeVisible();
});

test("执行结果使用浅色测试组选择区并展示真实最终报告与下载入口", async () => {
  await renderWorkspace();

  expect(screen.getByTestId("prototype-sidebar-brand-glyph")).toHaveClass(
    "prototype-brand-glyph",
  );
  fireEvent.click(screen.getByRole("button", { name: "执行与结果" }));

  expect(await screen.findByText("当前在线报告")).toBeVisible();
  expect(screen.getByText(/建议暂缓并补充验证/)).toBeVisible();
  expect(screen.getByText(/AI 分析状态：未启用/)).toBeVisible();
  const previewButton = screen.getByRole("button", {
    name: "预览最新报告（HTML）",
  });
  expect(previewButton).toBeEnabled();

  fireEvent.click(previewButton);
  const previewDialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(
    within(previewDialog).getByRole("heading", { name: /最终测试报告/ }),
  ).toBeVisible();
  expect(
    within(previewDialog).getByRole("heading", { name: "AI 测试分析" }),
  ).toBeVisible();
  // 预览不再内嵌 HTML iframe。
  expect(screen.queryByTitle("事实报告 HTML 预览")).toBeNull();
  expect(
    within(previewDialog).getByRole("link", { name: "下载 HTML 报告" }),
  ).toHaveAttribute("href", "/api/fact-reports/5.html");

  fireEvent.click(screen.getByRole("button", { name: "返回报告列表" }));
  const historyDialog = await screen.findByRole("dialog", {
    name: "历史报告列表",
  });
  expect(within(historyDialog).getByText("报告 #5")).toBeVisible();
  fireEvent.click(
    within(historyDialog).getByRole("button", { name: "预览报告 #5" }),
  );
  expect(
    await screen.findByRole("dialog", { name: "报告 #5 HTML 预览" }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "关闭报告预览" }));
});

test.each(["disabled", "enabled", "occupied"] as const)(
  "T24 placeholders repeat without writes and do not expose review or publish routes (%s)",
  async (mode) => {
    const mock = vi.mocked(globalThis.fetch);
    const original = mock.getMockImplementation()!;
    mock.mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/settings/ai/state") {
        return new Response(
          JSON.stringify({
            enabled: mode !== "disabled",
            can_enable: true,
            reason: null,
            provider: "deepseek",
            model: "deepseek-flash",
          }),
        );
      }
      if (url === "/api/settings/ai/active-invocation") {
        return new Response(
          JSON.stringify({
            active:
              mode === "occupied"
                ? {
                    invocation_id: "t24-running",
                    operation_type: "report_analysis",
                    display_name: "测试报告 AI 分析",
                    project_id: 1,
                    project_name: "IRIS 头环",
                    resource_id: 5,
                    status: "running",
                    stopping: false,
                    started_at: "2026-12-02T00:00:00Z",
                    execution_mode: "single_request",
                    config_fingerprint: "fixture",
                    input_fingerprint: "fixture",
                  }
                : null,
          }),
        );
      }
      return original(input, init);
    });
    await renderWorkspace();
    await screen.findByRole("button", {
      name: mode === "disabled" ? "开启 AI" : "关闭 AI",
    });
    fireEvent.click(screen.getByRole("button", { name: "需求 / 测试用例" }));
    fireEvent.click(screen.getByRole("button", { name: "测试需求" }));
    const fetchMock = vi.mocked(globalThis.fetch);
    const writes = () =>
      fetchMock.mock.calls.filter(([, init]) =>
        ["POST", "PUT", "PATCH", "DELETE"].includes(
          (init?.method ?? "GET").toUpperCase(),
        ),
      );
    const before = writes().length;
    const controls = [
      "导入需求点",
      "AI 分析",
      "智能测试用例推荐",
      "AI 风险分析与审核",
    ];
    const assertNoReviewOrPublish = () => {
      expect(
        screen.queryByRole("button", { name: /审核推荐用例|发布推荐用例/ }),
      ).toBeNull();
      expect(screen.queryByRole("tab", { name: /审核|发布/ })).toBeNull();
    };
    for (let round = 0; round < 2; round += 1) {
      const note = screen.getByLabelText("本版本 AI 补充说明输入");
      const initial = (note as HTMLTextAreaElement).value;
      const materials = screen.getByRole("region", { name: "导入需求点" });
      expect(
        within(materials).getByRole("button", { name: "智能测试用例推荐" }),
      ).toBeVisible();
      expect(
        within(materials).queryByLabelText("本版本 AI 补充说明输入"),
      ).toBeNull();
      const originalText = materials.textContent;
      for (const name of controls) {
        const button = screen.getByRole("button", { name });
        expect(button).toBeEnabled();
        const requestCount = fetchMock.mock.calls.length;
        fireEvent.click(button);
        expect(
          screen.getByRole("dialog", { name: "功能开发中" }),
        ).toHaveTextContent("该功能开发中");
        expect(document.querySelector('input[type="file"]')).toBeNull();
        expect(note).toHaveValue(initial);
        expect(fetchMock.mock.calls).toHaveLength(requestCount);
        assertNoReviewOrPublish();
        fireEvent.click(screen.getByRole("button", { name: "关闭提示" }));
        expect(screen.queryByRole("dialog")).toBeNull();
        expect(materials.textContent).toBe(originalText);
      }
      fireEvent.click(screen.getByRole("button", { name: "测试用例表" }));
      await screen.findByText("短按录制键，确认开始录制");
      assertNoReviewOrPublish();
      fireEvent.click(screen.getByRole("button", { name: "自动化用例表" }));
      await screen.findByText("AUTO-000001");
      assertNoReviewOrPublish();
      fireEvent.click(screen.getByRole("button", { name: "测试需求" }));
    }
    fireEvent.click(screen.getByRole("button", { name: "测试组设置" }));
    await screen.findByRole("button", { name: "编辑设置" });
    assertNoReviewOrPublish();
    cleanup();
    render(<FrontendRoot />);
    await screen.findAllByText("IRIS 头环");
    fireEvent.click(
      await screen.findByRole("button", { name: "需求 / 测试用例" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "测试需求" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    assertNoReviewOrPublish();
    expect(writes()).toHaveLength(before);
  },
);
