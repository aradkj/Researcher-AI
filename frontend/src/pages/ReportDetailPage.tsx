import { useEffect, useState } from "react";
import { Alert, Button, Card, Descriptions, message, Space, Spin, Table, Tabs, Tag, Typography } from "antd";
import { ArrowLeftOutlined, DownloadOutlined, FileWordOutlined } from "@ant-design/icons";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { ReportDetail } from "../types/api";

const { Title, Text } = Typography;

function getStableClaimRowKey(row: Record<string, unknown>, index: number): string {
  const claimId = typeof row.claim_id === "string" ? row.claim_id.trim() : "";
  if (claimId) return claimId;
  const text = typeof row.text === "string" ? row.text.trim() : "";
  if (text) return `legacy-${text.slice(0, 64)}-${index}`;
  return `claim-row-${index}`;
}

export function ReportDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [report, setReport] = useState<ReportDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportingDocx, setExportingDocx] = useState(false);

  const handleExportDocx = async () => {
    if (!report || exportingDocx) return;
    setExportingDocx(true);
    try {
      const { filename } = await api.downloadReportDocx(report.id);
      message.success(`Exported ${filename}`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to export Word document.");
    } finally {
      setExportingDocx(false);
    }
  };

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
  const sufficiency = (reportJson.research_sufficiency as Record<string, unknown> | undefined) ?? undefined;
  const semanticSummary = (reportJson.semantic_reasoning_summary as Record<string, unknown> | undefined) ?? undefined;
  const semanticAssessments = Array.isArray(semanticSummary?.assessments)
    ? (semanticSummary.assessments as Array<Record<string, unknown>>)
    : [];
  const claimAggregations = Array.isArray(semanticSummary?.claim_aggregations)
    ? (semanticSummary.claim_aggregations as Array<Record<string, unknown>>)
    : [];
  const semanticStatus = String(semanticSummary?.status ?? "");
  const semanticReadiness = String(semanticSummary?.readiness ?? "");
  const assessmentsOmitted = Number(semanticSummary?.assessments_omitted_count ?? 0);
  const assessmentsTotal = Number(semanticSummary?.assessments_total_count ?? semanticAssessments.length);
  const assessmentsStored = Number(semanticSummary?.assessments_stored_count ?? semanticAssessments.length);
  const budgetSkippedPairs = Number(semanticSummary?.budget_skipped_pairs ?? 0);
  const synthVal = (reportJson.synthesis_validation as Record<string, unknown> | undefined) ?? undefined;
  const synthWarnings = Array.isArray(synthVal?.warnings) ? (synthVal.warnings as string[]) : [];
  const synthCounts = (synthVal?.status_counts as Record<string, number> | undefined) ?? undefined;
  const rawClaimsTrace = Array.isArray(synthVal?.claims_trace)
    ? (synthVal.claims_trace as Array<Record<string, unknown>>)
    : [];
  const claimsTrace = rawClaimsTrace.map((row, idx) => ({
    ...row,
    row_key: getStableClaimRowKey(row, idx),
  }));
  const omittedClaimsCount = Number(
    synthVal?.claims_omitted_count ?? synthVal?.truncated_claims_count ?? 0,
  );
  const totalClaimsDetected = Number(
    synthVal?.total_claims_detected ?? synthCounts?.total ?? claimsTrace.length,
  );
  const claimsValidatedCount = Number(
    synthVal?.claims_validated_count ?? synthCounts?.total ?? claimsTrace.length,
  );
  const validationTruncated =
    Boolean(synthVal?.validation_truncated) || omittedClaimsCount > 0;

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
        <Space wrap>
          <Button
            type="primary"
            icon={<FileWordOutlined />}
            loading={exportingDocx}
            disabled={exportingDocx}
            onClick={() => void handleExportDocx()}
          >
            Export Word (.docx)
          </Button>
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
          {sufficiency && Boolean(sufficiency.status) && (
            <Descriptions.Item label="Research Sufficiency" span={3}>
              <StatusTag status={String(sufficiency.status)} />{" "}
              <span>{String(sufficiency.explanation ?? "")}</span>
            </Descriptions.Item>
          )}
          {semanticSummary && Boolean(semanticStatus) && (
            <Descriptions.Item label="Semantic Reasoning" span={3}>
              <Space wrap size={[6, 6]}>
                <Tag
                  color={
                    semanticStatus === "completed"
                      ? "green"
                      : semanticStatus === "completed_with_fallbacks" || semanticStatus === "partially_completed"
                        ? "orange"
                        : semanticStatus === "unavailable" || semanticStatus === "failed"
                          ? "red"
                          : "default"
                  }
                >
                  {semanticStatus}
                </Tag>
                {semanticReadiness && semanticReadiness !== semanticStatus && (
                  <Tag>{semanticReadiness}</Tag>
                )}
                <span>
                  Assessed: {String(semanticSummary.pairs_assessed ?? semanticAssessments.length)} | LLM:{" "}
                  {String(semanticSummary.llm_assessed_count ?? 0)} | Cache:{" "}
                  {String(semanticSummary.cache_hits ?? 0)} | Fallback:{" "}
                  {String(semanticSummary.fallback_count ?? 0)} | Unverified skips:{" "}
                  {String(semanticSummary.unverified_excerpt_skips ?? 0)}
                </span>
                {Number(semanticSummary.connection_failures ?? 0) > 0 && (
                  <Tag color="red">Connection failures: {String(semanticSummary.connection_failures)}</Tag>
                )}
                {Number(semanticSummary.timeout_failures ?? 0) > 0 && (
                  <Tag color="orange">Timeouts: {String(semanticSummary.timeout_failures)}</Tag>
                )}
                {Number(semanticSummary.http_client_failures ?? 0) > 0 && (
                  <Tag color="red">HTTP 4xx: {String(semanticSummary.http_client_failures)}</Tag>
                )}
                {Number(semanticSummary.http_server_failures ?? 0) > 0 && (
                  <Tag color="red">HTTP 5xx: {String(semanticSummary.http_server_failures)}</Tag>
                )}
                {Number(semanticSummary.invalid_response_failures ?? 0) > 0 && (
                  <Tag color="orange">Invalid output: {String(semanticSummary.invalid_response_failures)}</Tag>
                )}
              </Space>
            </Descriptions.Item>
          )}
        </Descriptions>
      </Card>

      {(assessmentsOmitted > 0 || budgetSkippedPairs > 0) && (
        <Alert
          type="warning"
          showIcon
          message="Incomplete Semantic Coverage"
          description={`Total assessed: ${assessmentsTotal} | Stored: ${assessmentsStored} | Omitted from view: ${assessmentsOmitted} | Budget-skipped pairs: ${budgetSkippedPairs}.`}
        />
      )}

      {claimAggregations.length > 0 && (
        <Card size="small" title="Cross-Source Claim Aggregations" dir={reportDir}>
          <Space direction="vertical" size="small" style={{ width: "100%" }}>
            {claimAggregations.map((agg, idx) => (
              <div key={`agg-${String(agg.claim_id ?? idx)}`}>
                <Space wrap size={[6, 6]}>
                  <Tag
                    color={
                      agg.aggregated_status === "supported"
                        ? "green"
                        : agg.aggregated_status === "contested" || agg.aggregated_status === "contradicted"
                          ? "red"
                          : agg.aggregated_status === "partially_supported"
                            ? "orange"
                            : "default"
                    }
                  >
                    {String(agg.aggregated_status ?? "unverifiable")}
                  </Tag>
                  <Tag color={agg.coverage_complete ? "blue" : "orange"}>
                    {agg.coverage_complete ? "complete" : agg.budget_exhausted ? "budget_exhausted" : "partial"}
                  </Tag>
                  <span>
                    {String(agg.claim_preview ?? agg.claim_id ?? "")} — eval:{" "}
                    {String(agg.evaluated_pairs_count ?? 0)}, sup: {String(agg.supported_pair_count ?? 0)}, con:{" "}
                    {String(agg.contradicted_pair_count ?? 0)}, unv: {String(agg.unverifiable_pair_count ?? 0)}
                  </span>
                </Space>
              </div>
            ))}
          </Space>
        </Card>
      )}

      {semanticAssessments.length > 0 && (
        <Card size="small" title="Semantic Evidence Assessments" dir={reportDir}>
          <Space direction="vertical" size="small" style={{ width: "100%" }}>
            {semanticAssessments.map((item, idx) => (
              <div key={`${String(item.claim_id ?? idx)}-${String(item.evidence_id ?? idx)}-${idx}`}>
                <Space wrap size={[6, 6]}>
                  <Tag>{String(item.relationship ?? "unverifiable")}</Tag>
                  <Tag color={item.assessment_source === "hybrid_llm_validated" ? "blue" : "default"}>
                    {String(item.assessment_source ?? "deterministic_only")}
                  </Tag>
                  {Boolean(item.source_id || item.evidence_id) && (
                    <Tag>{String(item.source_id || "")}:{String(item.evidence_id || "")}</Tag>
                  )}
                  {Boolean(item.supporting_span_present) && (
                    <Tag color={item.supporting_span_verified ? "green" : "red"}>
                      sup-span: {item.supporting_span_verified ? "verified" : "failed"}
                    </Tag>
                  )}
                  {Boolean(item.contradicting_span_present) && (
                    <Tag color={item.contradicting_span_verified ? "green" : "red"}>
                      con-span: {item.contradicting_span_verified ? "verified" : "failed"}
                    </Tag>
                  )}
                  {Boolean(item.fallback_reason) && (
                    <Tag color="orange">fallback: {String(item.fallback_reason)}</Tag>
                  )}
                  {typeof item.duration_ms === "number" && (
                    <span>{item.duration_ms.toFixed(1)} ms</span>
                  )}
                  <span>{String(item.explanation ?? "")}</span>
                </Space>
              </div>
            ))}
          </Space>
        </Card>
      )}

      {synthWarnings.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message="Synthesis Validation Warnings"
          description={synthWarnings.join(" ")}
        />
      )}

      {synthVal && (synthCounts || claimsTrace.length > 0) && (
        <Card
          size="small"
          title="Claim-Level Evidence Validation (V2)"
          extra={
            validationTruncated ? (
              <Tag color="orange" aria-label={`Incomplete validation: ${omittedClaimsCount} omitted`}>
                Incomplete ({omittedClaimsCount} omitted)
              </Tag>
            ) : (
              <Tag color="blue" aria-label="All detected claims evaluated">
                Complete ({claimsValidatedCount}/{totalClaimsDetected})
              </Tag>
            )
          }
          dir={reportDir}
        >
          {validationTruncated && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 12 }}
              message="Incomplete Claim-Level Validation"
              description={`Validated ${claimsValidatedCount} of ${totalClaimsDetected} detected claims (${omittedClaimsCount} omitted beyond validation limit).`}
            />
          )}
          {synthCounts && (
            <Space wrap size={[6, 6]} style={{ marginBottom: claimsTrace.length > 0 ? 12 : 0 }}>
              <Tag>Detected: {totalClaimsDetected}</Tag>
              <Tag>Validated: {claimsValidatedCount}</Tag>
              <Tag color="green">Supported: {synthCounts.supported ?? 0}</Tag>
              <Tag color="gold">Partial: {synthCounts.partially_supported ?? 0}</Tag>
              <Tag color="orange">Unsupported: {synthCounts.unsupported ?? 0}</Tag>
              <Tag>Unverifiable: {synthCounts.unverifiable ?? 0}</Tag>
              <Tag color="red">Contradicted: {synthCounts.contradicted ?? 0}</Tag>
              <Tag color="volcano">Invalid Citation: {synthCounts.citation_invalid ?? 0}</Tag>
              <Tag color="magenta">Numeric Mismatch: {synthCounts.numeric_mismatch ?? 0}</Tag>
              <Tag color="purple">Temporal Mismatch: {synthCounts.temporal_mismatch ?? 0}</Tag>
              <Tag color="geekblue">Insufficient Attribution: {synthCounts.insufficient_attribution ?? 0}</Tag>
            </Space>
          )}
          {claimsTrace.length > 0 ? (
            <Table
              size="small"
              rowKey="row_key"
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              dataSource={claimsTrace}
              columns={[
                {
                  title: "Status",
                  dataIndex: "status",
                  width: 170,
                  render: (val: unknown) => <StatusTag status={String(val ?? "unverifiable")} />,
                },
                {
                  title: "Claim",
                  dataIndex: "text",
                  render: (val: unknown) => <span dir="auto">{String(val ?? "")}</span>,
                },
                {
                  title: "Evidence IDs",
                  dataIndex: "supporting_evidence_ids",
                  width: 160,
                  render: (val: unknown) => {
                    const ids = Array.isArray(val) ? (val as string[]) : [];
                    return ids.length > 0 ? (
                      <code dir="ltr">{ids.join(", ")}</code>
                    ) : (
                      <Text type="secondary">None</Text>
                    );
                  },
                },
                {
                  title: "Details",
                  dataIndex: "explanation",
                  width: 240,
                  render: (val: unknown, row: Record<string, unknown>) => {
                    const urls = Array.isArray(row.associated_source_urls)
                      ? (row.associated_source_urls as string[])
                      : [];
                    return (
                      <Space direction="vertical" size={2}>
                        <span>{String(val ?? "")}</span>
                        {urls.slice(0, 2).map((u) => (
                          <a key={u} href={u} target="_blank" rel="noreferrer" dir="ltr">
                            {u}
                          </a>
                        ))}
                      </Space>
                    );
                  },
                },
              ]}
            />
          ) : (
            <Text type="secondary">No claim-level trace records available for this report.</Text>
          )}
        </Card>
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
