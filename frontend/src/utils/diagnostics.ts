import type {
  ExecutionDiagnostics,
  ExecutionMetaDiagnostics,
  RateLimiterDiagnostics,
  RetryDiagnostics,
  SearchDiagnostics,
  SourceCollectionDiagnostics,
  TerminalDiagnostics,
} from "../types/api";

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

const KNOWN_ENVELOPE_KEYS = new Set([
  "schema_version",
  "search",
  "source_collection",
  "rate_limiter",
  "retry",
  "execution",
  "terminal",
]);

/**
 * Normalize an incoming diagnostics payload (versioned envelope OR legacy flat
 * search / source_collection SSE payload) into a namespaced ExecutionDiagnostics object.
 */
export function normalizeDiagnosticsPayload(
  raw: unknown,
  stageHint?: string
): ExecutionDiagnostics | null {
  if (!isPlainObject(raw) || Object.keys(raw).length === 0) {
    return null;
  }

  const hasEnvelopeSection =
    isPlainObject(raw.search) ||
    isPlainObject(raw.source_collection) ||
    isPlainObject(raw.rate_limiter) ||
    isPlainObject(raw.retry) ||
    isPlainObject(raw.execution) ||
    isPlainObject(raw.terminal);

  if (hasEnvelopeSection) {
    return raw as ExecutionDiagnostics;
  }

  // Backward compatibility for legacy flat Phase 7.0 / 7.0.1 SSE payloads
  if (stageHint === "search" || "executed_count" in raw || "configured_provider" in raw) {
    return {
      schema_version: "legacy",
      search: raw as unknown as SearchDiagnostics,
    };
  }
  if (
    stageHint === "source_collection" ||
    "raw_results_count" in raw ||
    "duplicate_sources_skipped" in raw
  ) {
    return {
      schema_version: "legacy",
      source_collection: raw as unknown as SourceCollectionDiagnostics,
    };
  }

  // Preserve unknown future fields without fabricating known sections
  return { ...raw } as ExecutionDiagnostics;
}

/**
 * Safely merge an incoming diagnostics snapshot/partial update into previous state.
 * - Never overwrites populated nested sections with missing/empty values.
 * - Preserves unknown future top-level fields.
 * - Protects against duplicate/stale overwrites when caller tracks event IDs.
 */
export function mergeDiagnostics(
  prev: ExecutionDiagnostics | null | undefined,
  rawIncoming: unknown,
  stageHint?: string
): ExecutionDiagnostics | null {
  const incoming = normalizeDiagnosticsPayload(rawIncoming, stageHint);
  if (!incoming) {
    return prev ?? null;
  }
  const base: ExecutionDiagnostics = prev ? { ...prev } : {};

  if (typeof incoming.schema_version === "string" && incoming.schema_version) {
    if (!base.schema_version || incoming.schema_version !== "legacy") {
      base.schema_version = incoming.schema_version;
    }
  }

  if (isPlainObject(incoming.search)) {
    base.search = { ...(base.search || {}), ...(incoming.search as SearchDiagnostics) };
  }
  if (isPlainObject(incoming.source_collection)) {
    base.source_collection = {
      ...(base.source_collection || {}),
      ...(incoming.source_collection as SourceCollectionDiagnostics),
    };
  }
  if (isPlainObject(incoming.rate_limiter)) {
    const incomingRl = incoming.rate_limiter as RateLimiterDiagnostics;
    base.rate_limiter = {
      ...(base.rate_limiter || {}),
      ...incomingRl,
      providers: {
        ...(base.rate_limiter?.providers || {}),
        ...(incomingRl.providers || {}),
      },
    };
  }
  if (isPlainObject(incoming.retry)) {
    base.retry = { ...(base.retry || {}), ...(incoming.retry as RetryDiagnostics) };
  }
  if (isPlainObject(incoming.execution)) {
    base.execution = {
      ...(base.execution || {}),
      ...(incoming.execution as ExecutionMetaDiagnostics),
    };
  }
  if (isPlainObject(incoming.terminal)) {
    base.terminal = {
      ...(base.terminal || {}),
      ...(incoming.terminal as TerminalDiagnostics),
    };
  }

  for (const [k, v] of Object.entries(incoming)) {
    if (!KNOWN_ENVELOPE_KEYS.has(k) && v !== undefined) {
      base[k] = v;
    }
  }

  return Object.keys(base).length > 0 ? base : null;
}

