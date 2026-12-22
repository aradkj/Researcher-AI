# Phase 7.0 — Query Lifecycle & Provider Reliability Report

## 1. Defects Discovered & Remediated
| ID | Component | Defect | Remediation |
|---|---|---|---|
| P7-01 | `DuckDuckGoSearchProvider.search()` | Compact retry silently returned `[]` on HTTP `{403, 429, 500, 502, 503, 504}`, masking transient failures as definitive empty results. | Raises `SearchTransientError` with exact `http_status` and parsed `retry_after_seconds`. |
| P7-02 | `DuckDuckGoSearchProvider.search()` | Timeout and HTTP error strings were not passed through `_sanitize_error_message()`. | Applied `_sanitize_error_message()` to outgoing error messages. |
| P7-03 | `TavilySearchProvider` & `BraveSearchProvider` | `resp.json()` `ValueError` was not caught into a typed search exception; exact `http_status` and `Retry-After` were not preserved on failures. | Caught `ValueError` and raised `SearchTransientError`; attached `http_status` and `retry_after_seconds` to `SearchTransientError`, and `http_status` to `SearchAuthError`. |
| P7-04 | `SearchAuthError` / `SearchTransientError` | Lacked structured transport metadata fields aligned with the Wave 5.0.3/6.0.x error taxonomy. | Added optional backward-compatible `http_status: int | None = None`, `retryable` (`False` for auth, `True` for transient), `service="search"`, and `retry_after_seconds: float | None = None` (transient only). |

## 2. `Retry-After` Parsing (`_parse_retry_after`)
- Accepts numeric seconds (e.g. `"0"` -> `0.0`, `"2.5"` -> `2.5`).
- Caps maximum parsed delay at `60.0` seconds (`"120"` -> `60.0`).
- Safely returns `None` for missing, empty, negative (`"-5"`), non-numeric, or HTTP-date strings (`"Wed, 21 Oct 2015 07:28:00 GMT"`).
- Covered by 7 parametrized pytest cases in `test_p7_parse_retry_after`.

## 3. Provider Capabilities Contract
- Added `ProviderCapabilities` dataclass and `SearchProvider.capabilities()` method.
- Overridden on `FallbackSearchProvider` to reflect composite capabilities.
- Verified in `test_p7_provider_capabilities_metadata`.

## 4. Fallback Semantics & Compatibility
- Preserved Wave 4.5.2 outcome precedence:
  - Primary empty + secondary transient failure -> raises `SearchTransientError`.
  - Any provider `SearchAuthError` -> immediate failure without invoking secondary provider; preserves `http_status` and sanitizes message.
- `FallbackSearchProvider.last_attempts` remains strictly `[{"provider": ..., "outcome": ...}]`.
- Added `FallbackSearchProvider.last_attempt_durations_ms: list[dict[str, Any]]` for per-attempt timing telemetry without breaking existing equality assertions.

## 5. Multilingual Query Handling
- Verified Persian `_simplify_query` preserves technical English tokens during fallback compaction (`test_p7_persian_simplify_preserves_technical_tokens`).
