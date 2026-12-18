import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import {
  DeleteOutlined,
  EditOutlined,
  EyeOutlined,
  InboxOutlined,
  PlusOutlined,
  ReloadOutlined,
  UndoOutlined,
} from "@ant-design/icons";
import { api } from "../api/client";
import { formatDateTime } from "../components/StatusBadge";
import type {
  CreateMemoryPayload,
  MemoryCategory,
  MemoryProvenance,
  MemoryRecord,
  MemoryStatus,
} from "../types/api";

const { Title, Text, Paragraph } = Typography;

const CATEGORY_OPTIONS: Array<{ label: string; value: MemoryCategory }> = [
  { label: "Research Fact", value: "research_fact" },
  { label: "User Context", value: "user_context" },
  { label: "Research Preference", value: "research_preference" },
  { label: "Project Context", value: "project_context" },
  { label: "Temporary Context", value: "temporary_context" },
  { label: "System Summary", value: "system_summary" },
];

const PROVENANCE_OPTIONS: Array<{ label: string; value: MemoryProvenance }> = [
  { label: "User", value: "user" },
  { label: "Research Task", value: "research_task" },
  { label: "System", value: "system" },
];

const CATEGORY_COLORS: Record<string, string> = {
  research_fact: "blue",
  user_context: "purple",
  research_preference: "cyan",
  project_context: "geekblue",
  temporary_context: "orange",
  system_summary: "default",
};

interface MemoryFormValues {
  category: MemoryCategory;
  title: string;
  content: string;
  provenance: MemoryProvenance;
  source_ref?: string;
  importance: number;
}

