import type {
  FactReport,
  ReportAnalysis,
  ReportHistoryItem,
} from "../factReportsApi";

function fixtureReportSections(
  modules: FactReport["snapshot"]["modules"],
  environment: string,
): NonNullable<FactReport["snapshot"]["report_sections"]> {
  const softwareModules = modules.map((module, moduleIndex) => {
    const grouped = new Map<
      string,
      FactReport["snapshot"]["modules"][number]["records"]
    >();
    module.records.forEach((record) => {
      const itemName =
        record.test_item && record.test_item !== module.name
          ? record.test_item
          : record.title || "未分类测试项目";
      grouped.set(itemName, [...(grouped.get(itemName) ?? []), record]);
    });
    return {
      number: "1." + (moduleIndex + 1),
      name: module.name,
      items: [...grouped.entries()].map(([name, records], itemIndex) => {
        const statuses = new Set(records.map((record) => record.status));
        const conclusion = statuses.has("failed")
          ? "不通过"
          : statuses.has("blocked")
            ? "阻塞"
            : statuses.size === 1 && statuses.has("passed")
              ? "通过"
              : statuses.size === 1 && statuses.has("not_executed")
                ? "未执行"
                : "部分未执行";
        return {
          number: "1." + (moduleIndex + 1) + "." + (itemIndex + 1),
          name,
          conclusion,
          consistency_note: records.some((record) => record.result_consistency)
            ? "自动化与人工结果存在不一致，双方事实记录均已保留。"
            : "",
          environment: environment || "未记录",
          technical_requirements:
            records
              .map((record) => record.case_number)
              .filter(Boolean)
              .join("、") || "未记录",
          trial_period: "未记录",
          preparation:
            records
              .map((record) => record.pre_test_notes)
              .filter(Boolean)
              .join("；") || "未记录",
          records,
        };
      }),
    };
  });

  return [
    {
      key: "software",
      number: "1",
      numeral: "一",
      name: "软件功能测试",
      modules: softwareModules,
    },
    {
      key: "communication",
      number: "2",
      numeral: "二",
      name: "通信与外设测试",
      modules: [],
    },
    {
      key: "stability",
      number: "3",
      numeral: "三",
      name: "稳定性与异常场景测试",
      modules: [],
    },
    {
      key: "firmware",
      number: "4",
      numeral: "四",
      name: "固件与系统专项",
      modules: [],
    },
  ];
}

