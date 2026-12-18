import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Popconfirm,
  Progress,
  Select,
  Space,
  Table,
  Typography,
} from "antd";
import { PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { CreateTaskPayload, ModelsStatus, ResearchTaskSummary } from "../types/api";
import { useEventStream } from "../utils/useEventStream";

const { Title, Text } = Typography;

export function TasksPage() {
  const navigate = useNavigate();
  const [tasks, setTasks] = useState<ResearchTaskSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [models, setModels] = useState<ModelsStatus | null>(null);
  const [form] = Form.useForm<CreateTaskPayload>();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listTasks({
        status: statusFilter,
        search: search || undefined,
        page,
        page_size: 15,
      });
      setTasks(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load tasks.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, search, page]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (createOpen) {
      void api
        .getModels()
        .then((m) => setModels(m))
        .catch(() => setModels(null));
    }
  }, [createOpen]);

  useEventStream({
    enabled: true,
    onEvent: (event) => {
      if (event.task_id) {
        void load();
      }
    },
  });

  const handleCreate = async (values: CreateTaskPayload) => {
    setCreating(true);
    try {
      const created = await api.createTask(values);
      message.success("Research task created.");
      setCreateOpen(false);
      form.resetFields();
      navigate(`/tasks/${created.id}`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to create task.");
    } finally {
      setCreating(false);
    }
  };

  const handleAction = async (fn: () => Promise<unknown>, okMsg: string) => {
    try {
      await fn();
      message.success(okMsg);
      void load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Action failed.");
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Research Tasks
          </Title>
          <Text type="secondary">Create, monitor, cancel, retry, and inspect autonomous research tasks</Text>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            Refresh
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            Create Task
          </Button>
        </Space>
      </Space>

      {error && <Alert type="error" showIcon message="Failed to load tasks" description={error} />}

      <Card size="small">
        <Space wrap>
          <Input.Search
            placeholder="Search title or question..."
            allowClear
            style={{ width: 280 }}
            onSearch={(val) => {
              setPage(1);
              setSearch(val);
            }}
          />
          <Select
            placeholder="Filter by status"
            allowClear
            style={{ width: 180 }}
            value={statusFilter}
            onChange={(val) => {
              setPage(1);
              setStatusFilter(val);
            }}
            options={[
              { label: "Pending", value: "pending" },
              { label: "Queued", value: "queued" },
              { label: "Running", value: "running" },
              { label: "Completed", value: "completed" },
              { label: "Failed", value: "failed" },
              { label: "Cancelled", value: "cancelled" },
            ]}
          />
        </Space>
      </Card>

      <Card>
        <Table<ResearchTaskSummary>
          rowKey="id"
          loading={loading}
          dataSource={tasks}
          pagination={{
            current: page,
            pageSize: 15,
            total,
            onChange: (p) => setPage(p),
          }}
          scroll={{ x: 960 }}
          columns={[
            {
              title: "Title",
              dataIndex: "title",
              ellipsis: true,
              render: (v: string, rec) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/tasks/${rec.id}`)}>
                  {v}
                </Button>
              ),
            },
            { title: "Status", dataIndex: "status", width: 120, render: (v: string) => <StatusTag status={v} /> },
            { title: "Stage", dataIndex: "current_stage", width: 160 },
            {
              title: "Progress",
              dataIndex: "progress",
              width: 140,
              render: (p: number, rec) => (
                <Progress
                  percent={p}
                  size="small"
                  status={rec.status === "failed" ? "exception" : rec.status === "completed" ? "success" : "active"}
                />
              ),
            },
            { title: "Model", dataIndex: "model_name", width: 150, ellipsis: true },
            { title: "Provider", dataIndex: "search_provider", width: 110 },
            { title: "Created", dataIndex: "created_at", width: 170, render: formatDateTime },
            {
              title: "Actions",
              width: 210,
              render: (_, rec) => (
                <Space size={4}>
                  {(rec.status === "pending" || rec.status === "failed" || rec.status === "cancelled") && (
                    <Button
                      size="small"
                      onClick={() => void handleAction(() => api.startTask(rec.id), "Task started.")}
                    >
                      {rec.status === "pending" ? "Start" : "Retry"}
                    </Button>
                  )}
                  {(rec.status === "running" || rec.status === "pending" || rec.status === "queued") && (
                    <Popconfirm
                      title="Cancel this task?"
                      onConfirm={() => void handleAction(() => api.cancelTask(rec.id), "Cancellation requested.")}
                    >
                      <Button size="small" danger>
                        Cancel
                      </Button>
                    </Popconfirm>
                  )}
                  {rec.status !== "running" && (
                    <Popconfirm
                      title="Delete this task and all associated sources/reports?"
                      onConfirm={() => void handleAction(() => api.deleteTask(rec.id), "Task deleted.")}
                    >
                      <Button size="small" danger type="text">
                        Delete
                      </Button>
                    </Popconfirm>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="Create Research Task"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={creating}
        okText="Create Task"
      >
        <Form<CreateTaskPayload>
          form={form}
          layout="vertical"
          initialValues={{ research_depth: "standard", auto_start: true }}
          onFinish={(vals) => void handleCreate(vals)}
        >
          <Form.Item name="title" label="Title (optional)">
            <Input placeholder="Optional concise label" maxLength={200} />
          </Form.Item>
          <Form.Item
            name="question"
            label="Research Question"
            rules={[
              { required: true, message: "Please enter a research question." },
              { min: 5, message: "Question must be at least 5 characters." },
            ]}
          >
            <Input.TextArea rows={3} placeholder="What should the Researcher Agent investigate?" />
          </Form.Item>
          <Form.Item name="model_name" label="Ollama Model">
            <Select
              allowClear
              placeholder={models?.active_model || "Use default configured model"}
              options={(models?.models ?? [])
                .filter((m) => m.is_available)
                .map((m) => ({ label: m.name, value: m.name }))}
            />
          </Form.Item>
          <Space style={{ width: "100%" }} wrap>
            <Form.Item name="search_provider" label="Search Provider" style={{ width: 170 }}>
              <Select
                allowClear
                placeholder="Default"
                options={[
                  { label: "DuckDuckGo (no key)", value: "duckduckgo" },
                  { label: "Tavily (API key)", value: "tavily" },
                  { label: "Brave (API key)", value: "brave" },
                  { label: "Disabled", value: "none" },
                ]}
              />
            </Form.Item>
            <Form.Item name="research_depth" label="Depth" style={{ width: 140 }}>
              <Select
                options={[
                  { label: "Quick", value: "quick" },
                  { label: "Standard", value: "standard" },
                  { label: "Deep", value: "deep" },
                ]}
              />
            </Form.Item>
            <Form.Item name="max_searches" label="Max Searches" style={{ width: 130 }}>
              <InputNumber min={1} max={30} style={{ width: "100%" }} />
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </Space>
  );
}
