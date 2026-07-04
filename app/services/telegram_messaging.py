"""
Telegram messaging helpers — safe Markdown delivery and user-friendly errors.

Technical details are logged server-side; users see short, actionable messages.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Awaitable

from telegram import Message, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest

logger = logging.getLogger(__name__)

MAX_MESSAGE_LEN = 4000
_MD_PARSE_MARKERS = ("can't parse", "parse entities", "unsupported start tag", "character")


def _is_markdown_parse_error(exc: Exception) -> bool:
    if not isinstance(exc, BadRequest):
        return False
    msg = str(exc).lower()
    return any(marker in msg for marker in _MD_PARSE_MARKERS)


def user_friendly_error(
    exc: Exception | None = None,
    *,
    lang: str = "en",
    context: str = "generic",
) -> str:
    """Map exceptions to clean user messages; log technical detail."""
    if exc is not None:
        logger.error("User-facing error [%s]: %s", context, exc, exc_info=True)

    err_lower = str(exc).lower() if exc else ""

    if any(k in err_lower for k in ("quota", "429", "rate limit", "resource exhausted")):
        return (
            "❌ The assistant is busy right now. Please try again in a few minutes."
            if lang == "en"
            else "❌ المساعد مشغول حالياً. يرجى المحاولة بعد قليل."
        )

    if "api key" in err_lower or "groq_api" in err_lower or "google_api" in err_lower:
        return (
            "❌ The AI service is unavailable right now. Please try again later."
            if lang == "en"
            else "❌ خدمة الذكاء الاصطناعي غير متاحة حالياً. يرجى المحاولة لاحقاً."
        )

    if exc is not None and type(exc).__name__ == "CorruptedPdfTextError":
        user_message_en = getattr(exc, "user_message_en", None)
        user_message_ar = getattr(exc, "user_message_ar", None)
        if user_message_en and user_message_ar:
            return (
                f"❌ {user_message_en}"
                if lang == "en"
                else f"❌ {user_message_ar}"
            )

    if isinstance(exc, ValueError) and any(
        k in err_lower for k in ("extract", "readable text", "empty", "chunk")
    ):
        return (
            "❌ We couldn't read this document. Please upload a clear PDF."
            if lang == "en"
            else "❌ لم نتمكن من قراءة هذا الملف. يرجى رفع ملف PDF واضح."
        )

    if "transcribe" in err_lower or "voice" in err_lower:
        return (
            "❌ Couldn't understand the voice message. Please speak clearly or type your question."
            if lang == "en"
            else "❌ لم نتمكن من فهم الرسالة الصوتية. تحدث بوضوح أو اكتب سؤالك."
        )

    messages: dict[str, tuple[str, str]] = {
        "pdf_upload": (
            "❌ Couldn't prepare your document. Please try another PDF.",
            "❌ تعذر تجهيز الملف. يرجى تجربة ملف PDF آخر.",
        ),
        "pdf_question": (
            "❌ Something went wrong answering your question. Please try again.",
            "❌ حدث خطأ أثناء الإجابة. يرجى المحاولة مرة أخرى.",
        ),
        "voice": (
            "❌ Couldn't process your voice message. Please try again.",
            "❌ تعذر معالجة الرسالة الصوتية. يرجى المحاولة مرة أخرى.",
        ),
        "upload": (
            "❌ Upload failed. Please try again.",
            "❌ فشل الرفع. يرجى المحاولة مرة أخرى.",
        ),
        "quiz": (
            "❌ Couldn't generate the quiz. Please try again.",
            "❌ تعذر إنشاء الاختبار. يرجى المحاولة مرة أخرى.",
        ),
        "generic": (
            "❌ Something went wrong. Please try again.",
            "❌ حدث خطأ ما. يرجى المحاولة مرة أخرى.",
        ),
    }
    en, ar = messages.get(context, messages["generic"])
    return en if lang == "en" else ar


def api_detail_message(detail: str, *, lang: str = "en") -> str:
    """Show API detail only when it looks safe for end users."""
    detail = (detail or "").strip()
    unsafe = (
        not detail
        or len(detail) > 180
        or any(
            token in detail.lower()
            for token in ("traceback", "exception", "error:", "http", "stack", "file ")
        )
    )
    if unsafe:
        return user_friendly_error(lang=lang)
    return f"❌ {detail}"


async def safe_send_text(
    send_fn: Callable[..., Awaitable[Message]],
    text: str,
    *,
    fallback_plain: bool = True,
    **kwargs: Any,
) -> Message | None:
    """Send text with automatic plain-text fallback when Markdown parsing fails."""
    parse_mode = kwargs.get("parse_mode")
    try:
        return await send_fn(text, **kwargs)
    except BadRequest as exc:
        if fallback_plain and parse_mode and _is_markdown_parse_error(exc):
            logger.warning("Markdown parse failed, retrying as plain text: %s", exc)
            plain_kwargs = {k: v for k, v in kwargs.items() if k != "parse_mode"}
            return await send_fn(text, **plain_kwargs)
        raise


async def safe_reply(update: Update, text: str, **kwargs: Any) -> Message | None:
    if update.message is None:
        return None
    return await safe_send_text(update.message.reply_text, text, **kwargs)


async def safe_edit(message: Message, text: str, **kwargs: Any) -> Message | None:
    return await safe_send_text(message.edit_text, text, **kwargs)


def split_text_for_telegram(text: str, max_len: int = MAX_MESSAGE_LEN) -> list[str]:
    """Split text into chunks at word/newline boundaries so words are never cut."""
    if not text:
        return []
    if len(text) <= max_len:
        return [text]

    parts: list[str] = []
    start = 0
    text_len = len(text)

    while start < text_len:
        remaining = text_len - start
        if remaining <= max_len:
            parts.append(text[start:])
            break

        window = text[start : start + max_len]
        split_at = start + max_len

        last_nl = window.rfind("\n")
        if last_nl > 0:
            split_at = start + last_nl
        else:
            last_space = window.rfind(" ")
            if last_space > 0:
                split_at = start + last_space

        if split_at <= start:
            split_at = start + max_len

        part = text[start:split_at].rstrip()
        if part:
            parts.append(part)

        start = split_at
        while start < text_len and text[start] in " \n":
            start += 1

    return parts


async def send_long_message(update: Update, text: str, **kwargs: Any) -> None:
    """Split long replies and deliver each part with Markdown-safe fallback."""
    if update.message is None:
        return
    for part in split_text_for_telegram(text, MAX_MESSAGE_LEN):
        await safe_send_text(update.message.reply_text, part, **kwargs)


async def safe_push_notification(
    bot,
    telegram_id: int,
    text: str,
    parse_mode: str | None = None,
    **kwargs: Any,
) -> bool:
    """Send a Telegram push only when the student has notifications enabled."""
    from app.db.database import db_instance

    student = await asyncio.to_thread(
        db_instance.students.find_one,
        {
            "$or": [{"telegram_id": telegram_id}, {"telegram_chat_id": telegram_id}],
            "notifications_enabled": True,
        },
    )
    if not student:
        logger.debug(
            "Push skipped for telegram_id=%s (disabled or unknown student)",
            telegram_id,
        )
        return False

    try:
        send_kwargs: dict[str, Any] = {"chat_id": telegram_id, **kwargs}
        if parse_mode is not None:
            send_kwargs["parse_mode"] = parse_mode
        await safe_send_text(bot.send_message, text, **send_kwargs)
        return True
    except Exception as exc:
        logger.warning("Push notification failed for telegram_id=%s: %s", telegram_id, exc)
        return False
