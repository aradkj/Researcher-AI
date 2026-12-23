import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ExecutionDiagnosticsPanel } from "../src/components/ExecutionDiagnosticsPanel";

describe("ExecutionDiagnosticsPanel", () => {
  it("renders unavailable state when diagnostics are missing", () => {
    render(<ExecutionDiagnosticsPanel diagnostics={null} />);
    expect(
      screen.getByText(/Execution diagnostics are not available for this task/i)
    ).toBeInTheDocument();
  });

  it("distinguishes completed execution from insufficient research outcome", () => {
    render(
      <ExecutionDiagnosticsPanel
        executionStatus="completed"
        stopReason="insufficient_evidence"
        researchOutcome="insufficient"
        diagnostics={{
          terminal: {
            execution_status: "completed",
            stop_reason: "insufficient_evidence",
            research_outcome: "insufficient",
            completion_summary: "Evidence was insufficient.",
          },
          search: {
            initial_planned_count: 3,
            follow_up_count: 1,
            executed_count: 4,
            ok_count: 2,
            empty_count: 1,
            failed_count: 1,
            retry_count: 2,
            retry_wait_ms: 450,
            fallback_used_count: 1,
            configured_provider: "tavily",
            actual_providers: ["tavily", "duckduckgo"],
            partial_execution: true,
            rate_limiter: {
              providers: {
                tavily: {
                  acquired_count: 4,
                  wait_count: 1,
                  total_wait_ms: 120,
                  rejected_count: 0,
                  timeout_count: 0,
                },
              },
            },
          },
          source_collection: {
            raw_results_count: 10,
            unique_candidates_count: 7,
            invalid_candidates_count: 1,
            duplicate_sources_skipped: 2,
            blocked_count: 1,
            retrieval_attempts: 5,
            fetched_count: 4,
            fetch_failed_count: 1,
            skipped_budget_count: 1,
            truncated_count: 1,
            total_duration_ms: 320,
            partial_acquisition: true,
          },
        }}
      />
    );

    expect(
      screen.getByText(/Workflow executed, but research evidence is not fully sufficient/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Partial execution or acquisition detected/i)
    ).toBeInTheDocument();
    expect(screen.getAllByText(/insufficient_evidence/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/2 \(450 ms\)/)).toBeInTheDocument();
    expect(screen.getByText(/tavily: acq=4, waits=1/i)).toBeInTheDocument();
  });

  it("renders Persian completion summary cleanly", () => {
    render(
      <ExecutionDiagnosticsPanel
        executionStatus="completed"
        stopReason="sufficient_evidence"
        researchOutcome="sufficient"
        diagnostics={{
          terminal: {
            execution_status: "completed",
            stop_reason: "sufficient_evidence",
            research_outcome: "sufficient",
            completion_summary: "پژوهش با شواهد کافی تکمیل شد.",
          },
        }}
      />
    );
    expect(screen.getByText("پژوهش با شواهد کافی تکمیل شد.")).toBeInTheDocument();
  });
});
