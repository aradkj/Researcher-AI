import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  message,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { AgentRecord, ResearchTaskSummary } from "../types/api";

const { Title, Text, Paragraph } = Typography;

export function AgentsPage() {
  const navigate = useNavigate();
  const [agents, setAgents] = useState<AgentRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<AgentRecord | null>(null);
  const [history, setHistory] = useState<ResearchTaskSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listAgents();
      setAgents(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load agents.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openAgent = async (agent: AgentRecord) => {
    setSelected(agent);
    setHistoryLoading(true);
    try {
      const tasks = await api.listAgentTasks(agent.id, 1, 20);
      setHistory(tasks.items);
    } catch {
      setHistory([]);
    } finally {
      setHistoryLoading(false);
    }
  };

  const toggleEnabled = async (agent: AgentRecord, enabled: boolean) => {
    try {
      const updated = await api.updateAgent(agent.id, { enabled });
      setAgents((prev) => prev.map((a) => (a.id === agent.id ? updated : a)));
      if (selected?.id === agent.id) setSelected(updated);
      message.success(`Agent ${enabled ? "enabled" : "disabled"}.`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to update agent.");
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Agents
          </Title>
          <Text type="secondary">Inspect registered autonomous agents, configurations, and run history</Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
          Refresh
        </Button>
      </Space>

      {error && <Alert type="error" showIcon message="Failed to load agents" description={error} />}

      <Card>
        <Table<AgentRecord>
          rowKey="id"
          loading={loading}
          dataSource={agents}
          pagination={false}
          locale={{ emptyText: <Empty description="No agents registered." /> }}
          columns={[
            {
              title: "Name",
              dataIndex: "name",
              render: (val, rec) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => void openAgent(rec)}>
                  {val}
                </Button>
              ),
            },
            { title: "Type", dataIndex: "agent_type", render: (v: string) => <Tag>{v}</Tag> },
            { title: "Status", dataIndex: "status", render: (v: string) => <StatusTag status={v} /> },
            { title: "Default Model", dataIndex: "default_model", render: (v: string) => v || "—" },
            { title: "Version", dataIndex: "version" },
            {
              title: "Enabled",
              dataIndex: "enabled",
              render: (enabled: boolean, rec) => (
                <Switch
                  checked={enabled}
                  onChange={(checked) => void toggleEnabled(rec, checked)}
                  aria-label={`Toggle ${rec.name}`}
                />
              ),
            },
            { title: "Updated", dataIndex: "updated_at", render: formatDateTime },
          ]}
        />
      </Card>

      <Drawer
        title={selected?.name || "Agent Details"}
        open={selected !== null}
        onClose={() => setSelected(null)}
        width={680}
      >
        {selected && (
          <Space direction="vertical" size="large" style={{ width: "100%" }}>
            <Paragraph>{selected.description}</Paragraph>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="Slug">{selected.slug}</Descriptions.Item>
              <Descriptions.Item label="Status">
                <StatusTag status={selected.status} />
              </Descriptions.Item>
              <Descriptions.Item label="Default Model">{selected.default_model || "—"}</Descriptions.Item>
              <Descriptions.Item label="Version">{selected.version}</Descriptions.Item>
              <Descriptions.Item label="Enabled">{selected.enabled ? "Yes" : "No"}</Descriptions.Item>
              <Descriptions.Item label="Created">{formatDateTime(selected.created_at)}</Descriptions.Item>
            </Descriptions>

            {selected.active_configuration && (
              <Card title={`Active Configuration (v${selected.active_configuration.config_version})`} size="small">
                <Descriptions size="small" column={2} bordered>
                  <Descriptions.Item label="Max Iterations">
                    {selected.active_configuration.max_iterations}
                  </Descriptions.Item>
                  <Descriptions.Item label="Max Subquestions">
                    {selected.active_configuration.max_subquestions}
                  </Descriptions.Item>
                  <Descriptions.Item label="Max Searches">
                    {selected.active_configuration.max_searches}
                  </Descriptions.Item>
                  <Descriptions.Item label="Max Sources">
                    {selected.active_configuration.max_sources}
                  </Descriptions.Item>
                  <Descriptions.Item label="Temperature">
                    {selected.active_configuration.temperature}
                  </Descriptions.Item>
                  <Descriptions.Item label="System Prompt" span={2}>
                    <Text style={{ fontSize: 12 }}>{selected.active_configuration.system_prompt}</Text>
                  </Descriptions.Item>
                </Descriptions>
              </Card>
            )}

            <Card title="Execution History" size="small">
              <Table<ResearchTaskSummary>
                rowKey="id"
                size="small"
                loading={historyLoading}
                dataSource={history}
                pagination={{ pageSize: 5 }}
                locale={{ emptyText: <Empty description="No tasks executed yet." /> }}
                columns={[
                  {
                    title: "Title",
                    dataIndex: "title",
                    render: (v: string, r) => (
                      <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/tasks/${r.id}`)}>
                        {v}
                      </Button>
                    ),
                  },
                  { title: "Status", dataIndex: "status", render: (v: string) => <StatusTag status={v} /> },
                  { title: "Created", dataIndex: "created_at", render: formatDateTime },
                ]}
              />
            </Card>
          </Space>
        )}
      </Drawer>
    </Space>
  );
}
