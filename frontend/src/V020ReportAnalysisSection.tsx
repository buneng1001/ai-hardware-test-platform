import { useEffect, useRef, useState } from "react";

import { Status } from "./V020PrototypeShared";
import { V030ReportProgress } from "./V030ReportProgress";
import type { FactReport } from "./factReportsApi";

const statusLabels: Record<string, string> = {
  not_enabled: "AI 分析未启用",
  not_configured: "AI 分析未启用",
  pending: "分析中",
  cancelled: "分析已取消",
  completed: "分析已完成",
  failed: "分析未完成",
};

/** 冻结版报告 AI 区域：只展示接口状态、原因、结构化建议和单独重试。 */
export function V020ReportAnalysisSection({
  report,
  busy,
  onRetry,
  onRerun,
  onCheckRepeat,
  onRefresh,
  onCancel,
}: {
  report: FactReport;
  busy: boolean;
  onRetry: (resumeChoice?: "continue" | "restart") => void;
  onRerun: (overwrite: boolean, resumeChoice?: "continue" | "restart") => void;
  onCheckRepeat: () => Promise<{
    resume_available?: boolean;
    same_input: boolean;
    has_previous: boolean;
    running_same_operation: boolean;
    occupied_other: boolean;
  }>;
  onRefresh: () => Promise<void>;
  onCancel: () => Promise<string>;
}) {
  const analysis = report.analysis;
  const failed = analysis.status === "failed";
  const statusMessage =
    analysis.status === "completed" ||
    analysis.status === "not_enabled" ||
    analysis.status === "not_configured"
      ? ""
      : failed && analysis.error?.kind === "output_truncated"
        ? "AI 分析未完成：模型返回内容不完整。"
        : failed && analysis.error?.kind === "timeout"
          ? "AI 分析未完成：模型请求超时。"
          : analysis.message;
  const [waited, setWaited] = useState(0);
  const [cancelPending, setCancelPending] = useState(false);
  const [cancelNotice, setCancelNotice] = useState("");
  const [cancelError, setCancelError] = useState("");
  const [refreshError, setRefreshError] = useState("");
  const cancelLock = useRef(false);
  const requestCancel = async () => {
    if (cancelLock.current || analysis.stopping) return;
    cancelLock.current = true;
    setCancelPending(true);
    setCancelNotice("");
    setCancelError("");
    try {
      setCancelNotice(await onCancel());
    } catch (error) {
      setCancelError(
        error instanceof Error
          ? error.message
          : "取消请求失败，请刷新状态后重试。",
      );
    } finally {
      cancelLock.current = false;
      setCancelPending(false);
    }
  };
  const refresh = async () => {
    try {
      await onRefresh();
      setRefreshError("");
    } catch (error) {
      setRefreshError(
        error instanceof Error ? error.message : "分析状态刷新失败",
      );
    }
  };
  const [confirmRepeat, setConfirmRepeat] = useState(false);
  const [overwrite, setOverwrite] = useState(false);
  const [hasPriorResult, setHasPriorResult] = useState(false);
  const [rerunStopsCurrent, setRerunStopsCurrent] = useState(false);
  const [checkingRepeat, setCheckingRepeat] = useState(false);
  const [repeatError, setRepeatError] = useState<string | null>(null);
  const [resumeIntent, setResumeIntent] = useState<"retry" | "rerun" | null>(
    null,
  );
  const [resumeAvailable, setResumeAvailable] = useState(false);
  const [resumeOverwrite, setResumeOverwrite] = useState(false);
  const beginRetry = async () => {
    setRepeatError(null);
    setCheckingRepeat(true);
    try {
      const info = await onCheckRepeat();
      if (info.occupied_other) {
        setRepeatError("当前有功能正在占用 AI，请稍后再试。");
      } else if (info.resume_available) {
        setResumeIntent("retry");
      } else {
        onRetry();
      }
    } catch (error) {
      setRepeatError(
        error instanceof Error ? error.message : "续做条件检查失败",
      );
    } finally {
      setCheckingRepeat(false);
    }
  };

  const beginRerun = async () => {
    setRepeatError(null);
    setCheckingRepeat(true);
    try {
      const info = await onCheckRepeat();
      setResumeAvailable(Boolean(info.resume_available));
      if (info.occupied_other) {
        setRepeatError("当前有功能正在占用 AI，请稍后再试。");
        return;
      }
      if (info.same_input || info.running_same_operation) {
        setOverwrite(false);
        setHasPriorResult(info.has_previous);
        setRerunStopsCurrent(info.running_same_operation);
        setConfirmRepeat(true);
      } else if (info.resume_available) {
        setResumeIntent("rerun");
        setResumeOverwrite(false);
      } else {
        onRerun(false);
      }
    } catch (error) {
      setRepeatError(
        error instanceof Error ? error.message : "重试条件检查失败",
      );
    } finally {
      setCheckingRepeat(false);
    }
  };
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;

  // 后端进入终态才停止查询；不能把前端等待时长当作业务超时。
  useEffect(() => {
    if (analysis.status !== "pending") {
      setWaited(0);
      return;
    }
    const parsed = Date.parse(analysis.progress?.started_at ?? "");
    const startedAt = Number.isFinite(parsed) ? parsed : Date.now();
    setWaited(Math.max(0, Math.round((Date.now() - startedAt) / 1000)));
    const timer = setInterval(() => {
      const elapsed = Math.round((Date.now() - startedAt) / 1000);
      setWaited(elapsed);
      void refreshRef.current();
    }, 3000);
    return () => clearInterval(timer);
  }, [analysis.status, analysis.progress?.started_at]);
  return (
    <section
      aria-label="报告 AI 分析区域"
      className="prototype-report-ai-section"
    >
      <h2 id="rpt-ai">AI 测试分析</h2>
      <div className="prototype-report-ai-status">
        <Status
          tone={
            analysis.status === "completed"
              ? "good"
              : failed
                ? "warn"
                : "normal"
          }
        >
          {analysis.stopping && analysis.status === "pending"
            ? "正在停止"
            : (statusLabels[analysis.status] ?? analysis.status)}
        </Status>
        {statusMessage && (
          <p role={failed ? "alert" : undefined}>{statusMessage}</p>
        )}
        <V030ReportProgress progress={analysis.progress} />
        {analysis.status === "pending" && (
          <p className="prototype-muted">
            已等待 {waited} 秒，系统每 3 秒自动检查状态，直至任务结束。
            {analysis.stopping
              ? " 已请求停止；当前模型请求返回或超时并完成清理后，才能重新运行。"
              : waited > 300
                ? " 当前等待时间较长，可请求停止，或继续等待结果。"
                : " 可以关闭弹窗，稍后重新打开查看结果。"}
          </p>
        )}
        {failed && analysis.error?.action && (
          <p className="prototype-muted">下一步：{analysis.error.action}</p>
        )}
        {cancelError && <p role="alert">取消失败：{cancelError}</p>}
        {refreshError && (
          <p role="alert">状态查询失败：{refreshError}；系统将继续尝试查询。</p>
        )}
        {cancelNotice && (
          <p role="status">
            {analysis.status === "cancelled"
              ? "本次 AI 分析已取消。"
              : analysis.status !== "pending"
                ? "本次分析已结束，已刷新实际结果。"
                : cancelNotice}
          </p>
        )}
      </div>
      {analysis.status === "completed" && analysis.output && (
        <div className="prototype-report-ai-output">
          <ProfessionalAnalysis
            output={analysis.output}
            snapshot={report.snapshot}
          />
        </div>
      )}
      <div className="prototype-actions">
        {analysis.status === "pending" && (
          <>
            <button
              className="prototype-secondary"
              disabled={busy}
              onClick={() => void refresh()}
              type="button"
            >
              立即刷新状态
            </button>
            <button
              className="prototype-secondary"
              disabled={cancelPending || Boolean(analysis.stopping)}
              onClick={() => void requestCancel()}
              type="button"
            >
              {analysis.stopping
                ? "正在停止"
                : cancelPending
                  ? "正在提交取消…"
                  : "取消本次 AI 分析"}
            </button>
          </>
        )}
        <button
          className="prototype-secondary"
          disabled={busy || checkingRepeat || analysis.status === "pending"}
          onClick={() => void beginRetry()}
          type="button"
        >
          重试报告分析
        </button>
        <button
          className="prototype-secondary"
          disabled={
            checkingRepeat ||
            cancelPending ||
            Boolean(analysis.stopping) ||
            (busy && analysis.status !== "pending")
          }
          onClick={() => void beginRerun()}
          type="button"
        >
          重新运行分析
        </button>
      </div>
      {repeatError && <p role="alert">{repeatError}</p>}
      {confirmRepeat && (
        <div
          role="dialog"
          aria-label="确认重复报告分析"
          className="prototype-inline-note"
        >
          <p>
            当前输入内容及分析条件与上一次执行完全一致，重新执行可能得到相同或相似的结果。
          </p>{" "}
          {rerunStopsCurrent && (
            <p>重新执行会先停止当前 AI 调用，停止完成后再开始新分析。</p>
          )}
          {hasPriorResult && (
            <label>
              <input
                type="checkbox"
                checked={overwrite}
                onChange={(event) => setOverwrite(event.target.checked)}
              />
              覆盖上一次结果
            </label>
          )}
          <div className="prototype-actions">
            <button
              type="button"
              onClick={() => {
                setConfirmRepeat(false);
                if (resumeAvailable) {
                  setResumeOverwrite(overwrite);
                  setResumeIntent("rerun");
                } else {
                  onRerun(overwrite);
                }
              }}
            >
              重新执行
            </button>
            <button type="button" onClick={() => setConfirmRepeat(false)}>
              取消
            </button>
          </div>
        </div>
      )}
      {resumeIntent !== null && (
        <div
          role="dialog"
          aria-label="报告 AI 分批续做"
          className="prototype-inline-note"
        >
          <p>
            上一次 AI 分析未完成，但存在已保存的有效检查点。请选择如何处理：
          </p>
          <div className="prototype-actions">
            <button
              type="button"
              onClick={() => {
                const intent = resumeIntent;
                setResumeIntent(null);
                if (intent === "retry") onRetry("continue");
                else onRerun(resumeOverwrite, "continue");
              }}
            >
              继续进行
            </button>
            <button
              type="button"
              onClick={() => {
                const intent = resumeIntent;
                setResumeIntent(null);
                if (intent === "retry") onRetry("restart");
                else onRerun(resumeOverwrite, "restart");
              }}
            >
              重新运行
            </button>
            <button type="button" onClick={() => setResumeIntent(null)}>
              取消
            </button>
          </div>
        </div>
      )}
      <p className="prototype-muted">
        AI 建议只作为参考，不改变事实结论，也不构成强制质量门禁。
      </p>
    </section>
  );
}

