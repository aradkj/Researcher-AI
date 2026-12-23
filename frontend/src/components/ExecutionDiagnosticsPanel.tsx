import { Alert, Card, Descriptions, Empty, Space, Tag, Typography } from "antd";
import type { ExecutionDiagnostics } from "../types/api";

const { Text } = Typography;

interface ExecutionDiagnosticsPanelProps {
  diagnostics?: ExecutionDiagnostics | null;
  executionStatus?: string;
  stopReason?: string | null;
  researchOutcome?: string | null;
  isLive?: boolean;
}

function outcomeColor(outcome?: string | null): string {
  switch (outcome) {
    case "sufficient":
      return "success";
    case "partial":
      return "warning";
    case "insufficient":
      return "orange";
    case "cancelled":
      return "default";
    case "failed":
      return "error";
    default:
      return "processing";
  }
}

export function ExecutionDiagnosticsPanel({
  diagnostics,
  executionStatus,
  stopReason,
  researchOutcome,
  isLive = false,
}: ExecutionDiagnosticsPanelProps) {
  const search = diagnostics?.search && typeof diagnostics.search === "object" ? diagnostics.search : undefined;
  const sc =
    diagnostics?.source_collection && typeof diagnostics.source_collection === "object"
      ? diagnostics.source_collection
      : undefined;
  const terminal =
    diagnostics?.terminal && typeof diagnostics.terminal === "object" ? diagnostics.terminal : undefined;
  const topRateLimiter =
    diagnostics?.rate_limiter && typeof diagnostics.rate_limiter === "object"
      ? diagnostics.rate_limiter
      : search?.rate_limiter;
  const retryInfo =
    diagnostics?.retry && typeof diagnostics.retry === "object" ? diagnostics.retry : undefined;

  const effectiveStopReason = stopReason || terminal?.stop_reason || null;
  const effectiveOutcome = researchOutcome || terminal?.research_outcome || null;
  const effectiveStatus = executionStatus || terminal?.execution_status || null;

  const hasAny = Boolean(search || sc || terminal || topRateLimiter || retryInfo || effectiveStopReason || effectiveOutcome);
  if (!hasAny) {
    return (
      <Space direction="vertical" size="small" style={{ width: "100%" }}>
        <Tag>Unavailable</Tag>
        <Empty description="Execution diagnostics are not available for this task." />
      </Space>
    );
  }

  const showSufficiencyWarning =
    effectiveStatus === "completed" &&
    effectiveOutcome &&
    effectiveOutcome !== "sufficient";

  const showPartialWarning = Boolean(
    search?.partial_execution || sc?.partial_acquisition || diagnostics?.execution?.partial
  );

  const retryCount = retryInfo?.retry_count ?? search?.retry_count ?? 0;
  const retryWaitMs = retryInfo?.retry_wait_ms ?? search?.retry_wait_ms ?? 0;

  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <Space wrap>
        <Tag color={isLive ? "processing" : "default"}>{isLive ? "Live" : "Final"}</Tag>
        {showPartialWarning && <Tag color="warning">Partial</Tag>}
        {diagnostics?.schema_version && (
          <Tag color="blue">{`Schema ${diagnostics.schema_version}`}</Tag>
        )}
        {topRateLimiter?.scope && (
          <Tag>{`Limiter scope: ${topRateLimiter.scope}`}</Tag>
        )}
      </Space>

      {showSufficiencyWarning && (
        <Alert
          type={effectiveOutcome === "partial" ? "warning" : "error"}
          showIcon
          message="Workflow executed, but research evidence is not fully sufficient"
          description={
            <span dir="auto">
              Outcome: <strong>{effectiveOutcome}</strong>
              {effectiveStopReason ? ` (stop reason: ${effectiveStopReason})` : ""}
              {terminal?.completion_summary ? ` — ${terminal.completion_summary}` : ""}
            </span>
          }
        />
      )}

      {showPartialWarning && (
        <Alert
          type="warning"
          showIcon
          message="Partial execution or acquisition detected"
          description="Some planned queries or candidate sources were skipped, blocked, or failed during retrieval."
        />
      )}

      {(effectiveStatus || effectiveOutcome || effectiveStopReason) && (
        <Card size="small" title="Terminal Outcome">
          <Descriptions bordered size="small" column={3}>
            <Descriptions.Item label="Execution Status">
              {effectiveStatus ? <Tag>{effectiveStatus}</Tag> : "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Research Outcome">
              {effectiveOutcome ? (
                <Tag color={outcomeColor(effectiveOutcome)}>{effectiveOutcome}</Tag>
              ) : (
                "—"
              )}
            </Descriptions.Item>
            <Descriptions.Item label="Stop Reason">
              {effectiveStopReason ? <Text code>{effectiveStopReason}</Text> : "—"}
            </Descriptions.Item>
            {terminal?.completion_summary && (
              <Descriptions.Item label="Summary" span={3}>
                <span dir="auto">{terminal.completion_summary}</span>
              </Descriptions.Item>
            )}
          </Descriptions>
        </Card>
      )}

      {search && (
        <Card size="small" title="Search Execution & Provider Diagnostics">
          <Descriptions bordered size="small" column={3}>
            <Descriptions.Item label="Initial Planned">
              {search.initial_planned_count ?? search.planned_count ?? "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Follow-up Queries">
              {search.follow_up_count ?? "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Executed">
              {search.executed_count ?? "—"}
            </Descriptions.Item>
            <Descriptions.Item label="OK / Empty / Failed">
              {`${search.ok_count ?? 0} / ${search.empty_count ?? 0} / ${search.failed_count ?? 0}`}
            </Descriptions.Item>
            <Descriptions.Item label="Cancelled / Skipped">
              {`${search.cancelled_count ?? 0} / ${search.skipped_count ?? 0}`}
            </Descriptions.Item>
            <Descriptions.Item label="Retries (Wait ms)">
              {`${retryCount} (${retryWaitMs} ms)`}
            </Descriptions.Item>
            <Descriptions.Item label="Configured Provider">
              {search.configured_provider || "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Actual Providers">
              {search.actual_providers && search.actual_providers.length > 0
                ? search.actual_providers.map((p) => <Tag key={p}>{p}</Tag>)
                : "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Fallback Used">
              {search.fallback_used_count ?? 0}
            </Descriptions.Item>
            <Descriptions.Item label="Unique URLs / Domains">
              {`${search.unique_canonical_urls ?? 0} / ${search.unique_registrable_domains ?? 0}`}
            </Descriptions.Item>
            <Descriptions.Item label="Duplicate Hits Skipped">
              {search.duplicate_hits_skipped ?? 0}
            </Descriptions.Item>
            <Descriptions.Item label="Search Duration">
              {search.total_duration_ms !== undefined ? `${search.total_duration_ms} ms` : "—"}
            </Descriptions.Item>
          </Descriptions>
          {topRateLimiter?.providers && Object.keys(topRateLimiter.providers).length > 0 && (
            <div style={{ marginTop: 12 }}>
              <Text type="secondary" style={{ display: "block", marginBottom: 6 }}>
                Rate Limiter Snapshot ({topRateLimiter.scope || "per-provider"})
              </Text>
              <Space wrap>
                {Object.entries(topRateLimiter.providers).map(([providerName, stats]) => (
                  <Tag key={providerName}>
                    {`${providerName}: acq=${stats.acquired_count ?? 0}, waits=${stats.wait_count ?? 0} (${stats.total_wait_ms ?? 0}ms), rej=${stats.rejected_count ?? 0}, timeout=${stats.timeout_count ?? 0}${stats.cancelled_count ? `, cancel=${stats.cancelled_count}` : ""}`}
                  </Tag>
                ))}
              </Space>
            </div>
          )}
        </Card>
      )}

      {sc && (
        <Card size="small" title="Source Collection & Budget Diagnostics">
          <Descriptions bordered size="small" column={3}>
            <Descriptions.Item label="Raw Search Results">
              {sc.raw_results_count ?? "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Unique Candidates">
              {sc.unique_candidates_count ?? "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Invalid Candidates">
              {sc.invalid_candidates_count ?? 0}
            </Descriptions.Item>
            <Descriptions.Item label="Duplicate Skipped">
              {sc.duplicate_sources_skipped ?? 0}
            </Descriptions.Item>
            <Descriptions.Item label="Budget Skipped">
              {sc.skipped_budget_count ?? 0}
            </Descriptions.Item>
            <Descriptions.Item label="Blocked Sources">
              {sc.blocked_count ?? 0}
            </Descriptions.Item>
            <Descriptions.Item label="Retrieval Attempts">
              {sc.retrieval_attempts ?? "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Fetched / Failed">
              {`${sc.fetched_count ?? 0} / ${sc.fetch_failed_count ?? 0}`}
            </Descriptions.Item>
            <Descriptions.Item label="Truncated / Duration">
              {`${sc.truncated_count ?? 0} / ${sc.total_duration_ms ?? 0} ms`}
            </Descriptions.Item>
          </Descriptions>
        </Card>
      )}
    </Space>
  );
}
