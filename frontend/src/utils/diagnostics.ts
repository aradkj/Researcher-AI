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