const priorityLabels = {
  high: "高优先级",
  medium: "中优先级",
  low: "低优先级",
};
const priorityOrder = { high: 0, medium: 1, low: 2 };

function humanizeAnalysisText(value: string, snapshot: FactReport["snapshot"]) {
  const labels = new Map<string, string>([
    ["stage_progress", "总体测试结论"],
    ["scope_overview", "测试范围"],
    ["execution_context", "测试环境与执行信息"],
    ["source_catalog", "当前版本用例定义"],
    ["product_profile", "产品画像"],
    ["project_context", "项目与版本背景"],
  ]);
  snapshot.modules.forEach((module, moduleIndex) => {
    labels.set("module:" + moduleIndex, module.name || "相关测试模块");
    module.records.forEach((record, recordIndex) => {
      const recordLabel = record.title || "相关测试项目";
      labels.set("record:" + moduleIndex + ":" + recordIndex, recordLabel);
    });
  });
  snapshot.cross_module_issues.forEach((issue, index) => {
    labels.set("cross_issue:" + index, issue.message || "跨模块问题");
  });
  snapshot.historical_reports?.forEach((item) => {
    labels.set(
      "history_report:" + item.report_id,
      (item.product_version || "") + " 历史测试报告",
    );
  });
  let result = value;
  [...labels.entries()]
    .sort((a, b) => b[0].length - a[0].length)
    .forEach(([reference, label]) => {
      result = result.split(reference).join(label);
    });
  snapshot.modules.forEach((module) => {
    module.records.forEach((record) => {
      if (record.case_number) {
        result = result.split(record.case_number).join("");
      }
    });
  });
  return result.replace(/[（(]\s*[）)]/g, "");
}

