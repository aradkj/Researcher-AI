import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { OverviewPage } from "../src/pages/OverviewPage";
import { ModelsPage } from "../src/pages/ModelsPage";
import { MemoryPage } from "../src/pages/MemoryPage";
import { MonitoringPage } from "../src/pages/MonitoringPage";
import { ReportDetailPage } from "../src/pages/ReportDetailPage";
import { formatBytes, StatusTag } from "../src/components/StatusBadge";

describe("StatusBadge & helpers", () => {
  it("renders uppercase status tag", () => {
    render(<StatusTag status="healthy" />);
    expect(screen.getByText("HEALTHY")).toBeInTheDocument();
  });

  it("formats byte sizes readably", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(1024 * 1024 * 1024 * 4.5)).toBe("4.50 GB");
  });
});

describe("OverviewPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders live backend metrics from API", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          system_status: "healthy",
          backend_health: { status: "healthy", message: "ok", latency_ms: 2, details: {} },
          database_health: { status: "healthy", message: "PostgreSQL connected", latency_ms: 3, details: {} },
          ollama_health: { status: "healthy", message: "Ollama reachable", latency_ms: 5, details: { models_count: 1 } },
          search_health: { status: "healthy", message: "DuckDuckGo ready", latency_ms: null, details: {} },
          active_model: "qwen2.5:7b-instruct",
          available_models_count: 1,
          total_tasks: 7,
          pending_tasks: 1,
          running_tasks: 1,
          completed_tasks: 4,
          failed_tasks: 1,
          cancelled_tasks: 0,
          total_reports: 4,
          total_sources: 18,
          recent_activity: [],
          recent_reports: [],
          task_status_series: [
            { status: "Completed", count: 4 },
            { status: "Running", count: 1 },
          ],
        }),
      }),
    );

    render(
      <MemoryRouter>
        <OverviewPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("System Overview")).toBeInTheDocument();
      expect(screen.getByText("PostgreSQL connected")).toBeInTheDocument();
      expect(screen.getByText(/qwen2\.5:7b-instruct/)).toBeInTheDocument();
      expect(screen.getByText("18")).toBeInTheDocument();
    });
  });

  it("displays an honest error state when backend fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
        json: async () => ({ message: "Database unreachable" }),
      }),
    );

    render(
      <MemoryRouter>
        <OverviewPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Backend Unavailable")).toBeInTheDocument();
      expect(screen.getByText("Database unreachable")).toBeInTheDocument();
    });
  });
});

describe("ModelsPage", () => {
  it("shows honest disconnected status when Ollama is unreachable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          ollama_connected: false,
          ollama_base_url: "http://127.0.0.1:11434",
          active_model: "qwen2.5:7b-instruct",
          error: "Connection refused",
          models: [],
          running_models: [],
        }),
      }),
    );

    render(
      <MemoryRouter>
        <ModelsPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Connection refused")).toBeInTheDocument();
      expect(screen.getByText("UNHEALTHY")).toBeInTheDocument();
    });
  });
});

describe("ReportDetailPage", () => {
  it("renders markdown report and export links", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-1",
          task_id: "task-1",
          title: "RAG Benchmark Report",
          question: "How does RAG work?",
          executive_summary: "Grounded generation.",
          methodology: "Multi-source.",
          markdown_content: "# RAG Benchmark Report\n\nVerified claim with evidence.",
          html_content: "<h1>RAG Benchmark Report</h1>",
          report_json: { title: "RAG Benchmark Report" },
          confidence_level: "high",
          confidence_score: 0.88,
          sources_count: 3,
          findings_count: 5,
          markdown_path: null,
          html_path: null,
          json_path: null,
          generated_at: "2026-12-18T12:00:00Z",
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-1"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Verified claim with evidence.")).toBeInTheDocument();
      expect(screen.getByText("Export Markdown")).toBeInTheDocument();
      expect(screen.getByText("Export HTML")).toBeInTheDocument();
      expect(screen.getByText("Export JSON")).toBeInTheDocument();
    });
  });
});

describe("MemoryPage", () => {
  it("renders memory records and provenance notice from API", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          items: [
            {
              id: "mem-1",
              category: "project_context",
              title: "Target DB",
              content: "Uses PostgreSQL 16.16 on loopback.",
              provenance: "user",
              source_ref: "arch-doc",
              task_id: null,
              importance: 5,
              status: "active",
              expires_at: null,
              last_accessed_at: null,
              metadata_json: {},
              created_at: "2026-12-18T12:00:00Z",
              updated_at: "2026-12-18T12:00:00Z",
            },
          ],
          total: 1,
          page: 1,
          page_size: 20,
        }),
      }),
    );

    render(
      <MemoryRouter>
        <MemoryPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Memory Management")).toBeInTheDocument();
      expect(screen.getByText("Provenance Guarantee")).toBeInTheDocument();
      expect(screen.getByText("Target DB")).toBeInTheDocument();
    });
  });
});

describe("MonitoringPage", () => {
  it("renders real persisted task counts and agent status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (url: string) => {
        if (url.includes("/dashboard/overview")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              system_status: "healthy",
              backend_health: { status: "healthy", message: "ok", latency_ms: 1, details: {} },
              database_health: { status: "healthy", message: "ok", latency_ms: 1, details: {} },
              ollama_health: { status: "healthy", message: "ok", latency_ms: 1, details: {} },
              search_health: { status: "healthy", message: "ok", latency_ms: null, details: {} },
              active_model: "qwen2.5:7b-instruct",
              available_models_count: 1,
              total_tasks: 5,
              pending_tasks: 0,
              queued_tasks: 1,
              running_tasks: 1,
              completed_tasks: 2,
              failed_tasks: 1,
              cancelled_tasks: 0,
              total_reports: 2,
              total_sources: 5,
              recent_activity: [],
              recent_reports: [],
              task_status_series: [],
            }),
          };
        }
        if (url.includes("/agents")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              items: [
                {
                  id: "ag-1",
                  slug: "researcher",
                  name: "Primary Researcher",
                  description: "d",
                  agent_type: "researcher",
                  status: "running",
                  enabled: true,
                  default_model: "qwen2.5:7b-instruct",
                  version: "1.0",
                  created_at: "2026-12-18T12:00:00Z",
                  updated_at: "2026-12-18T12:00:00Z",
                  active_configuration: null,
                },
              ],
              total: 1,
              page: 1,
              page_size: 25,
            }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: [], total: 0, page: 1, page_size: 50 }),
        };
      }),
    );

    render(
      <MemoryRouter>
        <MonitoringPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Execution Monitoring")).toBeInTheDocument();
      expect(screen.getByText("Primary Researcher")).toBeInTheDocument();
      expect(screen.getByText("Queued")).toBeInTheDocument();
    });
  });
});
