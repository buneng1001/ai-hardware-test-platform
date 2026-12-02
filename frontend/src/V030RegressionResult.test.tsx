import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { V030RegressionResult } from "./V030RegressionResult";
import type { RegressionCandidate, RegressionResult } from "./factReportsApi";

const makeCandidate = (
  id: number,
  title: string,
  module: string,
  type: "manual" | "automation",
  sourceId: number,
  riskLevel: "high" | "medium" | "low" | null = "high",
): RegressionCandidate => ({
  id,
  title,
  module,
  case_type: type,
  test_type: "回归测试",
  risk_level: riskLevel,
  priority: id === 2 ? "medium" : "high",
  test_item: title,
  reason: "复核报告中已发现的异常，并确认修复后相关链路恢复正常。",
  preconditions: "设备已配对且电量充足",
  input: "测试数据 A",
  steps: "1. 开启采集\n2. 检查状态",
  expected_result: "采集状态正常，记录完整",
  sources: [{ report_id: sourceId, evidence_ref: "record:0:0" }],
  source_findings: [
    {
      report_id: sourceId,
      evidence_ref: "record:0:0",
      product_version: "EVT1",
      finding: "录像失败：文件缺失",
    },
  ],
});

const makeExistingCase = () => ({
  id: 1,
  case_number: "EGO-REC-001",
  record_ref: "record:0:0",
  title: "录像文件完整性",
  module: "录像",
  source: "原用例",
  status: "failed",
  priority: "high" as const,
  case_type: "manual" as const,
  test_type: "功能测试",
  test_item: "录像文件完整性",
  preconditions: "设备已启动，存储空间充足",
  input: "连续录像数据",
  steps: "1. 启动录像\n2. 中断后恢复\n3. 检查文件",
  expected_result: "录像文件可读取且内容完整",
  risk_level: "high" as const,
  reason: "原报告已存在该用例且结果失败，优先复测确认修复效果。",
  sources: [{ report_id: 20, evidence_ref: "record:0:0" }],
  source_findings: [
    {
      report_id: 20,
      evidence_ref: "record:0:0",
      product_version: "EVT1",
      finding: "录像文件完整性异常",
    },
  ],
  source_recommendation_ids: ["R01"],
});

const result = (invocationId = "run-1"): RegressionResult => {
  const evidence = [{ report_id: 20, evidence_ref: "record:0:0" }];
  const explanation = (content: string) => ({
    content,
    evidence_refs: evidence,
  });
  return {
    schema_version: 3,
    generation_status: "complete_ai",
    project_id: 1,
    main_report_id: 20,
    main_product_version_id: 3,
    auxiliary_report_ids: [21],
    input_fingerprint: "input",
    ai_context_fingerprint: "context",
    report_fingerprints: {},
    invocation_id: invocationId,
    config_fingerprint: "config",
    is_mock: true,
    analysis_mode: "mock",
    ai_call_count: 0,
    generated_at: "2026-11-24T13:00:00Z",
    prompt_version: "intelligent-regression-v9-full-ai-analysis",
    invocation_status: "completed",
    analysis_sections: {
      regression_necessity: explanation("需要针对已发现问题开展定向回归。"),
      impact_analysis: explanation("录像异常可能影响恢复后的文件完整性。"),
      execution_strategy: explanation("先复测已有用例，再补充独立覆盖。"),
      execution_readiness: explanation("执行前确认设备、版本、环境和数据。"),
    },
    key_changes: {
      content: "辅助报告事实对照",
      evidence_refs: [
        { report_id: 20, evidence_ref: "record:0:0" },
        { report_id: 21, evidence_ref: "record:0:0" },
      ],
    },
    inherited_recommendations: [
      {
        source_id: "R01",
        content: "若修复录像链路，应复测录像完整性。",
        status: "condition_pending",
        assessment_note: "原建议包含触发条件，当前未证明条件已经发生。",
        evidence_refs: ["record:0:0"],
        related_case_numbers: ["EGO-REC-001"],
        source_findings: [
          {
            report_id: 20,
            evidence_ref: "record:0:0",
            product_version: "EVT1",
            finding: "录像文件完整性异常",
          },
        ],
      },
    ],
    review_notes: [],
    deferred_targets: [],
    summary:
      "总体判断：当前证据尚不足以判定整体质量。\n\n本轮已验证：\n- 相机录制与文件导出已有通过记录。\n\n尚未验证或仍需核实：\n- 自动化模拟结果尚未由实机确认。\n\n跨模块共性：\n- 视频帧率与丢帧判定在多个图像模块出现一致性问题，需先核查公共判定口径。涉及模块：清晰度与解析力、帧率验证。\n\n下一步验证重点：\n- 先核对判定口径和采集链路，再开展实机复测。\n\n具体复测与新增用例请在下方统一回归用例清单中筛选和勾选。",
    modules: ["录像", "连接"],
    existing_case_recommendations: [makeExistingCase()],
    candidate_count: 3,
    candidates: [
      makeCandidate(1, "录像启动", "录像", "manual", 20, "high"),
      makeCandidate(2, "录像完整性", "录像", "automation", 21, "medium"),
      makeCandidate(3, "蓝牙连接", "连接", "manual", 99, null),
    ],
  };
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const checkbox = (name: string) =>
  screen.getByRole("checkbox", { name: "选择 " + name }) as HTMLInputElement;
const headerBox = () =>
  screen.getByRole("checkbox", {
    name: "全选当前筛选结果",
  }) as HTMLInputElement;
const filter = (name: string) => screen.getByRole("combobox", { name });

test("回归总览按原文标记呈现层级并支持折叠和从导航重新展开", () => {
  const data = result();
  data.summary = [
    "# 本轮测试覆盖与回归判断",
    "",
    "## 一、总体判断",
    "",
    "**总体判断：** 本轮测试要求尚未达成。",
    "",
    "## 二、本轮已验证",
    "",
    "- 中心区域清晰度通过。",
    "",
    "- 四角边缘清晰度通过。",
    "",
    "### 1. 实机验证结果",
    "",
    "> 证据范围以人工执行记录为准。",
  ].join("\n");

  render(<V030RegressionResult result={data} />);

  const summary = screen.getByTestId("v030-regression-summary-body");
  expect(
    screen.getByRole("heading", { level: 3, name: "本轮测试覆盖与回归判断" }),
  ).toBeVisible();
  expect(
    screen.getByRole("heading", { level: 4, name: "一、总体判断" }),
  ).toBeVisible();
  expect(screen.getByText("总体判断：").tagName).toBe("STRONG");
  expect(screen.getByText("中心区域清晰度通过。").closest("li")).not.toBeNull();
  expect(
    screen.getByText("证据范围以人工执行记录为准。").closest("blockquote"),
  ).not.toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "收起回归总览" }));
  expect(summary).not.toBeVisible();
  expect(screen.getByRole("table", { name: "统一回归用例清单" })).toBeVisible();
  expect(screen.getByRole("button", { name: "展开回归总览" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );

  fireEvent.click(screen.getByRole("button", { name: "展开回归总览" }));
  expect(summary).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "收起回归总览" }));
  fireEvent(window, new Event("v030-regression-overview-expand"));
  expect(summary).toBeVisible();
});

