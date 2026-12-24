import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Input,
  message,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { ApiOutlined, ReloadOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { api } from "../api/client";
import { formatBytes, formatDateTime, StatusTag } from "../components/StatusBadge";
import type { ModelInfo, ModelsStatus, ModelTestResult, RunningModelInfo } from "../types/api";

const { Title, Text, Paragraph } = Typography;

export function ModelsPage() {
  const [status, setStatus] = useState<ModelsStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [connTesting, setConnTesting] = useState(false);
  const [prompt, setPrompt] = useState("Reply with one concise sentence confirming you are operational.");
  const [selectedTestModel, setSelectedTestModel] = useState<string | undefined>(undefined);
  const [inferTesting, setInferTesting] = useState(false);
  const [inferResult, setInferResult] = useState<ModelTestResult | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getModels();
      setStatus(res);
      setSelectedTestModel((prev) => {
        const available = res.models.filter((m) => m.is_available).map((m) => m.name);
        if (prev && available.includes(prev)) return prev;
        if (res.active_model && available.includes(res.active_model)) return res.active_model;
        return available[0];
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load models.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleTestConnection = async () => {
    setConnTesting(true);
    try {
      const res = await api.testOllamaConnection();
      if (res.connected) {
        message.success(`Ollama reachable (${res.latency_ms ?? 0}ms): ${res.message ?? ""}`);
      } else {
        message.error(`Ollama unreachable: ${res.message ?? "connection failed"}`);
      }
      void load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Connection test failed.");
    } finally {
      setConnTesting(false);
    }
  };

  const handleSelectModel = async (name: string) => {
    try {
      const res = await api.selectModel(name);
      setStatus(res);
      message.success(`Active default model set to '${name}'.`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Failed to select model.");
    }
  };

  const handleTestInference = async (targetOverride?: string) => {
    const targetModel = targetOverride || selectedTestModel || status?.active_model || undefined;
    if (targetOverride) {
      setSelectedTestModel(targetOverride);
    }
    setInferTesting(true);
    setInferResult(null);
    try {
      const res = await api.testModelInference({
        model_name: targetModel,
        prompt,
      });
      setInferResult(res);
      if (res.success) {
        message.success(`Inference succeeded in ${res.latency_ms}ms.`);
      } else {
        message.error(res.error || "Inference failed.");
      }
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Inference request failed.");
    } finally {
      setInferTesting(false);
    }
  };

  const loadedNames = new Set((status?.running_models ?? []).map((rm) => rm.name));
  const availableModels = (status?.models ?? []).filter((m) => m.is_available);

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Title level={3} style={{ margin: 0 }}>
            Local Models (Ollama)
          </Title>
          <Text type="secondary">Inspect discovered models, verify connectivity, and run live inference tests</Text>
        </div>
        <Space>
          <Button icon={<ApiOutlined />} loading={connTesting} onClick={() => void handleTestConnection()}>
            Test Connection
          </Button>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            Refresh
          </Button>
        </Space>
      </Space>

      {error && <Alert type="error" showIcon message="Failed to query models" description={error} />}

      {status && (
        <>
          <Card size="small">
            <Descriptions size="small" bordered column={3}>
              <Descriptions.Item label="Ollama Status">
                <StatusTag status={status.ollama_connected ? "healthy" : "unhealthy"} />
              </Descriptions.Item>
              <Descriptions.Item label="Endpoint">{status.ollama_base_url}</Descriptions.Item>
              <Descriptions.Item label="Active Model">
                <Tag color="blue">{status.active_model || "none"}</Tag>
              </Descriptions.Item>
            </Descriptions>
            {status.error && (
              <Alert style={{ marginTop: 12 }} type="warning" showIcon message={status.error} />
            )}
          </Card>

          <Card title="Discovered Local Models" size="small">
            <Table<ModelInfo>
              rowKey="name"
              loading={loading}
              dataSource={status.models}
              pagination={false}
              locale={{ emptyText: <Empty description="No models discovered in Ollama yet." /> }}
              columns={[
                {
                  title: "Model Name",
                  dataIndex: "name",
                  render: (name: string, rec) => (
                    <Space wrap>
                      <Text strong>{name}</Text>
                      {rec.is_default && <Tag color="blue">DEFAULT</Tag>}
                      {loadedNames.has(name) && <Tag color="green">LOADED</Tag>}
                    </Space>
                  ),
                },
                {
                  title: "Availability",
                  dataIndex: "is_available",
                  width: 130,
                  render: (ok: boolean) => <StatusTag status={ok ? "healthy" : "unhealthy"} />,
                },
                { title: "Family", dataIndex: "family", width: 110, render: (v: string) => v || "—" },
                { title: "Parameters", dataIndex: "parameter_size", width: 110, render: (v: string) => v || "—" },
                { title: "Quantization", dataIndex: "quantization", width: 120, render: (v: string) => v || "—" },
                { title: "Size", dataIndex: "size_bytes", width: 110, render: formatBytes },
                { title: "Last Verified", dataIndex: "last_verified_at", width: 180, render: formatDateTime },
                {
                  title: "Action",
                  width: 210,
                  render: (_, rec) => (
                    <Space size="small">
                      {rec.is_default ? (
                        <Tag color="success">Active</Tag>
                      ) : (
                        <Button size="small" onClick={() => void handleSelectModel(rec.name)}>
                          Set Default
                        </Button>
                      )}
                      <Button
                        size="small"
                        icon={<ThunderboltOutlined />}
                        disabled={!status.ollama_connected || !rec.is_available || inferTesting}
                        onClick={() => void handleTestInference(rec.name)}
                      >
                        Test
                      </Button>
                    </Space>
                  ),
                },
              ]}
            />
          </Card>

          <Card title="Currently Loaded Models (Runtime VRAM / RAM)" size="small">
            <Table<RunningModelInfo>
              rowKey="name"
              loading={loading}
              dataSource={status.running_models}
              pagination={false}
              locale={{ emptyText: <Empty description="No models are currently loaded in memory." /> }}
              columns={[
                { title: "Model", dataIndex: "name", render: (v: string) => <Text strong>{v}</Text> },
                {
                  title: "VRAM Used",
                  dataIndex: "size_vram_bytes",
                  width: 130,
                  render: (v: number | null) => (v === null || v === undefined ? "—" : formatBytes(v)),
                },
                {
                  title: "Total Memory",
                  dataIndex: "size_bytes",
                  width: 130,
                  render: (v: number | null) => (v === null || v === undefined ? "—" : formatBytes(v)),
                },
                {
                  title: "Context Length",
                  dataIndex: "context_length",
                  width: 130,
                  render: (v: number | null) => (v === null || v === undefined ? "—" : v),
                },
                {
                  title: "Parameters",
                  dataIndex: "parameter_size",
                  width: 110,
                  render: (v: string | null) => v || "—",
                },
                {
                  title: "Quantization",
                  dataIndex: "quantization",
                  width: 120,
                  render: (v: string | null) => v || "—",
                },
                {
                  title: "Expires At",
                  dataIndex: "expires_at",
                  width: 180,
                  render: (v: string | null) => (v ? formatDateTime(v) : "—"),
                },
              ]}
            />
          </Card>

          <Card title="Live Inference Test" size="small">
            <Space direction="vertical" style={{ width: "100%" }}>
              <Select
                aria-label="Target Model for Inference Test"
                style={{ width: "100%", maxWidth: 420 }}
                placeholder="Select a discovered model to test"
                value={selectedTestModel}
                onChange={(val) => setSelectedTestModel(val)}
                options={availableModels.map((m) => ({
                  label: `${m.name}${m.is_default ? " (default)" : ""}${loadedNames.has(m.name) ? " • loaded" : ""}`,
                  value: m.name,
                }))}
              />
              <Input.TextArea
                rows={2}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Enter a short test prompt..."
              />
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={inferTesting}
                disabled={!status.ollama_connected || !(selectedTestModel || status.active_model)}
                onClick={() => void handleTestInference()}
              >
                Run Test Inference ({selectedTestModel || status.active_model || "none"})
              </Button>
              {inferResult && (
                <Alert
                  type={inferResult.success ? "success" : "error"}
                  showIcon
                  message={
                    inferResult.success
                      ? `Response from ${inferResult.model_name} (${inferResult.latency_ms}ms)`
                      : `Inference failed (${inferResult.latency_ms}ms)`
                  }
                  description={
                    <Paragraph style={{ margin: 0 }}>
                      {inferResult.success ? inferResult.response_text : inferResult.error}
                    </Paragraph>
                  }
                />
              )}
            </Space>
          </Card>
        </>
      )}
    </Space>
  );
}
