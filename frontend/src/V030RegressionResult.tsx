import {
  Fragment,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { REGRESSION_OVERVIEW_EXPAND_EVENT } from "./V020PrototypeShared";
import {
  applyAutomationRegression,
  applyManualRegression,
  applyRegressionToTestGroup,
  getFactReport,
  type RegressionApplicationFailure,
  type RegressionApplicationSummary,
  type RegressionManualApplyItemResult,
  type RegressionResult,
} from "./factReportsApi";
import { getProject, type ProductVersion } from "./projectsApi";
import { listTestGroups, type TestGroupSummary } from "./testGroupsApi";
import "./V030RegressionResult.css";

type RegressionObjectType = "existing" | "new";
type ExecutionType = "manual" | "automation";
type RegressionRow = {
  key: string;
  id: number;
  objectType: RegressionObjectType;
  caseNumber: string;
  title: string;
  module: string;
  riskLevel: "high" | "medium" | "low" | null;
  recommendationLevel: "high" | "medium" | "low";
  caseType: ExecutionType;
  testType: string;
  testItem: string;
  reason: string;
  preconditions: string;
  input: string;
  steps: string;
  expectedResult: string;
  sourceFindings: RegressionResult["candidates"][number]["source_findings"];
  application?: RegressionApplicationSummary | null;
  completionStatus: "ready" | "needs_details";
  applicationFailure?: RegressionApplicationFailure | null;
};

const PAGE_SIZE = 20;
const priorityLabels: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};
const riskLabels: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};
const executionLabels: Record<string, string> = {
  manual: "人工",
  automation: "自动化",
};
const objectLabels: Record<RegressionObjectType, string> = {
  existing: "复测",
  new: "新增",
};

function renderSummaryInline(text: string) {
  return text
    .split(/(\*\*[^*]+\*\*)/g)
    .map((part, index) =>
      part.startsWith("**") && part.endsWith("**") ? (
        <strong key={index}>{part.slice(2, -2)}</strong>
      ) : (
        part
      ),
    );
}

/** Render existing Markdown-like presentation markers without changing source wording. */
function renderSummaryContent(summary: string) {
  const lines = summary.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index].trim();
    if (!line) {
      index += 1;
      continue;
    }

    const key = blocks.length;
    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      const content = renderSummaryInline(heading[2]);
      if (heading[1].length === 1) {
        blocks.push(<h3 key={key}>{content}</h3>);
      } else if (heading[1].length === 2) {
        blocks.push(<h4 key={key}>{content}</h4>);
      } else {
        blocks.push(<h5 key={key}>{content}</h5>);
      }
      index += 1;
      continue;
    }

    if (/^-{3,}$/.test(line)) {
      blocks.push(<hr key={key} />);
      index += 1;
      continue;
    }

    if (line.startsWith(">")) {
      blocks.push(
        <blockquote key={key}>
          {renderSummaryInline(line.replace(/^>\s?/, ""))}
        </blockquote>,
      );
      index += 1;
      continue;
    }

    const unordered = line.match(/^[-*•]\s+(.+)$/);
    const ordered = line.match(/^\d+[.、．)）]\s+(.+)$/);
    if (unordered || ordered) {
      const items: string[] = [];
      const pattern = ordered ? /^\d+[.、．)）]\s+(.+)$/ : /^[-*•]\s+(.+)$/;
      let cursor = index;
      while (cursor < lines.length) {
        const current = lines[cursor].trim();
        const match = current.match(pattern);
        if (match) {
          items.push(match[1]);
          cursor += 1;
          continue;
        }
        if (!current && lines[cursor + 1]?.trim().match(pattern)) {
          cursor += 1;
          continue;
        }
        break;
      }
      const children = items.map((item, itemIndex) => (
        <li key={itemIndex}>{renderSummaryInline(item)}</li>
      ));
      blocks.push(
        ordered ? <ol key={key}>{children}</ol> : <ul key={key}>{children}</ul>,
      );
      index = cursor;
      continue;
    }

    if (line.length <= 48 && line.endsWith("：")) {
      blocks.push(<h5 key={key}>{renderSummaryInline(line)}</h5>);
    } else {
      blocks.push(<p key={key}>{renderSummaryInline(line)}</p>);
    }
    index += 1;
  }

  return blocks;
}

