"""Parse LLM quiz text and deliver as native Telegram quiz polls."""

from __future__ import annotations

import logging
import re
from typing import Any

from telegram import Poll, Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

_QUESTION_HEADER_RE = re.compile(
    r"^Q\s*(\d+)\s*[:\.)]\s*(.*)$",
    re.IGNORECASE,
)
_OPTION_LINE_RE = re.compile(
    r"^([A-Da-d])\s*[\)\.\]:]\s*(.+)$",
)
_CORRECT_LINE_RE = re.compile(
    r"(?:✅\s*)?(?:Correct|Answer|الإجابة|الاجابة|الصحيح(?:ة)?)\s*[:\-]?\s*([A-Da-d])",
    re.IGNORECASE,
)
_CITATION_FOOTER_RE = re.compile(r"^📄", re.UNICODE)


def _clean_quiz_line(line: str) -> str:
    return re.sub(r"\*\*", "", line).strip()


def _letter_to_index(letter: str | None) -> int:
    if not letter:
        return 0
    mapping = {"A": 0, "B": 1, "C": 2, "D": 3}
    return mapping.get(letter.upper(), 0)


def _finalize_question(question: str, options: list[str], correct_letter: str | None) -> dict[str, Any] | None:
    question = (question or "").strip()
    options = [opt.strip() for opt in options if opt and opt.strip()]
    if not question or len(options) < 2:
        return None
    correct_index = _letter_to_index(correct_letter)
    correct_index = max(0, min(correct_index, len(options) - 1))
    return {
        "question": question[:300],
        "options": [opt[:100] for opt in options[:10]],
        "correct_index": correct_index,
    }


def parse_llm_quiz_text(text: str) -> list[dict[str, Any]]:
    """
    Parse LLM quiz output formatted as:

    Q1: question
    A) option
    B) option
    C) option
    D) option
    ✅ Correct: B
    """
    if not text or not text.strip():
        return []

    questions: list[dict[str, Any]] = []
    current_question = ""
    current_options: list[str] = []
    current_correct: str | None = None

    def flush() -> None:
        nonlocal current_question, current_options, current_correct
        parsed = _finalize_question(current_question, current_options, current_correct)
        if parsed:
            questions.append(parsed)
        current_question = ""
        current_options = []
        current_correct = None

    for raw_line in text.splitlines():
        line = _clean_quiz_line(raw_line)
        if not line:
            continue
        if _CITATION_FOOTER_RE.match(line):
            if current_question and current_options:
                flush()
            break

        q_match = _QUESTION_HEADER_RE.match(line)
        if q_match:
            if current_question:
                flush()
            current_question = (q_match.group(2) or "").strip()
            continue

        correct_match = _CORRECT_LINE_RE.search(line)
        if correct_match and current_question:
            current_correct = correct_match.group(1)
            flush()
            continue

        opt_match = _OPTION_LINE_RE.match(line)
        if opt_match and current_question:
            current_options.append(opt_match.group(2).strip())
            continue

        if current_question and not current_options:
            current_question = f"{current_question} {line}".strip()

    if current_question and current_options:
        flush()

    return questions


async def send_quiz_polls_from_llm_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    *,
    lang: str = "en",
    max_questions: int = 5,
) -> int:
    """
    Parse LLM quiz text and send native Telegram quiz polls.

    Returns the number of polls sent (0 if parsing/delivery failed).
    """
    if update.effective_chat is None:
        return 0

    questions = parse_llm_quiz_text(text)
    if not questions:
        return 0

    from app.services.ai_quiz_generator import sanitize_quiz_questions

    sanitized = sanitize_quiz_questions(questions)
    if not sanitized:
        return 0

    chat_id = update.effective_chat.id
    sent = 0

    for question in sanitized[:max_questions]:
        try:
            await context.bot.send_poll(
                chat_id=chat_id,
                question=question["question"],
                options=question["options"],
                type=Poll.QUIZ,
                correct_option_id=question["correct_index"],
                is_anonymous=False,
            )
            sent += 1
        except Exception as exc:
            logger.error("Failed to send quiz poll: %s", exc, exc_info=True)

    if sent:
        intro = (
            f"📝 Here are {sent} quiz question(s) from your material. Good luck!"
            if lang == "en"
            else f"📝 إليك {sent} سؤال/أسئلة من محتوى الملف. بالتوفيق!"
        )
        await context.bot.send_message(chat_id=chat_id, text=intro)

    return sent