test("T17 one unified table combines existing and new cases with five independent filters", () => {
  render(<V030RegressionResult result={result()} />);
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.getAllByRole("columnheader")).toHaveLength(8);
  expect(
    screen.getByRole("region", { name: "本轮测试覆盖与回归判断" }),
  ).toBeTruthy();
  const summary = screen.getByRole("region", {
    name: "本轮测试覆盖与回归判断",
  });
  expect(summary.textContent).toContain("本轮已验证");
  expect(summary.textContent).toContain("尚未验证或仍需核实");
  expect(summary.textContent).toContain("跨模块共性");
  expect(summary.textContent).toContain("清晰度与解析力、帧率验证");
  expect(summary.textContent).toContain("下一步验证重点");
  expect(summary.textContent).not.toContain("EGO-REC-001");
  expect(summary.textContent).not.toContain("录像完整性");
  expect(screen.getByText("已验证成果、未闭环验证与跨模块共性")).toBeTruthy();
  expect(
    screen.getByText("具体执行项：在此筛选并勾选需要回归的用例"),
  ).toBeTruthy();
  expect(screen.queryByText(/约\s*500\s*字/)).toBeNull();
  expect(
    screen.queryByRole("region", { name: "继承的报告回归建议" }),
  ).toBeNull();
  expect(screen.getByText(/筛选命中 4 条 · 已选 0 条/)).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: "类型" })).toBeTruthy();

  fireEvent.click(checkbox("蓝牙连接"));
  fireEvent.change(filter("回归用例模块筛选"), { target: { value: "录像" } });
  fireEvent.click(screen.getByRole("button", { name: "全选当前筛选结果" }));
  expect(checkbox("EGO-REC-001 录像文件完整性").checked).toBe(true);
  expect(checkbox("录像启动").checked).toBe(true);
  expect(checkbox("录像完整性").checked).toBe(true);
  expect(screen.getByText(/筛选命中 3 条 · 已选 4 条/)).toBeTruthy();

  fireEvent.change(filter("回归用例执行方式筛选"), {
    target: { value: "automation" },
  });
  expect(screen.queryByText("没有符合当前筛选条件的回归用例。")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "反选当前筛选结果" }));
  expect(checkbox("录像完整性").checked).toBe(false);
  expect(screen.getByText(/筛选命中 1 条 · 已选 3 条/)).toBeTruthy();

  fireEvent.change(filter("回归用例执行方式筛选"), { target: { value: "" } });
  fireEvent.change(filter("回归用例模块筛选"), { target: { value: "" } });
  fireEvent.change(filter("回归用例风险等级筛选"), {
    target: { value: "unassessed" },
  });
  expect(screen.getByText("蓝牙连接")).toBeTruthy();
  fireEvent.change(filter("回归用例建议等级筛选"), {
    target: { value: "medium" },
  });
  expect(screen.getByText("没有符合当前筛选条件的回归用例。")).toBeTruthy();

  fireEvent.change(filter("回归用例建议等级筛选"), { target: { value: "" } });
  fireEvent.change(filter("回归用例风险等级筛选"), { target: { value: "" } });
  fireEvent.change(filter("类型筛选"), { target: { value: "existing" } });
  expect(screen.getByText("录像文件完整性")).toBeTruthy();
  fireEvent.change(filter("回归用例模块筛选"), { target: { value: "连接" } });
  expect(screen.getByText("没有符合当前筛选条件的回归用例。")).toBeTruthy();
  expect(headerBox().disabled).toBe(true);

  fireEvent.change(filter("类型筛选"), { target: { value: "" } });
  fireEvent.change(filter("回归用例模块筛选"), { target: { value: "" } });
  fireEvent.change(filter("回归用例风险等级筛选"), { target: { value: "" } });
  fireEvent.change(filter("回归用例执行方式筛选"), { target: { value: "" } });
  expect(checkbox("蓝牙连接").checked).toBe(true);
  expect(checkbox("EGO-REC-001 录像文件完整性").checked).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "清空选择" }));
  expect(screen.getByText(/筛选命中 4 条 · 已选 0 条/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "全选当前筛选结果" }));
  expect(headerBox().checked).toBe(true);
  fireEvent.click(headerBox());
  expect(screen.getByText(/筛选命中 4 条 · 已选 0 条/)).toBeTruthy();
});

