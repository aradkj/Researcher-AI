"""Deterministic, RTL-safe Microsoft Word (.docx) export service for Researcher AI reports.

Generates valid Office Open XML documents purely in memory from canonical structured
report data (`ResearchReport` + `report_json`). Never invokes an LLM, never executes
untrusted HTML, never touches the filesystem, and never mutates stored reports.
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from docx import Document
from docx.document import Document as DocumentObject
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph

from app.core.security import sanitize_filename

DOCX_MIME_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# Strip illegal XML 1.0 control characters while preserving tab (\x09), LF (\x0A), CR (\x0D).
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F-\x9F]")
_PERSIAN_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_RE = re.compile(r"[A-Za-z]")

# Consistent palette
_COLOR_HEADING = RGBColor(0x1E, 0x29, 0x3B)  # Slate 800
_COLOR_BODY = RGBColor(0x33, 0x41, 0x55)  # Slate 700
_COLOR_MUTED = RGBColor(0x64, 0x74, 0x8B)  # Slate 500
_COLOR_ACCENT = RGBColor(0x1D, 0x4E, 0xD8)  # Blue 700
_HEX_HEADER_BG = "EFF6FF"
_HEX_BORDER = "CBD5E1"
_HEX_QUOTE_BG = "F8FAFC"

_CLASSIFICATION_ORDER: tuple[tuple[str, str, RGBColor], ...] = (
    ("supported", "Supported Claims", RGBColor(0x15, 0x80, 0x3D)),
    ("partially_supported", "Partially Supported Claims", RGBColor(0xA1, 0x62, 0x07)),
    ("contradicted", "Contradicted Claims", RGBColor(0xB9, 0x1C, 0x1C)),
    ("unsupported", "Unsupported Claims", RGBColor(0xC2, 0x41, 0x0C)),
    ("unverifiable", "Unverifiable Claims", RGBColor(0x47, 0x55, 0x69)),
)

_FONT_ASCII = "Calibri"
_FONT_COMPLEX = "Tahoma"  # Widely available Arabic/Persian fallback across Windows/Office


def _clean_text(value: Any) -> str:
    """Safely stringify and remove illegal XML 1.0 control characters."""
    if value is None:
        return ""
    return _XML_ILLEGAL_RE.sub("", str(value)).strip()


def _is_rtl_text(text: str) -> bool:
    """Return True when text contains more Persian/Arabic characters than Latin letters."""
    if not text:
        return False
    rtl_count = len(_PERSIAN_ARABIC_RE.findall(text))
    if rtl_count == 0:
        return False
    ltr_count = len(_LATIN_RE.findall(text))
    return rtl_count >= ltr_count


def _is_safe_http_url(url: str) -> bool:
    """Allow strictly http:// or https:// URLs as clickable Word hyperlinks."""
    cleaned = _clean_text(url)
    if not cleaned or len(cleaned) > 2048:
        return False
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _set_run_fonts(run: Any, *, size_pt: float | None = None, bold: bool | None = None, italic: bool | None = None, color: RGBColor | None = None, rtl: bool | None = None) -> None:
    run.font.name = _FONT_ASCII
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), _FONT_ASCII)
    rfonts.set(qn("w:hAnsi"), _FONT_ASCII)
    rfonts.set(qn("w:cs"), _FONT_COMPLEX)
    rfonts.set(qn("w:eastAsia"), _FONT_ASCII)
    if rtl is True:
        existing_rtl = rpr.find(qn("w:rtl"))
        if existing_rtl is None:
            rpr.append(OxmlElement("w:rtl"))
        else:
            existing_rtl.set(qn("w:val"), "1")
    elif rtl is False:
        existing_rtl = rpr.find(qn("w:rtl"))
        if existing_rtl is None:
            el = OxmlElement("w:rtl")
            el.set(qn("w:val"), "0")
            rpr.append(el)
        else:
            existing_rtl.set(qn("w:val"), "0")


