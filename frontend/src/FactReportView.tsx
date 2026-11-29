import type {
  FactReport,
  ReportAttachmentCleanupImpact,
} from "./factReportsApi";
import { ReportAttachmentActions } from "./ReportAttachmentActions";

type FactReportViewProps = {
  report: FactReport;
  cleanupImpact: ReportAttachmentCleanupImpact | null;
  busy: boolean;
  onPrepareCleanup: () => void;
  onCleanup: () => void;
  onRetryAnalysis: () => void;
  onDelete: () => void;
};

const analysisStatusLabels: Record<string, string> = {
  not_enabled: "AI 分析未启用",
  not_configured: "AI 分析未启用",
  pending: "AI 分析中",
  completed: "AI 分析已完成",
  failed: "AI 分析未完成",
  cancelled: "AI 分析已取消",
};

function analysisMessage(report: FactReport) {
  if (
    ["completed", "not_enabled", "not_configured"].includes(
      report.analysis.status,
    )
  )
    return "";
  const errorKind = report.analysis.error?.kind;
  if (report.analysis.status === "failed" && errorKind === "output_truncated") {
    return "模型返回内容不完整，事实报告仍可正常阅读。";
  }
  if (report.analysis.status === "failed" && errorKind === "timeout") {
    return "模型请求超时，事实报告仍可正常阅读。";
  }
  return report.analysis.message;
}

export function FactReportView({
  report,
  cleanupImpact,
  busy,
  onPrepareCleanup,
  onCleanup,
  onRetryAnalysis,
  onDelete,
}: FactReportViewProps) {
  return (
    <div className="fact-report-view">
      <div className="fact-report-view-summary">
        <div>
          <span>在线报告状态</span>
          <strong>{reportStatusLabel(report.lifecycle_status)}</strong>
        </div>
        <div>
          <span>AI 分析状态</span>
          <strong>
            {analysisStatusLabels[report.analysis.status] ?? "状态待确认"}
          </strong>
          {analysisMessage(report) && <p>{analysisMessage(report)}</p>}
        </div>
      </div>
      {report.snapshot.warnings.map((warning) => (
        <p key={warning} role="status" className="fact-report-view-warning">
          {warning}
        </p>
      ))}
      <ReportAttachmentActions
        report={report}
        cleanupImpact={cleanupImpact}
        busy={busy}
        onPrepareCleanup={onPrepareCleanup}
        onCleanup={onCleanup}
      />
      {report.analysis.status !== "pending" && (
        <button type="button" disabled={busy} onClick={onRetryAnalysis}>
          {report.analysis.status === "completed"
            ? "重新运行分析"
            : "重试报告分析"}
        </button>
      )}
      <iframe
        className="fact-report-document-frame"
        title="最终测试报告预览"
        src={"/api/fact-reports/" + report.id + ".html"}
      />
      <div className="fact-report-view-downloads">
        <a href={"/api/fact-reports/" + report.id + ".html"} download>
          下载 HTML 报告
        </a>
        <a href={"/api/fact-reports/" + report.id + ".txt"} download>
          下载纯文字报告
        </a>
      </div>
      <button type="button" disabled={busy} onClick={onDelete}>
        删除在线报告
      </button>
    </div>
  );
}

function reportStatusLabel(status: FactReport["lifecycle_status"]) {
  return { current: "已生成", stale: "已过期", superseded: "已覆盖" }[status];
}
