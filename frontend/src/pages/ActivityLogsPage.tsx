import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Empty,
  Input,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import type { Dayjs } from "dayjs";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { ExecutionEvent } from "../types/api";
import { useEventStream } from "../utils/useEventStream";

const { Title, Text } = Typography;

export function ActivityLogsPage() {
  const navigate = useNavigate();
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [severity, setSeverity] = useState<string | undefined>(undefined);
  const [eventType, setEventType] = useState("");
  const [taskId, setTaskId] = useState("");
  const [range, setRange] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listActivity({
        severity,
        event_type: eventType || undefined,
        task_id: taskId || undefined,
        since: range?.[0]?.toISOString(),
        until: range?.[1]?.toISOString(),
        page,
        page_size: 25,
      });
      setEvents(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load activity logs.");
    } finally {
      setLoading(false);
    }
  }, [severity, eventType, taskId, range, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const { connected: sseConnected } = useEventStream({
    enabled: true,
    onEvent: (ev) => {
      if (page === 1 && !severity && !eventType && !taskId) {
        setEvents((prev) => (prev.some((x) => x.id === ev.id) ? prev : [ev, ...prev].slice(0, 25)));
        setTotal((t) => t + 1);
      }
    },
  });

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Activity Logs
          </Title>
          <Text type="secondary">Real execution events streamed over SSE and persisted in PostgreSQL</Text>
        </div>
        <Space>
          <Tag color={sseConnected ? "success" : "default"}>
            {sseConnected ? "LIVE STREAM" : "DISCONNECTED"}
          </Tag>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            Refresh
          </Button>
        </Space>
      </Space>

      {error && <Alert type="error" showIcon message="Failed to load activity logs" description={error} />}

      <Card size="small">
        <Space wrap>
          <Select
            placeholder="Severity"
            allowClear
            style={{ width: 140 }}
            value={severity}
            onChange={(v) => {
              setPage(1);
              setSeverity(v);
            }}
            options={[
              { label: "Info", value: "info" },
              { label: "Warning", value: "warning" },
              { label: "Error", value: "error" },
            ]}
          />
          <Input
            placeholder="Event type..."
            allowClear
            style={{ width: 170 }}
            value={eventType}
            onChange={(e) => {
              setPage(1);
              setEventType(e.target.value);
            }}
          />
          <Input
            placeholder="Task ID..."
            allowClear
            style={{ width: 220 }}
            value={taskId}
            onChange={(e) => {
              setPage(1);
              setTaskId(e.target.value);
            }}
          />
          <DatePicker.RangePicker
            showTime
            onChange={(vals) => {
              setPage(1);
              setRange(vals);
            }}
          />
        </Space>
      </Card>

      <Card>
        <Table<ExecutionEvent>
          rowKey="id"
          loading={loading}
          dataSource={events}
          pagination={{ current: page, pageSize: 25, total, onChange: setPage }}
          locale={{ emptyText: <Empty description="No activity events recorded." /> }}
          columns={[
            { title: "Time", dataIndex: "created_at", width: 180, render: formatDateTime },
            { title: "Severity", dataIndex: "severity", width: 100, render: (v: string) => <StatusTag status={v} /> },
            { title: "Event", dataIndex: "event_type", width: 140, render: (v: string) => <Tag>{v}</Tag> },
            { title: "Stage", dataIndex: "stage", width: 150 },
            { title: "Message", dataIndex: "message" },
            {
              title: "Task",
              dataIndex: "task_id",
              width: 110,
              render: (id: string | null) =>
                id ? (
                  <Button type="link" size="small" style={{ padding: 0 }} onClick={() => navigate(`/tasks/${id}`)}>
                    {id.slice(0, 8)}
                  </Button>
                ) : (
                  "—"
                ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
