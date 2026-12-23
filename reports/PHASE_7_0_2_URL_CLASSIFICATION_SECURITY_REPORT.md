# Phase 7.0.2 — URL Classification & Security Report

## 1. Finding Remediated
- **`P7.1-AUD-04` — URL Classification Double Counting** (`backend/app/agents/nodes/source_collection.py`)
  - Malformed/empty/disallowed-scheme/credential-bearing URLs failing `canonicalize_url()` now increment **only** `invalid_candidates_count` (never `blocked_count`).
  - Syntactically valid URLs rejected by `validate_external_url()` (SSRF, loopback, private IPv4/IPv6, IPv4-mapped IPv6) increment **only** `blocked_count` (never `invalid_candidates_count`).

## 2. New Security Defect Discovered & Fixed During Phase 7.0.2
- `test_p702_canonicalize_rejects_control_chars` caught that `canonicalize_url("https://example.com/\nfoo")` did **not** raise `SecurityViolationError` because Python's `urllib.parse.urlparse()` silently strips ASCII control characters in URLs.
- **Fix:** Added explicit ASCII control-character rejection (`ord(ch) < 0x20 or ord(ch) == 0x7F`) in [security.py](file:///c:/AI/resercher-agent/backend/app/core/security.py).

## 3. Canonicalization & SSRF Edge Cases Tested
- Hostname casing, default port stripping, fragment stripping.
- Tracking parameter removal vs meaningful query parameters and repeated parameter preservation.
- IDN encoding (`xn--`).
- IPv6 literal bracket preservation.
- ASCII control character rejection.
- Invalid scheme (`file://`, `ftp://`, `javascript:`) and embedded credentials rejection.
- IPv4-mapped IPv6 loopback (`::ffff:127.0.0.1`) SSRF blocking.
