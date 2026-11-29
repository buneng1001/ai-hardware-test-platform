import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { ReportHistoryItem } from "./factReportsApi";
import {
  callsOf,
  factReport,
  openReportView,
  reportAttachmentSummary,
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

test("最终报告按测试报告结构展示项目总览、测试条件、实际结果和备注", async () => {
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
  const moduleDetails = dialog.querySelector("#rpt-module-software-1-1");
  expect(moduleDetails).not.toBeNull();
  expect(
    within(dialog).getByRole("heading", { name: "测试项目总览" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "一、软件功能测试" }),
  ).toBeVisible();
  expect(
    within(dialog).getByText("试验条件", { selector: "th" }),
  ).toBeVisible();
  expect(
    within(dialog).getByText("试验结果", { selector: "th" }),
  ).toBeVisible();
  expect(within(dialog).getByText("备注", { selector: "th" })).toBeVisible();
  expect(within(dialog).getByText("前置条件")).toBeVisible();
  expect(within(dialog).getByText("测试步骤")).toBeVisible();
  expect(within(dialog).getByText("预期结果")).toBeVisible();
  expect(
    within(moduleDetails as HTMLElement).getByText(
      "检测到视频丢帧，未满足用例预期。",
    ),
  ).toBeVisible();
  expect(
    within(moduleDetails as HTMLElement).getByText(
      "需要进一步确认异常出现的时间段。",
    ),
  ).toBeVisible();
  expect(within(dialog).queryByText("record:0:0")).toBeNull();
});

test("过期在线报告仍可查看和下载，并明确提示不会自动改写", async () => {
  stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5, "stale")],
    reports: { 5: factReport({ lifecycle_status: "stale" }) },
  });
  await openReportView();
  expect(await screen.findByText("在线报告已过期")).toBeVisible();

  fireEvent.click(screen.getByRole("button", { name: "预览最新报告（HTML）" }));
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });
  expect(
    within(dialog).getByText(/该在线报告已过期，仍可查看和下载/),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("link", { name: "下载 HTML 报告" }),
  ).toHaveAttribute("href", "/api/fact-reports/5.html");
  expect(
    within(dialog).getByRole("link", { name: "下载纯文字报告" }),
  ).toHaveAttribute("href", "/api/fact-reports/5.txt");
});

test("报告预览不展示附件附录或附件清理管理区，原始附件数据不被自动删除", async () => {
  const fetchMock = stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: {
      5: factReport({ attachment_summary: reportAttachmentSummary() }),
    },
  });
  await openReportView();
  fireEvent.click(
    await screen.findByRole("button", { name: "预览最新报告（HTML）" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "报告 #5 HTML 预览",
  });

  expect(
    within(dialog).queryByRole("heading", {
      name: "附件证据（来自已选测试记录）",
    }),
  ).toBeNull();
  expect(
    within(dialog).queryByRole("heading", { name: "已使用附件" }),
  ).toBeNull();
  expect(dialog.querySelector(".prototype-report-attachment-tools")).toBeNull();
  expect(within(dialog).queryByText(/shot\\.png/)).toBeNull();
  expect(
    within(dialog).queryByRole("button", { name: "清理已使用附件" }),
  ).toBeNull();
  expect(
    callsOf(fetchMock).some(
      ([input, init]) =>
        String(input).includes("/used-attachments") &&
        init?.method === "DELETE",
    ),
  ).toBe(false);
  expect(
    within(dialog).getByRole("link", { name: "下载 HTML 报告" }),
  ).toBeVisible();
});
test("删除在线报告前展示影响，且不删除执行、人工记录或数据包", async () => {
  const fetchMock = stubReportApi({
    ...baseState(),
    history: [reportHistoryItem(5)],
    reports: { 5: factReport() },
  });
  await openReportView();
  await screen.findByText(/^报告 #5 · 生成时间/);

  fireEvent.click(screen.getByRole("button", { name: "删除在线报告" }));
  const dialog = await screen.findByRole("dialog", {
    name: "删除在线报告影响",
  });
  expect(dialog).toHaveTextContent("不删除自动化执行记录、人工记录、数据包");
  fireEvent.click(
    within(dialog).getByRole("button", { name: "确认删除在线报告" }),
  );

  expect(
    await screen.findByText(
      "在线报告已删除；自动化执行、人工记录和数据包不受影响。",
    ),
  ).toBeVisible();
  expect(await screen.findByText("尚无在线报告")).toBeVisible();
  expect(
    callsOf(fetchMock).some(
      ([input, init]) =>
        String(input) === "/api/fact-reports/5" && init?.method === "DELETE",
    ),
  ).toBe(true);
});

test("报告与历史记录只列最终报告并支持查找", async () => {
  // 历史里混着执行记录和人工批次，列表只保留最终报告。
  const historyItems: ReportHistoryItem[] = [
    reportHistoryItem(5),
    {
      record_type: "automation_execution",
      id: 3,
      label: "自动化执行 #3",
      status: "completed",
      occurred_at: "2026-10-30T09:00:00+00:00",
    },
    {
      record_type: "manual_result",
      id: 1,
      label: "人工记录批次 #1",
      status: "recorded",
      occurred_at: "2026-10-30T08:00:00+00:00",
    },
  ];
  const fetchMock = stubReportApi({
    ...baseState(),
    history: historyItems,
    reports: { 5: factReport() },
  });
  await openReportView();
  await screen.findByText(/^报告 #5 · 生成时间/);

  fireEvent.click(screen.getByRole("button", { name: "查看报告列表" }));
  const dialog = await screen.findByRole("dialog", {
    name: "历史报告列表",
  });
  expect(within(dialog).getByText("最终报告 #5")).toBeVisible();
  // 自动化执行和人工批次不再出现在最终报告列表里。
  expect(within(dialog).queryByText("自动化执行 #3")).toBeNull();
  expect(within(dialog).queryByText("人工记录批次 #1")).toBeNull();

  fireEvent.change(within(dialog).getByLabelText("查找最终报告"), {
    target: { value: "回归" },
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "查找" }));

  await waitFor(() =>
    expect(
      callsOf(fetchMock).some(([input]) => {
        const url = new URL(String(input), "http://local");
        return (
          url.pathname.endsWith("/report-history") &&
          url.searchParams.get("query") === "回归"
        );
      }),
    ).toBe(true),
  );
});
