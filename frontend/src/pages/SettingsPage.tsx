import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Form,
  Input,
  InputNumber,
  message,
  Row,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
} from "antd";
import { SaveOutlined } from "@ant-design/icons";
import { api } from "../api/client";
import type { SettingsData } from "../types/api";

const { Title, Text } = Typography;

export function SettingsPage() {
  const [data, setData] = useState<SettingsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form] = Form.useForm<SettingsData>();

  useEffect(() => {
    setLoading(true);
    void api
      .getSettings()
      .then((s) => {
        setData(s);
        form.setFieldsValue(s);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load settings."))
      .finally(() => setLoading(false));
  }, [form]);

  const handleSave = async (values: Partial<SettingsData>) => {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateSettings(values);
      setData(updated);
      form.setFieldsValue(updated);
      message.success("Settings saved and persisted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  };

  if (loading && !data) {
    return (
      <div style={{ textAlign: "center", padding: 64 }}>
        <Spin size="large" />
        <div style={{ marginTop: 12, color: "#64748b" }}>Loading configuration...</div>
      </div>
    );
  }

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <div>
        <Title level={3} style={{ margin: 0 }}>
          Settings
        </Title>
        <Text type="secondary">
          Validated local runtime configuration. Secrets stay strictly in environment variables and are never returned by the API.
        </Text>
      </div>

      {error && <Alert type="error" showIcon message="Configuration Error" description={error} />}

      {data && (
        <>
          <Card size="small" title="Security & Integration Status (Read-Only)">
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="Backend Bind">{data.backend_bind} (loopback only)</Descriptions.Item>
              <Descriptions.Item label="Allowed CORS Origins">{data.cors_origins.join(", ")}</Descriptions.Item>
              <Descriptions.Item label="Tavily API Key">
                <Tag color={data.tavily_configured ? "success" : "default"}>
                  {data.tavily_configured ? "CONFIGURED (ENV)" : "NOT SET"}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="Brave API Key">
                <Tag color={data.brave_configured ? "success" : "default"}>
                  {data.brave_configured ? "CONFIGURED (ENV)" : "NOT SET"}
                </Tag>
              </Descriptions.Item>
            </Descriptions>
          </Card>

          <Card title="Runtime Settings">
            <Form<SettingsData> form={form} layout="vertical" onFinish={(v) => void handleSave(v)}>
              <Row gutter={16}>
                <Col xs={24} md={12}>
                  <Form.Item
                    name="ollama_base_url"
                    label="Ollama Base URL (loopback only)"
                    rules={[{ required: true, message: "Required" }]}
                  >
                    <Input placeholder="http://127.0.0.1:11434" />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item
                    name="ollama_default_model"
                    label="Default Ollama Model"
                    rules={[{ required: true, message: "Required" }]}
                  >
                    <Input placeholder="qwen2.5:7b-instruct" />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="ollama_request_timeout_seconds" label="Ollama Timeout (s)">
                    <InputNumber min={5} max={600} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="ollama_num_ctx" label="Context Window (tokens)">
                    <InputNumber min={2048} max={131072} step={1024} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item name="search_provider" label="Default Search Provider">
                    <Select
                      options={[
                        { label: "DuckDuckGo Lite (no key)", value: "duckduckgo" },
                        { label: "Tavily (requires TAVILY_API_KEY)", value: "tavily" },
                        { label: "Brave Search (requires BRAVE_API_KEY)", value: "brave" },
                        { label: "Disabled (none)", value: "none" },
                      ]}
                    />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="search_timeout_seconds" label="Search Timeout (s)">
                    <InputNumber min={3} max={120} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="search_max_results_per_query" label="Results / Query">
                    <InputNumber min={1} max={20} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="default_research_depth" label="Default Depth">
                    <Select
                      options={[
                        { label: "Quick", value: "quick" },
                        { label: "Standard", value: "standard" },
                        { label: "Deep", value: "deep" },
                      ]}
                    />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="max_research_iterations" label="Max Iterations">
                    <InputNumber min={1} max={5} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="max_subquestions" label="Max Subquestions">
                    <InputNumber min={1} max={10} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="max_searches_per_task" label="Max Searches / Task">
                    <InputNumber min={1} max={30} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="max_sources_per_task" label="Max Sources / Task">
                    <InputNumber min={1} max={50} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="task_execution_timeout_seconds" label="Task Timeout (s)">
                    <InputNumber min={30} max={1800} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} md={6}>
                  <Form.Item name="log_level" label="Log Level">
                    <Select
                      options={[
                        { label: "DEBUG", value: "DEBUG" },
                        { label: "INFO", value: "INFO" },
                        { label: "WARNING", value: "WARNING" },
                        { label: "ERROR", value: "ERROR" },
                      ]}
                    />
                  </Form.Item>
                </Col>
              </Row>
              <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving}>
                Save Settings
              </Button>
            </Form>
          </Card>
        </>
      )}
    </Space>
  );
}