test("T17 pagination shows 20 rows and keeps selection when moving between pages", () => {
  const data = result();
  data.candidates = Array.from({ length: 21 }, (_, index) =>
    makeCandidate(index + 1, "分页用例 " + (index + 1), "模块 A", "manual", 20),
  );
  data.candidate_count = data.candidates.length;
  render(<V030RegressionResult result={data} />);
  expect(screen.getByText("每页 20 条 · 共 22 条")).toBeTruthy();
  expect(
    (screen.getByRole("button", { name: "下一页" }) as HTMLButtonElement)
      .disabled,
  ).toBe(false);
  fireEvent.click(checkbox("EGO-REC-001 录像文件完整性"));
  fireEvent.click(checkbox("分页用例 1"));
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  expect(screen.getByText("第 2 / 2 页")).toBeTruthy();
  fireEvent.click(checkbox("分页用例 20"));
  expect(screen.getByText(/已选 3 条/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "上一页" }));
  expect(checkbox("EGO-REC-001 录像文件完整性").checked).toBe(true);
  expect(checkbox("分页用例 1").checked).toBe(true);
  fireEvent.change(filter("回归用例模块筛选"), { target: { value: "模块 A" } });
  expect(screen.getByText("第 1 / 2 页")).toBeTruthy();
  expect(screen.getByText(/已选 3 条/)).toBeTruthy();
});

test("T17 existing case details preserve original definition and independent selection identity", () => {
  render(<V030RegressionResult result={result()} />);
  fireEvent.click(screen.getByRole("button", { name: "录像文件完整性" }));
  const detail = screen.getByRole("region", { name: "录像文件完整性 详情" });
  expect(within(detail).getByText("原用例编号：EGO-REC-001")).toBeTruthy();
  expect(within(detail).getByText("设备已启动，存储空间充足")).toBeTruthy();
  expect(within(detail).getByText("录像文件可读取且内容完整")).toBeTruthy();
  expect(within(detail).getByText("录像文件完整性异常")).toBeTruthy();
  expect(checkbox("EGO-REC-001 录像文件完整性").checked).toBe(false);
  fireEvent.click(checkbox("EGO-REC-001 录像文件完整性"));
  expect(checkbox("EGO-REC-001 录像文件完整性").checked).toBe(true);
});

test("T17 new-case details show concise evidence sources and real report preview errors", async () => {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.endsWith("/21"))
        return Promise.resolve(
          new Response(JSON.stringify({ id: 21, snapshot: {} })),
        );
      return Promise.resolve(
        new Response(JSON.stringify({ detail: "not found" }), { status: 404 }),
      );
    }),
  );
  render(<V030RegressionResult result={result()} />);
  const title = screen.getByRole("button", { name: "录像完整性" });
  fireEvent.click(title);
  expect(title.getAttribute("aria-expanded")).toBe("true");
  const detail = screen.getByRole("region", { name: "录像完整性 详情" });
  for (const heading of [
    "测试项",
    "前置条件",
    "测试输入",
    "测试步骤",
    "预期结果",
    "回归原因 / 建议",
    "来源依据",
  ])
    expect(within(detail).getByText(heading)).toBeTruthy();
  expect(within(detail).getByText("采集状态正常，记录完整")).toBeTruthy();
  fireEvent.click(
    within(detail).getByRole("button", { name: "报告 #21 · EVT1" }),
  );
  const preview = await screen.findByRole("dialog", {
    name: "来源报告 #21 预览",
  });
  expect(calls).toEqual(["/api/fact-reports/21"]);
  expect(within(preview).getByTitle("报告 #21 HTML").getAttribute("src")).toBe(
    "/api/fact-reports/21.html",
  );
  fireEvent.click(
    within(preview).getByRole("button", { name: "关闭报告预览" }),
  );
  expect(screen.queryByRole("dialog")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "蓝牙连接" }));
  const connectionDetail = screen.getByRole("region", {
    name: "蓝牙连接 详情",
  });
  fireEvent.click(
    within(connectionDetail).getByRole("button", { name: "报告 #99 · EVT1" }),
  );
  await screen.findByText(/报告 #99 不存在、不可访问或加载失败/);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls).toEqual(["/api/fact-reports/21", "/api/fact-reports/99"]);
});