function humanizeScopeNote(value: string, snapshot: FactReport["snapshot"]) {
  return humanizeAnalysisText(value, snapshot)
    .replace(/本轮纳入报告的执行记录共\s*\d+\s*项[：:][^。！？]*[。！？]?/g, "")
    .trim();
}

function evidenceModuleIndexes(evidenceRefs: string[]) {
  const indexes = new Set<number>();
  evidenceRefs.forEach((reference) => {
    const moduleMatch = reference.match(/^module:(\d+)$/);
    const recordMatch = reference.match(/^record:(\d+):\d+$/);
    const match = moduleMatch ?? recordMatch;
    if (match) indexes.add(Number(match[1]));
  });
  return [...indexes].sort((a, b) => a - b);
}

function evidenceModuleNames(
  evidenceRefs: string[],
  snapshot: FactReport["snapshot"],
) {
  return evidenceModuleIndexes(evidenceRefs)
    .map((index) => snapshot.modules[index]?.name)
    .filter((name): name is string => Boolean(name));
}

function ProfessionalAnalysis({
  output,
  snapshot,
}: {
  output: NonNullable<FactReport["analysis"]["output"]>;
  snapshot: FactReport["snapshot"];
}) {
  const directions = [...(output.test_directions ?? [])].sort(
    (a, b) => priorityOrder[a.priority] - priorityOrder[b.priority],
  );
  const hasDirections = output.test_directions != null;
  const crossModuleCandidates = directions.filter(
    (item) => evidenceModuleIndexes(item.evidence_refs).length >= 2,
  );
  const crossModuleDirections = crossModuleCandidates.slice(0, 10);
  const regression = output.regression_recommendations.map((item) =>
    humanizeAnalysisText(item.content, snapshot),
  );
  const records = snapshot.modules.flatMap((module) => module.records);
  const executionSummaryRows = [
    { label: "自动化", summary: snapshot.pass_rate.automation },
    { label: "人工", summary: snapshot.pass_rate.manual },
    { label: "合计", summary: snapshot.pass_rate.overall },
  ].filter((row) => row.label === "合计" || row.summary.total > 0);
  const itemKey = (record: (typeof records)[number]) =>
    [record.module, record.case_number || record.title, record.test_item].join(
      "::",
    );
  const inconsistentItemKeys = new Set(
    records
      .filter((record) => Boolean(record.result_consistency?.trim()))
      .map(itemKey),
  );
  const inconsistentItemCount = inconsistentItemKeys.size;
  const dataQualityItems = [
    {
      label: "自动化记录失败",
      value: records.filter(
        (record) =>
          record.source.includes("自动化") && record.status === "failed",
      ).length,
      detail: "已选自动化记录中的失败项",
    },
    {
      label: "人工记录未执行",
      value: records.filter(
        (record) =>
          record.source.includes("人工") && record.status === "not_executed",
      ).length,
      detail: "已选人工记录中尚未执行的项目",
    },
    {
      label: "阻塞记录",
      value: records.filter((record) => record.status === "blocked").length,
      detail: "当前条件下无法完成验证的记录",
    },
    {
      label: "不一致测试项",
      value: inconsistentItemCount,
      detail: "按模块和用例编号去重，双方原始记录均保留",
    },
  ].filter((item) => item.value > 0);
  const simulationMode =
    snapshot.basic_information.automation_execution?.execution_mode ===
    "data_driven_simulation";
  const realFailures = records.filter(
    (record) =>
      record.status === "failed" &&
      !(simulationMode && record.source.includes("自动化")),
  );
  const confirmedFailures = realFailures.filter(
    (record) => !inconsistentItemKeys.has(itemKey(record)),
  );
  const simulatedRecords = records.filter(
    (record) => simulationMode && record.source.includes("自动化"),
  );
  const manualCases = new Set(
    records
      .filter((record) => record.source.includes("人工"))
      .map((record) => record.case_number)
      .filter(Boolean),
  );
  const unresolvedSimulation = simulatedRecords.some(
    (record) =>
      record.status === "failed" ||
      !record.case_number ||
      !manualCases.has(record.case_number),
  );
  const unknownStatus = records.some(
    (record) =>
      !["passed", "failed", "blocked", "not_executed"].includes(record.status),
  );
  const qualityStatus =
    output.quality_status ??
    (confirmedFailures.length > 0
      ? "not_met"
      : !records.length ||
          realFailures.length > 0 ||
          unresolvedSimulation ||
          records.some((record) =>
            ["blocked", "not_executed"].includes(record.status),
          ) ||
          inconsistentItemCount > 0 ||
          unknownStatus
        ? "undetermined"
        : records.every((record) => record.status === "passed")
          ? "met"
          : "undetermined");
  const qualityLabels = {
    met: "本轮范围达标",
    conditional: "有条件达标",
    not_met: "测试要求未达标",
    undetermined: "本轮验证未达标",
  };
  const qualityTone =
    qualityStatus === "met"
      ? "good"
      : qualityStatus === "conditional"
        ? "normal"
        : "warn";

  const scopeNote = humanizeScopeNote(
    output.stage_recommendation.content,
    snapshot,
  );
  const qualityExplanation =
    qualityStatus === "met"
      ? "本结论仅适用于本报告选定范围，不外推至未纳入本轮的产品能力。"
      : qualityStatus === "not_met"
        ? "本轮存在可信的非模拟执行失败记录，相关测试要求尚未达成。"
        : qualityStatus === "conditional"
          ? "本轮结果满足部分条件，但仍有需要按条件跟进的事项。"
          : "这里的“未达标”指本轮验证证据或覆盖尚未闭环，不代表已经确认产品质量不合格；模拟失败、未执行和结果不一致均需进一步核实。";

  const priorityGroups = [
    { key: "high" as const, label: "高优先级" },
    { key: "medium" as const, label: "中优先级" },
    { key: "low" as const, label: "低优先级" },
  ].map((group) => ({
    ...group,
    items: directions.filter((item) => item.priority === group.key),
  }));

  const overall = output.overall_evaluation;
  const mainIssues = overall
    ? overall.main_issues.map((item) =>
        humanizeAnalysisText(item.content, snapshot),
      )
    : hasDirections
      ? directions
          .slice(0, 5)
          .map(
            (item) =>
              `${humanizeAnalysisText(item.title, snapshot)}：${humanizeAnalysisText(item.coverage_gap, snapshot)}`,
          )
      : [];
  const qualityRisks = overall
    ? overall.quality_risks.map((item) =>
        humanizeAnalysisText(item.content, snapshot),
      )
    : hasDirections
      ? directions
          .slice(0, 5)
          .map(
            (item) =>
              `${humanizeAnalysisText(item.title, snapshot)}：${humanizeAnalysisText(item.risk, snapshot)}`,
          )
      : output.risks.map((item) =>
          humanizeAnalysisText(item.content, snapshot),
        );
  const nextSteps = overall
    ? overall.next_steps.map((item) =>
        humanizeAnalysisText(item.content, snapshot),
      )
    : hasDirections
      ? directions
          .slice(0, 5)
          .map(
            (item) =>
              `${humanizeAnalysisText(item.title, snapshot)}：${humanizeAnalysisText(item.direction, snapshot)}`,
          )
      : output.additional_verifications.map((item) =>
          humanizeAnalysisText(item.content, snapshot),
        );

  return (
    <div className="v030-professional-analysis">
      <section className="v030-analysis-conclusion">
        <div className="v030-analysis-section-kicker">01 · 结论先行</div>
        <h3>整体测试评价</h3>
        <div className="v030-analysis-quality-line">
          <span>本轮测试结论</span>
          <Status tone={qualityTone}>{qualityLabels[qualityStatus]}</Status>
        </div>
        <p className="v030-analysis-overall-summary">
          {humanizeAnalysisText(
            output.stage_recommendation.suggestion,
            snapshot,
          )}
        </p>
        <p className="v030-analysis-table-note">{qualityExplanation}</p>
        <div className="v030-analysis-overall-content">
          <strong>本轮范围与执行情况</strong>
          <div className="v030-analysis-table-wrap">
            <table className="v030-analysis-table v030-analysis-execution-table">
              <thead>
                <tr>
                  <th>记录来源</th>
                  <th>记录总数</th>
                  <th>通过</th>
                  <th>失败</th>
                  <th>阻塞</th>
                  <th>未执行</th>
                </tr>
              </thead>
              <tbody>
                {executionSummaryRows.map(({ label, summary }) => (
                  <tr
                    key={label}
                    className={
                      label === "合计"
                        ? "v030-analysis-execution-total"
                        : undefined
                    }
                  >
                    <th scope="row">{label}</th>
                    <td>{summary.total}</td>
                    <td>{summary.passed}</td>
                    <td>{summary.failed}</td>
                    <td>{summary.blocked}</td>
                    <td>{summary.not_executed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {scopeNote && <p className="v030-analysis-scope-note">{scopeNote}</p>}
        </div>
      </section>

      <AnalysisSummarySection
        number="02"
        title="已验证成果"
        tone="positive"
        items={(output.verified_strengths ?? []).map((item) =>
          humanizeAnalysisText(item.content, snapshot),
        )}
        emptyText="本轮选定记录中没有可单独确认的有效通过成果。"
      />
      <AnalysisSummarySection
        number="03"
        title="主要问题"
        tone="warning"
        items={mainIssues}
        emptyText="本轮选定记录中未发现需要单独列出的不通过、阻塞或覆盖缺口。"
      />
      <AnalysisSummarySection
        number="04"
        title="质量风险"
        tone="warning"
        items={qualityRisks}
        emptyText="本轮分析未识别出有事实依据、需要单独列出的质量风险。"
      />
      <AnalysisSummarySection
        number="05"
        title="后续验证重点"
        items={nextSteps}
        emptyText="当前选定范围内暂无额外的后续验证建议。"
      />

      {hasDirections && crossModuleDirections.length > 0 && (
        <section className="v030-analysis-block">
          <div className="v030-analysis-section-kicker">06 · 关联影响</div>
          <h3>跨模块关联</h3>
          <div className="v030-analysis-table-wrap">
            <table className="v030-analysis-table v030-analysis-cross-table">
              <thead>
                <tr>
                  <th>关联问题</th>
                  <th>涉及模块</th>
                  <th>潜在影响</th>
                  <th>建议验证</th>
                </tr>
              </thead>
              <tbody>
                {crossModuleDirections.map((item, index) => (
                  <tr key={item.title + "-" + index}>
                    <td>
                      <strong>
                        {humanizeAnalysisText(item.title, snapshot)}
                      </strong>
                    </td>
                    <td>
                      {[
                        ...new Set(
                          evidenceModuleNames(item.evidence_refs, snapshot),
                        ),
                      ].join("、")}
                    </td>
                    <td>{humanizeAnalysisText(item.risk, snapshot)}</td>
                    <td>{humanizeAnalysisText(item.direction, snapshot)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {crossModuleCandidates.length > crossModuleDirections.length && (
            <p className="v030-analysis-table-note">
              其余 {crossModuleCandidates.length - crossModuleDirections.length}{" "}
              项关联方向保留在完整分析明细中。
            </p>
          )}
        </section>
      )}

      {(dataQualityItems.length > 0 || simulationMode) && (
        <section className="v030-analysis-block">
          <div className="v030-analysis-section-kicker">07 · 证据与覆盖</div>
          <h3>覆盖缺口与数据质量</h3>
          {dataQualityItems.length > 0 && (
            <div className="v030-analysis-quality-grid">
              {dataQualityItems.map((item) => (
                <article key={item.label}>
                  <span>{item.label}</span>
                  <strong>{item.value}</strong>
                  <small>{item.detail}</small>
                </article>
              ))}
            </div>
          )}
          {simulationMode && (
            <p className="v030-analysis-data-note">
              本报告包含 data_driven_simulation
              模拟执行记录。模拟结果可用于检查自动化流程，
              不能单独作为设备实机通过的证据。
            </p>
          )}
        </section>
      )}

      {hasDirections && directions.length > 0 && (
        <section className="v030-analysis-block v030-analysis-directions">
          <div className="v030-analysis-section-kicker">08 · 重点测试方向</div>
          <h3>重点测试方向（{directions.length} 项）</h3>
          <div className="v030-analysis-details-content">
            {priorityGroups.map((group) =>
              group.items.length > 0 ? (
                <details
                  className="v030-analysis-priority-details"
                  key={group.key}
                  open={group.key === "high"}
                >
                  <summary>
                    {group.label}（{group.items.length} 项）
                  </summary>
                  <ol className="v030-analysis-direction-list">
                    {group.items.map((item, index) => {
                      const modules = [
                        ...new Set(
                          evidenceModuleNames(item.evidence_refs, snapshot),
                        ),
                      ];
                      return (
                        <li key={item.title + "-" + index}>
                          <header>
                            <strong>
                              {humanizeAnalysisText(item.title, snapshot)}
                            </strong>
                            <span
                              className={
                                "v030-priority-badge v030-priority-badge--" +
                                item.priority
                              }
                            >
                              {priorityLabels[item.priority]}
                            </span>
                          </header>
                          <dl>
                            <div>
                              <dt>关联模块</dt>
                              <dd>
                                {modules.length
                                  ? modules.join("、")
                                  : "未能定位到具体模块"}
                              </dd>
                            </div>
                            <div>
                              <dt>覆盖缺口</dt>
                              <dd>
                                {humanizeAnalysisText(
                                  item.coverage_gap,
                                  snapshot,
                                )}
                              </dd>
                            </div>
                            <div>
                              <dt>风险</dt>
                              <dd>
                                {humanizeAnalysisText(item.risk, snapshot)}
                              </dd>
                            </div>
                            <div>
                              <dt>建议</dt>
                              <dd>
                                {humanizeAnalysisText(item.direction, snapshot)}
                              </dd>
                            </div>
                          </dl>
                        </li>
                      );
                    })}
                  </ol>
                </details>
              ) : null,
            )}
          </div>
        </section>
      )}
      {!hasDirections && (
        <p className="v030-analysis-table-note">
          历史分析未提供结构化测试方向；以上总体评价根据该报告已有的事实记录和分析字段整理。
        </p>
      )}
      {regression.length > 0 && (
        <section className="v030-analysis-block v030-analysis-regression">
          <div className="v030-analysis-section-kicker">09 · 版本变更回归</div>
          <h3>条件式回归建议</h3>
          <p className="v030-analysis-table-note">
            按建议中的触发条件选择回归对象；不要将新增测试覆盖直接等同于回归任务。
          </p>
          <details className="v030-analysis-details v030-analysis-regression-details">
            <summary>展开 {regression.length} 条回归建议</summary>
            <div className="v030-analysis-details-content">
              <ol className="v030-regression-cards">
                {regression.map((item, index) => (
                  <li key={index}>
                    <span>R{String(index + 1).padStart(2, "0")}</span>
                    <p>{item}</p>
                  </li>
                ))}
              </ol>
            </div>
          </details>
        </section>
      )}
    </div>
  );
}
function AnalysisSummarySection({
  number,
  title,
  items,
  emptyText,
  tone = "neutral",
}: {
  number: string;
  title: string;
  items: string[];
  emptyText: string;
  tone?: "positive" | "warning" | "neutral";
}) {
  return (
    <section
      className={`v030-analysis-block v030-analysis-summary-section v030-analysis-summary-section--${tone}`}
    >
      <div className="v030-analysis-section-kicker">
        {number} · {title}
      </div>
      <h3>{title}</h3>
      {items.length === 0 ? (
        <p className="v030-analysis-summary-empty">{emptyText}</p>
      ) : (
        <ul className="v030-analysis-summary-list">
          {items.map((item, index) => (
            <li key={`${item}-${index}`}>{item}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
