import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  List,
  message,
  Popconfirm,
  Progress,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { ArrowLeftOutlined, FileTextOutlined, ReloadOutlined } from "@ant-design/icons";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { ExecutionDiagnosticsPanel } from "../components/ExecutionDiagnosticsPanel";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { ExecutionDiagnostics, ExecutionEvent, ResearchTaskDetail } from "../types/api";
import {
  applyDiagnosticsEvent,
  createInitialDiagnosticsEventState,
  mergeDiagnostics,
  type DiagnosticsEventState,
} from "../utils/diagnostics";
import { useEventStream } from "../utils/useEventStream";

const { Title, Text, Paragraph } = Typography;

export function TaskDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [task, setTask] = useState<ResearchTaskDetail | null>(null);
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [liveDiagnostics, setLiveDiagnostics] = useState<ExecutionDiagnostics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const diagEventStateRef = useRef<DiagnosticsEventState>(createInitialDiagnosticsEventState());

  const load = useCallback(async () => {
    if (!id) return;
    setError(null);
    try {
      const [detail, activity] = await Promise.all([
        api.getTask(id),
        api.listActivity({ task_id: id, page_size: 100 }),
      ]);
      setTask(detail);
      setEvents(activity.items);
      // Apply historical activity events in chronological order through the reducer
      const ordered = [...activity.items].reverse();
      let nextState = diagEventStateRef.current;
      for (const item of ordered) {
        nextState = applyDiagnosticsEvent(nextState, item);
      }
      if (detail.execution_diagnostics && Object.keys(detail.execution_diagnostics).length > 0) {
        nextState = {
          ...nextState,
          diagnostics: mergeDiagnostics(nextState.diagnostics, detail.execution_diagnostics),
          terminalLocked:
            nextState.terminalLocked ||
            detail.status === "completed" ||
            detail.status === "failed" ||
            detail.status === "cancelled",
        };
      }
      diagEventStateRef.current = nextState;
      setLiveDiagnostics(nextState.diagnostics);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load task details.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    setLoading(true);
    setLiveDiagnostics(null);
    diagEventStateRef.current = createInitialDiagnosticsEventState();
    void load();
  }, [load]);

  const { connected: sseConnected } = useEventStream({
    taskId: id ?? null,
    enabled: Boolean(id && (task?.status === "running" || task?.status === "pending" || task?.status === "queued")),
    onEvent: (ev) => {
      setEvents((prev) => (prev.some((x) => x.id === ev.id) ? prev : [ev, ...prev]));
      const nextState = applyDiagnosticsEvent(diagEventStateRef.current, ev);
      if (nextState !== diagEventStateRef.current) {
        diagEventStateRef.current = nextState;
        setLiveDiagnostics(nextState.diagnostics);
      }
      if (
        ev.event_type === "task_completed" ||
        ev.event_type === "task_failed" ||
        ev.event_type === "task_cancelled" ||
        ev.event_type === "stage_progress"
      ) {
        void load();
      }
    },
  });

  if (loading && !task) {
    return (
      <div style={{ textAlign: "center", padding: 64 }}>
        <Spin size="large" />
        <div style={{ marginTop: 12, color: "#64748b" }}>Loading task...</div>
      </div>
    );
  }

  if (error || !task) {
    return (
      <Alert
        type="error"
        showIcon
        message="Unable to load task"
        description={error || "Task not found."}
        action={<Button onClick={() => navigate("/tasks")}>Back to Tasks</Button>}
      />
    );
  }

  const latestSession = task.sessions[task.sessions.length - 1];
  const activeDiagnostics = liveDiagnostics || task.execution_diagnostics || null;

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/tasks")}>
            Tasks
          </Button>
          <Title level={4} style={{ margin: 0 }}>
            {task.title}
          </Title>
          <StatusTag status={task.status} />
          {task.status === "running" && (
            <Tag color={sseConnected ? "success" : "default"}>
              {sseConnected ? "LIVE STREAM" : "RECONNECTING"}
            </Tag>
          )}
        </Space>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()}>
            Refresh
          </Button>
          {(task.status === "failed" || task.status === "cancelled" || task.status === "pending") && (
            <Button
              type="primary"
              onClick={() =>
                void api
                  .retryTask(task.id)
                  .then(() => {
                    message.success("Task started.");
                    void load();
                  })
                  .catch((e) => message.error(e instanceof Error ? e.message : "Failed"))
              }
            >
              {task.status === "pending" ? "Start" : "Retry"}
            </Button>
          )}
          {(task.status === "running" || task.status === "pending" || task.status === "queued") && (
            <Popconfirm
              title="Cancel this task?"
              onConfirm={() =>
                void api
                  .cancelTask(task.id)
                  .then(() => {
                    message.success("Cancellation requested.");
                    void load();
                  })
                  .catch((e) => message.error(e instanceof Error ? e.message : "Failed"))
              }
            >
              <Button danger>Cancel</Button>
            </Popconfirm>
          )}
          {task.reports.length > 0 && (
            <Button
              type="primary"
              icon={<FileTextOutlined />}
              onClick={() => navigate(`/reports/${task.reports[0].id}`)}
            >
              Open Report
            </Button>
          )}
        </Space>
      </Space>

      {task.error_message && (
        <Alert type="error" showIcon message="Execution Error" description={task.error_message} />
      )}

      <Card size="small">
        <Space direction="vertical" style={{ width: "100%" }}>
          <Text strong>Research Question</Text>
          <Paragraph style={{ marginBottom: 8 }}>{task.question}</Paragraph>
          <Progress
            percent={task.progress}
            status={task.status === "failed" ? "exception" : task.status === "completed" ? "success" : "active"}
          />
          <Descriptions bordered size="small" column={3}>
            <Descriptions.Item label="Stage">{task.current_stage}</Descriptions.Item>
            <Descriptions.Item label="Model">{task.model_name || "—"}</Descriptions.Item>
            <Descriptions.Item label="Search Provider">{task.search_provider}</Descriptions.Item>
            <Descriptions.Item label="Depth">{task.research_depth}</Descriptions.Item>
            <Descriptions.Item label="Iterations">
              {task.iterations_completed} / {task.max_iterations}
            </Descriptions.Item>
            <Descriptions.Item label="Started">{formatDateTime(task.started_at)}</Descriptions.Item>
          </Descriptions>
        </Space>
      </Card>

      <Card>
        <Tabs
          items={[
            {
              key: "events",
              label: `Live Timeline (${events.length})`,
              children:
                events.length === 0 ? (
                  <Empty description="No events yet." />
                ) : (
                  <List
                    size="small"
                    dataSource={events}
                    renderItem={(ev) => (
                      <List.Item>
                        <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
                          <Space>
                            <StatusTag status={ev.severity} />
                            <Tag>{ev.stage || ev.event_type}</Tag>
                            <Text>{ev.message}</Text>
                          </Space>
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            {formatDateTime(ev.created_at)}
                          </Text>
                        </Space>
                      </List.Item>
                    )}
                  />
                ),
            },
            {
              key: "sources",
              label: `Sources (${task.sources.length})`,
              children: (
                <Table
                  rowKey="id"
                  size="small"
                  dataSource={task.sources}
                  pagination={{ pageSize: 10 }}
                  locale={{ emptyText: <Empty description="No sources collected." /> }}
                  columns={[
                    {
                      title: "Title",
                      dataIndex: "title",
                      render: (t: string, r) => (
                        <a href={r.url} target="_blank" rel="noopener noreferrer">
                          {t || r.url}
                        </a>
                      ),
                    },
                    { title: "Domain", dataIndex: "domain", width: 160 },
                    { title: "Status", dataIndex: "status", width: 110, render: (v: string) => <StatusTag status={v} /> },
                    { title: "Quality", dataIndex: "quality_score", width: 90 },
                    { title: "Evidence Summary", dataIndex: "evidence_summary", ellipsis: true },
                  ]}
                />
              ),
            },
            {
              key: "findings",
              label: `Findings (${task.findings.length})`,
              children: (
                <Table
                  rowKey="id"
                  size="small"
                  dataSource={task.findings}
                  pagination={{ pageSize: 10 }}
                  locale={{ emptyText: <Empty description="No findings extracted." /> }}
                  columns={[
                    { title: "Claim", dataIndex: "claim" },
                    { title: "Type", dataIndex: "claim_type", width: 100, render: (v: string) => <Tag>{v}</Tag> },
                    { title: "Confidence", dataIndex: "confidence", width: 100 },
                    { title: "Excerpt", dataIndex: "evidence_excerpt", ellipsis: true },
                  ]}
                />
              ),
            },
            {
              key: "plan",
              label: "Plan & Gaps",
              children: latestSession ? (
                <Space direction="vertical" style={{ width: "100%" }}>
                  <Card size="small" title="Subquestions">
                    {latestSession.subquestions_json.length ? (
                      <ul>
                        {latestSession.subquestions_json.map((sq, i) => (
                          <li key={i}>{sq}</li>
                        ))}
                      </ul>
                    ) : (
                      <Text type="secondary">None recorded.</Text>
                    )}
                  </Card>
                  <Card size="small" title="Contradictions">
                    {latestSession.contradictions_json.length ? (
                      <ul>
                        {latestSession.contradictions_json.map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    ) : (
                      <Text type="secondary">No contradictions identified.</Text>
                    )}
                  </Card>
                  <Card size="small" title="Evidence Gaps">
                    {latestSession.gaps_json.length ? (
                      <ul>
                        {latestSession.gaps_json.map((g, i) => (
                          <li key={i}>{g}</li>
                        ))}
                      </ul>
                    ) : (
                      <Text type="secondary">No remaining gaps recorded.</Text>
                    )}
                  </Card>
                </Space>
              ) : (
                <Empty description="No research session state persisted yet." />
              ),
            },
            {
              key: "diagnostics",
              label: "Diagnostics",
              children: (
                <ExecutionDiagnosticsPanel
                  diagnostics={activeDiagnostics}
                  executionStatus={task.status}
                  stopReason={task.stop_reason}
                  researchOutcome={task.research_outcome}
                  isLive={task.status === "running" || task.status === "queued"}
                />
              ),
            },
            {
              key: "executions",
              label: `Attempts (${task.executions.length})`,
              children: (
                <Table
                  rowKey="id"
                  size="small"
                  dataSource={task.executions}
                  pagination={false}
                  columns={[
                    { title: "Attempt", dataIndex: "attempt_number", width: 80 },
                    { title: "Status", dataIndex: "status", width: 110, render: (v: string) => <StatusTag status={v} /> },
                    { title: "Stage", dataIndex: "stage_reached", width: 150 },
                    { title: "Searches", dataIndex: "searches_executed", width: 90 },
                    { title: "Sources", dataIndex: "sources_collected", width: 90 },
                    { title: "Findings", dataIndex: "findings_extracted", width: 90 },
                    {
                      title: "Duration",
                      dataIndex: "duration_ms",
                      width: 110,
                      render: (v: number | null) => (v ? `${(v / 1000).toFixed(1)}s` : "—"),
                    },
                    { title: "Error", dataIndex: "error_message", ellipsis: true },
                  ]}
                />
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