test("T17 identical current invocation preserves selection and a new invocation resets it", () => {
  const view = render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像启动"));
  view.rerender(<V030RegressionResult result={result()} />);
  expect(checkbox("录像启动").checked).toBe(true);
  view.rerender(<V030RegressionResult result={result("run-2")} />);
  expect(checkbox("录像启动").checked).toBe(false);
  expect(screen.getByText(/已选 0 条/)).toBeTruthy();
});

test("T18 manual suggestions use the unified apply action and require an explicit target version", async () => {
  const calls: Array<{ url: string; method: string; body: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({
        url,
        method: init?.method ?? "GET",
        body: typeof init?.body === "string" ? init.body : "",
      });
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (url === "/api/fact-reports/20/intelligent-regression/apply-manual")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              target_product_version_id: 8,
              target_product_version: "EVT2",
              results: [
                {
                  kind: "new",
                  id: 1,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 901,
                  case_number: "REG-000901",
                  applied_at: "2026-11-30T12:00:00Z",
                  message: "已新增到版本 EVT2",
                },
              ],
            }),
          ),
        );
      return Promise.resolve(
        new Response(JSON.stringify({ detail: "unexpected request" }), {
          status: 404,
        }),
      );
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像启动"));

  fireEvent.click(screen.getByRole("button", { name: "加入用例表" }));

  const dialog = await screen.findByRole("dialog", {
    name: "加入回归用例",
  });
  const softwareVersion = within(dialog).getByRole("textbox", {
    name: "软件版本（选填）",
  }) as HTMLInputElement;
  expect(softwareVersion.required).toBe(false);
  expect(softwareVersion.placeholder).toContain("留空则沿用产品版本");
  const targetVersion = within(dialog).getByRole("combobox", {
    name: "目标产品版本",
  }) as HTMLSelectElement;
  expect(targetVersion.value).toBe("");
  const confirm = within(dialog).getByRole("button", {
    name: "确认加入",
  }) as HTMLButtonElement;
  expect(confirm.disabled).toBe(true);

  fireEvent.change(targetVersion, { target: { value: "8" } });
  expect(confirm.disabled).toBe(false);
  fireEvent.change(softwareVersion, { target: { value: "V1.2.3" } });
  fireEvent.click(confirm);

  await waitFor(() => expect(screen.getByText("已加入 · EVT2")).toBeTruthy());
  const applyCall = calls.find(
    (item) =>
      item.url === "/api/fact-reports/20/intelligent-regression/apply-manual",
  );
  expect(applyCall?.method).toBe("POST");
  expect(JSON.parse(applyCall?.body ?? "{}")).toEqual({
    target_product_version_id: 8,
    software_version: "V1.2.3",
    items: [{ kind: "new", id: 1 }],
  });
  expect(checkbox("录像启动").disabled).toBe(true);
  expect(checkbox("录像完整性").checked).toBe(false);
  expect(screen.getByText(/可加入用例表的人工建议：0 条/)).toBeTruthy();
});

test("T18 failed application stays visible with failure details and remains retryable", async () => {
  let applyAttempt = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (url === "/api/fact-reports/20/intelligent-regression/apply-manual") {
        applyAttempt += 1;
        if (applyAttempt === 1) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                project_id: 1,
                main_report_id: 20,
                target_product_version_id: 8,
                target_product_version: "EVT2",
                results: [
                  {
                    kind: "new",
                    id: 1,
                    status: "failed",
                    target_product_version_id: 8,
                    target_product_version: "EVT2",
                    source_test_case_id: null,
                    case_number: null,
                    applied_at: null,
                    failure_stage: "建议来源映射写入",
                    source_record_created: false,
                    next_step: "检查数据库后重新选择本条建议并重试。",
                    failed_at: "2026-11-30T12:00:00Z",
                    message:
                      "建议来源映射写入失败：数据库异常。本条来源用例已回滚，未创建正式记录。",
                  },
                ],
              }),
            ),
          );
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              target_product_version_id: 8,
              target_product_version: "EVT2",
              results: [
                {
                  kind: "new",
                  id: 1,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 901,
                  case_number: "REG-000901",
                  applied_at: "2026-11-30T12:01:00Z",
                  failure_stage: null,
                  source_record_created: true,
                  next_step: "",
                  failed_at: null,
                  message: "已新增到版本 EVT2",
                },
              ],
            }),
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像启动"));
  fireEvent.click(screen.getByRole("button", { name: "加入用例表" }));
  const dialog = await screen.findByRole("dialog", {
    name: "加入回归用例",
  });
  fireEvent.change(
    within(dialog).getByRole("combobox", { name: "目标产品版本" }),
    { target: { value: "8" } },
  );
  fireEvent.click(within(dialog).getByRole("button", { name: "确认加入" }));

  expect(await screen.findByText("加入失败 · 建议来源映射写入")).toBeTruthy();
  expect(checkbox("录像启动").checked).toBe(true);
  expect(checkbox("录像启动").disabled).toBe(false);
  fireEvent.click(within(dialog).getAllByRole("button", { name: "取消" })[0]);
  fireEvent.click(screen.getByRole("button", { name: /录像启动/ }));
  expect(screen.getByText(/是否创建正式记录：否/)).toBeTruthy();
  expect(screen.getByText(/检查数据库后重新选择本条建议并重试/)).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "加入用例表" }));
  const retryDialog = await screen.findByRole("dialog", {
    name: "加入回归用例",
  });
  fireEvent.change(
    within(retryDialog).getByRole("combobox", { name: "目标产品版本" }),
    { target: { value: "8" } },
  );
  fireEvent.click(
    within(retryDialog).getByRole("button", { name: "确认加入" }),
  );
  await waitFor(() => expect(screen.getByText("已加入 · EVT2")).toBeTruthy());
  expect(screen.queryByText("加入失败 · 建议来源映射写入")).toBeNull();
  expect(checkbox("录像启动").disabled).toBe(true);
});

