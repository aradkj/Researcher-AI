import { describe, expect, it } from "vitest";
import {
  applyDiagnosticsEvent,
  createInitialDiagnosticsEventState,
} from "../src/utils/diagnostics";

describe("applyDiagnosticsEvent ordering reducer (Phase 7.0.3)", () => {
  it("accepts newer event_seq and rejects stale out-of-order event_seq", () => {
    let s = createInitialDiagnosticsEventState();
    s = applyDiagnosticsEvent(s, {
      id: "zzz-id",
      event_type: "stage_progress",
      stage: "search",
      event_seq: 5,
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 5 } },
      },
    });
    // Older event_seq arrives later (even though its UUID sorts earlier!)
    s = applyDiagnosticsEvent(s, {
      id: "aaa-id",
      event_type: "stage_progress",
      stage: "search",
      event_seq: 2,
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 1 } },
      },
    });
    expect(s.diagnostics?.search?.executed_count).toBe(5);
    expect(s.lastSeq).toBe(5);
  });

  it("ignores duplicate event IDs", () => {
    let s = createInitialDiagnosticsEventState();
    const ev = {
      id: "ev-1",
      event_type: "stage_progress",
      stage: "search",
      event_seq: 1,
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 2 } },
      },
    };
    s = applyDiagnosticsEvent(s, ev);
    const s2 = applyDiagnosticsEvent(s, ev);
    expect(s2).toBe(s);
  });

  it("locks terminal diagnostics and rejects subsequent non-terminal events", () => {
    let s = createInitialDiagnosticsEventState();
    s = applyDiagnosticsEvent(s, {
      id: "ev-term",
      event_type: "task_cancelled",
      stage: "cancelled",
      event_seq: 10,
      payload_json: {
        execution_diagnostics: {
          schema_version: "1.0",
          terminal: { execution_status: "cancelled", stop_reason: "cancelled" },
        },
      },
    });
    expect(s.terminalLocked).toBe(true);
    s = applyDiagnosticsEvent(s, {
      id: "ev-late",
      event_type: "stage_progress",
      stage: "search",
      event_seq: 11,
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 99 } },
      },
    });
    expect(s.diagnostics?.search?.executed_count).toBeUndefined();
    expect(s.diagnostics?.terminal?.execution_status).toBe("cancelled");
  });

  it("merges partial search and source_collection updates in order", () => {
    let s = createInitialDiagnosticsEventState();
    s = applyDiagnosticsEvent(s, {
      id: "e1",
      event_type: "stage_progress",
      stage: "search",
      event_seq: 1,
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 3 } },
      },
    });
    s = applyDiagnosticsEvent(s, {
      id: "e2",
      event_type: "stage_progress",
      stage: "source_collection",
      event_seq: 2,
      payload_json: {
        execution_diagnostics: {
          schema_version: "1.0",
          source_collection: { active_sources_count: 2 },
        },
      },
    });
    expect(s.diagnostics?.search?.executed_count).toBe(3);
    expect(s.diagnostics?.source_collection?.active_sources_count).toBe(2);
  });

  it("falls back safely to created_at timestamp for legacy events without event_seq", () => {
    let s = createInitialDiagnosticsEventState();
    s = applyDiagnosticsEvent(s, {
      id: "ev-new",
      event_type: "stage_progress",
      stage: "search",
      created_at: "2026-12-23T12:05:00Z",
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 4 } },
      },
    });
    s = applyDiagnosticsEvent(s, {
      id: "ev-old",
      event_type: "stage_progress",
      stage: "search",
      created_at: "2026-12-23T12:01:00Z",
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 1 } },
      },
    });
    expect(s.diagnostics?.search?.executed_count).toBe(4);
  });

  it("ignores malformed ordering metadata without crashing", () => {
    let s = createInitialDiagnosticsEventState();
    s = applyDiagnosticsEvent(s, {
      id: "ev-bad-seq",
      event_type: "stage_progress",
      stage: "search",
      event_seq: Number.NaN,
      created_at: "not-a-timestamp",
      payload_json: {
        execution_diagnostics: { schema_version: "1.0", search: { executed_count: 1 } },
      },
    });
    expect(s.lastSeq).toBeNull();
    expect(s.diagnostics?.search?.executed_count).toBe(1);
  });
});
