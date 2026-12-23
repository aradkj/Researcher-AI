import { describe, expect, it } from "vitest";
import { mergeDiagnostics, normalizeDiagnosticsPayload } from "../src/utils/diagnostics";

describe("diagnostics merger (Phase 7.0.2)", () => {
  it("merges partial search and source_collection updates without overwriting each other", () => {
    const afterSearch = mergeDiagnostics(null, {
      schema_version: "1.0",
      search: { executed_count: 2, ok_count: 2 },
      retry: { retry_count: 1, retry_wait_ms: 250 },
      rate_limiter: {
        scope: "task",
        providers: { tavily: { acquired_count: 3, wait_count: 1 } },
      },
    });
    const afterSc = mergeDiagnostics(afterSearch, {
      schema_version: "1.0",
      source_collection: { raw_results_count: 5, active_sources_count: 3 },
      execution: { stage: "source_collection", partial: false },
    });

    expect(afterSc?.schema_version).toBe("1.0");
    expect(afterSc?.search?.executed_count).toBe(2);
    expect(afterSc?.retry?.retry_count).toBe(1);
    expect(afterSc?.rate_limiter?.providers?.tavily?.acquired_count).toBe(3);
    expect(afterSc?.source_collection?.raw_results_count).toBe(5);
  });

  it("normalizes legacy flat search and source_collection SSE payloads safely", () => {
    const searchNorm = normalizeDiagnosticsPayload(
      { executed_count: 3, configured_provider: "duckduckgo" },
      "search"
    );
    expect(searchNorm?.search?.executed_count).toBe(3);
    expect(searchNorm?.schema_version).toBe("legacy");

    const scNorm = normalizeDiagnosticsPayload(
      { raw_results_count: 4, duplicate_sources_skipped: 1 },
      "source_collection"
    );
    expect(scNorm?.source_collection?.raw_results_count).toBe(4);
    expect(scNorm?.schema_version).toBe("legacy");
  });

  it("returns previous state for null, empty, or malformed inputs", () => {
    const initial = { schema_version: "1.0", search: { executed_count: 1 } };
    expect(mergeDiagnostics(initial, null)).toEqual(initial);
    expect(mergeDiagnostics(initial, {})).toEqual(initial);
    expect(mergeDiagnostics(initial, "bad-string")).toEqual(initial);
    expect(mergeDiagnostics(initial, [1, 2, 3])).toEqual(initial);
  });

  it("preserves unknown future fields and does not overwrite schema_version with legacy", () => {
    const next = mergeDiagnostics(
      { schema_version: "1.0", search: { executed_count: 2 } },
      { executed_count: 2, future_metric: 99 },
      "search"
    );
    expect(next?.schema_version).toBe("1.0");
    const withFuture = mergeDiagnostics(next, { schema_version: "1.0", future_section: { ok: true } });
    expect(withFuture?.future_section).toEqual({ ok: true });
  });
});