test("T18 already-applied recommendations remain visible but cannot be selected again", () => {
  const data = result();
  data.candidates[0].application = {
    target_product_version_id: 8,
    target_product_version: "EVT2",
    source_test_case_id: 901,
    case_number: "REG-000901",
    applied_at: "2026-11-30T12:00:00Z",
  };
  render(<V030RegressionResult result={data} />);
  expect(checkbox("录像启动").disabled).toBe(true);
  expect(screen.getByText("已加入 · EVT2")).toBeTruthy();
  expect(screen.getByText(/可加入用例表的人工建议：0 条/)).toBeTruthy();
  expect(screen.getByText(/来源用例：REG-000901（ID #901）/)).toBeTruthy();
});

test("T19 unified add-to-case-table action routes mixed selected suggestions by execution type", async () => {
  const calls: Array<{ url: string; method: string; body: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({
        url,
        method: init?.method ?? "GET",
        body: typeof init?.body === "string" ? init.body : "",
      });
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (url === "/api/fact-reports/20/intelligent-regression/apply-manual")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              target_product_version_id: 8,
              target_product_version: "EVT2",
              results: [
                {
                  kind: "new",
                  id: 1,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 900,
                  case_number: "REG-000900",
                  applied_at: "2026-12-01T09:00:00Z",
                  source_record_created: true,
                  next_step: "",
                  message: "已新增人工回归用例",
                },
              ],
            }),
          ),
        );
      if (
        url === "/api/fact-reports/20/intelligent-regression/apply-automation"
      )
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              target_product_version_id: 8,
              target_product_version: "EVT2",
              results: [
                {
                  kind: "new",
                  id: 2,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 901,
                  case_number: "REG-000901",
                  automation_test_case_id: 501,
                  automation_case_number: "AUTO-000501",
                  validation_status: "passed",
                  validation_message: "",
                  manual_review_status: "confirmed",
                  manual_reviewed_at: "2026-12-01T09:00:00Z",
                  manual_review_source: "intelligent_regression_apply",
                  automation_record_created: true,
                  applied_at: "2026-12-01T09:00:00Z",
                  source_record_created: true,
                  next_step: "",
                  message: "已新增自动化回归用例",
                },
              ],
            }),
          ),
        );
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像启动"));
  fireEvent.click(checkbox("录像完整性"));
  fireEvent.click(screen.getByRole("button", { name: "加入用例表" }));

  const dialog = await screen.findByRole("dialog", { name: "加入回归用例" });
  expect(within(dialog).getByText(/1 条人工建议/)).toBeTruthy();
  expect(within(dialog).getByText(/1 条自动化建议/)).toBeTruthy();
  fireEvent.change(
    within(dialog).getByRole("combobox", { name: "目标产品版本" }),
    { target: { value: "8" } },
  );
  fireEvent.click(within(dialog).getByRole("button", { name: "确认加入" }));

  await waitFor(() => {
    expect(checkbox("录像启动").disabled).toBe(true);
    expect(checkbox("录像完整性").disabled).toBe(true);
  });
  const manualCall = calls.find((call) => call.url.endsWith("/apply-manual"));
  const automationCall = calls.find((call) =>
    call.url.endsWith("/apply-automation"),
  );
  expect(manualCall?.method).toBe("POST");
  expect(automationCall?.method).toBe("POST");
  expect(JSON.parse(manualCall?.body ?? "{}").items).toEqual([
    { kind: "new", id: 1 },
  ]);
  expect(JSON.parse(automationCall?.body ?? "{}").items).toEqual([
    { kind: "new", id: 2 },
  ]);
  expect(screen.getByText(/本次新增 2 条/)).toBeTruthy();
  expect(screen.getByText(/技术校验：通过/)).toBeTruthy();
});