export interface DiagnosticsEventInput {
  id: string;
  event_type: string;
  stage?: string;
  created_at?: string;
  event_seq?: number | null;
  payload_json?: Record<string, unknown> | null;
}

export interface DiagnosticsEventState {
  diagnostics: ExecutionDiagnostics | null;
  lastSeq: number | null;
  lastTimestampMs: number | null;
  terminalLocked: boolean;
  seenIds: Set<string>;
}

const TERMINAL_EVENT_TYPES = new Set(["task_completed", "task_failed", "task_cancelled"]);

function extractValidSeq(event: DiagnosticsEventInput): number | null {
  const raw = event.event_seq ?? event.payload_json?.event_seq;
  if (typeof raw === "number" && Number.isFinite(raw) && raw >= 0) {
    return raw;
  }
  return null;
}

function extractTimestampMs(event: DiagnosticsEventInput): number | null {
  if (!event.created_at) return null;
  const parsed = Date.parse(event.created_at);
  return Number.isFinite(parsed) ? parsed : null;
}

export function createInitialDiagnosticsEventState(): DiagnosticsEventState {
  return {
    diagnostics: null,
    lastSeq: null,
    lastTimestampMs: null,
    terminalLocked: false,
    seenIds: new Set<string>(),
  };
}

/**
 * Authoritative event reducer with duplicate ignoring, monotonic `event_seq`
 * stale-event rejection, legacy timestamp fallback, and terminal locking.
 */
export function applyDiagnosticsEvent(
  state: DiagnosticsEventState,
  event: DiagnosticsEventInput
): DiagnosticsEventState {
  if (!event?.id || state.seenIds.has(event.id)) {
    return state;
  }

  const nextSeen = new Set(state.seenIds);
  nextSeen.add(event.id);
  const incomingSeq = extractValidSeq(event);
  const incomingTs = extractTimestampMs(event);
  const isTerminal = TERMINAL_EVENT_TYPES.has(event.event_type);

  // Reject any non-terminal event after a terminal snapshot has already been locked
  if (state.terminalLocked && !isTerminal) {
    return { ...state, seenIds: nextSeen };
  }

  // Authoritative monotonic per-task sequence check
  if (incomingSeq !== null && state.lastSeq !== null && incomingSeq < state.lastSeq) {
    return { ...state, seenIds: nextSeen };
  }

  // Safe legacy fallback when sequence metadata is absent (never lexicographic UUID)
  if (
    (incomingSeq === null || state.lastSeq === null) &&
    incomingTs !== null &&
    state.lastTimestampMs !== null &&
    incomingTs < state.lastTimestampMs
  ) {
    return { ...state, seenIds: nextSeen };
  }

  const merged = mergeDiagnostics(
    state.diagnostics,
    event.payload_json?.execution_diagnostics,
    event.stage
  );

  return {
    diagnostics: merged,
    lastSeq:
      incomingSeq !== null
        ? state.lastSeq === null
          ? incomingSeq
          : Math.max(state.lastSeq, incomingSeq)
        : state.lastSeq,
    lastTimestampMs:
      incomingTs !== null
        ? state.lastTimestampMs === null
          ? incomingTs
          : Math.max(state.lastTimestampMs, incomingTs)
        : state.lastTimestampMs,
    terminalLocked: state.terminalLocked || isTerminal,
    seenIds: nextSeen,
  };
}
