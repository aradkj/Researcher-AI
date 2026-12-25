import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReportsPage } from "../src/pages/ReportsPage";
import { ReportDetailPage } from "../src/pages/ReportDetailPage";
import { api } from "../src/api/client";
import type { ReportDetail, ReportSummary } from "../src/types/api";

vi.mock("../src/api/client", () => ({
  api: {
    listReports: vi.fn(),
    getReport: vi.fn(),
    getReportExportUrl: vi.fn((id: string, fmt: string) => `/api/v1/reports/${id}/export/${fmt}`),
    downloadReportDocx: vi.fn(),
  },
}));

const SAMPLE_SUMMARY: ReportSummary = {
  id: "rep-12345678-abcd",
  task_id: "task-12345678",
  title: "SQLite WAL Mode Analysis",
  question: "How does WAL mode work?",
  executive_summary: "WAL improves concurrency.",
  confidence_level: "medium",
  confidence_score: 0.75,
  sources_count: 2,
  findings_count: 3,
  generated_at: "2026-12-25T12:00:00Z",
};

const SAMPLE_DETAIL: ReportDetail = {
  ...SAMPLE_SUMMARY,
  methodology: "Docs review.",
  markdown_content: "# SQLite WAL Mode Analysis\n\nWAL improves concurrency.",
  html_content: "<h1>SQLite WAL Mode Analysis</h1>",
  report_json: {
    question_language: "en",
    research_outcome: "partial",
    stop_reason: "max_iterations_reached",
  },
  markdown_path: null,
  html_path: null,
  json_path: null,
};

describe("Word (.docx) export integration", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listReports).mockResolvedValue({
      items: [SAMPLE_SUMMARY],
      total: 1,
      page: 1,
      page_size: 15,
    });
    vi.mocked(api.getReport).mockResolvedValue(SAMPLE_DETAIL);
    vi.mocked(api.downloadReportDocx).mockResolvedValue({
      filename: "sqlite-wal-mode-analysis-rep-1234.docx",
      blob: new Blob(["PK"], {
        type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      }),
    });
  });

  it("shows Export Word (.docx) alongside MD/HTML/JSON on ReportsPage and downloads binary DOCX", async () => {
    render(
      <MemoryRouter>
        <ReportsPage />
      </MemoryRouter>,
    );
    await screen.findAllByText("SQLite WAL Mode Analysis");
    const wordBtn = screen.getByRole("button", { name: /Export Word \(\.docx\)/i });
    expect(wordBtn).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /MD/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /HTML/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /JSON/i })).toBeInTheDocument();

    fireEvent.click(wordBtn);
    await waitFor(() => {
      expect(api.downloadReportDocx).toHaveBeenCalledWith(SAMPLE_SUMMARY.id);
    });
  }, 10_000);

  it("prevents duplicate requests and displays error cleanly on ReportDetailPage", async () => {
    let rejectFn!: (err: Error) => void;
    vi.mocked(api.downloadReportDocx).mockImplementation(
      () =>
        new Promise((_res, rej) => {
          rejectFn = rej;
        }),
    );

    render(
      <MemoryRouter initialEntries={[`/reports/${SAMPLE_DETAIL.id}`]}>
        <Routes>
          <Route path="/reports/:id" element={<ReportDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );
    await screen.findAllByText("SQLite WAL Mode Analysis");
    const wordBtn = screen.getByRole("button", { name: /Export Word \(\.docx\)/i });
    expect(screen.getByRole("link", { name: /Export Markdown/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Export HTML/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Export JSON/i })).toBeInTheDocument();

    // Rapid double click -> only ONE backend request fired
    fireEvent.click(wordBtn);
    fireEvent.click(wordBtn);
    expect(api.downloadReportDocx).toHaveBeenCalledTimes(1);

    // Reject -> button re-enables cleanly without crashing page
    rejectFn(new Error("Export failed (500)"));
    await waitFor(() => {
      expect(wordBtn).not.toBeDisabled();
    });
  }, 10_000);
});
