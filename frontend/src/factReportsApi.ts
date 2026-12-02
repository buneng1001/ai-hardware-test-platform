import { jsonHeaders, request } from "./apiClient";
import type { AiErrorDetail } from "./aiSettingsApi";

export type FactReportSnapshotRecord = {
  case_number: string;
  title: string;
  module: string;
  test_item: string;
  priority?: string;
  preconditions?: string;
  input?: string;
  steps?: string;
  expected_result?: string;
  test_type?: string;
  case_type?: string;
  source: string;
  status: string;
  message: string;
  notes?: string;
  executed_at: string | null;
  result_consistency?: string;
  source_test_case_id?: number | null;
  source_import_record_id?: number | null;
  source_filename?: string;
  test_environment?: string;
  pre_test_notes?: string;
  planned_execution_time?: string;
  data_packages?: Array<{ id?: number; name?: string; filename?: string }>;
  execution_started_at?: string | null;
  execution_completed_at?: string | null;
};

export type HistoricalReportSnapshot = {
  report_id: number;
  product_version: string;
  test_group: string;
  generated_at: string;
  statistics_snapshot: {
    scope_overview: FactReportSnapshot["scope_overview"];
    pass_rate: FactReportSnapshot["pass_rate"];
    stage_progress: FactReportSnapshot["stage_progress"];
    module_summary?: FactReportSnapshot["module_summary"];
  };
};

export type HistoricalReportOption = {
  id: number;
  product_version: string;
  test_group: string;
  created_at: string;
  overall: PassRateBlock;
};

export type FactReportTestItem = {
  number: string;
  name: string;
  conclusion: string;
  consistency_note?: string;
  environment: string;
  technical_requirements: string;
  trial_period: string;
  preparation: string;
  records: FactReportSnapshotRecord[];
};

export type FactReportDomainSection = {
  key: string;
  number: string;
  numeral: string;
  name: string;
  modules: Array<{
    number: string;
    name: string;
    items: FactReportTestItem[];
  }>;
};

export type FactReportSnapshot = {
  historical_reports?: HistoricalReportSnapshot[];
  /** 纯硬件使用参考领域；Web、App、软硬件项目沿用来源模块与测试项目层级。 */
  report_sections?: FactReportDomainSection[];
  basic_information: {
    project_name: string;
    product_name: string;
    product_version: string;
    product_version_name?: string;
    project_description?: string;
    product_version_description?: string;
    version_ai_context?: string;
    test_group: string;
    generated_at: string;
    contains: string;
    automation_execution: {
      id: number;
      execution_number: number;
      status: string;
      execution_mode: string;
      started_at: string;
      completed_at: string | null;
    } | null;
    manual_batches: Array<{
      id: number;
      batch_number: number;
      created_at: string;
    }>;
    /** 产品画像：报告开头用它说明“测的是什么”。 */
    product_profile?: {
      physical_keys: number;
      indicator_lights: number;
      cameras: number;
      microphone: boolean;
      buzzer: boolean;
      interfaces: string;
      test_environment: string;
      platform: "none" | "web" | "app" | "hardware_software";
      web_url: string;
      app_package: string;
    } | null;
  };
  warnings: string[];
  stage_progress: { conclusion: string; basis: string[] };
  ai_analysis: { status: string; message: string };
  scope_overview: {
    original_case_count: number;
    module_count: number;
    automation_case_count: number;
    manual_case_count: number;
    counts: Record<string, number>;
  };
  /** 通过率只按已执行用例计算：通过 /（通过+失败+阻塞）。 */
  pass_rate: {
    overall: PassRateBlock;
    automation: PassRateBlock;
    manual: PassRateBlock;
  };
  /** 需要单独列出的问题用例，带实际结果。 */
  issues: {
    failed: FactReportIssue[];
    blocked: FactReportIssue[];
    not_executed: FactReportIssue[];
  };
  /** 按模块汇总，用于报告开头的汇总表。 */
  module_summary: Array<{
    name: string;
    conclusion: string;
    counts: Record<string, number>;
    pass_rate: PassRateBlock;
  }>;
  modules: Array<{
    name: string;
    conclusion: string;
    counts: Record<string, number>;
    records: FactReportSnapshotRecord[];
  }>;
  cross_module_issues: Array<{ case_number: string; message: string }>;
};

