# Phase 8.3 — Report Quality and Evidence Verification

## 1. Execution Success vs. Research Quality

- **Workflow Execution Status:** `completed` (`stop_reason = max_searches_reached`, `53.9 s`)
- **Research Quality Outcome:** `partial`
- **Calibrated Confidence:** `insufficient` (`0.00`) — honestly downgraded rather than overstated, because `2/6` findings were contradicted and both fetched URLs share `1` registrable domain (`python.org`).

## 2. Persisted Sources (Verified Real HTTP 200)

| URL | Domain | Status | HTTP | Provider |
|---|---|---|---:|---|
| `https://docs.python.org/3/howto/free-threading-python.html` | `docs.python.org` | `fetched` | `200` | `duckduckgo` |
| `https://peps.python.org/pep-0703/` | `peps.python.org` | `fetched` | `200` | `duckduckgo` |

## 3. Findings & Evidence Attribution

- **Total Findings:** `6`
- **Verification Breakdown:** `supported = 2`, `partially_supported = 2`, `contradicted = 2`
- **Executive Summary Length:** `529` chars
- **Sample Verified Findings (`excerpt_verified: true` on all 3 sampled):**
  1. `partially_supported` — `https://peps.python.org/pep-0703/` — *"The purpose of Python 3.13 free-threaded mode (PEP 703) is to add a build configuration (--disable-gil) to CPython to let it run Python code..."*
  2. `supported` — `https://docs.python.org/3/howto/free-threading-python.html` — *"Starting with the 3.13 release, CPython has support for a build of Python called free threading where the global interpreter lock (GIL) is d..."*
  3. `contradicted` — `https://docs.python.org/3/howto/free-threading-python.html` — *"programs designed with threading in mind will run faster on multi-core hardware."*

## 4. Assessment

No fabricated citations were found. Contradictions are preserved and visibly affect confidence calibration. Insufficient evidence is explicitly surfaced instead of hidden behind a `completed` badge.
