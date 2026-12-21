import { useEffect, useState } from "react";
import { Alert, Button, Card, Descriptions, Space, Spin, Tabs, Typography } from "antd";
import { ArrowLeftOutlined, DownloadOutlined } from "@ant-design/icons";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { ReportDetail } from "../types/api";

const { Title, Text } = Typography;

export function ReportDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [report, setReport] = useState<ReportDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    setError(null);
    void api
      .getReport(id)
      .then((r) => setReport(r))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load report."))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) {
    return (
      <div style={{ textAlign: "center", padding: 64 }}>
        <Spin size="large" />
        <div style={{ marginTop: 12, color: "#64748b" }}>Loading report...</div>
      </div>
    );
  }

  if (error || !report) {
    return (
      <Alert
        type="error"
        showIcon
        message="Unable to load report"
        description={error || "Report not found."}
        action={<Button onClick={() => navigate("/reports")}>Back to Reports</Button>}
      />
    );
  }

  const reportJson = (report.report_json as Record<string, unknown> | null) ?? {};
  const qLang = String(reportJson.question_language ?? "");
  const isPersian = qLang === "fa" || /[\u0600-\u06FF]/.test(report.title || "");
  const reportDir = isPersian ? "rtl" : qLang === "mixed" ? "auto" : "ltr";
  const stopReason = String(reportJson.stop_reason ?? "");
  const researchOutcome = String(reportJson.research_outcome ?? "");
  const freshness = (reportJson.freshness_summary as Record<string, unknown> | undefined) ?? undefined;
  const synthVal = (reportJson.synthesis_validation as Record<string, unknown> | undefined) ?? undefined;
  const synthWarnings = Array.isArray(synthVal?.warnings) ? (synthVal.warnings as string[]) : [];

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/reports")}>
            Reports
          </Button>
          <Title level={4} style={{ margin: 0 }}>
            {report.title}
          </Title>
          <StatusTag status={report.confidence_level} />
        </Space>
        <Space>
          <Button icon={<DownloadOutlined />} href={api.getReportExportUrl(report.id, "markdown")}>
            Export Markdown
          </Button>
          <Button icon={<DownloadOutlined />} href={api.getReportExportUrl(report.id, "html")}>
            Export HTML
          </Button>
          <Button icon={<DownloadOutlined />} href={api.getReportExportUrl(report.id, "json")}>
            Export JSON
          </Button>
        </Space>
      </Space>

      <Card size="small">
        <Descriptions size="small" bordered column={3}>
          <Descriptions.Item label="Generated">{formatDateTime(report.generated_at)}</Descriptions.Item>
          <Descriptions.Item label="Confidence Score">{report.confidence_score.toFixed(2)}</Descriptions.Item>
          <Descriptions.Item label="Sources / Findings">
            {report.sources_count} / {report.findings_count}
          </Descriptions.Item>
          <Descriptions.Item label="Task" span={3}>
            <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/tasks/${report.task_id}`)}>
              View Task ({report.task_id})
            </Button>
          </Descriptions.Item>
          {stopReason && (
            <Descriptions.Item label="Outcome / Stop Reason" span={3}>
              <StatusTag status={researchOutcome || stopReason} /> <span>{stopReason}</span>
            </Descriptions.Item>
          )}
          {freshness && (
            <Descriptions.Item label="Freshness" span={3}>
              Intent: {String(freshness.temporal_intent ?? "evergreen")} | Fresh:{" "}
              {String(freshness.fresh_count ?? 0)} | Stale: {String(freshness.stale_count ?? 0)} | Unknown:{" "}
              {String(freshness.unknown_count ?? 0)}
            </Descriptions.Item>
          )}
        </Descriptions>
      </Card>

      {synthWarnings.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message="Synthesis Validation Warnings"
          description={synthWarnings.join(" ")}
        />
      )}

      <Card>
        <Tabs
          items={[
            {
              key: "markdown",
              label: "Rendered Report",
              children: (
                <div className="markdown-report" dir={reportDir} lang={isPersian ? "fa" : "en"}>
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{report.markdown_content}</ReactMarkdown>
                </div>
              ),
            },
            {
              key: "raw-md",
              label: "Markdown Source",
              children: (
                <pre style={{ whiteSpace: "pre-wrap", fontSize: 13, background: "#f8fafc", padding: 16 }}>
                  {report.markdown_content}
                </pre>
              ),
            },
            {
              key: "json",
              label: "JSON Structure",
              children: (
                <pre style={{ whiteSpace: "pre-wrap", fontSize: 12, background: "#f8fafc", padding: 16 }}>
                  {JSON.stringify(report.report_json, null, 2)}
                </pre>
              ),
            },
          ]}
        />
        {(report.markdown_path || report.html_path || report.json_path) && (
          <Text type="secondary" style={{ fontSize: 12 }}>
            Saved copies: {report.markdown_path ? "MD" : ""} {report.html_path ? "HTML" : ""}{" "}
            {report.json_path ? "JSON" : ""}
          </Text>
        )}
      </Card>
    </Space>
  );
}
