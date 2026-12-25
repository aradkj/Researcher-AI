import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  message,
  Select,
  Space,
  Table,
  Typography,
} from "antd";
import { DownloadOutlined, FileWordOutlined, ReloadOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { ReportSummary } from "../types/api";

const { Title, Text } = Typography;

export function ReportsPage() {
  const navigate = useNavigate();
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [confidence, setConfidence] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportingDocxId, setExportingDocxId] = useState<string | null>(null);

  const handleExportDocx = async (reportId: string) => {
    if (exportingDocxId === reportId) return;
    setExportingDocxId(reportId);
    try {
      const { filename } = await api.downloadReportDocx(reportId);
      message.success(`Exported ${filename}`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to export Word document.");
    } finally {
      setExportingDocxId((curr) => (curr === reportId ? null : curr));
    }
  };

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listReports({
        search: search || undefined,
        confidence_level: confidence,
        page,
        page_size: 15,
      });
      setReports(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load reports.");
    } finally {
      setLoading(false);
    }
  }, [search, confidence, page]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Reports
          </Title>
          <Text type="secondary">Browse, search, view, and export persisted research reports</Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
          Refresh
        </Button>
      </Space>

      {error && <Alert type="error" showIcon message="Failed to load reports" description={error} />}

      <Card size="small">
        <Space wrap>
          <Input.Search
            placeholder="Search report title, question, or summary..."
            allowClear
            style={{ width: 320 }}
            onSearch={(val) => {
              setPage(1);
              setSearch(val);
            }}
          />
          <Select
            placeholder="Confidence level"
            allowClear
            style={{ width: 170 }}
            value={confidence}
            onChange={(val) => {
              setPage(1);
              setConfidence(val);
            }}
            options={[
              { label: "High", value: "high" },
              { label: "Medium", value: "medium" },
              { label: "Low", value: "low" },
              { label: "Insufficient", value: "insufficient" },
            ]}
          />
        </Space>
      </Card>

      <Card>
        <Table<ReportSummary>
          rowKey="id"
          loading={loading}
          dataSource={reports}
          pagination={{ current: page, pageSize: 15, total, onChange: setPage }}
          locale={{ emptyText: <Empty description="No reports generated yet." /> }}
          columns={[
            {
              title: "Title",
              dataIndex: "title",
              render: (v: string, rec) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => navigate(`/reports/${rec.id}`)}>
                  {v}
                </Button>
              ),
            },
            {
              title: "Confidence",
              dataIndex: "confidence_level",
              width: 150,
              render: (v: string, rec) => (
                <Space size={4}>
                  <StatusTag status={v} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {rec.confidence_score.toFixed(2)}
                  </Text>
                </Space>
              ),
            },
            { title: "Sources", dataIndex: "sources_count", width: 90 },
            { title: "Findings", dataIndex: "findings_count", width: 90 },
            { title: "Generated", dataIndex: "generated_at", width: 180, render: formatDateTime },
            {
              title: "Export",
              width: 300,
              render: (_, rec) => (
                <Space size={4} wrap>
                  <Button
                    size="small"
                    icon={<FileWordOutlined />}
                    loading={exportingDocxId === rec.id}
                    disabled={exportingDocxId === rec.id}
                    onClick={() => void handleExportDocx(rec.id)}
                  >
                    Export Word (.docx)
                  </Button>
                  <Button
                    size="small"
                    icon={<DownloadOutlined />}
                    href={api.getReportExportUrl(rec.id, "markdown")}
                  >
                    MD
                  </Button>
                  <Button
                    size="small"
                    icon={<DownloadOutlined />}
                    href={api.getReportExportUrl(rec.id, "html")}
                  >
                    HTML
                  </Button>
                  <Button
                    size="small"
                    icon={<DownloadOutlined />}
                    href={api.getReportExportUrl(rec.id, "json")}
                  >
                    JSON
                  </Button>
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
