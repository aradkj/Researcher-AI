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

describe("ReportDetailPage (Wave 4.9)", () => {
  it("renders claim-level validation summary and RTL for Persian reports", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-fa-1",
          task_id: "task-1",
          title: "گزارش تست فارسی",
          confidence_level: "medium",
          confidence_score: 0.65,
          sources_count: 1,
          findings_count: 1,
          generated_at: "2026-12-21T12:00:00Z",
          markdown_content: "خلاصه گزارش",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {
            question_language: "fa",
            stop_reason: "max_iterations_reached",
            research_outcome: "partial",
            freshness_summary: {
              temporal_intent: "current",
              fresh_count: 0,
              stale_count: 1,
              unknown_count: 0,
            },
            synthesis_validation: {
              status: "warnings",
              warnings: ["Synthesis cited 1 URL(s) not present in collected sources."],
              status_counts: {
                total: 2,
                supported: 1,
                partially_supported: 0,
                unsupported: 0,
                unverifiable: 0,
                contradicted: 0,
                citation_invalid: 1,
                numeric_mismatch: 0,
                temporal_mismatch: 0,
                insufficient_attribution: 0,
              },
              claims_trace: [
                {
                  claim_id: "pcl-1",
                  text: "ادعای پشتیبانی‌شده",
                  status: "supported",
                  supporting_evidence_ids: ["ev-1"],
                  associated_source_urls: ["https://postgresql.org/docs/16/wal.html"],
                  explanation: "Matched 1 verified evidence record(s) directly.",
                },
                {
                  claim_id: "pcl-2",
                  text: "https://fake.example/bad",
                  status: "citation_invalid",
                  supporting_evidence_ids: [],
                  associated_source_urls: [],
                  explanation: "Cited URL not present in collected sources.",
                },
              ],
            },
          },
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-fa-1"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Claim-Level Evidence Validation (V2)")).toBeInTheDocument();
      expect(screen.getByText("Supported: 1")).toBeInTheDocument();
      expect(screen.getByText("Invalid Citation: 1")).toBeInTheDocument();
      expect(screen.getByText("ev-1")).toBeInTheDocument();
      expect(screen.getByText("Synthesis Validation Warnings")).toBeInTheDocument();
    });
  });

  it("renders legacy reports without synthesis_validation gracefully", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-leg-1",
          task_id: "task-leg",
          title: "Legacy Report",
          confidence_level: "low",
          confidence_score: 0.4,
          sources_count: 1,
          findings_count: 0,
          generated_at: "2026-12-18T12:00:00Z",
          markdown_content: "Legacy body",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {},
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-leg-1"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Legacy Report")).toBeInTheDocument();
      expect(screen.queryByText("Claim-Level Evidence Validation (V2)")).not.toBeInTheDocument();
    });
  });

  it("renders incomplete validation warning when claims are omitted beyond limit", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-trunc-1",
          task_id: "task-trunc",
          title: "Truncated Validation Report",
          confidence_level: "medium",
          confidence_score: 0.6,
          sources_count: 1,
          findings_count: 1,
          generated_at: "2026-12-21T12:00:00Z",
          markdown_content: "Body",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {
            question_language: "en",
            synthesis_validation: {
              status: "warnings",
              total_claims_detected: 45,
              claims_validated_count: 40,
              claims_omitted_count: 5,
              validation_truncated: true,
              validation_complete: false,
              status_counts: { total: 40, supported: 40 },
              claims_trace: [{ text: "Legacy row without claim_id", status: "supported" }],
              warnings: ["5 synthesis sentence(s) exceeded trace limit (40)."],
            },
          },
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-trunc-1"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Incomplete (5 omitted)")).toBeInTheDocument();
      expect(screen.getByText("Incomplete Claim-Level Validation")).toBeInTheDocument();
      expect(screen.getByText("Legacy row without claim_id")).toBeInTheDocument();
    });
  });

  it("renders completed semantic reasoning summary and span verification badges (Wave 5.0.1)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-sem-1",
          task_id: "task-sem",
          title: "Semantic Report",
          confidence_level: "high",
          confidence_score: 0.9,
          sources_count: 2,
          findings_count: 1,
          generated_at: "2026-12-22T12:00:00Z",
          markdown_content: "Body",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {
            question_language: "en",
            semantic_reasoning_summary: {
              status: "completed",
              llm_assessed_count: 1,
              cache_hits: 0,
              fallback_count: 0,
              unverified_excerpt_skips: 0,
              assessments: [
                {
                  claim_id: "fnd-1",
                  evidence_id: "ev-1",
                  relationship: "supported",
                  assessment_source: "hybrid_llm_validated",
                  supporting_span_present: true,
                  supporting_span_verified: true,
                  contradicting_span_present: false,
                  contradicting_span_verified: false,
                  explanation: "Verbatim span verified.",
                },
              ],
            },
          },
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-sem-1"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Semantic Reasoning")).toBeInTheDocument();
      expect(screen.getByText("completed")).toBeInTheDocument();
      expect(screen.getByText("Semantic Evidence Assessments")).toBeInTheDocument();
      expect(screen.getByText("sup-span: verified")).toBeInTheDocument();
      expect(screen.getByText("Verbatim span verified.")).toBeInTheDocument();
    });
  });

  it("renders disabled semantic reasoning honestly without false success (Wave 5.0.1)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-sem-dis",
          task_id: "task-sem-dis",
          title: "Semantic Disabled Report",
          confidence_level: "medium",
          confidence_score: 0.6,
          sources_count: 1,
          findings_count: 1,
          generated_at: "2026-12-22T12:00:00Z",
          markdown_content: "Body",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {
            question_language: "en",
            semantic_reasoning_summary: {
              status: "disabled",
              llm_assessed_count: 0,
              cache_hits: 0,
              fallback_count: 0,
              unverified_excerpt_skips: 0,
              assessments: [],
            },
          },
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-sem-dis"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Semantic Reasoning")).toBeInTheDocument();
      expect(screen.getByText("disabled")).toBeInTheDocument();
      expect(screen.queryByText("Semantic Evidence Assessments")).not.toBeInTheDocument();
    });
  });

  it("renders cross-source contested claim aggregation and incomplete coverage alert (Wave 5.0.2)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-multi-1",
          task_id: "task-multi",
          title: "Multi-Evidence Report",
          confidence_level: "medium",
          confidence_score: 0.55,
          sources_count: 3,
          findings_count: 1,
          generated_at: "2026-12-22T13:00:00Z",
          markdown_content: "Body",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {
            question_language: "en",
            semantic_reasoning_summary: {
              status: "partially_completed",
              readiness: "ready",
              pairs_assessed: 55,
              llm_assessed_count: 55,
              cache_hits: 0,
              fallback_count: 0,
              unverified_excerpt_skips: 0,
              budget_skipped_pairs: 2,
              assessments_total_count: 55,
              assessments_stored_count: 50,
              assessments_omitted_count: 5,
              claim_aggregations: [
                {
                  claim_id: "f1",
                  claim_preview: "PostgreSQL 16 uses WAL.",
                  aggregated_status: "contested",
                  coverage_complete: false,
                  budget_exhausted: true,
                  evaluated_pairs_count: 2,
                  supported_pair_count: 1,
                  contradicted_pair_count: 1,
                  unverifiable_pair_count: 0,
                },
              ],
              assessments: [
                {
                  claim_id: "f1",
                  evidence_id: "e1",
                  source_id: "s1",
                  relationship: "supported",
                  assessment_source: "hybrid_llm_validated",
                  supporting_span_present: true,
                  supporting_span_verified: true,
                  duration_ms: 120.5,
                  explanation: "Source A supports.",
                },
              ],
            },
          },
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-multi-1"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Incomplete Semantic Coverage")).toBeInTheDocument();
      expect(screen.getByText("Cross-Source Claim Aggregations")).toBeInTheDocument();
      expect(screen.getByText("contested")).toBeInTheDocument();
      expect(screen.getByText("budget_exhausted")).toBeInTheDocument();
      expect(screen.getByText("s1:e1")).toBeInTheDocument();
      expect(screen.getByText("120.5 ms")).toBeInTheDocument();
    });
  });

  it("renders distinct safe failure taxonomy tags without raw exceptions (Wave 5.0.3)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          id: "rep-err-tax",
          task_id: "task-err-tax",
          title: "Transport Error Taxonomy Report",
          confidence_level: "low",
          confidence_score: 0.3,
          sources_count: 2,
          findings_count: 1,
          generated_at: "2026-12-22T13:30:00Z",
          markdown_content: "Body",
          markdown_path: null,
          html_path: null,
          json_path: null,
          report_json: {
            question_language: "en",
            semantic_reasoning_summary: {
              status: "completed_with_fallbacks",
              readiness: "ready",
              pairs_assessed: 5,
              llm_assessed_count: 1,
              cache_hits: 0,
              fallback_count: 4,
              connection_failures: 1,
              timeout_failures: 1,
              http_client_failures: 1,
              http_server_failures: 0,
              invalid_response_failures: 1,
              unverified_excerpt_skips: 0,
              assessments: [],
            },
          },
        }),
      }),
    );

    render(
      <MemoryRouter initialEntries={["/reports/rep-err-tax"]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText("Connection failures: 1")).toBeInTheDocument();
      expect(screen.getByText("Timeouts: 1")).toBeInTheDocument();
      expect(screen.getByText("HTTP 4xx: 1")).toBeInTheDocument();
      expect(screen.getByText("Invalid output: 1")).toBeInTheDocument();
    });
  });
});
