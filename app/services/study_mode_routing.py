"""
Year-level Study Mode routing — maps academic levels to department Telegram bots.

External bot handles (official layout):
  - First Year:  FCI_ASSIUT_Bot
  - Second Year: SecondTerm_bot, assuitfcibot
  - Third Year:  Fcai3_bot
  - Fourth Year Term 1: FCI_4thYear_1stTerm_bot
  - Fourth Year Term 2: FCI_4thYear_2ndTerm_bot
"""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

# Callback prefixes (keep under Telegram's 64-byte limit)
CB_YEAR_PREFIX = "study_yr:"
CB_YEAR4_TERM = "study_yr4:"
CB_AI_TUTOR = "study_ai"
CB_BACK_YEARS = "study_back_years"


def telegram_bot_url(handle: str) -> str:
    username = (handle or "").strip().lstrip("@")
    return f"https://t.me/{username}"


YEAR_LEVELS: list[dict] = [
    {
        "id": "1",
        "label_en": "First Year",
        "label_ar": "المستوى الأول",
        "bots": [("FCI_ASSIUT_Bot", "FCI Assiut Bot")],
    },
    {
        "id": "2",
        "label_en": "Second Year",
        "label_ar": "المستوى الثاني",
        "bots": [
            ("SecondTerm_bot", "Second Term Bot"),
            ("assuitfcibot", "Assiut FCI Bot"),
        ],
    },
    {
        "id": "3",
        "label_en": "Third Year",
        "label_ar": "المستوى الثالث",
        "bots": [("Fcai3_bot", "FCAI Year 3")],
    },
    {
        "id": "4",
        "label_en": "Fourth Year",
        "label_ar": "المستوى الرابع",
        "submenu": True,
        "terms": [
            {
                "id": "t1",
                "label_en": "Term 1",
                "label_ar": "الترم الأول",
                "bot": "FCI_4thYear_1stTerm_bot",
            },
            {
                "id": "t2",
                "label_en": "Term 2",
                "label_ar": "الترم الثاني",
                "bot": "FCI_4thYear_2ndTerm_bot",
            },
        ],
    },
]


def study_mode_entry_message(lang: str = "en") -> str:
    if lang == "ar":
        return (
            "📖 *وضع الدراسة*\n\n"
            "اختر مستواك الدراسي للانتقال إلى بوت المادة الخاص بك، "
            "أو استخدم *مساعد الدراسة الذكي* للأسئلة على موادك المسجلة."
        )
    return (
        "📖 *Study Mode*\n\n"
        "Select your academic year to open your department study bot, "
        "or use *AI Study Assistant* to ask questions about your enrolled courses."
    )


def build_year_level_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    """Study Mode entry keyboard — 2×2 year grid, then AI tutor."""
    levels_by_id = {level["id"]: level for level in YEAR_LEVELS}
    y1 = levels_by_id["1"]
    y2 = levels_by_id["2"]
    y3 = levels_by_id["3"]
    y4 = levels_by_id["4"]

    def level_label(level: dict) -> str:
        return level["label_ar"] if lang == "ar" else level["label_en"]

    # Second level uses Assiut FCI Bot only (Second Term Bot removed from UI).
    y2_handle = next(
        (handle for handle, _ in y2["bots"] if handle == "assuitfcibot"),
        y2["bots"][-1][0],
    )

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                level_label(y1),
                url=telegram_bot_url(y1["bots"][0][0]),
            ),
            InlineKeyboardButton(
                level_label(y2),
                url=telegram_bot_url(y2_handle),
            ),
        ],
        [
            InlineKeyboardButton(
                level_label(y3),
                url=telegram_bot_url(y3["bots"][0][0]),
            ),
            InlineKeyboardButton(
                level_label(y4),
                callback_data=f"{CB_YEAR_PREFIX}{y4['id']}",
            ),
        ],
        [
            InlineKeyboardButton(
                "🤖 مساعد الدراسة الذكي" if lang == "ar" else "🤖 AI Study Assistant",
                callback_data=CB_AI_TUTOR,
            )
        ],
    ]

    return InlineKeyboardMarkup(rows)


def build_fourth_year_term_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    level = next(l for l in YEAR_LEVELS if l["id"] == "4")
    rows: list[list[InlineKeyboardButton]] = []

    for term in level["terms"]:
        label = term["label_ar"] if lang == "ar" else term["label_en"]
        rows.append([
            InlineKeyboardButton(label, url=telegram_bot_url(term["bot"]))
        ])

    back_label = "« رجوع للمستويات" if lang == "ar" else "« Back to levels"
    rows.append([InlineKeyboardButton(back_label, callback_data=CB_BACK_YEARS)])

    return InlineKeyboardMarkup(rows)


def fourth_year_prompt_message(lang: str = "en") -> str:
    if lang == "ar":
        return "📖 *المستوى الرابع*\n\nاختر الترم:"
    return "📖 *Fourth Year*\n\nSelect your term:"
