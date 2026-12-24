"""Excel scorecard export helper for B2B live interview sessions."""
import io
from datetime import datetime, timezone
from typing import Dict, List, Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_HEADERS = [
    "#", "Candidate Name", "Candidate Email", "Job Title", "Mode", "Difficulty",
    "Status", "Overall AI Score", "Confidence (10)", "Clarity (10)",
    "Relevance (10)", "Proctoring Warnings", "Cheating Risk Score",
    "Integrity Status", "Key Strengths", "Critical Gaps / Weaknesses",
    "Assessment Summary", "Link Expiry Status", "Completed Date",
]

_CENTER_COLS = {1, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 18, 19}
_GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
_RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")


def _format_row(idx: int, s: Dict) -> tuple:
    score_val = s.get("overall_score")
    warnings = s.get("warning_count", 0)
    cheat_score = s.get("cheating_score", 0.0)
    aborted = s.get("session_aborted", False)
    is_expired = s.get("is_expired", False)
    raw_status = s.get("status", "Pending")

    if aborted:
        status_str, integrity_status, score_display, link_status = (
            "Aborted", "ABORTED (Violations)", "Disqualified (Aborted)", "Terminated"
        )
        default_summary = f"Session auto-terminated due to {warnings} severe proctoring violations ({round(cheat_score * 100, 1)}% risk)"
    elif raw_status == "completed":
        status_str = "Completed"
        integrity_status = "Clean (0 Flags)" if warnings == 0 else f"Flagged ({warnings} warnings)"
        score_display = f"{score_val}/10" if score_val is not None else "Evaluated"
        link_status = "Completed"
        default_summary = "Assessment completed successfully"
    elif is_expired:
        status_str = "Expired"
        integrity_status = "Clean (0 Flags)" if warnings == 0 else f"Flagged ({warnings} warnings)"
        score_display, link_status = "N/A (Expired)", "Expired"
        default_summary = "Invitation expired before candidate completion"
    else:
        status_str = "Pending"
        integrity_status = "Clean (0 Flags)" if warnings == 0 else f"Flagged ({warnings} warnings)"
        score_display, link_status = "Pending", "Active"
        default_summary = "Awaiting candidate submission"

    summary = s.get("improvement_summary") or s.get("summary") or default_summary
    strengths = ", ".join(s.get("strength_areas") or s.get("strengths") or []) or "None noted"
    weaknesses = ", ".join(s.get("weakness_areas") or s.get("weaknesses") or []) or "None noted"
    completed_at = s.get("completed_at", "")[:19].replace("T", " ") if s.get("completed_at") else "-"

    return (
        idx,
        s.get("candidate_name") or "Anonymous",
        s.get("candidate_email") or "N/A",
        s.get("job_title") or "N/A",
        s.get("interview_type", "mixed").capitalize(),
        s.get("difficulty", "medium").capitalize(),
        status_str,
        score_display,
        s.get("avg_confidence") if s.get("avg_confidence") is not None else "-",
        s.get("avg_clarity") if s.get("avg_clarity") is not None else "-",
        s.get("avg_relevance") if s.get("avg_relevance") is not None else "-",
        warnings,
        f"{round(cheat_score * 100, 1)}%",
        integrity_status,
        strengths,
        weaknesses,
        summary,
        link_status,
        completed_at,
    )


def build_sessions_excel(sessions: List[Dict], job_id: Optional[str] = None) -> bytes:
    """Generate a formatted .xlsx workbook containing assessment scorecards & proctoring logs."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Assessment Evaluations"

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=15, bold=True, color="1E3A8A")
    sub_font = Font(name="Calibri", size=10, italic=True, color="64748B")
    regular_font = Font(name="Calibri", size=10)
    center_align = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")
    side = Side(style="thin", color="E2E8F0")
    thin_border = Border(left=side, right=side, top=side, bottom=side)

    total = len(sessions)
    completed = sum(1 for s in sessions if s.get("status") == "completed")
    aborted = sum(1 for s in sessions if s.get("session_aborted", False))
    expired = sum(1 for s in sessions if s.get("is_expired", False) and s.get("status") != "completed")
    pending = max(0, total - completed - aborted - expired)

    job_label = f" — {sessions[0]['job_title']}" if job_id and sessions and sessions[0].get("job_title") else ""
    ws.merge_cells("A1:S1")
    ws["A1"] = f"CareerShala AI{job_label} — Live Assessment Evaluations & Proctoring Report"
    ws["A1"].font = title_font
    ws["A1"].alignment = left_align

    ws.merge_cells("A2:S2")
    ws["A2"] = (
        f"Generated on {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | "
        f"Total Sessions: {total} | Completed: {completed} | Aborted: {aborted} | Expired: {expired} | Pending: {pending}"
    )
    ws["A2"].font = sub_font
    ws["A2"].alignment = left_align
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 18
    ws.row_dimensions[4].height = 26

    for col_idx, h in enumerate(_HEADERS, 1):
        cell = ws.cell(row=4, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border

    for idx, s in enumerate(sessions, 1):
        row_num = 4 + idx
        ws.row_dimensions[row_num].height = 20
        for c_idx, val in enumerate(_format_row(idx, s), 1):
            cell = ws.cell(row=row_num, column=c_idx, value=val)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = center_align if c_idx in _CENTER_COLS else left_align
            if c_idx == 7:
                if val == "Completed":
                    cell.fill = _GREEN_FILL
                elif val in ("Expired", "Aborted"):
                    cell.fill = _RED_FILL
            elif c_idx == 14:
                if "Clean" in str(val):
                    cell.fill = _GREEN_FILL
                elif "Flagged" in str(val) or "ABORTED" in str(val):
                    cell.fill = _RED_FILL

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col if c.row > 3), default=0)
        ws.column_dimensions[get_column_letter(col[0].column)].width = max(max_len + 4, 12)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output.getvalue()
