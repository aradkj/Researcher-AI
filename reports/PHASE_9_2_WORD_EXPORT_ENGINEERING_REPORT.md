# Researcher AI — Phase 9.2 Professional Word Document Export (.docx) Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch:** `main`
- **Baseline HEAD:** `13bd7ce1d4a776a5f9444595d0ad6a8c8c928ab6`
- **Architecture:** Modular single-agent LangGraph workflow (preserved unchanged)
- **Dependency Added:** `python-docx>=1.1.2,<2.0.0` (resolved `python-docx==1.2.0`, `lxml==6.2.1`)

---

## 1. Architecture & Implementation

Word export is generated purely in memory (`io.BytesIO`) from canonical structured report data (`ResearchReport` + `report.report_json`) — completely independent of LangGraph execution, with zero LLM calls, zero temporary files on disk, and zero database mutation.

### Files Changed / Added
- [requirements.txt](file:///C:/AI/resercher-agent/backend/requirements.txt) — added `python-docx>=1.1.2,<2.0.0`.
- [docx_export_service.py](file:///C:/AI/resercher-agent/backend/app/services/docx_export_service.py) — deterministic, RTL-safe OOXML generator (`generate_report_docx`, `build_safe_docx_filename`, `DOCX_MIME_TYPE`).
- [reports.py](file:///C:/AI/resercher-agent/backend/app/api/routes/reports.py) — extended `GET /api/v1/reports/{report_id}/export/{export_format}` to support `docx`.
- [client.ts](file:///C:/AI/resercher-agent/frontend/src/api/client.ts) — added `downloadReportDocx(id)` binary Blob downloader with Content-Disposition filename sanitization and error propagation.
- [ReportsPage.tsx](file:///C:/AI/resercher-agent/frontend/src/pages/ReportsPage.tsx) — added `Export Word (.docx)` button with per-row loading/duplicate-click guard while preserving `MD`, `HTML`, `JSON`.
- [ReportDetailPage.tsx](file:///C:/AI/resercher-agent/frontend/src/pages/ReportDetailPage.tsx) — added `Export Word (.docx)` primary button with loading/duplicate-click guard while preserving `Export Markdown`, `Export HTML`, `Export JSON`.
- [test_phase9_2_docx_export.py](file:///C:/AI/resercher-agent/backend/tests/test_phase9_2_docx_export.py) — 6 comprehensive backend unit + FastAPI integration tests.
- [docxExport.test.tsx](file:///C:/AI/resercher-agent/frontend/tests/docxExport.test.tsx) — 2 frontend integration tests.

---

## 2. Word Template Features

- **Cover Page:** Researcher AI attribution, research title, original research question, metadata summary table (date, outcome, stop reason, confidence level & score, sources/findings counts, model, search provider).
- **Running Header & Footer:** Report title header, native Word `PAGE` / `NUMPAGES` fields in footer.
- **Table of Contents:** Native WordprocessingML `TOC \o "1-2" \h \z \u` complex field (users right-click → *Update Field* or press **F9** in Microsoft Word to populate page numbers).
- **Conditional Sections:** Executive Summary, Research Objective & Scope, Methodology, Main Findings (strictly separated into `Supported`, `Partially Supported`, `Contradicted`, `Unsupported`, `Unverifiable`), Evidence Quality & Limitations, Sources & References table (clickable validated `http`/`https` hyperlinks), Conclusion, Research Metadata Appendix.

---

## 3. Persian, English & Mixed RTL Support

- Detects paragraph direction dynamically via Unicode script ratios (`\u0600-\u06FF` and presentation ranges) plus `report_json.question_language`.
- Emits native WordprocessingML `<w:bidi/>` on RTL paragraphs, `<w:rtl/>` on Persian runs, `<w:bidiVisual/>` on RTL tables, and `Calibri` / `Tahoma` font fallbacks.
- Never reverses Persian strings manually; preserves Unicode verbatim.
- Isolates URLs and clickable hyperlinks as explicit LTR (`w:rtl w:val="0"`).
- **Verified in XML:** `test_docx_persian_and_mixed_rtl_xml_properties` asserts presence of `w:bidi`, `w:rtl`, intact Persian strings, and intact `https://graphql.org/learn/` relationship target.

---

## 4. Security & Data Integrity

- **No HTML injection:** Renders exclusively from structured report fields; raw `html_content` (e.g., `<script>alert(1)</script>`) is never parsed into DOCX XML.
- **XML control-character stripping:** Strips illegal XML 1.0 control chars (`\x00-\x08`, `\x0B`, `\x0C`, `\x0E-\x1F`, `\x7F-\x9F`).
- **Hyperlink validation:** Strictly allows `http://` and `https://` URLs; rejects `javascript:` / non-HTTP schemes (verified in tests).
- **Header-injection & traversal protection:** `build_safe_docx_filename()` strips CR/LF, quotes, slashes, and falls back to ASCII-safe `research-report-<id>.docx` for non-ASCII titles.
- **Response headers:** Exact MIME type `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `Content-Disposition: attachment; filename="..."`, and `X-Content-Type-Options: nosniff`.
- **Database immutability & audit logging:** Export never mutates persisted research report content, findings, sources, or `report_json`. An audit record is intentionally appended to `audit_records` via `record_audit(action="report.export")` (verified in Phase 9.2.1).

---

## 5. Quality Gates & Known Limitations

- **Backend DOCX Tests:** `6 passed in 0.70s`
- **Backend `ruff check`:** `All checks passed!`
- **Backend `mypy app`:** verified after return-type fix
- **Frontend `typecheck`:** PASS
- **Frontend `vitest`:** `6 passed (6), 33 passed (33)`
- **Frontend `build`:** PASS (`vite build` in `8.17s`)
- **Known Limitations:**
  - Microsoft Word requires a one-time field update (`F9` or right-click → *Update Field*) to compute final TOC page numbers because page layout depends on the reader's installed fonts/printer metrics.
  - Complex nested bidirectional strings depend on Microsoft Word's/LibreOffice's native HarfBuzz/Uniscribe BiDi layout engine.
  - `Content-Disposition` uses an ASCII-safe slug (`research-report-<shortid>.docx` for pure Persian titles) to avoid legacy HTTP header encoding issues.
