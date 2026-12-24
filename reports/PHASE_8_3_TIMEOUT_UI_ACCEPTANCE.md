# Phase 8.3 — Deterministic Timeout UI Acceptance

- **Type:** Supplementary deterministic failure UI test (Playwright `page.route` interception — clearly separated from the live research acceptance).
- **Synthetic Task ID:** `00000000-0000-4000-8000-000000000803`
- **Mocked Terminal Contract:** `status="failed"`, `stop_reason="execution_timeout"`, `research_outcome="failed"`, `error_message="Research task exceeded execution timeout."`

## Observed Chrome Results

| Assertion | Initial Load (Header) | Initial Load (Diagnostics Tab) | After Reload (Diagnostics Tab) |
|---|---|---|---|
| Shows `failed` | **PASS** | **PASS** | **PASS** |
| Shows `execution_timeout` | `false` *(in Diagnostics tab)* | **PASS** | **PASS** |
| Shows timeout message | **PASS** | **PASS** | **PASS** |
| Does NOT show `search_failed` | **PASS** | **PASS** | **PASS** |
| Does NOT show `completed` | **PASS** | **PASS** | **PASS** |
| No `Open Report` button | **PASS** | **PASS** | **PASS** |

- **Console Errors:** `0` (`[]`)
- **Page Errors:** `0` (`[]`)
