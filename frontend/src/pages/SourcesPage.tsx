import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Card, Empty, Input, Select, Space, Table, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { SourceRecord } from "../types/api";

const { Title, Text } = Typography;

export function SourcesPage() {
  const navigate = useNavigate();
  const [sources, setSources] = useState<SourceRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listSources({
        search: search || undefined,
        status,
        page,
        page_size: 20,
      });
      setSources(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sources.");
    } finally {
      setLoading(false);
    }
  }, [search, status, page]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Sources
          </Title>
          <Text type="secondary">All validated external sources collected across research tasks</Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
          Refresh
        </Button>
      </Space>

      {error && <Alert type="error" showIcon message="Failed to load sources" description={error} />}

      <Card size="small">
        <Space wrap>
          <Input.Search
            placeholder="Search title, URL, or evidence summary..."
            allowClear
            style={{ width: 320 }}
            onSearch={(val) => {
              setPage(1);
              setSearch(val);
            }}
          />
          <Select
            placeholder="Status"
            allowClear
            style={{ width: 160 }}
            value={status}
            onChange={(val) => {
              setPage(1);
              setStatus(val);
            }}
            options={[
              { label: "Fetched", value: "fetched" },
              { label: "Collected", value: "collected" },
              { label: "Fetch Failed", value: "fetch_failed" },
              { label: "Blocked (SSRF)", value: "blocked" },
            ]}
          />
        </Space>
      </Card>

      <Card>
        <Table<SourceRecord>
          rowKey="id"
          loading={loading}
          dataSource={sources}
          scroll={{ x: 1000 }}
          pagination={{ current: page, pageSize: 20, total, onChange: setPage }}
          locale={{ emptyText: <Empty description="No sources collected yet." /> }}
          columns={[
            {
              title: "Source",
              dataIndex: "title",
              ellipsis: true,
              render: (t: string, r) => (
                <a href={r.url} target="_blank" rel="noopener noreferrer">
                  {t || r.url}
                </a>
              ),
            },
            { title: "Domain", dataIndex: "domain", width: 170 },
            { title: "Status", dataIndex: "status", width: 120, render: (v: string) => <StatusTag status={v} /> },
            { title: "Quality", dataIndex: "quality_score", width: 90 },
            { title: "Evidence Summary", dataIndex: "evidence_summary", ellipsis: true },
            {
              title: "Task",
              dataIndex: "task_id",
              width: 110,
              render: (taskId: string) => (
                <Button type="link" size="small" style={{ padding: 0 }} onClick={() => navigate(`/tasks/${taskId}`)}>
                  {taskId.slice(0, 8)}
                </Button>
              ),
            },
            { title: "Retrieved", dataIndex: "retrieved_at", width: 175, render: formatDateTime },
          ]}
        />
      </Card>
    </Space>
  );
}
