import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  message,
  Progress,
  Row,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import {
  PlayCircleOutlined,
  ReloadOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { AgentRecord, DashboardOverview, ResearchTaskSummary } from "../types/api";
import { useEventStream } from "../utils/useEventStream";

const { Title, Text } = Typography;

function formatDuration(startedAt: string | null, completedAt: string | null): string {
  if (!startedAt) return "—";
  const start = new Date(startedAt).getTime();
  const end = completedAt ? new Date(completedAt).getTime() : Date.now();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return "—";
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

export function MonitoringPage() {
  const navigate = useNavigate();
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [tasks, setTasks] = useState<ResearchTaskSummary[]>([]);
  const [agents, setAgents] = useState<AgentRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, tk, ag] = await Promise.all([
        api.getOverview(),
        api.listTasks({ page: 1, page_size: 50 }),
        api.listAgents(),
      ]);
      setOverview(ov);
      setTasks(tk.items);
      setAgents(ag.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load execution monitoring data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const { connected, replayGap } = useEventStream({
    enabled: true,
    onEvent: () => {
      void load();
    },
  });

  const handleCancel = async (taskId: string) => {
    try {
      await api.cancelTask(taskId);
      message.success("Cancellation requested.");
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to cancel task.");
    }
  };

  const handleResume = async (taskId: string) => {
    try {
      const cp = await api.getTaskCheckpoint(taskId);
      if (!cp.resumable) {
        message.warning(`Cannot resume: ${cp.reason}`);
        return;
      }
      await api.resumeTask(taskId);
      message.success(`Resuming task from checkpoint stage '${cp.current_stage || "unknown"}'.`);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to resume task.");
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Execution Monitoring
          </Title>
          <Text type="secondary">
            Live persisted task states, agent activity, cancellation, and checkpoint recovery
          </Text>
        </div>
        <Space>
          <Tag color={connected ? "success" : "default"}>
            {connected ? "SSE LIVE" : "DISCONNECTED"}
          </Tag>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            Refresh
          </Button>
        </Space>
      </Space>

      {error && <Alert type="error" showIcon message="Monitoring error" description={error} />}
      {replayGap && (
        <Alert
          type="warning"
          showIcon
          message="SSE Replay Gap Detected"
          description={`Missed event history may exist (${replayGap}). Refreshing from persisted database state is recommended.`}
        />
      )}

      {overview && (
        <Row gutter={[16, 16]}>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="Running" value={overview.running_tasks} valueStyle={{ color: "#1677ff" }} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="Queued" value={overview.queued_tasks ?? 0} valueStyle={{ color: "#722ed1" }} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="Pending" value={overview.pending_tasks} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="Completed" value={overview.completed_tasks} valueStyle={{ color: "#52c41a" }} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="Failed" value={overview.failed_tasks} valueStyle={{ color: "#ff4d4f" }} />
            </Card>
          </Col>
          <Col xs={12} md={4}>
            <Card size="small">
              <Statistic title="Cancelled" value={overview.cancelled_tasks} valueStyle={{ color: "#fa8c16" }} />
            </Card>
          </Col>
        </Row>
      )}

      <Card title="Agent Status" size="small">
        <Table<AgentRecord>
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={agents}
          pagination={false}
          locale={{ emptyText: <Empty description="No registered agents." /> }}
          columns={[
            { title: "Agent", dataIndex: "name" },
            { title: "Type", dataIndex: "agent_type", width: 140 },
            { title: "Status", dataIndex: "status", width: 120, render: (v: string) => <StatusTag status={v} /> },
            {
              title: "Enabled",
              dataIndex: "enabled",
              width: 100,
              render: (ok: boolean) => <Tag color={ok ? "success" : "default"}>{ok ? "Enabled" : "Disabled"}</Tag>,
            },
            { title: "Default Model", dataIndex: "default_model", width: 200 },
          ]}
        />
      </Card>

      <Card title="Task Execution Queue & History" size="small">
        <Table<ResearchTaskSummary>
          rowKey="id"
          loading={loading}
          dataSource={tasks}
          pagination={{ pageSize: 15 }}
          locale={{ emptyText: <Empty description="No tasks recorded." /> }}
          columns={[
            {
              title: "Task",
              dataIndex: "title",
              render: (v: string, rec) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/tasks/${rec.id}`)}>
                  {v}
                </Button>
              ),
            },
            {
              title: "Status",
              dataIndex: "status",
              width: 120,
              render: (v: string, rec) => (
                <Space size={4}>
                  <StatusTag status={v} />
                  {rec.cancel_requested && v === "running" && <Tag color="orange">cancelling</Tag>}
                </Space>
              ),
            },
            { title: "Stage", dataIndex: "current_stage", width: 150 },
            {
              title: "Progress",
              dataIndex: "progress",
              width: 140,
              render: (p: number) => <Progress percent={p} size="small" />,
            },
            {
              title: "Duration",
              width: 90,
              render: (_, rec) => formatDuration(rec.started_at, rec.completed_at),
            },
            {
              title: "Updated",
              dataIndex: "updated_at",
              width: 170,
              render: formatDateTime,
            },
            {
              title: "Error",
              dataIndex: "error_message",
              render: (v: string | null) =>
                v ? (
                  <Text type="danger" ellipsis style={{ maxWidth: 200 }}>
                    {v}
                  </Text>
                ) : (
                  "—"
                ),
            },
            {
              title: "Actions",
              width: 160,
              render: (_, rec) => (
                <Space size="small">
                  {(rec.status === "running" || rec.status === "queued") && (
                    <Button size="small" danger icon={<StopOutlined />} onClick={() => void handleCancel(rec.id)}>
                      Cancel
                    </Button>
                  )}
                  {rec.status === "failed" && (
                    <Button size="small" icon={<PlayCircleOutlined />} onClick={() => void handleResume(rec.id)}>
                      Resume
                    </Button>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