export type PassRateBlock = {
  tested: number;
  passed: number;
  failed: number;
  blocked: number;
  not_executed: number;
  total: number;
  rate: number | null;
};

export type FactReportIssue = {
  case_number: string;
  title: string;
  module: string;
  source: string;
  status: string;
  actual_result: string;
};

export type FactReport = {
  id: number;
  project_id?: number;
  test_group_id: number;
  product_version_id: number;
  automation_execution_id: number | null;
  manual_batch_ids: number[];
  created_at: string;
  historical_report_ids?: number[];
  lifecycle_status: "current" | "stale" | "superseded";
  attachment_summary: ReportAttachmentSummary;
  snapshot: FactReportSnapshot;
  analysis: ReportAnalysis;
};

export type ReportAttachment = {
  id: number | null;
  filename: string;
  content_type: string;
  size_bytes: number;
  storage_status: "stored" | "cleaned";
  usage_status: "used";
};

export type ReportAttachmentSummary = {
  attachment_count: number;
  total_size_bytes: number;
  attachments: ReportAttachment[];
};

export type ReportAttachmentCleanupImpact = ReportAttachmentSummary & {
  report_id: number;
  message: string;
};

export type ReportHistoryItem = {
  record_type: "automation_execution" | "manual_result" | "fact_report";
  id: number;
  label: string;
  status: string;
  occurred_at: string;
};

export type ReportTestDirection = {
  dimension: string;
  priority: "high" | "medium" | "low";
  title: string;
  coverage_gap: string;
  risk: string;
  direction: string;
  evidence_refs: string[];
};

export type ReportAnalysis = {
  status: string;
  message: string;
  output: {
    risks: { content: string; evidence_refs: string[] }[];
    additional_verifications: { content: string; evidence_refs: string[] }[];
    regression_recommendations: { content: string; evidence_refs: string[] }[];
    test_directions?: ReportTestDirection[] | null;
    stage_recommendation: {
      suggestion: string;
      content: string;
      evidence_refs: string[];
    };
    verified_strengths?: { content: string; evidence_refs: string[] }[];
    quality_status?: "met" | "conditional" | "not_met" | "undetermined" | null;
    overall_evaluation?: {
      main_issues: { content: string; evidence_refs: string[] }[];
      quality_risks: { content: string; evidence_refs: string[] }[];
      next_steps: { content: string; evidence_refs: string[] }[];
    } | null;
  } | null;
  error?: AiErrorDetail | null;
  run_id?: number | null;
  fingerprint?: string | null;
  stage?: string | null;
  elapsed_ms?: number | null;
  reused?: boolean;
  stopping?: boolean;
  progress?: {
    invocation_id: string;
    status: string;
    started_at: string;
    phase: string;
    completed_batches: number | null;
    total_batches: number | null;
    saved_units: number;
  } | null;
};

export function listHistoricalFactReports(groupId: number) {
  return request<{ items: HistoricalReportOption[] }>(
    `/api/test-groups/${groupId}/historical-fact-reports`,
    { cache: "no-store" },
  );
}

export type RegressionAuxiliaryReportOption = {
  id: number;
  product_version: string;
  test_group: string;
  created_at: string;
  analysis_status: string;
};

export function listRegressionAuxiliaryReports(reportId: number) {
  return request<{ items: RegressionAuxiliaryReportOption[] }>(
    `/api/fact-reports/${reportId}/regression-auxiliary-options`,
    { cache: "no-store" },
  );
}