def _apply_paragraph_direction(paragraph: Paragraph, *, rtl: bool, align_default: bool = True) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    existing_bidi = ppr.find(qn("w:bidi"))
    if rtl:
        if existing_bidi is None:
            bidi = OxmlElement("w:bidi")
            bidi.set(qn("w:val"), "1")
            ppr.append(bidi)
        else:
            existing_bidi.set(qn("w:val"), "1")
        if align_default:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    else:
        if existing_bidi is not None:
            existing_bidi.set(qn("w:val"), "0")
        if align_default:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def _set_table_borders(table: Any, border_hex: str = _HEX_BORDER) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), border_hex)
        borders.append(el)
    tbl_pr.append(borders)


def _set_table_rtl(table: Any, rtl: bool) -> None:
    if not rtl:
        return
    tbl_pr = table._tbl.tblPr
    if tbl_pr.find(qn("w:bidiVisual")) is None:
        tbl_pr.append(OxmlElement("w:bidiVisual"))


def _set_paragraph_shading_and_border(paragraph: Paragraph, *, fill_hex: str = _HEX_QUOTE_BG, rtl: bool = False) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    ppr.append(shd)
    pbdr = OxmlElement("w:pBdr")
    side = "right" if rtl else "left"
    bdr = OxmlElement(f"w:{side}")
    bdr.set(qn("w:val"), "single")
    bdr.set(qn("w:sz"), "12")
    bdr.set(qn("w:space"), "6")
    bdr.set(qn("w:color"), "2563EB")
    pbdr.append(bdr)
    ppr.append(pbdr)


def _add_xml_field(paragraph: Paragraph, instruction: str, placeholder_text: str = "") -> None:
    """Insert a native WordprocessingML complex field (e.g. PAGE, NUMPAGES, TOC)."""
    run_begin = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run_begin._r.append(fld_begin)

    run_instr = paragraph.add_run()
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = f" {instruction} "
    run_instr._r.append(instr_el)

    run_sep = paragraph.add_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run_sep._r.append(fld_sep)

    if placeholder_text:
        placeholder_run = paragraph.add_run(placeholder_text)
        _set_run_fonts(placeholder_run, size_pt=9.5, italic=True, color=_COLOR_MUTED, rtl=False)

    run_end = paragraph.add_run()
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run_end._r.append(fld_end)


def _add_hyperlink(paragraph: Paragraph, url: str, display_text: str | None = None) -> None:
    """Add a validated, clickable Word hyperlink (always isolated as LTR)."""
    safe_url = _clean_text(url)
    label = _clean_text(display_text or safe_url)
    if not _is_safe_http_url(safe_url):
        run = paragraph.add_run(label)
        _set_run_fonts(run, size_pt=9.5, color=_COLOR_MUTED, rtl=False)
        return

    rel_id = paragraph.part.relate_to(
        safe_url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), rel_id)

    new_run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rfonts = OxmlElement("w:rFonts")
    rfonts.set(qn("w:ascii"), _FONT_ASCII)
    rfonts.set(qn("w:hAnsi"), _FONT_ASCII)
    rfonts.set(qn("w:cs"), _FONT_COMPLEX)
    rpr.append(rfonts)

    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1D4ED8")
    rpr.append(color)

    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(underline)

    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "19")  # 9.5 pt
    rpr.append(sz)

    rtl_el = OxmlElement("w:rtl")
    rtl_el.set(qn("w:val"), "0")
    rpr.append(rtl_el)

    new_run.append(rpr)
    text_el = OxmlElement("w:t")
    text_el.set(qn("xml:space"), "preserve")
    text_el.text = label
    new_run.append(text_el)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def _add_styled_paragraph(
    doc: DocumentObject,
    text: str,
    *,
    doc_rtl: bool = False,
    size_pt: float = 10.5,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = _COLOR_BODY,
    space_after_pt: float = 5.0,
) -> Paragraph:
    cleaned = _clean_text(text)
    rtl = _is_rtl_text(cleaned) if cleaned else doc_rtl
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after_pt)
    p.paragraph_format.line_spacing = 1.2
    _apply_paragraph_direction(p, rtl=rtl)
    run = p.add_run(cleaned)
    _set_run_fonts(run, size_pt=size_pt, bold=bold, italic=italic, color=color, rtl=rtl)
    return p