export function MemoryPage() {
  const [items, setItems] = useState<MemoryRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [category, setCategory] = useState<MemoryCategory | undefined>(undefined);
  const [statusFilter, setStatusFilter] = useState<MemoryStatus | undefined>(undefined);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<MemoryRecord | null>(null);
  const [saving, setSaving] = useState(false);
  const [detail, setDetail] = useState<MemoryRecord | null>(null);
  const [form] = Form.useForm<MemoryFormValues>();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listMemories({
        category,
        status: statusFilter,
        search: search || undefined,
        page,
        page_size: 20,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load memories.");
    } finally {
      setLoading(false);
    }
  }, [category, statusFilter, search, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ category: "project_context", provenance: "user", importance: 3 });
    setModalOpen(true);
  };

  const openEdit = (rec: MemoryRecord) => {
    setEditing(rec);
    form.setFieldsValue({
      category: rec.category,
      title: rec.title,
      content: rec.content,
      provenance: rec.provenance,
      source_ref: rec.source_ref,
      importance: rec.importance,
    });
    setModalOpen(true);
  };

  const handleInspect = async (id: string) => {
    try {
      const rec = await api.getMemory(id);
      setDetail(rec);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to load memory detail.");
    }
  };

  const handleSubmit = async (values: MemoryFormValues) => {
    setSaving(true);
    try {
      if (editing) {
        await api.updateMemory(editing.id, {
          category: values.category,
          title: values.title,
          content: values.content,
          source_ref: values.source_ref || "",
          importance: values.importance,
        });
        message.success("Memory updated.");
      } else {
        const payload: CreateMemoryPayload = {
          category: values.category,
          title: values.title,
          content: values.content,
          provenance: values.provenance,
          source_ref: values.source_ref || "",
          importance: values.importance,
        };
        await api.createMemory(payload);
        message.success("Memory created.");
      }
      setModalOpen(false);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to save memory.");
    } finally {
      setSaving(false);
    }
  };

  const handleArchiveToggle = async (rec: MemoryRecord) => {
    try {
      if (rec.status === "active") {
        await api.archiveMemory(rec.id);
        message.success("Memory archived.");
      } else {
        await api.restoreMemory(rec.id);
        message.success("Memory restored.");
      }
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Operation failed.");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await api.deleteMemory(id);
      message.success("Memory deleted.");
      if (detail?.id === id) setDetail(null);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to delete memory.");
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Memory Management
          </Title>
          <Text type="secondary">
            Persistent context and preferences strictly separated from verified external citations
          </Text>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            Refresh
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            New Memory
          </Button>
        </Space>
      </Space>

      <Alert
        type="info"
        showIcon
        message="Provenance Guarantee"
        description="Stored memories are internal context only and are never treated as independently verified external source citations. Credentials and secrets are rejected."
      />

      {error && <Alert type="error" showIcon message="Failed to load memories" description={error} />}

      <Card size="small">
        <Space wrap>
          <Input.Search
            placeholder="Search title or content..."
            allowClear
            style={{ width: 260 }}
            onSearch={(val) => {
              setPage(1);
              setSearch(val.trim());
            }}
          />
          <Select
            placeholder="Category"
            allowClear
            style={{ width: 190 }}
            value={category}
            onChange={(val) => {
              setPage(1);
              setCategory(val);
            }}
            options={CATEGORY_OPTIONS}
          />
          <Select
            placeholder="Status"
            allowClear
            style={{ width: 140 }}
            value={statusFilter}
            onChange={(val) => {
              setPage(1);
              setStatusFilter(val);
            }}
            options={[
              { label: "Active", value: "active" },
              { label: "Archived", value: "archived" },
            ]}
          />
        </Space>
      </Card>

      <Card>
        <Table<MemoryRecord>
          rowKey="id"
          loading={loading}
          dataSource={items}
          pagination={{ current: page, pageSize: 20, total, onChange: setPage }}
          locale={{ emptyText: <Empty description="No memory records match the current filters." /> }}
          columns={[
            {
              title: "Title",
              dataIndex: "title",
              render: (v: string, rec) => (
                <Space direction="vertical" size={0}>
                  <Text strong>{v}</Text>
                  <Text type="secondary" ellipsis style={{ maxWidth: 320 }}>
                    {rec.content}
                  </Text>
                </Space>
              ),
            },
            {
              title: "Category",
              dataIndex: "category",
              width: 165,
              render: (v: string) => <Tag color={CATEGORY_COLORS[v] || "default"}>{v}</Tag>,
            },
            {
              title: "Provenance",
              dataIndex: "provenance",
              width: 120,
              render: (v: string) => <Tag>{v}</Tag>,
            },
            {
              title: "Importance",
              dataIndex: "importance",
              width: 100,
              render: (v: number) => `${v}/5`,
            },
            {
              title: "Status",
              dataIndex: "status",
              width: 100,
              render: (v: string) => <Tag color={v === "active" ? "success" : "default"}>{v}</Tag>,
            },
            {
              title: "Updated",
              dataIndex: "updated_at",
              width: 170,
              render: formatDateTime,
            },
            {
              title: "Actions",
              width: 220,
              render: (_, rec) => (
                <Space size="small">
                  <Button size="small" icon={<EyeOutlined />} onClick={() => void handleInspect(rec.id)} aria-label="View memory" />
                  <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(rec)} aria-label="Edit memory" />
                  <Button
                    size="small"
                    icon={rec.status === "active" ? <InboxOutlined /> : <UndoOutlined />}
                    onClick={() => void handleArchiveToggle(rec)}
                    aria-label={rec.status === "active" ? "Archive memory" : "Restore memory"}
                  />
                  <Popconfirm
                    title="Delete this memory permanently?"
                    okText="Delete"
                    okButtonProps={{ danger: true }}
                    onConfirm={() => void handleDelete(rec.id)}
                  >
                    <Button size="small" danger icon={<DeleteOutlined />} aria-label="Delete memory" />
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editing ? "Edit Memory" : "Create Memory"}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={saving}
        okText={editing ? "Save Changes" : "Create"}
      >
        <Form<MemoryFormValues> form={form} layout="vertical" onFinish={(v) => void handleSubmit(v)}>
          <Form.Item name="category" label="Category" rules={[{ required: true }]}>
            <Select options={CATEGORY_OPTIONS} />
          </Form.Item>
          <Form.Item
            name="title"
            label="Title"
            rules={[{ required: true, min: 2, max: 200 }]}
          >
            <Input placeholder="Concise memory label..." />
          </Form.Item>
          <Form.Item
            name="content"
            label="Content"
            rules={[{ required: true, min: 2 }]}
          >
            <Input.TextArea rows={4} placeholder="Context, preference, or project note (no secrets)..." />
          </Form.Item>
          {!editing && (
            <Form.Item name="provenance" label="Provenance" rules={[{ required: true }]}>
              <Select options={PROVENANCE_OPTIONS} />
            </Form.Item>
          )}
          <Form.Item name="source_ref" label="Source Reference (optional)">
            <Input placeholder="e.g. user-note or document reference" />
          </Form.Item>
          <Form.Item name="importance" label="Importance (1-5)" rules={[{ required: true }]}>
            <InputNumber min={1} max={5} style={{ width: "100%" }} />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer
        title={detail?.title || "Memory Detail"}
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        width={480}
      >
        {detail && (
          <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="ID">{detail.id}</Descriptions.Item>
              <Descriptions.Item label="Category">
                <Tag color={CATEGORY_COLORS[detail.category] || "default"}>{detail.category}</Tag>
              </Descriptions.Item>
              <Descriptions.Item label="Provenance">{detail.provenance}</Descriptions.Item>
              <Descriptions.Item label="Source Ref">{detail.source_ref || "—"}</Descriptions.Item>
              <Descriptions.Item label="Status">{detail.status}</Descriptions.Item>
              <Descriptions.Item label="Importance">{detail.importance}/5</Descriptions.Item>
              <Descriptions.Item label="Linked Task">{detail.task_id || "—"}</Descriptions.Item>
              <Descriptions.Item label="Created">{formatDateTime(detail.created_at)}</Descriptions.Item>
              <Descriptions.Item label="Updated">{formatDateTime(detail.updated_at)}</Descriptions.Item>
              <Descriptions.Item label="Last Accessed">{formatDateTime(detail.last_accessed_at)}</Descriptions.Item>
            </Descriptions>
            <Card size="small" title="Content">
              <Paragraph style={{ margin: 0, whiteSpace: "pre-wrap" }}>{detail.content}</Paragraph>
            </Card>
          </Space>
        )}
      </Drawer>
    </Space>
  );
}