export function validateRegressionAuxiliaryReports(
  reportId: number,
  reportIds: number[],
) {
  return request<{ report_ids: number[] }>(
    `/api/fact-reports/${reportId}/regression-auxiliary-validation`,
    {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ report_ids: reportIds }),
    },
  );
}

export type RegressionEvidence = { report_id: number; evidence_ref: string };
export type RegressionExplanation = {
  content: string;
  evidence_refs: RegressionEvidence[];
};
export type RegressionApplicationSummary = {
  target_product_version_id: number;
  target_product_version: string;
  source_test_case_id: number;
  case_number: string;
  applied_at: string;
  automation_test_case_id?: number | null;
  automation_case_number?: string | null;
  validation_status?: "unvalidated" | "passed" | "failed" | null;
  validation_message?: string;
  manual_review_status?: "pending" | "confirmed" | null;
  manual_reviewed_at?: string | null;
  manual_review_source?: string;
  target_test_group_id?: number | null;
  test_group_status?: "added" | "pending_validation" | "failed" | null;
};
export type RegressionApplicationFailure = {
  kind: "existing" | "new";
  id: number;
  target_product_version_id: number;
  target_product_version: string;
  failure_stage: string;
  message: string;
  source_record_created: boolean;
  automation_record_created?: boolean;
  next_step: string;
  failed_at: string;
  target_test_group_id?: number | null;
  source_test_case_id?: number | null;
  automation_test_case_id?: number | null;
};
export type RegressionManualApplyItem = {
  kind: "existing" | "new";
  id: number;
};
export type RegressionManualApplyItemResult = {
  kind: "existing" | "new";
  id: number;
  status: "applied" | "already_applied" | "failed";
  target_product_version_id: number;
  target_product_version: string;
  source_test_case_id: number | null;
  case_number: string | null;
  applied_at: string | null;
  automation_test_case_id?: number | null;
  automation_case_number?: string | null;
  validation_status?: "unvalidated" | "passed" | "failed" | null;
  validation_message?: string;
  manual_review_status?: "pending" | "confirmed" | null;
  manual_reviewed_at?: string | null;
  manual_review_source?: string;
  automation_record_created?: boolean;
  message: string;
  failure_stage?: string | null;
  source_record_created: boolean;
  next_step: string;
  failed_at?: string | null;
  target_test_group_id?: number | null;
  test_group_status?:
    "added" | "already_in_group" | "pending_validation" | "failed";
};
export type RegressionManualApplyResult = {
  project_id: number;
  main_report_id: number;
  target_product_version_id: number;
  target_product_version: string;
  results: RegressionManualApplyItemResult[];
};

export type RegressionTestGroupApplyResult = {
  project_id: number;
  main_report_id: number;
  test_group_id: number;
  test_group_name: string;
  target_product_version_id: number;
  target_product_version: string;
  automation_action: "add" | "defer";
  manual_results: RegressionManualApplyItemResult[];
  automation_results: RegressionManualApplyItemResult[];
  deferred_automation: RegressionManualApplyItem[];
};
export type RegressionCandidate = {
  id: number;
  title: string;
  case_type: "manual" | "automation";
  test_type: "回归测试";
  module: string;
  risk_level?: "high" | "medium" | "low" | null;
  priority: "high" | "medium" | "low";
  test_item: string;
  reason: string;
  preconditions: string;
  input: string;
  steps: string;
  expected_result: string;
  sources: RegressionEvidence[];
  completion_status?: "ready" | "needs_details";
  source_findings: (RegressionEvidence & {
    product_version: string;
    finding: string;
  })[];
  application?: RegressionApplicationSummary | null;
  application_failure?: RegressionApplicationFailure | null;
};
export type RegressionExistingCaseRecommendation = {
  id: number;
  case_number: string;
  record_ref?: string;
  title: string;
  module: string;
  source: string;
  status: string;
  priority: "high" | "medium" | "low";
  case_type?: "manual" | "automation" | null;
  test_type?: string;
  test_item?: string;
  preconditions?: string;
  input?: string;
  steps?: string;
  expected_result?: string;
  risk_level?: "high" | "medium" | "low" | null;
  reason: string;
  sources: RegressionEvidence[];
  source_findings: (RegressionEvidence & {
    product_version: string;
    finding: string;
  })[];
  source_recommendation_ids?: string[];
  application?: RegressionApplicationSummary | null;
  application_failure?: RegressionApplicationFailure | null;
};
export type RegressionInheritedRecommendation = {
  source_id: string;
  content: string;
  status: "inherited" | "condition_pending" | "adjusted" | "review_required";
  assessment_note: string;
  evidence_refs: string[];
  related_case_numbers: string[];
  source_findings: (RegressionEvidence & {
    product_version: string;
    finding: string;
  })[];
};

