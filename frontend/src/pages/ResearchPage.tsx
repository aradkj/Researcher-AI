import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  Form,
  Input,
  InputNumber,
  message,
  Row,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import { ExperimentOutlined, RocketOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router";
import { api } from "../api/client";
import type { CreateTaskPayload, ModelsStatus, SettingsData } from "../types/api";

const { Title, Text, Paragraph } = Typography;

export function ResearchPage() {
  const navigate = useNavigate();
  const [models, setModels] = useState<ModelsStatus | null>(null);
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form] = Form.useForm<CreateTaskPayload>();

  useEffect(() => {
    void Promise.all([api.getModels(), api.getSettings()])
      .then(([m, s]) => {
        setModels(m);
        setSettings(s);
        form.setFieldsValue({
          model_name: m.active_model || undefined,
          search_provider: s.search_provider,
          research_depth: s.default_research_depth,
          max_searches: s.max_searches_per_task,
          max_sources: s.max_sources_per_task,
        });
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to load runtime options.");
      });
  }, [form]);

  const handleSubmit = async (values: CreateTaskPayload) => {
    setSubmitting(true);
    setError(null);
    try {
      const task = await api.submitResearch({ ...values, auto_start: true });
      message.success("Research workflow launched!");
      navigate(`/tasks/${task.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit research task.");
    } finally {
      setSubmitting(false);
    }
  };

  const availableModels = (models?.models ?? []).filter((m) => m.is_available);

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <div>
        <Title level={3} style={{ margin: 0 }}>
          <ExperimentOutlined /> Launch New Research
        </Title>
        <Text type="secondary">
          Submit a question to the LangGraph multi-stage Researcher Agent (plan → search → validate → extract → evaluate → gap analysis → synthesize → report)
        </Text>
      </div>

      {error && <Alert type="error" showIcon message="Submission Notice" description={error} />}

      {models && !models.ollama_connected && (
        <Alert
          type="warning"
          showIcon
          message="Ollama Server Unreachable"
          description={models.error || "Local Ollama service is not responding. Research execution requires a running model."}
        />
      )}

      {models && models.ollama_connected && availableModels.length === 0 && (
        <Alert
          type="warning"
          showIcon
          message="No Local Models Available"
          description="Ollama is running, but no models are currently installed. Pull a model (e.g., qwen2.5:7b-instruct) before running research."
        />
      )}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={16}>
          <Card title="Research Brief">
            <Form<CreateTaskPayload>
              form={form}
              layout="vertical"
              initialValues={{ research_depth: "standard", auto_start: true }}
              onFinish={(vals) => void handleSubmit(vals)}
            >
              <Form.Item name="title" label="Report Title (Optional)">
                <Input placeholder="e.g., Comparison of Vector Indexing Methods for Local RAG" maxLength={200} />
              </Form.Item>
              <Form.Item
                name="question"
                label="Research Question"
                rules={[
                  { required: true, message: "Enter a clear research question." },
                  { min: 5, message: "At least 5 characters required." },
                ]}
              >
                <Input.TextArea
                  rows={5}
                  placeholder="Ask a specific, evidence-oriented question that benefits from multi-source verification..."
                />
              </Form.Item>

              <Row gutter={16}>
                <Col xs={24} md={12}>
                  <Form.Item name="model_name" label="Local Model (Ollama)">
                    <Select
                      placeholder="Default configured model"
                      allowClear
                      options={availableModels.map((m) => ({
                        label: `${m.name}${m.parameter_size ? ` (${m.parameter_size})` : ""}`,
                        value: m.name,
                      }))}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={12}>
                  <Form.Item name="search_provider" label="Search Provider">
                    <Select
                      options={[
                        { label: "DuckDuckGo Lite (no key fallback)", value: "duckduckgo" },
                        {
                          label: `Tavily (${settings?.tavily_configured ? "configured" : "key missing"})`,
                          value: "tavily",
                        },
                        {
                          label: `Brave Search (${settings?.brave_configured ? "configured" : "key missing"})`,
                          value: "brave",
                        },
                        { label: "Disabled (none)", value: "none" },
                      ]}
                    />
                  </Form.Item>
                </Col>
              </Row>

              <Row gutter={16}>
                <Col xs={24} sm={8}>
                  <Form.Item name="research_depth" label="Research Depth">
                    <Select
                      options={[
                        { label: "Quick (1 pass, fast)", value: "quick" },
                        { label: "Standard (up to 2 passes)", value: "standard" },
                        { label: "Deep (up to 3 passes)", value: "deep" },
                      ]}
                    />
                  </Form.Item>
                </Col>
                <Col xs={12} sm={8}>
                  <Form.Item name="max_searches" label="Max Searches">
                    <InputNumber min={1} max={30} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
                <Col xs={12} sm={8}>
                  <Form.Item name="max_sources" label="Max Sources">
                    <InputNumber min={1} max={50} style={{ width: "100%" }} />
                  </Form.Item>
                </Col>
              </Row>

              <Button
                type="primary"
                size="large"
                htmlType="submit"
                icon={<RocketOutlined />}
                loading={submitting}
              >
                Start Autonomous Research
              </Button>
            </Form>
          </Card>
        </Col>

        <Col xs={24} lg={8}>
          <Card title="Workflow Stages" size="small">
            <Space direction="vertical" size={8}>
              {[
                "1. Intake & Validation",
                "2. Question Analysis & Decomposition",
                "3. Research Planning",
                "4. Web Search Execution",
                "5. SSRF-Safe Source Collection",
                "6. Evidence Extraction",
                "7. Cross-Source Evaluation",
                "8. Gap Analysis & Conditional Loop",
                "9. Synthesis & Uncertainty Review",
                "10. Markdown / HTML / JSON Report",
              ].map((step) => (
                <Tag key={step} color="blue" style={{ width: "100%", padding: "4px 8px" }}>
                  {step}
                </Tag>
              ))}
              <Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8 }}>
                Every claim is restricted to URLs actually retrieved during the run. If search fails or evidence is insufficient, the report explicitly states what could not be verified.
              </Paragraph>
            </Space>
          </Card>
        </Col>
      </Row>
    </Space>
  );
}