test("T19 applies only selected automation recommendations and displays human review separately from validation", async () => {
  const calls: Array<{ url: string; method: string; body: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({
        url,
        method: init?.method ?? "GET",
        body: typeof init?.body === "string" ? init.body : "",
      });
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (
        url === "/api/fact-reports/20/intelligent-regression/apply-automation"
      )
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              target_product_version_id: 8,
              target_product_version: "EVT2",
              results: [
                {
                  kind: "new",
                  id: 2,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 901,
                  case_number: "REG-000901",
                  automation_test_case_id: 501,
                  automation_case_number: "AUTO-000501",
                  validation_status: "failed",
                  validation_message: "缺少可断言的预期信号",
                  manual_review_status: "confirmed",
                  manual_reviewed_at: "2026-12-01T09:00:00Z",
                  manual_review_source: "intelligent_regression_apply",
                  automation_record_created: true,
                  applied_at: "2026-12-01T09:00:00Z",
                  source_record_created: true,
                  next_step: "",
                  message: "已保存自动化资产，但技术校验未通过",
                },
              ],
            }),
          ),
        );
      return Promise.resolve(
        new Response(JSON.stringify({ detail: "unexpected request" }), {
          status: 404,
        }),
      );
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像完整性"));
  fireEvent.click(screen.getByRole("button", { name: "加入用例表" }));

  const dialog = await screen.findByRole("dialog", {
    name: "加入回归用例",
  });
  expect(within(dialog).getByText(/0 条人工建议/)).toBeTruthy();
  expect(within(dialog).getByText(/1 条自动化建议/)).toBeTruthy();
  const targetVersion = within(dialog).getByRole("combobox", {
    name: "目标产品版本",
  }) as HTMLSelectElement;
  fireEvent.change(targetVersion, { target: { value: "8" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "确认加入" }));

  await waitFor(() =>
    expect(
      screen.getByText(/技术校验：失败 · 缺少可断言的预期信号/),
    ).toBeTruthy(),
  );
  expect(screen.getByText(/人工确认：已确认/)).toBeTruthy();
  expect(screen.getByText(/来源：智能回归建议应用/)).toBeTruthy();
  expect(screen.getByText(/自动化用例：AUTO-000501（ID #501）/)).toBeTruthy();
  expect(screen.getByText(/技术校验失败 1 条/)).toBeTruthy();
  expect(checkbox("录像完整性").disabled).toBe(true);
  expect(checkbox("录像启动").disabled).toBe(false);

  const applyCall = calls.find(
    (item) =>
      item.url ===
      "/api/fact-reports/20/intelligent-regression/apply-automation",
  );
  expect(applyCall?.method).toBe("POST");
  expect(JSON.parse(applyCall?.body ?? "{}")).toEqual({
    target_product_version_id: 8,
    software_version: "",
    items: [{ kind: "new", id: 2 }],
  });
});

test("T19 failed automation application remains selected and retryable", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (
        url === "/api/fact-reports/20/intelligent-regression/apply-automation"
      )
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              target_product_version_id: 8,
              target_product_version: "EVT2",
              results: [
                {
                  kind: "new",
                  id: 2,
                  status: "failed",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: null,
                  case_number: null,
                  automation_test_case_id: null,
                  automation_case_number: null,
                  validation_status: null,
                  validation_message: "",
                  manual_review_status: null,
                  manual_reviewed_at: null,
                  manual_review_source: "",
                  automation_record_created: false,
                  applied_at: null,
                  failed_at: "2026-12-01T09:00:00Z",
                  failure_stage: "建议来源映射写入",
                  source_record_created: false,
                  next_step: "检查数据库后重新选择本条建议并重试。",
                  message: "来源与自动化资产已回滚，未创建孤立记录。",
                },
              ],
            }),
          ),
        );
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像完整性"));
  fireEvent.click(screen.getByRole("button", { name: "加入用例表" }));
  const dialog = await screen.findByRole("dialog", {
    name: "加入回归用例",
  });
  fireEvent.change(
    within(dialog).getByRole("combobox", { name: "目标产品版本" }),
    { target: { value: "8" } },
  );
  fireEvent.click(within(dialog).getByRole("button", { name: "确认加入" }));

  expect(await screen.findByText("加入失败 · 建议来源映射写入")).toBeTruthy();
  expect(checkbox("录像完整性").checked).toBe(true);
  expect(checkbox("录像完整性").disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: /录像完整性/ }));
  expect(screen.getByText(/检查数据库后重新选择本条建议并重试/)).toBeTruthy();
  expect(screen.getByText(/是否创建自动化资产：否/)).toBeTruthy();
});

