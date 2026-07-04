"""
AI-assisted assignment grading via Groq API.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)

GROQ_MODEL = "llama-3.3-70b-versatile"


def _extract_json_block(text: str) -> dict:
    """Parse JSON from model output, tolerating markdown fences."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def _download_telegram_file_bytes(file_id: str) -> tuple[Optional[bytes], Optional[str]]:
    """Download a Telegram file by file_id using the bot token."""
    token = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN")
    if not token or not file_id:
        return None, None
    try:
        with httpx.Client(timeout=30.0) as client:
            meta = client.get(f"https://api.telegram.org/bot{token}/getFile", params={"file_id": file_id})
            if meta.status_code != 200:
                return None, None
            file_path = meta.json().get("result", {}).get("file_path")
            if not file_path:
                return None, None
            file_resp = client.get(f"https://api.telegram.org/file/bot{token}/{file_path}")
            if file_resp.status_code != 200:
                return None, None
            return file_resp.content, os.path.basename(file_path)
    except Exception as exc:
        logger.warning("Telegram file download failed: %s", exc)
        return None, None


def _extract_text_from_bytes(data: bytes, filename: str) -> str:
    """Best-effort text extraction for AI context."""
    name = (filename or "").lower()
    if name.endswith(".txt") or name.endswith(".md"):
        try:
            return data.decode("utf-8", errors="ignore")[:8000]
        except Exception:
            return ""
    if name.endswith(".pdf"):
        try:
            import pypdf
            from io import BytesIO
            reader = pypdf.PdfReader(BytesIO(data))
            parts = []
            for page in reader.pages[:10]:
                parts.append(page.extract_text() or "")
            return "\n".join(parts)[:8000]
        except Exception:
            return ""
    return ""


def ai_grade_submission(
    assignment: dict,
    submission: dict,
    target_grade: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Use Groq to suggest a grade (0–100) and written feedback.

    If target_grade is set, the model must justify that exact score.

    Returns dict with keys: suggested_grade, review, grading_mode.
    """
    from groq import Groq

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not configured")

    file_id = submission.get("file_id")
    file_name = submission.get("file_name", "submission")
    submission_excerpt = ""
    file_bytes, resolved_name = _download_telegram_file_bytes(file_id)
    if file_bytes:
        submission_excerpt = _extract_text_from_bytes(file_bytes, resolved_name or file_name)

    content_note = (
        f"Submission file text excerpt:\n{submission_excerpt}"
        if submission_excerpt
        else f"Submission file: {file_name} (content not extracted — evaluate using assignment rubric and metadata)."
    )

    prompt = (
        "You are an expert academic grader. Evaluate the student submission against the assignment.\n\n"
        f"Assignment Title: {assignment.get('title', '')}\n"
        f"Assignment Description / Rubric:\n{assignment.get('description', '')}\n"
        f"Due Date: {assignment.get('due_date', 'N/A')}\n"
        f"Student: {submission.get('student_name', 'Unknown')}\n"
        f"{content_note}\n\n"
        "Respond ONLY with valid JSON in this exact shape:\n"
        '{"suggested_grade": <number 0-100>, "review": "<detailed feedback>", "strengths": "<brief>", "improvements": "<brief>"}\n'
        "Be fair and align the numeric grade with your written review."
    )

    if target_grade is not None:
        mandated = max(0.0, min(100.0, float(target_grade)))
        prompt += (
            f"\n\nIMPORTANT: The professor has mandated a final score of EXACTLY {mandated}/100. "
            "You MUST assign this exact score. Generate your textual feedback and critique "
            "specifically to justify why the student deserves this exact score based on their submission."
        )

    client = Groq(api_key=api_key)
    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
    )
    raw = response.choices[0].message.content or ""
    parsed = _extract_json_block(raw)
    if target_grade is not None:
        grade = max(0.0, min(100.0, float(target_grade)))
    else:
        grade = float(parsed.get("suggested_grade", 0))
        grade = max(0.0, min(100.0, grade))
    review = parsed.get("review", raw)
    strengths = parsed.get("strengths", "")
    improvements = parsed.get("improvements", "")
    full_review = review
    if strengths:
        full_review += f"\n\n**Strengths:** {strengths}"
    if improvements:
        full_review += f"\n\n**Improvements:** {improvements}"

    return {
        "suggested_grade": round(grade, 1),
        "review": full_review,
        "grading_mode": "ai_assisted",
    }