export function factReport(overrides: Partial<FactReport> = {}): FactReport {
  const base: FactReport = {
    id: 5,
    project_id: 1,
    test_group_id: 21,
    product_version_id: 11,
    automation_execution_id: 3,
    manual_batch_ids: [1],
    created_at: "2026-10-30T10:00:00+00:00",
    lifecycle_status: "current",
    attachment_summary: {
      attachment_count: 0,
      total_size_bytes: 0,
      attachments: [],
    },
    snapshot: {
      basic_information: {
        project_name: "IRIS",
        product_name: "Recorder",
        product_version: "EVT1",
        test_group: "EVT1 基础回归",
        generated_at: "2026-10-30T10:00:00+00:00",
        contains: "自动化和人工结果",
        automation_execution: {
          id: 3,
          execution_number: 3,
          status: "completed",
          execution_mode: "data_driven_simulation",
          started_at: "2026-10-30T09:00:00+00:00",
          completed_at: "2026-10-30T09:00:10+00:00",
        },
        manual_batches: [
          { id: 1, batch_number: 1, created_at: "2026-10-30T09:30:00+00:00" },
        ],
      },
      warnings: [],
      stage_progress: {
        conclusion: "建议暂缓并补充验证",
        basis: ["失败 1 项"],
      },
      ai_analysis: {
        status: "not_configured",
        message: "AI 未配置；事实报告已按确定性记录生成。",
      },
      scope_overview: {
        original_case_count: 2,
        module_count: 1,
        automation_case_count: 1,
        manual_case_count: 1,
        counts: { passed: 0, failed: 1, blocked: 0, not_executed: 1 },
      },
      pass_rate: {
        overall: {
          tested: 1,
          passed: 0,
          failed: 1,
          blocked: 0,
          not_executed: 1,
          total: 2,
          rate: 0,
        },
        automation: {
          tested: 1,
          passed: 0,
          failed: 1,
          blocked: 0,
          not_executed: 0,
          total: 1,
          rate: 0,
        },
        manual: {
          tested: 0,
          passed: 0,
          failed: 0,
          blocked: 0,
          not_executed: 1,
          total: 1,
          rate: null,
        },
      },
      issues: {
        failed: [
          {
            case_number: "SRC-001",
            title: "录制",
            module: "采集",
            source: "自动化",
            status: "failed",
            actual_result: "确定性检查实际结果：video_drop；未满足用例预期。",
          },
        ],
        blocked: [],
        not_executed: [
          {
            case_number: "SRC-002",
            title: "人工检查",
            module: "采集",
            source: "人工",
            status: "not_executed",
            actual_result: "未填写补充说明",
          },
        ],
      },
      module_summary: [
        {
          name: "采集",
          conclusion: "建议暂缓并补充验证",
          counts: { passed: 0, failed: 1, blocked: 0, not_executed: 1 },
          pass_rate: {
            tested: 1,
            passed: 0,
            failed: 1,
            blocked: 0,
            not_executed: 1,
            total: 2,
            rate: 0,
          },
        },
      ],
      modules: [
        {
          name: "采集",
          conclusion: "建议暂缓并补充验证",
          counts: { passed: 0, failed: 1, blocked: 0, not_executed: 1 },
          records: [
            {
              case_number: "SRC-001",
              title: "录制",
              module: "采集",
              test_item: "录制",
              priority: "high",
              preconditions: "设备已充满电，已插入有效 TF 卡。",
              input: "连续录制 60 分钟。",
              steps:
                "1. 启动设备并开始录制。\n2. 连续录制 60 分钟。\n3. 导出文件并检查视频数据。",
              expected_result: "录制文件完整，视频帧率稳定，无异常丢帧。",
              source: "自动化",
              status: "failed",
              message: "检测到视频丢帧，未满足用例预期。",
              notes: "需要进一步确认异常出现的时间段。",
              executed_at: "2026-10-30T09:00:10+00:00",
            },
          ],
        },
      ],
      cross_module_issues: [],
    },
    analysis: {
      status: "not_configured",
      message: "AI 分析未启用",
      output: null,
    },
  };
  const report: FactReport = {
    ...base,
    ...overrides,
    snapshot: {
      ...base.snapshot,
      ...(overrides.snapshot ?? {}),
    },
  };
  report.snapshot.report_sections = fixtureReportSections(
    report.snapshot.modules,
    report.snapshot.basic_information.product_profile?.test_environment ??
      "办公室常温",
  );
  return report;
}

export function reportHistoryItem(
  id: number,
  status = "current",
  occurredAt = "2026-10-30T10:00:00+00:00",
): ReportHistoryItem {
  return {
    record_type: "fact_report",
    id,
    label: `最终报告 #${id}`,
    status,
    occurred_at: occurredAt,
  };
}

export function completedAnalysis(): ReportAnalysis {
  return {
    status: "completed",
    message: "AI 分析已完成",
    output: {
      risks: [
        {
          content: "优先人工复核失败与结果不一致项。",
          evidence_refs: ["stage_progress"],
        },
      ],
      additional_verifications: [
        {
          content: "补充验证录制中断后的文件完整性。",
          evidence_refs: ["module:0"],
        },
      ],
      regression_recommendations: [
        {
          content: "下一版本回归录制恢复用例。",
          evidence_refs: ["record:0:0"],
        },
      ],
      stage_recommendation: {
        suggestion: "请依据已保存事实报告补充验证后，再决定是否推进阶段。",
        content: "阶段建议仅作为参考，不构成强制质量门禁。",
        evidence_refs: ["stage_progress"],
      },
    },
  };
}

export function reportAttachmentSummary(): FactReport["attachment_summary"] {
  return {
    attachment_count: 2,
    total_size_bytes: 3072,
    attachments: [
      {
        id: 20,
        filename: "shot.png",
        content_type: "image/png",
        size_bytes: 2048,
        storage_status: "stored",
        usage_status: "used",
      },
      {
        id: 21,
        filename: "log.txt",
        content_type: "text/plain",
        size_bytes: 1024,
        storage_status: "stored",
        usage_status: "used",
      },
    ],
  };
}