test("T20 mixed application selects an existing group and retains failed automation assets for later validation", async () => {
  const calls: Array<{ url: string; method: string; body: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      const body = typeof init?.body === "string" ? init.body : "";
      calls.push({ url, method, body });
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: 1,
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (url.startsWith("/api/product-versions/8/test-groups?"))
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 88,
                  product_version_id: 8,
                  name: "指定回归组",
                  description: "",
                  hidden: false,
                  source_test_case_count: 0,
                  automation_test_case_count: 0,
                  data_package_assignment_count: 0,
                  created_at: "",
                  updated_at: "",
                },
              ],
              page: 1,
              page_size: 100,
              total: 1,
            }),
          ),
        );
      if (
        url === "/api/fact-reports/20/intelligent-regression/apply-test-group"
      )
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              test_group_id: 88,
              test_group_name: "指定回归组",
              target_product_version_id: 8,
              target_product_version: "EVT2",
              automation_action: "add",
              manual_results: [
                {
                  kind: "new",
                  id: 1,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 301,
                  case_number: "REG-000301",
                  applied_at: "2026-12-01T09:00:00Z",
                  source_record_created: true,
                  next_step: "",
                  message: "已加入测试组",
                  test_group_status: "added",
                },
              ],
              automation_results: [
                {
                  kind: "new",
                  id: 2,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 302,
                  case_number: "REG-000302",
                  automation_test_case_id: 402,
                  automation_case_number: "AUTO-000402",
                  applied_at: "2026-12-01T09:00:00Z",
                  validation_status: "failed",
                  validation_message: "缺少可判定的预期信号",
                  manual_review_status: "confirmed",
                  manual_reviewed_at: "2026-12-01T09:00:00Z",
                  manual_review_source: "intelligent_regression_apply",
                  source_record_created: true,
                  automation_record_created: true,
                  next_step: "校验通过后自动加入测试组",
                  message: "资产已保留，等待技术校验",
                  test_group_status: "pending_validation",
                },
              ],
              deferred_automation: [],
            }),
          ),
        );
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像启动"));
  fireEvent.click(checkbox("录像完整性"));
  fireEvent.click(screen.getByRole("button", { name: "加入指定测试组" }));
  const dialog = await screen.findByRole("dialog", { name: "加入指定测试组" });
  fireEvent.change(
    within(dialog).getByRole("combobox", { name: "目标测试组" }),
    {
      target: { value: "88" },
    },
  );
  fireEvent.click(
    within(dialog).getByRole("radio", {
      name: /确认加入自动化资产，并在技术校验通过后加入测试组/,
    }),
  );
  fireEvent.click(
    within(dialog).getByRole("button", { name: "确认应用到测试组" }),
  );

  await waitFor(() =>
    expect(screen.getByText(/测试组「指定回归组」/)).toBeTruthy(),
  );
  expect(screen.getByText(/1 条待技术校验/)).toBeTruthy();
  expect(
    screen.getByText(/技术校验：失败 · 缺少可判定的预期信号/),
  ).toBeTruthy();
  expect(checkbox("录像启动").disabled).toBe(true);
  expect(checkbox("录像完整性").disabled).toBe(true);
  const applyCall = calls.find(
    (item) =>
      item.url ===
      "/api/fact-reports/20/intelligent-regression/apply-test-group",
  );
  expect(applyCall?.method).toBe("POST");
  expect(JSON.parse(applyCall?.body ?? "{}")).toEqual({
    test_group_id: 88,
    manual_items: [{ kind: "new", id: 1 }],
    automation_items: [{ kind: "new", id: 2 }],
    automation_action: "add",
  });
});

test("T20 deferring automation still applies manual recommendations and keeps deferred rows selected", async () => {
  const calls: Array<{ url: string; body: string }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? init.body : "";
      calls.push({ url, body });
      if (url === "/api/projects/1")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: 1,
              product_versions: [
                {
                  id: 8,
                  project_id: 1,
                  version: "EVT2",
                  name: "工程验证版",
                  description: "",
                  ai_context: "",
                  created_at: "",
                  updated_at: "",
                },
              ],
            }),
          ),
        );
      if (url.startsWith("/api/product-versions/8/test-groups?"))
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: 88,
                  product_version_id: 8,
                  name: "指定回归组",
                  description: "",
                  hidden: false,
                  source_test_case_count: 0,
                  automation_test_case_count: 0,
                  data_package_assignment_count: 0,
                  created_at: "",
                  updated_at: "",
                },
              ],
              page: 1,
              page_size: 100,
              total: 1,
            }),
          ),
        );
      if (
        url === "/api/fact-reports/20/intelligent-regression/apply-test-group"
      )
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: 1,
              main_report_id: 20,
              test_group_id: 88,
              test_group_name: "指定回归组",
              target_product_version_id: 8,
              target_product_version: "EVT2",
              automation_action: "defer",
              manual_results: [
                {
                  kind: "new",
                  id: 1,
                  status: "applied",
                  target_product_version_id: 8,
                  target_product_version: "EVT2",
                  source_test_case_id: 301,
                  case_number: "REG-000301",
                  applied_at: "2026-12-01T09:00:00Z",
                  source_record_created: true,
                  next_step: "",
                  message: "已加入测试组",
                  test_group_status: "added",
                },
              ],
              automation_results: [],
              deferred_automation: [{ kind: "new", id: 2 }],
            }),
          ),
        );
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );

  render(<V030RegressionResult result={result()} />);
  fireEvent.click(checkbox("录像启动"));
  fireEvent.click(checkbox("录像完整性"));
  fireEvent.click(screen.getByRole("button", { name: "加入指定测试组" }));
  const dialog = await screen.findByRole("dialog", { name: "加入指定测试组" });
  fireEvent.change(
    within(dialog).getByRole("combobox", { name: "目标测试组" }),
    {
      target: { value: "88" },
    },
  );
  fireEvent.click(
    within(dialog).getByRole("radio", {
      name: /暂不加入自动化（不创建自动化资产，仅处理人工建议）/,
    }),
  );
  fireEvent.click(
    within(dialog).getByRole("button", { name: "确认应用到测试组" }),
  );

  await waitFor(() =>
    expect(screen.getByText(/1 条自动化建议已暂缓且未创建资产/)).toBeTruthy(),
  );
  expect(checkbox("录像启动").disabled).toBe(true);
  expect(checkbox("录像完整性").checked).toBe(true);
  expect(checkbox("录像完整性").disabled).toBe(false);
  const applyCall = calls.find(
    (item) =>
      item.url ===
      "/api/fact-reports/20/intelligent-regression/apply-test-group",
  );
  expect(JSON.parse(applyCall?.body ?? "{}")).toEqual({
    test_group_id: 88,
    manual_items: [{ kind: "new", id: 1 }],
    automation_items: [{ kind: "new", id: 2 }],
    automation_action: "defer",
  });
});