export type IntelligentRegressionProgress = {
  invocation_id: string;
  status: string;
  started_at: string;
  stopping: boolean;
  phase: string;
  current_batch_index: number;
  completed_batches: number;
  total_batches: number | null;
  current_module: string | null;
  stream_response_chars: number;
  stream_event_count: number;
  stream_last_chunk_at: string | null;
};
export type RegressionResult = {
  schema_version: number;
  generation_status: "complete_ai" | "legacy_incomplete";
  project_id: number;
  main_report_id: number;
  main_product_version_id: number;
  auxiliary_report_ids: number[];
  input_fingerprint: string;
  ai_context_fingerprint: string;
  report_fingerprints: Record<string, string>;
  invocation_id: string;
  config_fingerprint: string;
  is_mock: boolean;
  analysis_mode: "inheritance_only" | "incremental_ai" | "mock";
  ai_call_count: number;
  generated_at: string;
  prompt_version: string;
  invocation_status: "completed";
  analysis_sections: {
    regression_necessity: RegressionExplanation;
    impact_analysis: RegressionExplanation;
    execution_strategy: RegressionExplanation;
    execution_readiness: RegressionExplanation;
  } | null;
  key_changes: RegressionExplanation | null;
  inherited_recommendations: RegressionInheritedRecommendation[];
  review_notes: {
    content: string;
    source_findings: (RegressionEvidence & {
      product_version: string;
      finding: string;
    })[];
  }[];
  deferred_targets: {
    module: string;
    title: string;
    reason: string;
    source_findings: (RegressionEvidence & {
      product_version: string;
      finding: string;
    })[];
  }[];
  summary: string;
  modules: string[];
  existing_case_recommendations?: RegressionExistingCaseRecommendation[];
  application_failures?: RegressionApplicationFailure[];

  candidate_count: number;
  candidates: RegressionCandidate[];
};
export function applyManualRegression(
  reportId: number,
  command: {
    target_product_version_id: number;
    items: RegressionManualApplyItem[];
    software_version?: string;
  },
) {
  return request<RegressionManualApplyResult>(
    `/api/fact-reports/${reportId}/intelligent-regression/apply-manual`,
    {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(command),
    },
  );
}

export function applyAutomationRegression(
  reportId: number,
  command: {
    target_product_version_id: number;
    items: RegressionManualApplyItem[];
    software_version?: string;
  },
) {
  return request<RegressionManualApplyResult>(
    `/api/fact-reports/${reportId}/intelligent-regression/apply-automation`,
    {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(command),
    },
  );
}

export function applyRegressionToTestGroup(
  reportId: number,
  command: {
    test_group_id: number;
    manual_items: RegressionManualApplyItem[];
    automation_items: RegressionManualApplyItem[];
    automation_action: "add" | "defer";
  },
) {
  return request<RegressionTestGroupApplyResult>(
    `/api/fact-reports/${reportId}/intelligent-regression/apply-test-group`,
    {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(command),
    },
  );
}

export function getCurrentIntelligentRegression(
  groupId: number | undefined,
  reportId: number | null,
) {
  const base =
    groupId !== undefined
      ? `/api/test-groups/${groupId}`
      : `/api/fact-reports/${reportId}`;
  return request<{ project_id: number; result: RegressionResult | null }>(
    `${base}/intelligent-regression/current`,
    { cache: "no-store" },
  );
}