export function V030RegressionResult({ result }: { result: RegressionResult }) {
  const [module, setModule] = useState("");
  const [riskLevel, setRiskLevel] = useState("");
  const [recommendationLevel, setRecommendationLevel] = useState("");
  const [caseType, setCaseType] = useState("");
  const [objectType, setObjectType] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [summaryExpanded, setSummaryExpanded] = useState(true);
  const allBox = useRef<HTMLInputElement>(null);
  const [applicationByKey, setApplicationByKey] = useState<
    Record<string, RegressionApplicationSummary>
  >({});
  const [applicationFailureByKey, setApplicationFailureByKey] = useState<
    Record<string, RegressionApplicationFailure | null>
  >({});
  const [applyDialogOpen, setApplyDialogOpen] = useState(false);

  const [applyVersions, setApplyVersions] = useState<ProductVersion[]>([]);
  const [applyVersionsLoading, setApplyVersionsLoading] = useState(false);
  const [applyVersionsError, setApplyVersionsError] = useState("");
  const [applyTargetVersionId, setApplyTargetVersionId] = useState("");
  const [applySoftwareVersion, setApplySoftwareVersion] = useState("");
  const [applyBusy, setApplyBusy] = useState(false);
  const [applyMessage, setApplyMessage] = useState("");
  const [applyError, setApplyError] = useState("");
  const [groupApplyDialogOpen, setGroupApplyDialogOpen] = useState(false);
  const [groupApplyLoading, setGroupApplyLoading] = useState(false);
  const [groupApplyError, setGroupApplyError] = useState("");
  const [applyGroups, setApplyGroups] = useState<
    Array<TestGroupSummary & { product_version: string }>
  >([]);
  const [applyTargetGroupId, setApplyTargetGroupId] = useState("");
  const [groupAutomationAction, setGroupAutomationAction] = useState<
    "add" | "defer" | ""
  >("");

  const existingRecommendations = result.existing_case_recommendations ?? [];
  const rows = useMemo<RegressionRow[]>(() => {
    const existingRows: RegressionRow[] = existingRecommendations.map(
      (item) => ({
        key:
          "existing:" +
          (item.record_ref || item.case_number || "unlinked") +
          ":" +
          item.id,
        id: item.id,
        objectType: "existing",
        caseNumber: item.case_number,
        title: item.title,
        module: item.module,
        riskLevel: item.risk_level ?? null,
        recommendationLevel: item.priority,
        caseType: item.case_type ?? "manual",
        testType: item.test_type ?? "",
        testItem: item.test_item ?? "",
        reason: item.reason,
        preconditions: item.preconditions ?? "",
        input: item.input ?? "",
        steps: item.steps ?? "",
        expectedResult: item.expected_result ?? "",
        sourceFindings: item.source_findings,
        application: item.application ?? null,
        applicationFailure: item.application_failure ?? null,
        completionStatus:
          item.preconditions?.trim() &&
          item.input?.trim() &&
          item.steps?.trim() &&
          item.expected_result?.trim()
            ? "ready"
            : "needs_details",
      }),
    );
    const newRows: RegressionRow[] = result.candidates.map((item) => ({
      key: "new:" + item.id,
      id: item.id,
      objectType: "new",
      caseNumber: "",
      title: item.title,
      module: item.module,
      riskLevel: item.risk_level ?? null,
      recommendationLevel: item.priority,
      caseType: item.case_type,
      testType: item.test_type,
      testItem: item.test_item,
      reason: item.reason,
      preconditions: item.preconditions,
      input: item.input,
      steps: item.steps,
      expectedResult: item.expected_result,
      sourceFindings: item.source_findings,
      application: item.application ?? null,
      applicationFailure: item.application_failure ?? null,
      completionStatus: item.completion_status ?? "ready",
    }));
    return [...existingRows, ...newRows];
  }, [existingRecommendations, result.candidates]);

  const modules = useMemo(
    () => [...new Set(rows.map((item) => item.module))].sort(),
    [rows],
  );
  const matched = useMemo(
    () =>
      rows.filter(
        (item) =>
          (!module || item.module === module) &&
          (!riskLevel ||
            (riskLevel === "unassessed"
              ? item.riskLevel === null
              : item.riskLevel === riskLevel)) &&
          (!recommendationLevel ||
            item.recommendationLevel === recommendationLevel) &&
          (!caseType || item.caseType === caseType) &&
          (!objectType || item.objectType === objectType),
      ),
    [rows, module, riskLevel, recommendationLevel, caseType, objectType],
  );
  const applicationFor = (item: RegressionRow) =>
    applicationByKey[item.key] ?? item.application ?? null;
  const failureFor = (item: RegressionRow) =>
    Object.prototype.hasOwnProperty.call(applicationFailureByKey, item.key)
      ? applicationFailureByKey[item.key]
      : (item.applicationFailure ?? null);
  const canSelect = (item: RegressionRow) =>
    !applicationFor(item) &&
    !failureFor(item)?.target_test_group_id &&
    item.completionStatus === "ready";
  const statusLabel = (item: RegressionRow) => {
    const application = applicationFor(item);
    if (failureFor(item) || !application) return "";
    if (
      application.test_group_status === "pending_validation" ||
      (application.validation_status &&
        application.validation_status !== "passed" &&
        application.test_group_status !== "added")
    )
      return "已保存，待校验";
    return "已加入";
  };
  const selectableMatched = matched.filter(canSelect);
  const selectedRows = rows.filter(
    (item) => selected.has(item.key) && canSelect(item),
  );
  const selectedManualRows = selectedRows.filter(
    (item) => item.caseType === "manual" && item.completionStatus === "ready",
  );
  const selectedAutomationRows = selectedRows.filter(
    (item) =>
      item.caseType === "automation" && item.completionStatus === "ready",
  );

  const pageCount = Math.max(1, Math.ceil(matched.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const visibleRows = matched.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE,
  );
  const allMatched =
    selectableMatched.length > 0 &&
    selectableMatched.every((item) => selected.has(item.key));
  const someMatched = selectableMatched.some((item) => selected.has(item.key));

  useEffect(() => {
    if (allBox.current)
      allBox.current.indeterminate = someMatched && !allMatched;
  }, [someMatched, allMatched]);

  useEffect(() => {
    setSelected(new Set());
    setExpanded(new Set());
    setPage(1);
    setModule("");
    setRiskLevel("");
    setRecommendationLevel("");
    setCaseType("");
    setObjectType("");
    setApplicationByKey({});
    setApplyDialogOpen(false);
    setGroupApplyDialogOpen(false);
    setGroupApplyLoading(false);
    setGroupApplyError("");
    setApplyGroups([]);
    setApplyTargetGroupId("");
    setGroupAutomationAction("");
    setApplicationFailureByKey({});
    setApplyTargetVersionId("");
    setApplySoftwareVersion("");
    setApplyMessage("");
    setApplyError("");
  }, [result.invocation_id]);
  useEffect(() => {
    setSummaryExpanded(true);
  }, [result.invocation_id]);
  useEffect(() => {
    setApplicationByKey({});
    setApplicationFailureByKey({});
  }, [result]);

  useEffect(() => {
    const expandOverview = () => setSummaryExpanded(true);
    window.addEventListener(REGRESSION_OVERVIEW_EXPAND_EVENT, expandOverview);
    return () =>
      window.removeEventListener(
        REGRESSION_OVERVIEW_EXPAND_EVENT,
        expandOverview,
      );
  }, []);

  const resetPageAnd = (setter: (value: string) => void, value: string) => {
    setter(value);
    setPage(1);
  };
  const selectMatched = (checked: boolean) =>
    setSelected((previous) => {
      const next = new Set(previous);
      for (const item of selectableMatched)
        checked ? next.add(item.key) : next.delete(item.key);
      return next;
    });
  const invert = () =>
    setSelected((previous) => {
      const next = new Set(previous);
      for (const item of selectableMatched)
        next.has(item.key) ? next.delete(item.key) : next.add(item.key);
      return next;
    });
  const toggle = (key: string, checked: boolean) =>
    setSelected((previous) => {
      const next = new Set(previous);
      checked ? next.add(key) : next.delete(key);
      return next;
    });
  const toggleExpanded = (key: string) =>
    setExpanded((previous) => {
      const next = new Set(previous);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });

  const [sourceBusy, setSourceBusy] = useState<number | null>(null);
  const [sourceError, setSourceError] = useState<{
    id: number;
    message: string;
  } | null>(null);
  const [preview, setPreview] = useState<number | null>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const sourceButton = useRef<HTMLButtonElement | null>(null);
  const sourceSequence = useRef(0);
  useEffect(
    () => () => {
      ++sourceSequence.current;
    },
    [],
  );
  const openSource = async (id: number, button: HTMLButtonElement) => {
    const sequence = ++sourceSequence.current;
    sourceButton.current = button;
    setSourceBusy(id);
    setSourceError(null);
    try {
      const report = await getFactReport(id);
      if (!report || report.id !== id || !report.snapshot)
        throw new Error("invalid report");
      if (sequence === sourceSequence.current) setPreview(id);
    } catch {
      if (sequence === sourceSequence.current) {
        setSourceError({
          id,
          message:
            "报告 #" + id + " 不存在、不可访问或加载失败；原关联发现仍保留。",
        });
      }
    } finally {
      if (sequence === sourceSequence.current) setSourceBusy(null);
    }
  };

  const openApplyDialog = async () => {
    if (!selectedManualRows.length && !selectedAutomationRows.length) return;
    setApplyDialogOpen(true);
    setApplyVersionsLoading(true);
    setApplyVersionsError("");
    setApplyTargetVersionId("");
    setApplySoftwareVersion("");
    setApplyMessage("");
    setApplyError("");
    try {
      const project = await getProject(result.project_id);
      setApplyVersions(project.product_versions);
      if (!project.product_versions.length)
        setApplyVersionsError(
          "当前项目还没有可选的产品版本，请先创建产品版本。",
        );
    } catch (error) {
      setApplyVersionsError(
        error instanceof Error ? error.message : "产品版本列表加载失败",
      );
    } finally {
      setApplyVersionsLoading(false);
    }
  };

  const acceptApplicationResult = (
    row: RegressionRow,
    item: RegressionManualApplyItemResult,
    groupId?: number,
  ) => {
    setApplicationFailureByKey((previous) => ({
      ...previous,
      [row.key]:
        item.status === "failed"
          ? {
              kind: item.kind,
              id: item.id,
              target_product_version_id: item.target_product_version_id,
              target_product_version: item.target_product_version,
              target_test_group_id: item.target_test_group_id ?? groupId,
              source_test_case_id: item.source_test_case_id,
              automation_test_case_id: item.automation_test_case_id,
              failure_stage: item.failure_stage ?? "数据库事务",
              message: item.message,
              source_record_created: item.source_record_created,
              automation_record_created: item.automation_record_created,
              next_step: item.next_step,
              failed_at: item.failed_at ?? "",
            }
          : null,
    }));
    if (
      item.status !== "failed" &&
      item.source_test_case_id != null &&
      item.applied_at
    ) {
      setApplicationByKey((previous) => ({
        ...previous,
        [row.key]: {
          target_product_version_id: item.target_product_version_id,
          target_product_version: item.target_product_version,
          source_test_case_id: item.source_test_case_id!,
          case_number: item.case_number ?? "",
          applied_at: item.applied_at!,
          automation_test_case_id: item.automation_test_case_id,
          automation_case_number: item.automation_case_number,
          validation_status: item.validation_status,
          validation_message: item.validation_message ?? "",
          manual_review_status: item.manual_review_status,
          manual_reviewed_at: item.manual_reviewed_at,
          manual_review_source: item.manual_review_source ?? "",
          target_test_group_id: item.target_test_group_id ?? groupId,
          test_group_status:
            item.test_group_status === "already_in_group"
              ? "added"
              : item.test_group_status,
        },
      }));
    }
    // A failed group item retains its original destination and is retried individually.
    if (item.status !== "failed" || groupId != null) {
      setSelected((previous) => {
        const next = new Set(previous);
        next.delete(row.key);
        return next;
      });
    }
  };

  const retryApplication = async (row: RegressionRow) => {
    const failure = failureFor(row);
    if (!failure || applyBusy) return;
    setApplyBusy(true);
    setApplyError("");
    setApplyMessage("");
    try {
      const item = { kind: row.objectType, id: row.id };
      const groupId = failure.target_test_group_id;
      let retried: RegressionManualApplyItemResult | undefined;
      if (groupId != null) {
        const response = await applyRegressionToTestGroup(
          result.main_report_id,
          {
            test_group_id: groupId,
            manual_items: row.caseType === "manual" ? [item] : [],
            automation_items: row.caseType === "automation" ? [item] : [],
            automation_action: row.caseType === "automation" ? "add" : "defer",
          },
        );
        retried = [
          ...response.manual_results,
          ...response.automation_results,
        ][0];
      } else {
        const apply =
          row.caseType === "manual"
            ? applyManualRegression
            : applyAutomationRegression;
        const response = await apply(result.main_report_id, {
          target_product_version_id: failure.target_product_version_id,
          items: [item],
        });
        retried = response.results[0];
      }
      if (!retried || retried.id !== row.id || retried.kind !== row.objectType)
        throw new Error("重试未返回当前建议的应用结果，请刷新后核对。");
      acceptApplicationResult(row, retried, groupId ?? undefined);
      if (retried.status === "failed") setApplyError(retried.message);
      else setApplyMessage("重试完成：" + retried.message);
    } catch (error) {
      setApplyError(
        error instanceof Error ? error.message : "重试失败，请检查后重试。",
      );
    } finally {
      setApplyBusy(false);
    }
  };

  const confirmApply = async () => {
    const rowsToApply = [...selectedManualRows, ...selectedAutomationRows];
    if (!applyTargetVersionId || !rowsToApply.length || applyBusy) return;
    setApplyBusy(true);
    setApplyError("");
    setApplyMessage("");
    const responseResults: Awaited<
      ReturnType<typeof applyManualRegression>
    >["results"] = [];
    const requestErrors: string[] = [];
    const commandFor = (items: RegressionRow[]) => ({
      target_product_version_id: Number(applyTargetVersionId),
      software_version: applySoftwareVersion.trim(),
      items: items.map((item) => ({
        kind: item.objectType,
        id: item.id,
      })),
    });
    const applyBatch = async (
      apply: typeof applyManualRegression,
      items: RegressionRow[],
      label: string,
    ) => {
      if (!items.length) return;
      try {
        const response = await apply(result.main_report_id, commandFor(items));
        responseResults.push(...response.results);
      } catch (error) {
        requestErrors.push(
          `${label}建议应用请求失败：${error instanceof Error ? error.message : "请检查网络后重试"}`,
        );
      }
    };

    try {
      await applyBatch(applyManualRegression, selectedManualRows, "人工");
      await applyBatch(
        applyAutomationRegression,
        selectedAutomationRows,
        "自动化",
      );

      for (const item of responseResults) {
        const row = rowsToApply.find(
          (row) => row.objectType === item.kind && row.id === item.id,
        );
        if (row) acceptApplicationResult(row, item);
      }
      const applied = responseResults.filter(
        (item) => item.status === "applied",
      ).length;
      const alreadyApplied = responseResults.filter(
        (item) => item.status === "already_applied",
      ).length;
      const failed = responseResults.filter((item) => item.status === "failed");
      const validationFailed = responseResults.filter(
        (item) => item.validation_status === "failed",
      ).length;
      const summary = `本次新增 ${applied} 条，此前已加入 ${alreadyApplied} 条，应用失败 ${failed.length} 条，技术校验失败 ${validationFailed} 条。`;
      setApplyMessage(
        requestErrors.length
          ? `${summary} 另有 ${requestErrors.length} 个应用请求未获得结果。`
          : summary,
      );
      const errors = [...failed.map((item) => item.message), ...requestErrors];
      if (errors.length) {
        setApplyError(errors.join("；"));
      } else {
        setApplyDialogOpen(false);
      }
    } catch (error) {
      setApplyError(
        error instanceof Error ? error.message : "应用失败，请检查网络后重试",
      );
    } finally {
      setApplyBusy(false);
    }
  };
  const openGroupApplyDialog = async () => {
    if (!selectedManualRows.length && !selectedAutomationRows.length) return;
    setGroupApplyDialogOpen(true);
    setGroupApplyLoading(true);
    setGroupApplyError("");
    setApplyGroups([]);
    setApplyTargetGroupId("");
    setGroupAutomationAction(selectedAutomationRows.length ? "" : "defer");
    try {
      const project = await getProject(result.project_id);
      const groupsByVersion = await Promise.all(
        project.product_versions.map(async (version) => {
          const groups: TestGroupSummary[] = [];
          let page = 1;
          let total = 0;
          do {
            const response = await listTestGroups(version.id, {
              page,
              page_size: 100,
              hidden: false,
              sort: "name_asc",
            });
            groups.push(...response.items);
            total = response.total;
            page += 1;
          } while (groups.length < total);
          return groups.map((group) => ({
            ...group,
            product_version: version.version,
          }));
        }),
      );
      const options = groupsByVersion.flat().filter((group) => !group.hidden);
      setApplyGroups(options);
      if (!options.length)
        setGroupApplyError(
          "当前项目没有可选的测试组，请先在对应产品版本中创建测试组。",
        );
    } catch (error) {
      setGroupApplyError(
        error instanceof Error ? error.message : "测试组列表加载失败",
      );
    } finally {
      setGroupApplyLoading(false);
    }
  };

  const confirmGroupApply = async () => {
    if (
      !applyTargetGroupId ||
      (!selectedManualRows.length && !selectedAutomationRows.length) ||
      (selectedAutomationRows.length > 0 && !groupAutomationAction) ||
      applyBusy
    )
      return;
    setApplyBusy(true);
    setApplyError("");
    setGroupApplyError("");
    setApplyMessage("");
    try {
      const response = await applyRegressionToTestGroup(result.main_report_id, {
        test_group_id: Number(applyTargetGroupId),
        manual_items: selectedManualRows.map((item) => ({
          kind: item.objectType,
          id: item.id,
        })),
        automation_items: selectedAutomationRows.map((item) => ({
          kind: item.objectType,
          id: item.id,
        })),
        automation_action: groupAutomationAction === "add" ? "add" : "defer",
      });
      const allResults = [
        ...response.manual_results,
        ...response.automation_results,
      ];
      for (const item of allResults) {
        const row = [...selectedManualRows, ...selectedAutomationRows].find(
          (row) => row.objectType === item.kind && row.id === item.id,
        );
        if (row) acceptApplicationResult(row, item, response.test_group_id);
      }
      const manualAdded = response.manual_results.filter(
        (item) => item.status !== "failed",
      ).length;
      const automationAdded = response.automation_results.filter(
        (item) => item.test_group_status === "added",
      ).length;
      const automationPending = response.automation_results.filter(
        (item) => item.test_group_status === "pending_validation",
      ).length;
      const automationDeferred = response.deferred_automation.length;
      const failed = allResults.filter((item) => item.status === "failed");
      const summary = `测试组「${response.test_group_name}」：人工建议 ${manualAdded} 条已加入；自动化建议 ${automationAdded} 条已加入、${automationPending} 条待技术校验；${automationDeferred} 条自动化建议已暂缓且未创建资产。`;
      setApplyMessage(summary);
      setGroupApplyDialogOpen(false);
      if (failed.length) {
        setApplyError(failed.map((item) => item.message).join("；"));
      }
    } catch (error) {
      setGroupApplyError(
        error instanceof Error ? error.message : "加入指定测试组失败，请重试",
      );
    } finally {
      setApplyBusy(false);
    }
  };

  const closePreview = () => {
    setPreview(null);
    sourceButton.current?.focus();
  };
  useEffect(() => {
    if (preview !== null) closeButton.current?.focus();
  }, [preview]);

  if (
    result.generation_status === "legacy_incomplete" ||
    !result.analysis_sections
  ) {
    return (
      <section
        aria-label="旧版智能回归结果"
        className="v030-regression-current"
      >
        <header className="v030-regression-heading">
          <h4>历史建议需要重新生成</h4>
          <p role="alert">
            这份建议由旧版流程生成，尚未完成当前版本的回归分析，暂不可应用。请重新生成智能回归建议。
          </p>
        </header>
      </section>
    );
  }

  const sourceDetails = (item: RegressionRow) => (
    <div className="v030-regression-evidence">
      {item.sourceFindings.map((source, index) => (
        <article
          key={source.report_id + ":" + source.evidence_ref + ":" + index}
        >
          <div>
            <span className="prototype-muted">来源报告</span>
            <button
              type="button"
              className="v030-regression-link"
              disabled={sourceBusy !== null}
              onClick={(event) =>
                void openSource(source.report_id, event.currentTarget)
              }
            >
              报告 #{source.report_id} · {source.product_version}
              {sourceBusy === source.report_id ? "（加载中）" : ""}
            </button>
          </div>
          <div>
            <span className="prototype-muted">关联发现</span>
            <p>{source.finding}</p>
          </div>
          {sourceError?.id === source.report_id && (
            <p role="alert" className="v030-regression-source-error">
              {sourceError.message}
            </p>
          )}
        </article>
      ))}
    </div>
  );

  return (
    <section aria-label="智能回归生成结果" className="v030-regression-current">
      <header className="v030-regression-heading">
        <div>
          <h4>智能回归方案</h4>
          <p className="prototype-muted">
            当前有效建议 · 主报告 #{result.main_report_id}
            {result.generated_at
              ? " · " + result.generated_at.slice(0, 19).replace("T", " ")
              : ""}
            {result.is_mock
              ? " · Mock"
              : result.analysis_mode === "incremental_ai"
                ? " · 增量 AI 核验"
                : " · 报告建议继承"}
          </p>
        </div>
        <p className="prototype-muted">
          人工与自动化回归建议分别应用；自动化应用会同时创建来源用例和关联自动化资产，并独立记录人工确认与技术校验结果
        </p>
      </header>

      <section
        id="v030-regression-overview"
        className="v030-regression-summary"
        aria-label="本轮测试覆盖与回归判断"
      >
        <div className="v030-regression-summary-heading">
          <div className="v030-regression-section-copy">
            <h4>本轮测试覆盖与回归判断</h4>
            <p className="v030-regression-section-caption">
              已验证成果、未闭环验证与跨模块共性
            </p>
          </div>
          <button
            type="button"
            className="v030-regression-summary-toggle"
            aria-expanded={summaryExpanded}
            aria-controls="v030-regression-summary-content"
            aria-label={summaryExpanded ? "收起回归总览" : "展开回归总览"}
            onClick={() => setSummaryExpanded((value) => !value)}
          >
            <span>{summaryExpanded ? "收起" : "展开"}</span>
            <span aria-hidden="true">{summaryExpanded ? "⌃" : "⌄"}</span>
          </button>
        </div>
        <div
          id="v030-regression-summary-content"
          className="v030-regression-summary-body"
          data-testid="v030-regression-summary-body"
          hidden={!summaryExpanded}
        >
          {renderSummaryContent(result.summary)}
        </div>
      </section>

      <section
        id="v030-regression-cases"
        className="v030-regression-cases"
        aria-label="回归用例"
      >
        <div className="v030-regression-table-heading">
          <div className="v030-regression-section-copy">
            <h4>回归用例清单</h4>
            <p className="v030-regression-section-caption">
              具体执行项：在此筛选并勾选需要回归的用例
            </p>
          </div>
          <p className="prototype-muted" aria-live="polite">
            筛选命中 {matched.length} 条 · 已选 {selected.size} 条
          </p>
        </div>

        <div
          className="v030-regression-case-controls"
          aria-label="回归用例筛选和批量选择"
        >
          <label>
            模块
            <select
              aria-label="回归用例模块筛选"
              value={module}
              onChange={(event) => resetPageAnd(setModule, event.target.value)}
            >
              <option value="">全部模块</option>
              {modules.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label>
            风险等级
            <select
              aria-label="回归用例风险等级筛选"
              value={riskLevel}
              onChange={(event) =>
                resetPageAnd(setRiskLevel, event.target.value)
              }
            >
              <option value="">全部风险等级</option>
              <option value="high">高</option>
              <option value="medium">中</option>
              <option value="low">低</option>
              <option value="unassessed">未评估</option>
            </select>
          </label>
          <label>
            回归建议等级
            <select
              aria-label="回归用例建议等级筛选"
              value={recommendationLevel}
              onChange={(event) =>
                resetPageAnd(setRecommendationLevel, event.target.value)
              }
            >
              <option value="">全部建议等级</option>
              <option value="high">高</option>
              <option value="medium">中</option>
              <option value="low">低</option>
            </select>
          </label>
          <label>
            执行方式
            <select
              aria-label="回归用例执行方式筛选"
              value={caseType}
              onChange={(event) =>
                resetPageAnd(setCaseType, event.target.value)
              }
            >
              <option value="">全部方式</option>
              <option value="manual">人工</option>
              <option value="automation">自动化</option>
            </select>
          </label>
          <label>
            类型
            <select
              aria-label="类型筛选"
              value={objectType}
              onChange={(event) =>
                resetPageAnd(setObjectType, event.target.value)
              }
            >
              <option value="">全部</option>
              <option value="existing">复测</option>
              <option value="new">新增</option>
            </select>
          </label>
          <div className="v030-regression-bulk-actions">
            <button
              type="button"
              className="prototype-secondary"
              disabled={!selectableMatched.length}
              onClick={() => selectMatched(true)}
            >
              全选当前筛选结果
            </button>
            <button
              type="button"
              className="prototype-secondary"
              disabled={!selectableMatched.length}
              onClick={invert}
            >
              反选当前筛选结果
            </button>
            <button
              type="button"
              className="prototype-secondary"
              disabled={!selected.size}
              onClick={() => setSelected(new Set())}
            >
              清空选择
            </button>
          </div>
        </div>

        <div className="v030-regression-apply-actions">
          <div>
            <strong>
              可加入用例表的人工建议：{selectedManualRows.length} 条 ·
              自动化建议：{selectedAutomationRows.length} 条
            </strong>
            <p>
              一次确认即可应用当前勾选的人工与自动化建议；系统按执行方式分流，自动化建议会创建来源用例和关联自动化资产。
              {selectedManualRows.some((item) => Boolean(failureFor(item))) ||
              selectedAutomationRows.some((item) => Boolean(failureFor(item)))
                ? " 当前选择包含上次应用失败的建议，可按原建议重试。"
                : ""}
            </p>
          </div>
          <button
            type="button"
            className="prototype-primary"
            disabled={
              (!selectedManualRows.length && !selectedAutomationRows.length) ||
              applyBusy
            }
            onClick={() => void openApplyDialog()}
          >
            加入用例表
          </button>
          <button
            type="button"
            className="prototype-secondary"
            disabled={
              (!selectedManualRows.length && !selectedAutomationRows.length) ||
              applyBusy
            }
            onClick={() => void openGroupApplyDialog()}
          >
            加入指定测试组
          </button>
        </div>
        {applyMessage && (
          <p className="v030-regression-apply-message" role="status">
            {applyMessage}
          </p>
        )}
        {applyError && !applyDialogOpen && !groupApplyDialogOpen && (
          <p className="v030-regression-apply-error" role="alert">
            {applyError}
          </p>
        )}
        <div
          className="v030-regression-table-scroll"
          role="region"
          aria-label="回归用例表格滚动区域"
          tabIndex={0}
        >
          <table
            className="v030-regression-table"
            aria-label="统一回归用例清单"
          >
            <colgroup>
              <col className="v030-regression-col-check" />
              <col className="v030-regression-col-object" />
              <col className="v030-regression-col-title" />
              <col className="v030-regression-col-module" />
              <col className="v030-regression-col-risk" />
              <col className="v030-regression-col-priority" />
              <col className="v030-regression-col-type" />
              <col className="v030-regression-col-reason" />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">
                  <input
                    ref={allBox}
                    type="checkbox"
                    aria-label="全选当前筛选结果"
                    checked={allMatched}
                    disabled={!selectableMatched.length}
                    onChange={(event) => selectMatched(event.target.checked)}
                  />
                </th>
                <th scope="col">类型</th>
                <th scope="col">用例编号 / 标题</th>
                <th scope="col">所属模块</th>
                <th scope="col">风险等级</th>
                <th scope="col">回归建议等级</th>
                <th scope="col">执行方式</th>
                <th scope="col">回归原因 / 建议</th>
              </tr>
            </thead>
            <tbody>
              {matched.length === 0 ? (
                <tr>
                  <td colSpan={8} className="v030-regression-empty">
                    没有符合当前筛选条件的回归用例。
                  </td>
                </tr>
              ) : (
                visibleRows.map((item) => {
                  const open = expanded.has(item.key);
                  const isSelected = selected.has(item.key);
                  const rowName = item.caseNumber
                    ? item.caseNumber + " " + item.title
                    : item.title;
                  return (
                    <Fragment key={item.key}>
                      <tr
                        className={
                          isSelected
                            ? "v030-regression-row-selected"
                            : undefined
                        }
                      >
                        <td>
                          <input
                            type="checkbox"
                            aria-label={"选择 " + rowName}
                            checked={isSelected}
                            disabled={!canSelect(item) || applyBusy}
                            onChange={(event) =>
                              toggle(item.key, event.target.checked)
                            }
                          />
                        </td>
                        <td>
                          <span
                            className={
                              "v030-regression-object v030-regression-object-" +
                              item.objectType
                            }
                          >
                            {objectLabels[item.objectType]}
                          </span>
                          {statusLabel(item) && (
                            <small
                              className={
                                statusLabel(item) === "已加入"
                                  ? "v030-regression-application-status"
                                  : "v030-regression-application-pending"
                              }
                            >
                              {statusLabel(item)} ·{" "}
                              {applicationFor(item)?.target_product_version}
                            </small>
                          )}
                          {applicationFor(item) && (
                            <small className="v030-regression-application-source">
                              来源用例：{applicationFor(item)?.case_number}（ID
                              #{applicationFor(item)?.source_test_case_id}）
                            </small>
                          )}
                          {applicationFor(item)?.automation_case_number && (
                            <small className="v030-regression-application-source">
                              自动化用例：
                              {applicationFor(item)?.automation_case_number}（ID
                              #{applicationFor(item)?.automation_test_case_id}）
                            </small>
                          )}
                          {applicationFor(item)?.manual_review_status && (
                            <small className="v030-regression-application-source">
                              人工确认：
                              {applicationFor(item)?.manual_review_status ===
                              "confirmed"
                                ? "已确认"
                                : "待确认"}
                              {applicationFor(item)?.manual_reviewed_at
                                ? " · " +
                                  applicationFor(item)?.manual_reviewed_at
                                : ""}
                              {applicationFor(item)?.manual_review_source
                                ? " · 来源：" +
                                  (applicationFor(item)
                                    ?.manual_review_source ===
                                  "intelligent_regression_apply"
                                    ? "智能回归建议应用"
                                    : applicationFor(item)
                                        ?.manual_review_source)
                                : ""}
                            </small>
                          )}
                          {applicationFor(item)?.validation_status && (
                            <small className="v030-regression-application-source">
                              技术校验：
                              {applicationFor(item)?.validation_status ===
                              "passed"
                                ? "通过"
                                : applicationFor(item)?.validation_status ===
                                    "failed"
                                  ? "失败"
                                  : "未校验"}
                              {applicationFor(item)?.validation_message
                                ? " · " +
                                  applicationFor(item)?.validation_message
                                : ""}
                            </small>
                          )}
                          {failureFor(item) && (
                            <>
                              <small className="v030-regression-application-failed">
                                加入失败 · {failureFor(item)?.failure_stage}
                              </small>
                              <button
                                type="button"
                                className="v030-regression-link"
                                aria-label={
                                  "重试未完成步骤 " +
                                  objectLabels[item.objectType] +
                                  " #" +
                                  item.id
                                }
                                disabled={applyBusy}
                                onClick={() => void retryApplication(item)}
                              >
                                重试未完成步骤
                              </button>
                            </>
                          )}
                          {!applicationFor(item) &&
                            item.completionStatus !== "ready" && (
                              <small className="v030-regression-application-pending">
                                待补充
                              </small>
                            )}
                        </td>
                        <td>
                          {item.caseNumber && (
                            <small className="v030-regression-case-number">
                              {item.caseNumber}
                            </small>
                          )}
                          <button
                            type="button"
                            className="v030-regression-link v030-regression-title-link"
                            aria-expanded={open}
                            onClick={() => toggleExpanded(item.key)}
                          >
                            {item.title}
                            <span
                              aria-hidden="true"
                              className="v030-regression-chevron"
                            >
                              {open ? "▾" : "▸"}
                            </span>
                          </button>
                        </td>
                        <td>{item.module}</td>
                        <td>
                          <span
                            className={
                              "v030-regression-level " +
                              (item.riskLevel
                                ? "level-" + item.riskLevel
                                : "level-unassessed")
                            }
                          >
                            {item.riskLevel
                              ? riskLabels[item.riskLevel]
                              : "未评估"}
                          </span>
                        </td>
                        <td>
                          <span
                            className={
                              "v030-regression-level level-" +
                              item.recommendationLevel
                            }
                          >
                            {priorityLabels[item.recommendationLevel]}
                          </span>
                        </td>
                        <td>{executionLabels[item.caseType]}</td>
                        <td className="v030-regression-reason">
                          <div>{item.reason}</div>
                        </td>
                      </tr>
                      {open && (
                        <tr className="v030-regression-detail-row">
                          <td colSpan={8}>
                            <section
                              className="v030-regression-detail"
                              aria-label={item.title + " 详情"}
                            >
                              <div className="v030-regression-detail-meta">
                                <span>
                                  类型：{objectLabels[item.objectType]}
                                </span>
                                {item.caseNumber && (
                                  <span>原用例编号：{item.caseNumber}</span>
                                )}
                                <span>
                                  测试类型：{item.testType || "报告快照未提供"}
                                </span>
                                <span>
                                  执行方式：
                                  {executionLabels[item.caseType]}
                                </span>
                                {statusLabel(item) && (
                                  <span>
                                    应用状态：{statusLabel(item)} ·{" "}
                                    {
                                      applicationFor(item)
                                        ?.target_product_version
                                    }
                                  </span>
                                )}
                                {applicationFor(item) && (
                                  <span>
                                    新建来源用例：
                                    {applicationFor(item)?.case_number}（ID #
                                    {applicationFor(item)?.source_test_case_id}
                                    ）
                                  </span>
                                )}
                                {applicationFor(item)
                                  ?.automation_case_number && (
                                  <span>
                                    新建自动化用例：
                                    {
                                      applicationFor(item)
                                        ?.automation_case_number
                                    }
                                    （ID #
                                    {
                                      applicationFor(item)
                                        ?.automation_test_case_id
                                    }
                                    ）
                                  </span>
                                )}
                                {applicationFor(item)?.manual_review_status && (
                                  <span>
                                    人工确认：
                                    {applicationFor(item)
                                      ?.manual_review_status === "confirmed"
                                      ? "已确认"
                                      : "待确认"}
                                    {applicationFor(item)?.manual_reviewed_at
                                      ? " · " +
                                        applicationFor(item)?.manual_reviewed_at
                                      : ""}
                                    {applicationFor(item)?.manual_review_source
                                      ? " · 来源：" +
                                        (applicationFor(item)
                                          ?.manual_review_source ===
                                        "intelligent_regression_apply"
                                          ? "智能回归建议应用"
                                          : applicationFor(item)
                                              ?.manual_review_source)
                                      : ""}
                                  </span>
                                )}
                                {applicationFor(item)?.validation_status && (
                                  <span>
                                    技术校验：
                                    {applicationFor(item)?.validation_status ===
                                    "passed"
                                      ? "通过"
                                      : applicationFor(item)
                                            ?.validation_status === "failed"
                                        ? "失败"
                                        : "未校验"}
                                    {applicationFor(item)?.validation_message
                                      ? " · " +
                                        applicationFor(item)?.validation_message
                                      : ""}
                                  </span>
                                )}
                                {failureFor(item) && (
                                  <>
                                    <span>
                                      失败环节：
                                      {failureFor(item)?.failure_stage}
                                    </span>
                                    <span>
                                      是否创建正式记录：
                                      {failureFor(item)?.source_record_created
                                        ? "是"
                                        : "否"}
                                    </span>
                                    {failureFor(item)
                                      ?.automation_record_created !==
                                      undefined && (
                                      <span>
                                        是否创建自动化资产：
                                        {failureFor(item)
                                          ?.automation_record_created
                                          ? "是"
                                          : "否"}
                                      </span>
                                    )}
                                    {failureFor(item)?.source_test_case_id !=
                                      null && (
                                      <span>
                                        已建来源用例 ID：#
                                        {failureFor(item)?.source_test_case_id}
                                      </span>
                                    )}
                                    {failureFor(item)
                                      ?.automation_test_case_id != null && (
                                      <span>
                                        已建自动化用例 ID：#
                                        {
                                          failureFor(item)
                                            ?.automation_test_case_id
                                        }
                                      </span>
                                    )}
                                    {failureFor(item)?.target_test_group_id !=
                                      null && (
                                      <span>
                                        原目标测试组 ID：#
                                        {failureFor(item)?.target_test_group_id}
                                      </span>
                                    )}
                                    <span>
                                      失败原因：{failureFor(item)?.message}
                                    </span>
                                    <span>
                                      下一步：{failureFor(item)?.next_step}
                                    </span>
                                  </>
                                )}
                              </div>
                              <div className="v030-regression-detail-grid">
                                {(
                                  [
                                    ["测试项", item.testItem],
                                    ["前置条件", item.preconditions],
                                    ["测试输入", item.input],
                                    ["测试步骤", item.steps],
                                    ["预期结果", item.expectedResult],
                                    ["回归原因 / 建议", item.reason],
                                  ] as const
                                ).map(([label, value]) => (
                                  <div key={label}>
                                    <h5>{label}</h5>
                                    <p>{value || "报告快照未提供"}</p>
                                  </div>
                                ))}
                              </div>
                              <h5>来源依据</h5>
                              {item.sourceFindings.length ? (
                                sourceDetails(item)
                              ) : (
                                <p className="prototype-muted">
                                  当前结果未提供可展示的来源说明。
                                </p>
                              )}
                            </section>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="v030-regression-pagination" aria-label="回归用例分页">
          <span>
            每页 {PAGE_SIZE} 条 · 共 {matched.length} 条
          </span>
          <div>
            <button
              type="button"
              className="prototype-secondary"
              aria-label="上一页"
              disabled={currentPage <= 1}
              onClick={() => setPage((value) => Math.max(1, value - 1))}
            >
              上一页
            </button>
            <span aria-live="polite">
              第 {currentPage} / {pageCount} 页
            </span>
            <button
              type="button"
              className="prototype-secondary"
              aria-label="下一页"
              disabled={currentPage >= pageCount}
              onClick={() => setPage((value) => Math.min(pageCount, value + 1))}
            >
              下一页
            </button>
          </div>
        </div>
      </section>

      {applyDialogOpen && (
        <div className="v030-regression-apply-overlay">
          <section
            className="v030-regression-apply-dialog"
            role="dialog"
            aria-modal="true"
            aria-label="加入回归用例"
          >
            <header>
              <div>
                <h4>加入用例表</h4>
                <p>将已勾选的人工与自动化回归建议新增到指定产品版本</p>
              </div>
              <button
                type="button"
                className="prototype-secondary"
                onClick={() => setApplyDialogOpen(false)}
                disabled={applyBusy}
              >
                取消
              </button>
            </header>
            <div className="v030-regression-apply-body">
              <p>
                本次将新增或重试 {selectedManualRows.length} 条人工建议、
                {selectedAutomationRows.length} 条自动化建议。
                不覆盖或关联目标版本中的旧用例。
              </p>
              <label>
                目标产品版本
                <select
                  aria-label="目标产品版本"
                  value={applyTargetVersionId}
                  onChange={(event) =>
                    setApplyTargetVersionId(event.target.value)
                  }
                  disabled={applyVersionsLoading || applyBusy}
                >
                  <option value="">请选择目标产品版本</option>
                  {applyVersions.map((version) => (
                    <option key={version.id} value={version.id}>
                      {version.version}
                      {version.name ? " · " + version.name : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                软件版本（选填）
                <input
                  aria-label="软件版本（选填）"
                  value={applySoftwareVersion}
                  onChange={(event) =>
                    setApplySoftwareVersion(event.target.value)
                  }
                  maxLength={120}
                  placeholder="例如 V1.2.3；留空则沿用产品版本"
                  disabled={applyBusy}
                />
              </label>
              <p>
                留空时，软件版本默认沿用产品版本：
                <strong>
                  {applyVersions.find(
                    (version) => String(version.id) === applyTargetVersionId,
                  )?.version ?? "尚未选择"}
                </strong>
                。
              </p>
              {applyVersionsLoading && (
                <p role="status">正在加载项目产品版本…</p>
              )}
              {applyVersionsError && <p role="alert">{applyVersionsError}</p>}
              {applyError && <p role="alert">{applyError}</p>}
              {[...selectedManualRows, ...selectedAutomationRows].some((item) =>
                Boolean(failureFor(item)),
              ) && (
                <p className="v030-regression-apply-error">
                  已失败记录会按单条事务重试；失败项不会显示为已加入。
                </p>
              )}
            </div>
            <footer>
              <button
                type="button"
                className="prototype-secondary"
                onClick={() => setApplyDialogOpen(false)}
                disabled={applyBusy}
              >
                取消
              </button>
              <button
                type="button"
                className="prototype-primary"
                disabled={
                  !applyTargetVersionId ||
                  (!selectedManualRows.length &&
                    !selectedAutomationRows.length) ||
                  applyVersionsLoading ||
                  Boolean(applyVersionsError) ||
                  applyBusy
                }
                onClick={() => void confirmApply()}
              >
                {applyBusy ? "正在加入…" : "确认加入"}
              </button>
            </footer>
          </section>
        </div>
      )}
      {groupApplyDialogOpen && (
        <div className="v030-regression-apply-overlay">
          <section
            className="v030-regression-apply-dialog"
            role="dialog"
            aria-modal="true"
            aria-label="加入指定测试组"
          >
            <header>
              <div>
                <h4>加入指定测试组</h4>
                <p>目标产品版本由所选测试组确定，不会自动创建或复制测试组</p>
              </div>
              <button
                type="button"
                className="prototype-secondary"
                onClick={() => setGroupApplyDialogOpen(false)}
                disabled={applyBusy}
              >
                取消
              </button>
            </header>
            <div className="v030-regression-apply-body">
              <p>
                本次选择：人工建议 {selectedManualRows.length} 条 · 自动化建议{" "}
                {selectedAutomationRows.length} 条。
                人工建议直接加入所选测试组。
              </p>
              <label>
                目标测试组
                <select
                  aria-label="目标测试组"
                  value={applyTargetGroupId}
                  onChange={(event) =>
                    setApplyTargetGroupId(event.target.value)
                  }
                  disabled={groupApplyLoading || applyBusy}
                >
                  <option value="">请选择已有测试组</option>
                  {applyGroups.map((group) => (
                    <option key={group.id} value={group.id}>
                      {group.name} · {group.product_version}
                    </option>
                  ))}
                </select>
              </label>
              {selectedAutomationRows.length > 0 && (
                <fieldset>
                  <legend>自动化建议处理方式（需要明确确认）</legend>
                  <label>
                    <input
                      type="radio"
                      name="group-automation-action"
                      value="add"
                      checked={groupAutomationAction === "add"}
                      onChange={() => setGroupAutomationAction("add")}
                      disabled={applyBusy}
                    />
                    确认加入自动化资产，并在技术校验通过后加入测试组
                  </label>
                  <label>
                    <input
                      type="radio"
                      name="group-automation-action"
                      value="defer"
                      checked={groupAutomationAction === "defer"}
                      onChange={() => setGroupAutomationAction("defer")}
                      disabled={applyBusy}
                    />
                    暂不加入自动化（不创建自动化资产，仅处理人工建议）
                  </label>
                  {groupAutomationAction === "add" && (
                    <p>
                      若技术校验失败，系统会保留自动化资产、失败原因和本次授权，但不会加入测试组；后续校验通过后自动加入，无需再次确认。
                    </p>
                  )}
                </fieldset>
              )}
              {groupApplyLoading && (
                <p role="status">正在加载项目已有测试组…</p>
              )}
              {groupApplyError && <p role="alert">{groupApplyError}</p>}
            </div>
            <footer>
              <button
                type="button"
                className="prototype-secondary"
                onClick={() => setGroupApplyDialogOpen(false)}
                disabled={applyBusy}
              >
                取消
              </button>
              <button
                type="button"
                className="prototype-primary"
                disabled={
                  !applyTargetGroupId ||
                  groupApplyLoading ||
                  Boolean(groupApplyError) ||
                  (selectedAutomationRows.length > 0 &&
                    !groupAutomationAction) ||
                  applyBusy
                }
                onClick={() => void confirmGroupApply()}
              >
                {applyBusy ? "正在加入…" : "确认应用到测试组"}
              </button>
            </footer>
          </section>
        </div>
      )}
      {preview !== null && (
        <div
          className="v030-regression-preview-overlay"
          onKeyDown={(event) => {
            if (event.key === "Escape") closePreview();
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label={"来源报告 #" + preview + " 预览"}
            className="v030-regression-preview"
          >
            <header>
              <strong>来源报告 #{preview} · 只读预览</strong>
              <button
                ref={closeButton}
                className="prototype-secondary"
                type="button"
                onClick={closePreview}
              >
                关闭报告预览
              </button>
            </header>
            <iframe
              title={"报告 #" + preview + " HTML"}
              src={"/api/fact-reports/" + preview + ".html"}
              sandbox=""
            />
          </section>
        </div>
      )}
    </section>
  );
}
