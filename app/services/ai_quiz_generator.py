import os
import json
import logging
import re
from datetime import datetime
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

_GROQ_QUIZ_METADATA_RULE = (
    "NEVER ask about page numbers, chunk numbers, section IDs, filenames, PDF layout, "
    "or any document metadata. Questions must test understanding of the subject matter only."
)

_GROQ_QUIZ_LANGUAGE_RULE = (
    "Generate the questions strictly based on the provided context. "
    "The generated questions MUST BE IN THE EXACT SAME LANGUAGE as the context text "
    "(e.g., if the context is in Arabic, the questions and answers must be in Arabic)."
)

_PROMPT_LEAK_PATTERNS = [
    r"^generate\s+\d+",
    r"multiple[- ]choice",
    r"return only",
    r"json array",
    r"json object",
    r"correct_index",
    r"correct_option_index",
    r"you are an expert",
    r"you are a helpful",
    r"do not include markdown",
]


def _looks_like_prompt_leak(text: str, topic: str = "") -> bool:
    """Detect AI instructions or user prompts accidentally used as question text."""
    if not text or not isinstance(text, str):
        return True
    cleaned = text.strip()
    if len(cleaned) < 8:
        return True
    lower = cleaned.lower()
    if topic and topic.strip().lower() in lower and len(cleaned) <= len(topic.strip()) + 20:
        return True
    for pattern in _PROMPT_LEAK_PATTERNS:
        if re.search(pattern, lower):
            return True
    if lower.startswith("{") or lower.startswith("["):
        return True
    return False


def sanitize_quiz_questions(questions: List[Dict[str, Any]], topic: str = "") -> List[Dict[str, Any]]:
    """Normalize and filter AI/manual quiz questions for student-facing polls."""
    sanitized = []
    for raw in questions or []:
        if not isinstance(raw, dict):
            continue
        question_text = str(raw.get("question", "")).strip()
        options = raw.get("options") or raw.get("choices") or []
        if not isinstance(options, list):
            continue
        options = [str(opt).strip() for opt in options if str(opt).strip()]
        if len(options) < 2:
            continue
        if _looks_like_prompt_leak(question_text, topic):
            logger.warning("Filtered quiz question that looks like a prompt leak: %s", question_text[:120])
            continue
        correct_index = raw.get("correct_index", raw.get("correct_option_index", 0))
        try:
            correct_index = int(correct_index)
        except (TypeError, ValueError):
            correct_index = 0
        correct_index = max(0, min(correct_index, len(options) - 1))
        sanitized.append({
            "question": question_text[:300],
            "options": [opt[:100] for opt in options[:10]],
            "correct_index": correct_index,
        })
    return sanitized


def _get_groq_client():
    try:
        from groq import Groq
    except ImportError:
        logger.error("Groq client not installed.")
        return None

    from app.ml.pdf_qa import get_groq_api_key
    api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
    if not api_key:
        logger.error("Groq API key is missing.")
        return None
    return Groq(api_key=api_key)


def _parse_json_string_list(content: str) -> List[str]:
    """Parse Groq output as a JSON array of strings or {topics: [...]}."""
    data = json.loads(content)
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict):
        raw = data.get("topics") or data.get("items") or []
    else:
        return []
    topics = [str(t).strip() for t in raw if str(t).strip()]
    return topics[:5]


def extract_topics_from_text(context_text: str) -> List[str]:
    """
    First AI call: extract 3–5 main topics from document text.
    Returns a list of topic name strings.
    """
    client = _get_groq_client()
    if not client:
        return []

    source = (context_text or "").strip()[:12000]
    if not source:
        return []

    prompt = (
        "Analyze the following educational text and extract exactly 3 to 5 main SUBJECT-MATTER topics. "
        "Ignore page numbers, filenames, or document structure. "
        "Return ONLY a valid JSON array of strings representing these topics. "
        "Do not include markdown formatting or explanations.\n\n"
        f"TEXT:\n\"\"\"\n{source}\n\"\"\""
    )

    try:
        response = client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You output strictly valid JSON. "
                        'Return a JSON object: {"topics": ["topic1", "topic2", ...]} '
                        "with exactly 3 to 5 topic strings."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            model="llama-3.3-70b-versatile",
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        topics = _parse_json_string_list(content)
        return topics if len(topics) >= 1 else []
    except Exception as e:
        logger.error(f"Error extracting topics with Groq: {e}")
        return []