test("T21 failed membership exposes saved IDs and retries just the original group item", async () => {
  const data = result();
  const application = {
    target_product_version_id: 8,
    target_product_version: "EVT2",
    target_test_group_id: 88,
    source_test_case_id: 302,
    case_number: "REG-000302",
    automation_test_case_id: 402,
    automation_case_number: "AUTO-000402",
    applied_at: "2026-12-01T09:00:00Z",
    validation_status: "passed" as const,
    manual_review_status: "confirmed" as const,
    test_group_status: "failed" as const,
  };
  data.candidates[1].application = application;
  data.candidates[1].application_failure = {
    kind: "new",
    id: 2,
    target_product_version_id: 8,
    target_product_version: "EVT2",
    target_test_group_id: 88,
    source_test_case_id: 302,
    automation_test_case_id: 402,
    source_record_created: true,
    automation_record_created: true,
    failure_stage: "测试组关系写入",
    message: "正式资产已保存，但测试组关系写入失败：数据库异常",
    next_step: "仅重试原测试组关联。",
    failed_at: "2026-12-01T09:00:01Z",
  };
  data.candidates[0].application = {
    target_product_version_id: 8,
    target_product_version: "EVT2",
    target_test_group_id: 88,
    source_test_case_id: 301,
    case_number: "REG-000301",
    applied_at: "2026-12-01T09:00:00Z",
    test_group_status: "added",
  };
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    expect(String(input)).toBe(
      "/api/fact-reports/20/intelligent-regression/apply-test-group",
    );
    expect(JSON.parse(String(init?.body))).toEqual({
      test_group_id: 88,
      manual_items: [],
      automation_items: [{ kind: "new", id: 2 }],
      automation_action: "add",
    });
    return Promise.resolve(
      new Response(
        JSON.stringify({
          project_id: 1,
          main_report_id: 20,
          test_group_id: 88,
          test_group_name: "原测试组",
          target_product_version_id: 8,
          target_product_version: "EVT2",
          automation_action: "add",
          manual_results: [],
          automation_results: [
            {
              ...application,
              kind: "new",
              id: 2,
              status: "already_applied",
              test_group_status: "added",
              source_record_created: true,
              automation_record_created: true,
              message: "已加入目标测试组，未重复创建正式资产。",
              next_step: "",
            },
          ],
          deferred_automation: [],
        }),
      ),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<V030RegressionResult result={data} />);
  expect(screen.getAllByText("已加入 · EVT2")).toHaveLength(1);
  expect(screen.getByText("加入失败 · 测试组关系写入")).toBeTruthy();
  expect(checkbox("录像完整性").disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: /录像完整性/ }));
  expect(screen.getByText("已建来源用例 ID：#302")).toBeTruthy();
  expect(screen.getByText("已建自动化用例 ID：#402")).toBeTruthy();
  expect(screen.getByText("原目标测试组 ID：#88")).toBeTruthy();
  expect(screen.getByText(/仅重试原测试组关联/)).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "重试未完成步骤 新增 #2" }),
  );
  await waitFor(() =>
    expect(screen.getAllByText("已加入 · EVT2")).toHaveLength(2),
  );
  expect(screen.queryByText("加入失败 · 测试组关系写入")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "重试未完成步骤 新增 #2" }),
  ).toBeNull();
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

test("T21 pending validation stays distinct from failure and refresh reflects completed authorization", () => {
  const data = result();
  const application = {
    target_product_version_id: 8,
    target_product_version: "EVT2",
    target_test_group_id: 88,
    source_test_case_id: 302,
    case_number: "REG-000302",
    automation_test_case_id: 402,
    automation_case_number: "AUTO-000402",
    applied_at: "2026-12-01T09:00:00Z",
    validation_status: "failed" as const,
    validation_message: "缺少可判定的信号",
    test_group_status: "pending_validation" as const,
  };
  data.candidates[1].application = application;
  const view = render(<V030RegressionResult result={data} />);
  expect(screen.getByText("已保存，待校验 · EVT2")).toBeTruthy();
  expect(screen.getByText(/技术校验：失败 · 缺少可判定的信号/)).toBeTruthy();
  expect(screen.queryByText(/加入失败 ·/)).toBeNull();
  expect(screen.queryByRole("button", { name: /重试未完成步骤/ })).toBeNull();
  expect(checkbox("录像完整性").disabled).toBe(true);
  const refreshed = result();
  refreshed.candidates[1].application = {
    ...application,
    validation_status: "passed",
    validation_message: "",
    test_group_status: "added",
  };
  view.rerender(<V030RegressionResult result={refreshed} />);
  expect(screen.getByText("已加入 · EVT2")).toBeTruthy();
  expect(screen.queryByText("已保存，待校验 · EVT2")).toBeNull();
});
