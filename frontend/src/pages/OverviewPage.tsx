import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  List,
  Row,
  Space,
  Spin,
  Statistic,
  Tag,
  Typography,
} from "antd";
import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  LinkOutlined,
  ReloadOutlined,
  RobotOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import { useNavigate } from "react-router";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import { formatDateTime, StatusTag } from "../components/StatusBadge";
import type { DashboardOverview } from "../types/api";
import { useEventStream } from "../utils/useEventStream";

const { Title, Text } = Typography;

export function OverviewPage() {
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const overview = await api.getOverview();
      setData(overview);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard overview.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const { connected: sseConnected } = useEventStream({
    enabled: true,
    onEvent: (event) => {
      if (
        event.event_type === "task_started" ||
        event.event_type === "task_completed" ||
        event.event_type === "task_failed" ||
        event.event_type === "task_cancelled"
      ) {
        void load();
      }
    },
  });

  if (loading && !data) {
    return (
      <div style={{ textAlign: "center", padding: 64 }}>
        <Spin size="large" />
        <div style={{ marginTop: 12, color: "#64748b" }}>Loading live system status...</div>
      </div>
    );
  }

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Row justify="space-between" align="middle">
        <Col>
          <Title level={3} style={{ margin: 0 }}>
            System Overview
          </Title>
          <Text type="secondary">
            Real-time health, task metrics, and research activity from local services
          </Text>
        </Col>
        <Col>
          <Space>
            <Tag color={sseConnected ? "success" : "default"}>
              {sseConnected ? "LIVE SSE" : "SSE OFFLINE"}
            </Tag>
            <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
              Refresh
            </Button>
            <Button type="primary" onClick={() => navigate("/research")}>
              New Research
            </Button>
          </Space>
        </Col>
      </Row>

      {error && (
        <Alert
          type="error"
          showIcon
          message="Backend Unavailable"
          description={error}
          action={
            <Button size="small" onClick={() => void load()}>
              Retry
            </Button>
          }
        />
      )}

      {data && (
        <>
          <Row gutter={[16, 16]}>
            <Col xs={24} sm={12} lg={6}>
              <Card size="small">
                <Space direction="vertical" size={4}>
                  <Text type="secondary">Overall System</Text>
                  <StatusTag status={data.system_status} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Backend: {data.backend_health.status}
                  </Text>
                </Space>
              </Card>
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Card size="small">
                <Space direction="vertical" size={4}>
                  <Space size={6}>
                    <DatabaseOutlined />
                    <Text type="secondary">PostgreSQL Database</Text>
                  </Space>
                  <StatusTag status={data.database_health.status} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {data.database_health.message || "—"}
                  </Text>
                </Space>
              </Card>
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Card size="small">
                <Space direction="vertical" size={4}>
                  <Space size={6}>
                    <RobotOutlined />
                    <Text type="secondary">Ollama Runtime</Text>
                  </Space>
                  <StatusTag status={data.ollama_health.status} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    Model: {data.active_model || "none"} ({data.available_models_count} available)
                  </Text>
                </Space>
              </Card>
            </Col>
            <Col xs={24} sm={12} lg={6}>
              <Card size="small">
                <Space direction="vertical" size={4}>
                  <Space size={6}>
                    <LinkOutlined />
                    <Text type="secondary">Search Provider</Text>
                  </Space>
                  <StatusTag status={data.search_health.status} />
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {data.search_health.message || "—"}
                  </Text>
                </Space>
              </Card>
            </Col>
          </Row>

          <Row gutter={[16, 16]}>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic title="Total Tasks" value={data.total_tasks} prefix={<ClockCircleOutlined />} />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="Running"
                  value={data.running_tasks}
                  prefix={<SyncOutlined spin={data.running_tasks > 0} />}
                  valueStyle={{ color: "#1677ff" }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="Completed"
                  value={data.completed_tasks}
                  prefix={<CheckCircleOutlined />}
                  valueStyle={{ color: "#389e0d" }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic
                  title="Failed"
                  value={data.failed_tasks}
                  valueStyle={{ color: data.failed_tasks > 0 ? "#cf1322" : undefined }}
                />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic title="Reports" value={data.total_reports} prefix={<FileTextOutlined />} />
              </Card>
            </Col>
            <Col xs={12} sm={8} lg={4}>
              <Card size="small">
                <Statistic title="Sources" value={data.total_sources} prefix={<LinkOutlined />} />
              </Card>
            </Col>
          </Row>

          <Row gutter={[16, 16]}>
            <Col xs={24} lg={12}>
              <Card title="Task Status Distribution" size="small">
                <div style={{ width: "100%", height: 240 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.task_status_series}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="status" />
                      <YAxis allowDecimals={false} />
                      <Tooltip />
                      <Bar dataKey="count" fill="#1677ff" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </Card>
            </Col>
            <Col xs={24} lg={12}>
              <Card
                title="Recent Reports"
                size="small"
                extra={
                  <Button type="link" size="small" onClick={() => navigate("/reports")}>
                    View all
                  </Button>
                }
              >
                {data.recent_reports.length === 0 ? (
                  <Empty description="No reports generated yet." image={Empty.PRESENTED_IMAGE_SIMPLE} />
                ) : (
                  <List
                    size="small"
                    dataSource={data.recent_reports}
                    renderItem={(report) => (
                      <List.Item
                        actions={[
                          <Button
                            key="open"
                            type="link"
                            size="small"
                            onClick={() => navigate(`/reports/${report.id}`)}
                          >
                            Open
                          </Button>,
                        ]}
                      >
                        <List.Item.Meta
                          title={report.title}
                          description={
                            <Space size={8}>
                              <StatusTag status={report.confidence_level} />
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                {report.sources_count} sources &bull; {formatDateTime(report.generated_at)}
                              </Text>
                            </Space>
                          }
                        />
                      </List.Item>
                    )}
                  />
                )}
              </Card>
            </Col>
          </Row>

          <Card
            title="Recent Activity"
            size="small"
            extra={
              <Button type="link" size="small" onClick={() => navigate("/activity")}>
                View logs
              </Button>
            }
          >
            {data.recent_activity.length === 0 ? (
              <Empty description="No execution events recorded yet." image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <List
                size="small"
                dataSource={data.recent_activity}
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
            )}
          </Card>
        </>
      )}
    </Space>
  );
}