def generate_ai_quiz_from_cart(
    context_text: str,
    topic_counts: Dict[Any, int],
    topics: List[str],
) -> List[Dict[str, Any]]:
    """
    Second AI call: generate quiz with exact per-topic question counts.
    """
    client = _get_groq_client()
    if not client:
        return []

    source = (context_text or "").strip()[:12000]
    requirement_lines = []
    total_questions = 0
    for idx in sorted(topic_counts.keys(), key=lambda x: int(x)):
        count = int(topic_counts.get(idx, 0) or 0)
        if count <= 0:
            continue
        try:
            topic_name = topics[int(idx)]
        except (IndexError, TypeError, ValueError):
            continue
        requirement_lines.append(f"- {count} questions about '{topic_name}'")
        total_questions += count

    if total_questions < 1 or not requirement_lines:
        return []

    requirements = "\n".join(requirement_lines)
    prompt = f"""
Generate a quiz from the provided text. You MUST generate EXACTLY these questions:
{requirements}

SOURCE MATERIAL:
\"\"\"
{source}
\"\"\"

Return ONLY a valid JSON object with a single key "questions" containing an array.
Output in the required JSON format below.
Each array item must use exactly this shape:
{{
    "question": "Clear exam-style question ending with ?",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correct_index": 0
}}

Rules:
- You MUST generate exactly {total_questions} questions total — no more, no fewer.
- Follow the per-topic counts above precisely.
- Questions must be answerable from the SOURCE MATERIAL educational content only.
- {_GROQ_QUIZ_METADATA_RULE}
- {_GROQ_QUIZ_LANGUAGE_RULE}
- Question text must be ONLY the exam question. Never repeat instructions in question text.
- Never include phrases like "Generate", "Return ONLY", "JSON", or system instructions in question text.
- Provide exactly 4 options per question.
- correct_index must be 0, 1, 2, or 3.
"""

    try:
        response = client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You output strictly valid JSON for quiz questions. "
                        f"You must generate exactly {total_questions} questions. "
                        f"{_GROQ_QUIZ_LANGUAGE_RULE} "
                        "Never put instructions in question fields."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            model="llama-3.3-70b-versatile",
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        data = json.loads(content)
        questions = data.get("questions", [])
        if isinstance(questions, dict):
            questions = [questions]
        topic_label = "; ".join(requirement_lines)
        return sanitize_quiz_questions(questions, topic=topic_label)
    except Exception as e:
        logger.error(f"Error generating cart quiz with Groq: {e}")
        return []


def generate_ai_quiz(
    topic: str,
    num_questions: int,
    context_text: str | None = None,
    topic_focus: str | None = None,
) -> List[Dict[str, Any]]:
    """
    Generates MCQ questions using Groq API.
    Returns a list of dicts: [{"question": "...", "options": ["A", "B", "C", "D"], "correct_index": 0}]
    """
    try:
        from groq import Groq
    except ImportError:
        logger.error("Groq client not installed.")
        return []

    client = _get_groq_client()
    if not client:
        return []

    num_questions = max(1, min(int(num_questions or 5), 10))

    if context_text and context_text.strip():
        source = context_text.strip()[:12000]
        focus = (topic_focus or topic or "").strip()
        if focus:
            intro = (
                f"Generate exactly {num_questions} multiple-choice quiz questions from the "
                f"provided text, specifically focusing on the topic: {focus}"
            )
        else:
            intro = (
                f"Generate exactly {num_questions} multiple-choice quiz questions based ONLY "
                f"on the following source material"
            )
        prompt = f"""
{intro}

SOURCE MATERIAL:
\"\"\"
{source}
\"\"\"

Return ONLY a valid JSON object with a single key "questions" containing an array.
Each array item must use exactly this shape:
{{
    "question": "Clear exam-style question ending with ?",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correct_index": 0
}}

Rules:
- You MUST generate exactly {num_questions} questions — no more, no fewer.
- Questions must be answerable from the source material only.
- {_GROQ_QUIZ_LANGUAGE_RULE}
- Question text must be ONLY the exam question. Never repeat instructions in question text.
- Never include phrases like "Generate", "Return ONLY", "JSON", or system instructions in question text.
- Provide exactly 4 options per question.
- correct_index must be 0, 1, 2, or 3.
"""
    else:
        prompt = f"""
Generate exactly {num_questions} multiple-choice quiz questions about this academic topic: "{topic}"

Return ONLY a valid JSON object with a single key "questions" containing an array.
Each array item must use exactly this shape:
{{
    "question": "Clear exam-style question ending with ?",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correct_index": 0
}}

Rules:
- You MUST generate exactly {num_questions} questions — no more, no fewer.
- Question text must be ONLY the exam question. Never repeat the topic instruction or generation request.
- Never include phrases like "Generate", "Return ONLY", "JSON", or system instructions in question text.
- Provide exactly 4 options per question.
- correct_index must be 0, 1, 2, or 3.
"""

    try:
        response = client.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You output strictly valid JSON for quiz questions. "
                        f"You must generate exactly {num_questions} questions. "
                        f"{_GROQ_QUIZ_LANGUAGE_RULE} "
                        "Never put instructions in question fields."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            model="llama-3.3-70b-versatile",
            temperature=0.2,
            response_format={"type": "json_object"}
        )

        content = response.choices[0].message.content
        data = json.loads(content)
        questions = data.get("questions", [])
        if isinstance(questions, dict):
            questions = [questions]
        return sanitize_quiz_questions(questions, topic=topic)
    except Exception as e:
        logger.error(f"Error generating AI quiz with Groq: {e}")
        return []


def build_ai_quiz_title(topic: str | None = None) -> str:
    """Build a distinguishable default title for AI-generated quizzes."""
    stamp = datetime.now().strftime("%b %d, %H:%M")
    raw = (topic or "General").strip() or "General"
    if len(raw) > 20:
        raw = f"{raw[:17]}..."
    return f"AI Quiz: {raw} ({stamp})"