def _add_section_heading(doc: DocumentObject, text: str, *, level: int = 1, doc_rtl: bool = False) -> Paragraph:
    p = doc.add_heading(level=level)
    p.paragraph_format.space_before = Pt(14 if level == 1 else 10)
    p.paragraph_format.space_after = Pt(6)
    _apply_paragraph_direction(p, rtl=doc_rtl)
    run = p.add_run(_clean_text(text))
    _set_run_fonts(
        run,
        size_pt=14.5 if level == 1 else 11.5,
        bold=True,
        color=_COLOR_HEADING if level == 1 else _COLOR_ACCENT,
        rtl=doc_rtl,
    )
    return p  # type: ignore[no-any-return]


def _add_kv_table(doc: DocumentObject, rows: list[tuple[str, str]], *, doc_rtl: bool = False) -> None:
    if not rows:
        return
    table = doc.add_table(rows=len(rows), cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(table)
    _set_table_rtl(table, doc_rtl)
    for idx, (k, v) in enumerate(rows):
        key_cell, val_cell = table.rows[idx].cells[0], table.rows[idx].cells[1]
        key_cell.width = Inches(2.1)
        val_cell.width = Inches(4.7)
        _set_cell_shading(key_cell, _HEX_HEADER_BG)

        kp = key_cell.paragraphs[0]
        kp.paragraph_format.space_after = Pt(2)
        _apply_paragraph_direction(kp, rtl=doc_rtl)
        kr = kp.add_run(_clean_text(k))
        _set_run_fonts(kr, size_pt=9.5, bold=True, color=_COLOR_HEADING, rtl=doc_rtl)

        vp = val_cell.paragraphs[0]
        vp.paragraph_format.space_after = Pt(2)
        val_clean = _clean_text(v)
        val_rtl = _is_rtl_text(val_clean)
        _apply_paragraph_direction(vp, rtl=val_rtl)
        vr = vp.add_run(val_clean)
        _set_run_fonts(vr, size_pt=9.5, color=_COLOR_BODY, rtl=val_rtl)


def _format_iso_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M UTC")
    raw = _clean_text(value)
    if not raw:
        return "Not specified"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return raw


def _normalize_classification(raw: Any) -> str:
    val = _clean_text(raw).lower().replace(" ", "_").replace("-", "_")
    if val in {"supported", "partially_supported", "contradicted", "unsupported", "unverifiable"}:
        return val
    if val == "partial":
        return "partially_supported"
    return "unverifiable"


def build_safe_docx_filename(title: str, report_id: str) -> str:
    """Return a safe, header-injection-free .docx filename for Content-Disposition."""
    raw_slug = _clean_text(title).lower().replace(" ", "-")
    # Keep ASCII-safe header filename; fallback to "research-report" for pure non-ASCII titles.
    ascii_slug = re.sub(r"[^a-z0-9\-_]+", "", raw_slug).strip("-_")
    slug = sanitize_filename(ascii_slug or "research-report", max_length=60)
    short_id = sanitize_filename(_clean_text(report_id)[:8] or "report", max_length=12)
    return f"{slug}-{short_id}.docx"


def generate_report_docx(report: Any) -> bytes:
    """Generate a deterministic, editable .docx document from a ResearchReport object or dict.

    Accepts either a SQLAlchemy `ResearchReport` model instance or a plain dictionary
    matching its fields (`id`, `task_id`, `title`, `question`, `executive_summary`,
    `methodology`, `report_json`, `confidence_level`, `confidence_score`, `sources_count`,
    `findings_count`, `generated_at`).
    """

    def _get(attr: str, default: Any = None) -> Any:
        if isinstance(report, dict):
            return report.get(attr, default)
        return getattr(report, attr, default)

    report_id = _clean_text(_get("id", ""))
    task_id = _clean_text(_get("task_id", ""))
    title = _clean_text(_get("title", "Research Report")) or "Research Report"
    question = _clean_text(_get("question", ""))
    exec_summary = _clean_text(_get("executive_summary", ""))
    methodology = _clean_text(_get("methodology", ""))
    confidence_level = _clean_text(_get("confidence_level", "insufficient")) or "insufficient"
    raw_score = _get("confidence_score", 0.0)
    confidence_score = float(raw_score) if isinstance(raw_score, (int, float)) else 0.0
    generated_at = _format_iso_date(_get("generated_at"))

    rj_raw = _get("report_json")
    rj: dict[str, Any] = dict(rj_raw) if isinstance(rj_raw, dict) else {}

    original_question = _clean_text(rj.get("original_question")) or question
    question_lang = _clean_text(rj.get("question_language", "unknown")).lower()
    doc_rtl = question_lang == "fa" or _is_rtl_text(title) or _is_rtl_text(original_question)

    objective = _clean_text(rj.get("objective", ""))
    subquestions = [_clean_text(s) for s in (rj.get("subquestions") or []) if _clean_text(s)]
    methodology_final = methodology or _clean_text(rj.get("methodology", ""))
    synthesis_notes = _clean_text(rj.get("synthesis_notes", ""))
    stop_reason = _clean_text(rj.get("stop_reason", ""))
    research_outcome = _clean_text(rj.get("research_outcome", ""))
    completion_summary = _clean_text(rj.get("completion_summary", ""))
    model_name = _clean_text(rj.get("model_name", ""))
    search_provider = _clean_text(rj.get("search_provider", ""))
    iterations = rj.get("iterations")

    findings_raw = list(rj.get("findings") or []) if isinstance(rj.get("findings"), list) else []
    sources_raw = list(rj.get("sources") or []) if isinstance(rj.get("sources"), list) else []
    contradictions = [_clean_text(c) for c in (rj.get("contradictions") or []) if _clean_text(c)]
    gaps = [_clean_text(g) for g in (rj.get("gaps") or []) if _clean_text(g)]
    limitations = [_clean_text(lim) for lim in (rj.get("limitations") or []) if _clean_text(lim)]
    extraction_failures = [_clean_text(e) for e in (rj.get("extraction_failures") or []) if _clean_text(e)]
    cb = rj.get("confidence_breakdown") if isinstance(rj.get("confidence_breakdown"), dict) else {}
    quote_metrics = rj.get("quote_metrics") if isinstance(rj.get("quote_metrics"), dict) else {}

    sources_count = int(_get("sources_count", len(sources_raw)) or len(sources_raw))
    findings_count = int(_get("findings_count", len(findings_raw)) or len(findings_raw))

    doc = Document()

    # Fixed deterministic core properties (no wall-clock drift on identical input).
    doc.core_properties.title = title
    doc.core_properties.author = "Researcher AI"
    doc.core_properties.subject = original_question[:250] if original_question else "Research Report"
    doc.core_properties.comments = "Generated from canonical structured report data by Researcher AI."

    # Base Normal style
    normal_style = doc.styles["Normal"]
    normal_style.font.name = _FONT_ASCII
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = _COLOR_BODY

    # Margins + Running Header / Footer
    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.85)
    section.right_margin = Inches(0.85)
    section.different_first_page_header_footer = True

    header_p = section.header.paragraphs[0]
    header_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if doc_rtl else WD_ALIGN_PARAGRAPH.LEFT
    hr = header_p.add_run(f"Researcher AI  |  {title[:80]}")
    _set_run_fonts(hr, size_pt=8.5, color=_COLOR_MUTED, rtl=False)

    footer_p = section.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr1 = footer_p.add_run("Page ")
    _set_run_fonts(fr1, size_pt=8.5, color=_COLOR_MUTED, rtl=False)
    _add_xml_field(footer_p, "PAGE", "1")
    fr2 = footer_p.add_run(" of ")
    _set_run_fonts(fr2, size_pt=8.5, color=_COLOR_MUTED, rtl=False)
    _add_xml_field(footer_p, "NUMPAGES", "1")

    # ---------------- COVER PAGE ----------------
    attr_p = doc.add_paragraph()
    attr_p.paragraph_format.space_before = Pt(36)
    attr_p.paragraph_format.space_after = Pt(10)
    _apply_paragraph_direction(attr_p, rtl=False)
    ar = attr_p.add_run("RESEARCHER AI  •  STRUCTURED RESEARCH REPORT")
    _set_run_fonts(ar, size_pt=9.5, bold=True, color=_COLOR_ACCENT, rtl=False)

    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_after = Pt(14)
    _apply_paragraph_direction(title_p, rtl=_is_rtl_text(title) or doc_rtl)
    tr = title_p.add_run(title)
    _set_run_fonts(tr, size_pt=24.0, bold=True, color=_COLOR_HEADING, rtl=_is_rtl_text(title) or doc_rtl)

    if original_question:
        q_p = doc.add_paragraph()
        q_p.paragraph_format.space_after = Pt(24)
        q_rtl = _is_rtl_text(original_question)
        _apply_paragraph_direction(q_p, rtl=q_rtl)
        qr_label = q_p.add_run("سوال پژوهش: " if q_rtl else "Research Question: ")
        _set_run_fonts(qr_label, size_pt=11.5, bold=True, color=_COLOR_ACCENT, rtl=q_rtl)
        qr_val = q_p.add_run(original_question)
        _set_run_fonts(qr_val, size_pt=11.5, italic=False, color=_COLOR_BODY, rtl=q_rtl)

    cover_rows: list[tuple[str, str]] = [
        ("Generated Date", generated_at),
        ("Research Outcome", research_outcome or "Not specified"),
        ("Stop Reason", stop_reason or "Not specified"),
        ("Confidence", f"{confidence_level.upper()} ({confidence_score:.2f})"),
        ("Sources / Findings", f"{sources_count} / {findings_count}"),
    ]
    if model_name:
        cover_rows.append(("Model", model_name))
    if search_provider:
        cover_rows.append(("Search Provider", search_provider))
    cover_rows.append(("Attribution", "Generated by Researcher AI (local-first single-agent workflow)"))
    _add_kv_table(doc, cover_rows, doc_rtl=False)

    doc.add_page_break()

    # ---------------- TABLE OF CONTENTS FIELD ----------------
    _add_section_heading(doc, "Table of Contents", level=1, doc_rtl=False)
    toc_p = doc.add_paragraph()
    toc_p.paragraph_format.space_after = Pt(12)
    _add_xml_field(
        toc_p,
        'TOC \\o "1-2" \\h \\z \\u',
        "Right-click here and choose 'Update Field' (or press F9) in Microsoft Word to populate the table of contents.",
    )

    section_num = 1

    # ---------------- 1. EXECUTIVE SUMMARY ----------------
    if exec_summary:
        _add_section_heading(doc, f"{section_num}. Executive Summary", level=1, doc_rtl=doc_rtl)
        _add_styled_paragraph(doc, exec_summary, doc_rtl=doc_rtl)
        section_num += 1

    # ---------------- 2. OBJECTIVE & SCOPE ----------------
    if objective or subquestions:
        _add_section_heading(doc, f"{section_num}. Research Objective and Scope", level=1, doc_rtl=doc_rtl)
        if objective:
            _add_styled_paragraph(doc, objective, doc_rtl=doc_rtl)
        if subquestions:
            _add_section_heading(doc, "Subquestions", level=2, doc_rtl=doc_rtl)
            for sq in subquestions:
                bp = doc.add_paragraph(style="List Bullet")
                bp_rtl = _is_rtl_text(sq)
                _apply_paragraph_direction(bp, rtl=bp_rtl)
                br = bp.add_run(sq)
                _set_run_fonts(br, size_pt=10.0, color=_COLOR_BODY, rtl=bp_rtl)
        section_num += 1

    # ---------------- 3. METHODOLOGY ----------------
    if methodology_final:
        _add_section_heading(doc, f"{section_num}. Methodology and Research Approach", level=1, doc_rtl=doc_rtl)
        _add_styled_paragraph(doc, methodology_final, doc_rtl=doc_rtl)
        section_num += 1

    # ---------------- 4. MAIN FINDINGS (DISTINCT CLASSIFICATIONS) ----------------
    if findings_raw:
        _add_section_heading(doc, f"{section_num}. Main Findings", level=1, doc_rtl=doc_rtl)
        grouped: dict[str, list[dict[str, Any]]] = {k: [] for k, _, _ in _CLASSIFICATION_ORDER}
        for item in findings_raw:
            if not isinstance(item, dict):
                continue
            cls = _normalize_classification(item.get("verification_status"))
            grouped[cls].append(item)

        for key, label, color in _CLASSIFICATION_ORDER:
            group_items = grouped[key]
            if not group_items:
                continue
            _add_section_heading(doc, f"{label} ({len(group_items)})", level=2, doc_rtl=False)
            for idx, f in enumerate(group_items, start=1):
                claim = _clean_text(f.get("claim") or f.get("statement") or f.get("title"))
                if not claim:
                    continue
                claim_rtl = _is_rtl_text(claim)
                cp = doc.add_paragraph()
                cp.paragraph_format.space_before = Pt(6)
                cp.paragraph_format.space_after = Pt(2)
                _apply_paragraph_direction(cp, rtl=claim_rtl)
                badge = cp.add_run(f"[{label.replace(' Claims', '').upper()} #{idx}] ")
                _set_run_fonts(badge, size_pt=9.5, bold=True, color=color, rtl=False)
                cr = cp.add_run(claim)
                _set_run_fonts(cr, size_pt=10.5, bold=True, color=_COLOR_HEADING, rtl=claim_rtl)

                rationale = _clean_text(f.get("verification_rationale") or f.get("explanation"))
                if rationale:
                    _add_styled_paragraph(doc, rationale, doc_rtl=claim_rtl, size_pt=9.5, color=_COLOR_MUTED, space_after_pt=2)

                excerpt = _clean_text(f.get("evidence_excerpt") or f.get("exact_excerpt"))
                if excerpt:
                    ep = doc.add_paragraph()
                    ep.paragraph_format.left_indent = Inches(0.25)
                    ep.paragraph_format.right_indent = Inches(0.25)
                    ep.paragraph_format.space_after = Pt(3)
                    ex_rtl = _is_rtl_text(excerpt)
                    _apply_paragraph_direction(ep, rtl=ex_rtl)
                    _set_paragraph_shading_and_border(ep, rtl=ex_rtl)
                    er = ep.add_run(excerpt)
                    _set_run_fonts(er, size_pt=9.5, italic=True, color=_COLOR_BODY, rtl=ex_rtl)

                meta_p = doc.add_paragraph()
                meta_p.paragraph_format.space_after = Pt(4)
                _apply_paragraph_direction(meta_p, rtl=False)
                f_conf = f.get("confidence")
                conf_str = f"{float(f_conf):.2f}" if isinstance(f_conf, (int, float)) else "n/a"
                mr = meta_p.add_run(f"Confidence: {conf_str}")
                _set_run_fonts(mr, size_pt=9.0, color=_COLOR_MUTED, rtl=False)
                src_url = _clean_text(f.get("source_url"))
                src_title = _clean_text(f.get("source_title"))
                if src_url:
                    sep = meta_p.add_run("  |  Source: ")
                    _set_run_fonts(sep, size_pt=9.0, color=_COLOR_MUTED, rtl=False)
                    _add_hyperlink(meta_p, src_url, src_title or src_url)
        section_num += 1

    # ---------------- 5. EVIDENCE QUALITY & LIMITATIONS ----------------
    if cb or contradictions or gaps or limitations or extraction_failures:
        _add_section_heading(doc, f"{section_num}. Evidence Quality and Limitations", level=1, doc_rtl=doc_rtl)
        if cb:
            cb_rows: list[tuple[str, str]] = [
                ("Calibrated Confidence", f"{confidence_level.upper()} ({confidence_score:.2f})"),
                ("Supported Claims", str(cb.get("supported_claims", 0))),
                ("Partially Supported Claims", str(cb.get("partial_claims", 0))),
                ("Contradicted Claims", str(cb.get("contradicted_claims", 0))),
                ("Unsupported Claims", str(cb.get("unsupported_claims", 0))),
                ("Unverifiable Claims", str(cb.get("unverifiable_claims", 0))),
                ("Independent Domains", str(cb.get("independent_domains", 0))),
            ]
            if cb.get("explanation"):
                cb_rows.append(("Calibration Explanation", _clean_text(cb["explanation"])))
            _add_kv_table(doc, cb_rows, doc_rtl=False)

        for sub_title, items in (
            ("Contradictions", contradictions),
            ("Research Gaps", gaps),
            ("Limitations", limitations),
            ("Extraction Failures", extraction_failures),
        ):
            if not items:
                continue
            _add_section_heading(doc, sub_title, level=2, doc_rtl=False)
            for item_text in items:
                bp = doc.add_paragraph(style="List Bullet")
                bp_rtl = _is_rtl_text(item_text)
                _apply_paragraph_direction(bp, rtl=bp_rtl)
                br = bp.add_run(item_text)
                _set_run_fonts(br, size_pt=9.5, color=_COLOR_BODY, rtl=bp_rtl)
        section_num += 1

    # ---------------- 6. SOURCES & REFERENCES ----------------
    if sources_raw:
        _add_section_heading(doc, f"{section_num}. Sources and References", level=1, doc_rtl=False)
        table = doc.add_table(rows=len(sources_raw) + 1, cols=4)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_borders(table)
        headers = ("#", "Title / Source", "Domain / Date", "Status")
        for c_idx, h_text in enumerate(headers):
            cell = table.rows[0].cells[c_idx]
            _set_cell_shading(cell, _HEX_HEADER_BG)
            hp = cell.paragraphs[0]
            hr = hp.add_run(h_text)
            _set_run_fonts(hr, size_pt=9.0, bold=True, color=_COLOR_HEADING, rtl=False)

        for r_idx, src in enumerate(sources_raw, start=1):
            if not isinstance(src, dict):
                continue
            cells = table.rows[r_idx].cells
            np = cells[0].paragraphs[0]
            nr = np.add_run(str(r_idx))
            _set_run_fonts(nr, size_pt=9.0, color=_COLOR_MUTED, rtl=False)

            tp = cells[1].paragraphs[0]
            s_title = _clean_text(src.get("title") or src.get("url") or f"Source {r_idx}")
            s_url = _clean_text(src.get("final_url") or src.get("url") or "")
            if s_url:
                _add_hyperlink(tp, s_url, s_title)
            else:
                tr_run = tp.add_run(s_title)
                _set_run_fonts(tr_run, size_pt=9.0, color=_COLOR_BODY, rtl=_is_rtl_text(s_title))

            dp = cells[2].paragraphs[0]
            dom = _clean_text(src.get("domain") or "")
            pub = _clean_text(src.get("published_date") or "")
            dom_text = " | ".join(x for x in (dom, pub) if x) or "—"
            dr = dp.add_run(dom_text)
            _set_run_fonts(dr, size_pt=8.5, color=_COLOR_MUTED, rtl=False)

            sp = cells[3].paragraphs[0]
            st_val = _clean_text(src.get("status") or src.get("extraction_status") or "—")
            sr = sp.add_run(st_val)
            _set_run_fonts(sr, size_pt=8.5, color=_COLOR_MUTED, rtl=False)
        section_num += 1

    # ---------------- 7. CONCLUSION ----------------
    if synthesis_notes or completion_summary:
        _add_section_heading(doc, f"{section_num}. Conclusion", level=1, doc_rtl=doc_rtl)
        if synthesis_notes:
            for block in synthesis_notes.split("\n\n"):
                if block.strip():
                    _add_styled_paragraph(doc, block.strip(), doc_rtl=doc_rtl)
        if completion_summary and completion_summary != synthesis_notes:
            _add_styled_paragraph(
                doc,
                f"Outcome Summary: {completion_summary}",
                doc_rtl=_is_rtl_text(completion_summary),
                size_pt=9.5,
                italic=True,
                color=_COLOR_MUTED,
            )
        section_num += 1

    # ---------------- 8. METADATA APPENDIX ----------------
    _add_section_heading(doc, f"{section_num}. Research Metadata Appendix", level=1, doc_rtl=False)
    app_rows: list[tuple[str, str]] = [
        ("Report ID", report_id or "Not specified"),
        ("Task ID", task_id or "Not specified"),
        ("Question Language", question_lang or "unknown"),
        ("Generated At", generated_at),
        ("Stop Reason", stop_reason or "Not specified"),
        ("Research Outcome", research_outcome or "Not specified"),
        ("Model Name", model_name or "Not specified"),
        ("Search Provider", search_provider or "Not specified"),
        ("Iterations", str(iterations) if iterations is not None else "Not specified"),
        ("Sources Count", str(sources_count)),
        ("Findings Count", str(findings_count)),
    ]
    if quote_metrics:
        app_rows.append(
            (
                "Quote Verification",
                (
                    f"exact={quote_metrics.get('verbatim_exact_quotes_count', 0)}, "
                    f"normalized={quote_metrics.get('normalized_quotes_count', 0)}, "
                    f"approximate={quote_metrics.get('approximate_quotes_count', 0)}, "
                    f"rejected={quote_metrics.get('rejected_quotes_count', 0)}"
                ),
            )
        )
    _add_kv_table(doc, app_rows, doc_rtl=False)

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