export function getIntelligentRegressionProgress(reportId: number) {
  return request<IntelligentRegressionProgress | null>(
    `/api/fact-reports/${reportId}/intelligent-regression/progress`,
    { cache: "no-store" },
  );
}

export function getIntelligentRegressionRepeatInfo(
  reportId: number,
  reportIds: number[],
) {
  return request<{
    same_input: boolean;
    has_previous: boolean;
    running_same_operation: boolean;
    occupied_other: boolean;
    active_invocation_id: string | null;
    resume_available: boolean;
    completed_batches: number;
    total_batches: number;
    completed_modules: string[];
    total_modules: number;
  }>("/api/fact-reports/" + reportId + "/intelligent-regression/repeat-info", {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify({ report_ids: reportIds }),
  });
}

export function generateIntelligentRegression(
  reportId: number,
  reportIds: number[],
  force = false,
  resume = false,
) {
  const suffix = force ? "?force=true" : "";
  return request<RegressionResult>(
    "/api/fact-reports/" + reportId + "/intelligent-regression" + suffix,
    {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ report_ids: reportIds, resume }),
    },
  );
}

export function cancelIntelligentRegression(reportId: number) {
  return request<{ stopping: boolean }>(
    "/api/fact-reports/" + reportId + "/intelligent-regression/cancel",
    { method: "POST" },
  );
}
export function createFactReport(
  groupId: number,
  input: {
    automation_execution_id: number | null;
    manual_batch_ids: number[];
    historical_report_ids?: number[];
  },
) {
  return request<FactReport>(`/api/test-groups/${groupId}/fact-reports`, {
    method: "POST",
    headers: jsonHeaders,
    body: JSON.stringify(input),
  });
}

export function getFactReportRepeatInfo(reportId: number) {
  return request<{
    resume_available?: boolean;
    same_input: boolean;
    has_previous: boolean;
    running_same_operation: boolean;
    occupied_other: boolean;
  }>(`/api/fact-reports/${reportId}/analysis/repeat-info`);
}

export function retryFactReportAnalysis(
  reportId: number,
  force = false,
  overwrite = false,
  resumeChoice?: "continue" | "restart",
) {
  const params = new URLSearchParams();
  if (force) {
    params.set("force", "true");
    params.set("overwrite_previous", String(overwrite));
  }
  if (resumeChoice) params.set("resume_choice", resumeChoice);
  const suffix = params.size ? `?${params.toString()}` : "";
  return request<ReportAnalysis>(
    `/api/fact-reports/${reportId}/analysis${suffix}`,
    { method: "POST" },
  );
}

export function cancelFactReportAnalysis(reportId: number) {
  return request<{ cancel_requested: boolean; stopping: boolean }>(
    `/api/fact-reports/${reportId}/analysis/cancel`,
    { method: "POST" },
  );
}

export function getFactReport(reportId: number) {
  return request<FactReport>(`/api/fact-reports/${reportId}`, {
    cache: "no-store",
  });
}

export function getReportHistory(groupId: number, query = "") {
  const suffix = query ? `?query=${encodeURIComponent(query)}` : "";
  return request<{ items: ReportHistoryItem[] }>(
    `/api/test-groups/${groupId}/report-history${suffix}`,
  );
}

export function getReportAttachmentCleanupImpact(reportId: number) {
  return request<ReportAttachmentCleanupImpact>(
    `/api/fact-reports/${reportId}/attachment-cleanup-impact`,
  );
}

export function cleanupReportUsedAttachments(reportId: number) {
  return request<void>(
    `/api/fact-reports/${reportId}/used-attachments?confirm=true`,
    { method: "DELETE" },
  );
}

export function deleteFactReport(reportId: number) {
  return request<void>(`/api/fact-reports/${reportId}`, { method: "DELETE" });
}
