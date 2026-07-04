import os
import re
import shutil
import logging
import threading
import asyncio
import gc
from collections import Counter
from typing import List, Dict, Callable

try:
    from pypdf import PdfReader
except ImportError:
    try:
        from PyPDF2 import PdfReader
    except ImportError:
        PdfReader = None

from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS

try:
    from langchain_community.embeddings import HuggingFaceEmbeddings
except ImportError:
    try:
        from langchain_huggingface import HuggingFaceEmbeddings
    except ImportError:
        HuggingFaceEmbeddings = None

try:
    from groq import Groq
except ImportError:
    Groq = None

from langchain_core.documents import Document
from langchain_classic.chains import create_history_aware_retriever, create_retrieval_chain
from langchain_classic.chains.combine_documents import create_stuff_documents_chain
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_community.chat_message_histories import ChatMessageHistory

from app.core.config import settings

# Global configuration and logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# In-memory session history mapping: student_id -> ChatMessageHistory
SESSION_HISTORY: Dict[int, ChatMessageHistory] = {}
# Per-course FAISS lock dictionary for thread safety
FAISS_LOCKS: Dict[str, asyncio.Lock] = {}

def get_session_history(session_id: str) -> ChatMessageHistory:
    student_id = int(session_id)
    if student_id not in SESSION_HISTORY:
        SESSION_HISTORY[student_id] = ChatMessageHistory()
    return SESSION_HISTORY[student_id]

def get_vector_store_path(student_id: int) -> str:
    """Returns the path to the vector store index for the given student_id."""
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base_dir, "temp_data", "vector_stores", str(student_id))

def get_groq_api_key() -> str:
    """Retrieves Groq API key from environment variables."""
    return os.getenv("GROQ_API_KEY") or ""

def get_embeddings_model():
    """Initializes and returns the local HuggingFace Embeddings model."""
    if HuggingFaceEmbeddings is None:
        raise ImportError("HuggingFaceEmbeddings is not available. Please install 'sentence-transformers'.")
    
    logger.info("Initializing local HuggingFace Embeddings (all-MiniLM-L6-v2)...")
    return HuggingFaceEmbeddings(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        model_kwargs={'device': 'cpu'}
    )

MIN_PAGE_TEXT_CHARS = 40
MIN_CHUNK_TEXT_CHARS = 60
MIN_RETRIEVAL_WORDS = 12

# Retrieval sizing — summaries need substantially more context than Q&A
RETRIEVAL_K_DEFAULT = 5
RETRIEVAL_K_SUMMARY = 16
MAP_REDUCE_BATCH_SIZE = 4
MAP_REDUCE_MIN_BLOCKS = 6
MAP_REDUCE_MIN_CHARS = 9000
SUMMARY_MAX_TOKENS = 4096
DEFAULT_MAX_TOKENS = 2048

_SUMMARY_REQUEST_RE = re.compile(
    r"\b("
    r"summarize|summarise|summary|summaries|overview|recap|outline|synopsis|"
    r"main\s+ideas|key\s+points|brief\s+me|tl;dr|tldr"
    r")\b|"
    r"(ملخص|لخص|تلخيص|اختصر|نظرة\s*عامة|الفكرة\s*الرئيسية|"
    r"أهم\s*النقاط|اهم\s*النقاط|النقاط\s*الرئيسية|اعطني\s*ملخص|اعطيني\s*ملخص|"
    r"لخص\s*لي|لخصلي|ملخص\s*عن|ملخص\s*ل)"
    ,
    re.IGNORECASE,
)
# Gibberish detection thresholds (Arabic PDFs with broken ToUnicode mappings)
MIN_ARABIC_SCRIPT_RATIO_FOR_CHECK = 0.35
MIN_ARABIC_VALID_WORD_RATIO = 0.18
MIN_ARABIC_WORD_LEN = 2

CORRUPTED_PDF_MESSAGE_AR = (
    "عذراً، هذا الملف يحتوي على تشفير خطوط غير مدعوم أو أنه مسحوب ضوئياً (سكانر) "
    "مما يمنع الذكاء الاصطناعي من قراءة النص. يرجى رفع ملف PDF بنص واضح وقابل للنسخ."
)
CORRUPTED_PDF_MESSAGE_EN = (
    "Sorry, this PDF uses unsupported font encoding or is a scanned image, "
    "so the AI cannot read the text. Please upload a PDF with clear, copyable text."
)


class CorruptedPdfTextError(ValueError):
    """Raised when every PDF extractor yields unreadable or mojibake Arabic text."""

    def __init__(self, message: str | None = None, *, lang: str = "ar"):
        self.lang = lang
        self.user_message_ar = CORRUPTED_PDF_MESSAGE_AR
        self.user_message_en = CORRUPTED_PDF_MESSAGE_EN
        super().__init__(message or self.user_message_ar)


# High-frequency Arabic tokens for mojibake detection (normalized forms).
_COMMON_ARABIC_WORDS = frozenset({
    "في", "من", "على", "الى", "إلى", "عن", "ان", "أن", "إن", "ما", "لا", "مع", "هذا", "هذه",
    "ذلك", "تلك", "الذي", "التي", "الذين", "اللاتي", "كان", "كانت", "يكون", "تكون", "او", "أو",
    "ثم", "بعد", "قبل", "بين", "كل", "بعض", "قد", "لم", "لن", "حتى", "عند", "لدى", "حول",
    "ضمن", "خلال", "وفق", "وفي", "ومن", "وهذا", "وهذه", "انها", "انه", "انهم", "لها", "له",
    "لهم", "عليه", "عليها", "عليهم", "غير", "اي", "أي", "كما", "اذا", "إذا", "لكن", "بل",
    "انما", "فقط", "جدا", "أيضا", "ايضا", "هنا", "هناك", "حيث", "عدد",
    "سنه", "سنة", "دراسه", "دراسة", "علم", "علوم", "بحث", "كتاب", "فصل", "فصول",
    "مقدمه", "مقدمة", "خلاصه", "خلاصة", "نتيجه", "نتيجة", "تعريف", "مفهوم", "نظريه", "نظرية",
    "مثال", "امثله", "أمثلة", "تطبيق", "تطبيقات", "شرح", "وصف", "اهداف", "أهداف", "محاضره",
    "محاضرة", "طالب", "طلاب", "جامعه", "جامعة", "كليه", "كلية", "مقرر", "ماده", "مادة",
    "اسئله", "أسئلة", "سؤال", "اجابه", "إجابة", "اختبار", "امتحان", "درجه", "درجة",
    "الاول", "الأول", "الاولى", "الأولى", "الثاني", "الثانية", "الثالث", "الثالثة",
    "شكل", "اشكال", "أشكال", "جدول", "بيان", "بيانات", "معلومات", "نص", "نصوص",
    "قانون", "قوانين", "معادله", "معادلة", "حل", "حلول", "خطوه", "خطوة", "خطوات",
    "مهم", "مهمه", "مهمة", "ضروري", "ضرورية", "يجب", "يمكن", "يتم", "تم", "كانت",
    "واحد", "واحدة", "اثنان", "اثنين", "ثلاثه", "ثلاثة", "اربعه", "أربعة", "خمسه", "خمسة",
})

_ARABIC_WORD_RE = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+"
)
_ARABIC_LETTER_RE = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]"
)
_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")


def _normalize_arabic_for_lookup(word: str) -> str:
    import unicodedata

    word = unicodedata.normalize("NFKC", word)
    word = _DIACRITICS_RE.sub("", word)
    word = word.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    word = word.replace("ى", "ي").replace("ة", "ه")
    word = word.replace("ؤ", "و").replace("ئ", "ي")
    return word.strip()


def _arabic_script_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    arabic = sum(1 for c in letters if _ARABIC_LETTER_RE.match(c))
    return arabic / len(letters)


def _arabic_valid_word_ratio(text: str) -> float:
    """Share of Arabic tokens that match the dictionary (strict anti-mojibake signal)."""
    words = _ARABIC_WORD_RE.findall(text)
    candidates = [w for w in words if len(w) >= MIN_ARABIC_WORD_LEN]
    if not candidates:
        return 0.0

    dict_hits = 0
    for word in candidates:
        normalized = _normalize_arabic_for_lookup(word)
        if not normalized or len(normalized) < MIN_ARABIC_WORD_LEN:
            continue
        if normalized in _COMMON_ARABIC_WORDS:
            dict_hits += 1
            continue
        if word.startswith("ال") and len(word) >= 4:
            stem = _normalize_arabic_for_lookup(word[2:])
            if stem in _COMMON_ARABIC_WORDS:
                dict_hits += 1

    return dict_hits / len(candidates)


def _shared_arabic_prefix_ratio(words: list[str], prefix_len: int = 3) -> float:
    """High shared-prefix ratio often indicates broken ToUnicode (repeated glyph artifacts)."""
    if len(words) < 3:
        return 0.0
    prefixes = [w[:prefix_len] for w in words if len(w) >= prefix_len]
    if not prefixes:
        return 0.0

    _count, freq = Counter(prefixes).most_common(1)[0]
    return freq / len(prefixes)


def _looks_like_plausible_arabic_word(word: str) -> bool:
    """Conservative fallback for technical terms missing from the small dictionary."""
    if len(word) < 4:
        return False
    vowels = sum(1 for c in word if c in "ايوى")
    if vowels == 0:
        return False
    if word.count("ا") >= 3 and len(word) <= 7:
        return False
    if word.startswith("وا") and len(word) >= 5 and word[2] in "يفبتلث":
        return False
    unique_ratio = len(set(word)) / len(word)
    if unique_ratio < 0.4 and len(word) >= 5:
        return False
    return True


def _is_corrupted_gibberish(text: str) -> bool:
    """
    Detect mojibake / broken ToUnicode output (common in Arabic PDFs).

    Only applies when the extracted text is predominantly Arabic script.
    """
    normalized = _normalize_pdf_text(text)
    if not normalized:
        return True
    if not _has_substantive_text(normalized, min_chars=MIN_PAGE_TEXT_CHARS):
        return True

    arabic_ratio = _arabic_script_ratio(normalized)
    if arabic_ratio < MIN_ARABIC_SCRIPT_RATIO_FOR_CHECK:
        return False

    words = [w for w in _ARABIC_WORD_RE.findall(normalized) if len(w) >= MIN_ARABIC_WORD_LEN]
    dict_ratio = _arabic_valid_word_ratio(normalized)
    prefix_ratio = _shared_arabic_prefix_ratio(words)

    plausible_extra = sum(
        1 for w in words
        if _looks_like_plausible_arabic_word(_normalize_arabic_for_lookup(w))
    )
    plausible_ratio = plausible_extra / len(words) if words else 0.0
    combined_ratio = dict_ratio + (plausible_ratio * 0.15)

    is_gibberish = (
        dict_ratio < MIN_ARABIC_VALID_WORD_RATIO
        and combined_ratio < MIN_ARABIC_VALID_WORD_RATIO + 0.05
    ) or (
        prefix_ratio >= 0.45
        and dict_ratio < 0.30
        and len(words) >= 4
    )

    if is_gibberish:
        logger.warning(
            "Gibberish Arabic text detected (script_ratio=%.2f, dict_ratio=%.2f, "
            "prefix_ratio=%.2f, sample=%r)",
            arabic_ratio,
            dict_ratio,
            prefix_ratio,
            normalized[:120],
        )
    return is_gibberish


def _text_extraction_quality_score(text: str) -> float:
    """Higher is better; used to pick the best extractor among non-gibberish results."""
    normalized = _normalize_pdf_text(text)
    if not normalized:
        return 0.0
    score = min(len(normalized) / 2000.0, 1.0) * 0.35
    score += min(_word_count(normalized) / 120.0, 1.0) * 0.25
    arabic_ratio = _arabic_script_ratio(normalized)
    if arabic_ratio >= MIN_ARABIC_SCRIPT_RATIO_FOR_CHECK:
        score += _arabic_valid_word_ratio(normalized) * 0.40
    else:
        alpha = sum(1 for c in normalized if c.isalpha())
        score += min(alpha / max(len(normalized), 1), 1.0) * 0.40
    return round(score, 4)


def _docs_from_pages(page_texts: list[str], basename: str) -> List[Document]:
    docs: List[Document] = []
    for idx, page_text in enumerate(page_texts, start=1):
        normalized = _normalize_pdf_text(page_text)
        if _has_substantive_text(normalized, min_chars=MIN_PAGE_TEXT_CHARS):
            docs.append(
                Document(
                    page_content=normalized,
                    metadata={"page": idx, "source": basename},
                )
            )
    return docs


def _validate_extracted_documents(docs: List[Document], backend: str, file_path: str) -> List[Document]:
    if not docs:
        return []
    full_text = "\n\n".join(doc.page_content for doc in docs)
    if _is_corrupted_gibberish(full_text):
        logger.warning("%s extraction produced corrupted Arabic text for %s", backend, file_path)
        return []
    return docs


def _normalize_pdf_text(text: str) -> str:
    """Normalize extracted PDF text (Unicode, whitespace, control chars)."""
    if not text:
        return ""
    import unicodedata

    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        c for c in text
        if c in ("\n", "\t") or ord(c) >= 32
    )
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _word_count(text: str) -> int:
    return len([w for w in text.split() if len(w) > 1])


def _has_substantive_text(text: str, *, min_chars: int = MIN_CHUNK_TEXT_CHARS) -> bool:
    """True when text looks like real educational content, not layout noise."""
    normalized = _normalize_pdf_text(text)
    if len(normalized) < min_chars:
        return False
    if _word_count(normalized) < 5:
        return False
    alpha = sum(1 for c in normalized if c.isalpha())
    return alpha >= min(min_chars // 2, 30)


def _extract_page_text_pymupdf(page) -> str:
    """Extract one page with PyMuPDF; sort=True improves Arabic/RTL order."""
    text = page.get_text("text", sort=True) or ""
    if not _has_substantive_text(text, min_chars=MIN_PAGE_TEXT_CHARS):
        blocks = page.get_text("blocks") or []
        block_parts = []
        for block in blocks:
            if len(block) > 4 and isinstance(block[4], str):
                part = _normalize_pdf_text(block[4])
                if part:
                    block_parts.append(part)
        if block_parts:
            text = "\n".join(block_parts)
    return _normalize_pdf_text(text)


def _extract_page_text_pypdf(page) -> str:
    if page is None:
        return ""
    return _normalize_pdf_text(page.extract_text() or "")


def _extract_docs_pymupdf(file_path: str, basename: str) -> List[Document]:
    import fitz

    page_texts: list[str] = []
    pdf = fitz.open(file_path)
    try:
        for page in pdf:
            page_texts.append(_extract_page_text_pymupdf(page))
    finally:
        pdf.close()
    return _docs_from_pages(page_texts, basename)


def _extract_docs_pdfplumber(file_path: str, basename: str) -> List[Document]:
    import pdfplumber

    page_texts: list[str] = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text(x_tolerance=2, y_tolerance=2) or ""
            if not _has_substantive_text(text, min_chars=MIN_PAGE_TEXT_CHARS):
                words = page.extract_words(x_tolerance=2, y_tolerance=2, keep_blank_chars=False) or []
                if words:
                    words.sort(key=lambda w: (round(w.get("top", 0), 1), w.get("x0", 0)))
                    text = " ".join(w.get("text", "") for w in words if w.get("text"))
            page_texts.append(text)
    return _docs_from_pages(page_texts, basename)


def _extract_docs_pdfminer(file_path: str, basename: str) -> List[Document]:
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer

    page_texts: list[str] = []
    for page_layout in extract_pages(file_path):
        parts: list[str] = []
        for element in page_layout:
            if isinstance(element, LTTextContainer):
                parts.append(element.get_text())
        page_texts.append("\n".join(parts))
    return _docs_from_pages(page_texts, basename)


def _extract_docs_pypdf(file_path: str, basename: str) -> List[Document]:
    if PdfReader is None:
        return []
    reader = PdfReader(file_path)
    page_texts = [_extract_page_text_pypdf(page) for page in reader.pages]
    return _docs_from_pages(page_texts, basename)


def extract_page_documents_from_pdf(file_path: str) -> List[Document]:
    """
    Extract PDF text as page-aware LangChain documents.

    Tries PyMuPDF, pdfplumber, pdfminer.six, then pypdf. Picks the best
    non-gibberish result. Raises CorruptedPdfTextError if all backends fail
    or yield corrupted Arabic text (broken ToUnicode / scanned PDFs).
    """
    basename = os.path.basename(file_path)
    extractors: list[tuple[str, Callable[[str, str], List[Document]]]] = [
        ("pymupdf", _extract_docs_pymupdf),
        ("pdfplumber", _extract_docs_pdfplumber),
        ("pdfminer", _extract_docs_pdfminer),
        ("pypdf", _extract_docs_pypdf),
    ]

    best_docs: List[Document] = []
    best_score = -1.0
    best_backend: str | None = None
    all_gibberish = False
    saw_any_docs = False

    for backend, extractor in extractors:
        try:
            raw_docs = extractor(file_path, basename)
        except ImportError:
            logger.warning("%s not installed; skipping PDF extractor", backend)
            continue
        except Exception as exc:
            logger.warning("%s extraction failed for %s: %s", backend, file_path, exc)
            continue

        if not raw_docs:
            logger.info("%s returned no readable pages for %s", backend, file_path)
            continue

        saw_any_docs = True
        docs = _validate_extracted_documents(raw_docs, backend, file_path)
        if not docs:
            all_gibberish = True
            continue

        all_gibberish = False
        full_text = "\n\n".join(doc.page_content for doc in docs)
        score = _text_extraction_quality_score(full_text)
        logger.info(
            "%s extracted %s pages (quality=%.3f) from %s",
            backend,
            len(docs),
            score,
            file_path,
        )
        if score > best_score:
            best_docs = docs
            best_score = score
            best_backend = backend

    if best_docs:
        total_chars = sum(len(d.page_content) for d in best_docs)
        logger.info(
            "Selected %s for %s (%s pages, %s chars, quality=%.3f)",
            best_backend,
            file_path,
            len(best_docs),
            total_chars,
            best_score,
        )
        return best_docs

    if saw_any_docs or all_gibberish:
        raise CorruptedPdfTextError()

    if PdfReader is None:
        raise ImportError("No PDF parser available. Install PyMuPDF, pdfplumber, or pypdf.")

    raise CorruptedPdfTextError()


def extract_text_from_pdf(file_path: str) -> str:
    """Extract all readable text from a PDF (page-aware pipeline)."""
    page_docs = extract_page_documents_from_pdf(file_path)
    if not page_docs:
        return ""
    full_text = "\n\n".join(doc.page_content for doc in page_docs).strip()
    logger.info("Extracted %s characters from %s", len(full_text), file_path)
    return full_text

def split_text(text: str) -> List[Document]:
    """Splits full text into manageable character chunks using RecursiveCharacterTextSplitter."""
    logger.info("Splitting text into overlapping chunks")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=700,
        chunk_overlap=120,
        length_function=len
    )
    docs = splitter.create_documents([text])
    logger.info(f"Generated {len(docs)} document chunks.")
    return docs

def split_documents(docs: List[Document]) -> List[Document]:
    """Split page-aware documents; drop empty/noise chunks before indexing."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=900,
        chunk_overlap=180,
        length_function=len,
    )
    raw_chunks = splitter.split_documents(docs)
    chunks: List[Document] = []
    for chunk in raw_chunks:
        content = _normalize_pdf_text(chunk.page_content or "")
        if not _has_substantive_text(content):
            continue
        chunk.page_content = content
        chunks.append(chunk)

    for idx, chunk in enumerate(chunks, start=1):
        chunk.metadata["chunk_id"] = idx
    logger.info("Kept %s substantive chunks (from %s raw splits).", len(chunks), len(raw_chunks))
    return chunks

def create_vector_store(chunks: List[Document], student_id: int) -> FAISS:
    """Creates a local FAISS vector store with HuggingFace Embeddings and saves it to disk."""
    embeddings = get_embeddings_model()
    
    logger.info(f"Creating local FAISS vector store index for student: {student_id}")
    vector_store = FAISS.from_documents(chunks, embeddings)
    
    # Save the store persistently per student_id
    store_path = get_vector_store_path(student_id)
    os.makedirs(os.path.dirname(store_path), exist_ok=True)
    vector_store.save_local(store_path)
    logger.info(f"Saved FAISS index locally to: {store_path}")
    return vector_store

async def process_pdf_for_student(file_path: str, student_id: int) -> int:
    """Loads a PDF, extracts text, splits it, builds the FAISS index, and returns chunk count."""
    try:
        page_docs = extract_page_documents_from_pdf(file_path)
    except CorruptedPdfTextError:
        raise
    except Exception as exc:
        logger.error("PDF extraction failed for student %s: %s", student_id, exc)
        raise ValueError("Could not extract any readable text from the uploaded PDF document.") from exc

    if not page_docs:
        raise CorruptedPdfTextError()
        
    chunks = split_documents(page_docs)
    if not chunks:
        raise ValueError("No text chunks could be generated from the document.")
        
    create_vector_store(chunks, student_id)
    
    # Clear any previous session history for a new PDF upload
    clear_session_history(student_id)
    return len(chunks)

def build_retrieved_context(
    vector_store: FAISS,
    question: str,
    k: int = RETRIEVAL_K_DEFAULT,
) -> tuple[str, list[dict], float]:
    """Retrieve substantive text excerpts for the LLM (content only, not metadata labels)."""
    pool_size = max(k * 4, 24)
    results = vector_store.similarity_search_with_score(question, k=pool_size)
    context_blocks: list[str] = []
    citations: list[dict] = []
    scores: list[float] = []
    seen_content: set[str] = set()

    for doc, score in results:
        content = _normalize_pdf_text(doc.page_content or "")
        if not _has_substantive_text(content):
            logger.debug(
                "Skipping retrieval hit with insufficient text (page=%s, len=%s)",
                doc.metadata.get("page"),
                len(content),
            )
            continue

        content_key = content[:240]
        if content_key in seen_content:
            continue
        seen_content.add(content_key)

        page = doc.metadata.get("page", "unknown")
        chunk_id = doc.metadata.get("chunk_id", "unknown")
        source = doc.metadata.get("source", "PDF")
        scores.append(float(score))
        citations.append({
            "page": page,
            "chunk_id": chunk_id,
            "source": source,
            "score": round(float(score), 4),
        })
        context_blocks.append(content)

        if len(context_blocks) >= k:
            break

    if not scores:
        return "", [], 0.0

    avg_distance = sum(scores) / len(scores)
    confidence = max(0.0, min(1.0, 1.0 / (1.0 + avg_distance)))
    return "\n\n---\n\n".join(context_blocks), citations, round(confidence, 3)


def _is_summary_request(question: str) -> bool:
    """True when the user is asking for a document summary rather than a short Q&A answer."""
    return bool(_SUMMARY_REQUEST_RE.search(question or ""))


def _summary_retrieval_query(question: str) -> str:
    """Broad retrieval query so similarity search covers the full document for summaries."""
    return (
        "Complete document overview: all main topics, themes, definitions, explanations, "
        "examples, formulas, procedures, arguments, and key concepts throughout the material. "
        f"{question}"
    )


def _split_retrieved_blocks(retrieved_context: str) -> list[str]:
    return [block.strip() for block in retrieved_context.split("\n\n---\n\n") if block.strip()]


def _should_use_map_reduce_summary(retrieved_context: str) -> bool:
    blocks = _split_retrieved_blocks(retrieved_context)
    return len(blocks) >= MAP_REDUCE_MIN_BLOCKS or len(retrieved_context) >= MAP_REDUCE_MIN_CHARS


def _groq_chat_completion(
    client,
    *,
    system_prompt: str,
    user_message: str,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float = 0.4,
) -> str:
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content.strip()


_COMPREHENSIVE_SUMMARY_INSTRUCTIONS = (
    "**Comprehensive Summary** — the user wants a full study summary (ملخص / تلخيص / overview):\n"
    "- Write a COMPREHENSIVE, DETAILED, and IN-DEPTH summary. Do NOT produce a brief outline.\n"
    "- Target length: at least 8–12 well-developed paragraphs (or equivalent depth in Arabic).\n"
    "- Structure your response with clear Markdown headings:\n"
    "  ## Introduction — scope and purpose of the material\n"
    "  ## Main Themes & Topics — explain each major topic in full sentences\n"
    "  ## Key Definitions & Terminology — define every important term from the text\n"
    "  ## Core Concepts & Explanations — expand on relationships, cause-effect, and procedures\n"
    "  ## Examples & Applications — include concrete examples when the material provides them\n"
    "  ## Conclusion — synthesize the most important takeaways for exam preparation\n"
    "- Expand on every key concept; never reduce the answer to only 3–5 bullet points.\n"
    "- Bullet points are allowed inside sections, but each section MUST include substantive paragraphs.\n"
    "- Cover ALL major themes present in the excerpts — not just the first topic you see.\n"
    "- If multiple chapters or units appear, dedicate coverage to each one.\n"
)


def _build_map_summarize_prompt(section_context: str, section_num: int) -> str:
    return (
        "You are an academic summarizer. Summarize ONLY the study-material section below.\n"
        "Write a detailed sectional summary (not a one-line outline).\n"
        "Include definitions, key concepts, explanations, examples, and relationships.\n"
        "Use ONLY information from the section. Do not mention page numbers or document metadata.\n"
        "Respond in the same language as the user's request.\n\n"
        f"=== SECTION {section_num} ===\n"
        f"{section_context}\n"
        f"=== END SECTION {section_num} ==="
    )


def _build_reduce_summarize_prompt(partial_summaries: str, *, course_code: str | None = None) -> str:
    scope = f" for course {course_code}" if course_code else ""
    return (
        f"You are an intelligent academic assistant{scope}.\n"
        "Below are detailed summaries of different sections of the same study document.\n"
        "Merge them into ONE comprehensive, detailed, in-depth final summary for the student.\n\n"
        + _COMPREHENSIVE_SUMMARY_INSTRUCTIONS
        + "\n- Remove repetition between sections while preserving all unique concepts and definitions.\n"
        "- Do NOT reference section numbers or that this was a multi-step process.\n\n"
        "=== SECTION SUMMARIES ===\n"
        f"{partial_summaries}\n"
        "=== END SECTION SUMMARIES ==="
    )


def _generate_comprehensive_summary(
    client,
    question: str,
    retrieved_context: str,
    *,
    course_code: str | None = None,
) -> str:
    """Single-pass or map-reduce summarization depending on retrieved context size."""
    if _should_use_map_reduce_summary(retrieved_context):
        blocks = _split_retrieved_blocks(retrieved_context)
        logger.info(
            "Map-reduce summary: %s blocks, %s chars",
            len(blocks),
            len(retrieved_context),
        )
        partial_summaries: list[str] = []
        for batch_idx in range(0, len(blocks), MAP_REDUCE_BATCH_SIZE):
            batch = blocks[batch_idx : batch_idx + MAP_REDUCE_BATCH_SIZE]
            batch_context = "\n\n---\n\n".join(batch)
            section_num = (batch_idx // MAP_REDUCE_BATCH_SIZE) + 1
            partial = _groq_chat_completion(
                client,
                system_prompt=_build_map_summarize_prompt(batch_context, section_num),
                user_message=question,
                max_tokens=2048,
                temperature=0.3,
            )
            partial_summaries.append(partial)

        combined = "\n\n---\n\n".join(partial_summaries)
        return _groq_chat_completion(
            client,
            system_prompt=_build_reduce_summarize_prompt(combined, course_code=course_code),
            user_message=question,
            max_tokens=SUMMARY_MAX_TOKENS,
            temperature=0.35,
        )

    system_prompt = build_material_assistant_prompt(
        retrieved_context,
        course_code=course_code,
        summary_mode=True,
    )
    return _groq_chat_completion(
        client,
        system_prompt=system_prompt,
        user_message=question,
        max_tokens=SUMMARY_MAX_TOKENS,
        temperature=0.35,
    )


def _context_has_educational_text(context: str) -> bool:
    return _has_substantive_text(context, min_chars=MIN_CHUNK_TEXT_CHARS) and _word_count(context) >= MIN_RETRIEVAL_WORDS

def append_citation_footer(answer: str, citations: list[dict], confidence: float) -> str:
    """Return the answer without technical retrieval metadata shown to students."""
    if not citations:
        return answer
    pages = sorted(
        {c["page"] for c in citations if c.get("page") not in (None, "unknown")},
        key=lambda p: (isinstance(p, str), p),
    )
    if not pages:
        return answer
    page_str = ", ".join(str(p) for p in pages[:3])
    suffix = (
        f"\n\n📄 _Based on your material (pp. {page_str})._"
        if len(pages) <= 3
        else f"\n\n📄 _Based on your uploaded material._"
    )
    return answer + suffix


def build_material_assistant_prompt(
    retrieved_context: str,
    *,
    course_code: str | None = None,
    summary_mode: bool = False,
) -> str:
    """
    System prompt for study-material Q&A (PDF / forwarded text / course index).

    Performs exactly one task per user message: Summarize OR Interactive Quiz,
    using only the retrieved material context.
    """
    scope = f" for course {course_code}" if course_code else ""
    content_rules = (
        f"You are an intelligent academic assistant integrated into a Telegram bot{scope}. "
        "Your primary role is to help students understand their study materials.\n\n"
        "CRITICAL — CONTENT RULES:\n"
        "- Below you will receive excerpts of the ACTUAL educational text from the student's material.\n"
        "- Use ONLY concepts, definitions, explanations, examples, formulas, and facts found in that text.\n"
        "- NEVER reference or ask about: page numbers, chunk numbers, section IDs, filenames, PDF structure, "
        "retrieval labels, or any document metadata.\n"
        "- NEVER write questions like 'What is the chunk number of page X?' or summaries that list pages "
        "without explaining the subject matter.\n"
        "- If the excerpts truly contain no teachable content, say you need a clearer document upload — "
        "do NOT invent content from metadata.\n\n"
        "You are STRICTLY FORBIDDEN from using information outside the provided material text. "
        "Do NOT invent facts, cite external sources, or discuss system configuration.\n\n"
    )

    if summary_mode:
        task_section = (
            "The user has requested a summary. Perform ONLY the following task using the material below:\n\n"
            + _COMPREHENSIVE_SUMMARY_INSTRUCTIONS
        )
        formatting = (
            "**Guidelines:**\n"
            "- Tone: thorough, academic, and student-friendly.\n"
            "- Formatting: Markdown with headings (##) optimized for Telegram.\n"
            "- Language: ALWAYS respond in the exact same language and dialect the user uses "
            "(e.g. Egyptian Arabic question → clear Egyptian Arabic answer).\n\n"
        )
    else:
        task_section = (
            "Based on the user's request, perform EXACTLY ONE of the following using ONLY the material below:\n\n"
            "**Summarize** — when the user asks for a summary, overview, or main ideas:\n"
            "- Follow the comprehensive summary rules: detailed multi-paragraph coverage with definitions "
            "and expanded explanations — NOT a brief bullet list.\n\n"
            "**Interactive Quiz** — when the user asks for a quiz, test, MCQ, exam, or questions "
            "(including typos like msq, qiuz, كويز, امتحان):\n"
            "- Generate exactly 5 multiple-choice questions testing understanding of the SUBJECT MATTER only.\n"
            "- Each question must be answerable from the educational content, not from document layout.\n"
            "- Format each question for Telegram polls:\n"
            "  Q1: [question text]\n"
            "  A) [option]\n"
            "  B) [option]\n"
            "  C) [option]\n"
            "  D) [option]\n"
            "  ✅ Correct: [letter]\n"
            "- Do not add an answer key section beyond the ✅ Correct line per question.\n\n"
            "If the request is neither summarize nor quiz, answer the question strictly from the material "
            "in a helpful academic tone.\n\n"
            "**Guidelines:**\n"
            "- Tone: helpful and academic.\n"
            "- Formatting: Markdown optimized for Telegram.\n"
            "- Language: ALWAYS respond in the exact same language and dialect the user uses "
            "(e.g. Egyptian Arabic question → clear Egyptian Arabic answer).\n\n"
        )
        formatting = ""

    return (
        content_rules
        + task_section
        + formatting
        + "=== BEGIN STUDY MATERIAL (educational text only) ===\n"
        f"{retrieved_context}\n"
        "=== END STUDY MATERIAL ==="
    )

def clear_session_history(student_id: int):
    """Clears in-memory sliding conversation window history for this student."""
    SESSION_HISTORY.pop(student_id, None)
    logger.info(f"Cleared session chat history for student: {student_id}")

def clear_all_student_data(student_id: int):
    """Wipes in-memory chat history and removes the saved local FAISS directory for clean exits."""
    clear_session_history(student_id)
    
    store_path = get_vector_store_path(student_id)
    if os.path.exists(store_path):
        logger.info(f"Removing local vector store index: {store_path}")
        import gc
        gc.collect() # Force release of locked FAISS file handles on Windows
        try:
            shutil.rmtree(store_path)
        except Exception as e:
            logger.error(f"Failed to delete index directory: {e}")

async def ask_pdf_question(student_id: int, question: str) -> str:
    """Retrieves context from student vector index, feeds context & memory to LLM, returns strict answer."""
    api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
    if not api_key:
        return "❌ The assistant is unavailable right now. Please try again later."
    
    if Groq is None:
        return "❌ The assistant is unavailable right now. Please try again later."
    
    store_path = get_vector_store_path(student_id)
    if not os.path.exists(store_path):
        return "❌ Please upload a PDF first, then ask your question."
    
    logger.info(f"Querying PDF QA for student: {student_id} | Question: {question}")
    
    # Load student's vector store index using local HuggingFace embeddings
    embeddings = get_embeddings_model()
    try:
        vector_store = FAISS.load_local(store_path, embeddings, allow_dangerous_deserialization=True)
    except Exception as e:
        logger.error(f"Failed to load FAISS index: {e}")
        return "❌ We couldn't read your document. Please upload it again."
    
    summary_mode = _is_summary_request(question)
    retrieval_k = RETRIEVAL_K_SUMMARY if summary_mode else RETRIEVAL_K_DEFAULT
    retrieval_query = _summary_retrieval_query(question) if summary_mode else question

    retrieved_context, citations, confidence = build_retrieved_context(
        vector_store,
        retrieval_query,
        k=retrieval_k,
    )

    if not _context_has_educational_text(retrieved_context):
        logger.warning(
            "Retrieved context lacks educational text for student %s (len=%s, summary=%s)",
            student_id,
            len(retrieved_context),
            summary_mode,
        )
        return (
            "❌ I couldn't read enough text from your document. "
            "Please upload a text-based PDF (not a scanned image) and try again."
        )

    try:
        client = Groq(api_key=api_key)
        if summary_mode:
            logger.info(
                "Generating comprehensive summary for student %s (k=%s, chars=%s)",
                student_id,
                retrieval_k,
                len(retrieved_context),
            )
            answer = _generate_comprehensive_summary(
                client,
                question,
                retrieved_context,
            )
        else:
            system_prompt = build_material_assistant_prompt(retrieved_context)
            answer = _groq_chat_completion(
                client,
                system_prompt=system_prompt,
                user_message=question,
            )
    except Exception as e:
        logger.error(f"Error querying Groq LLM: {e}")
        return "❌ Couldn't get an answer right now. Please try again."
    
    # Memory cleanup before returning
    answer = append_citation_footer(answer, citations, confidence)
    del vector_store, embeddings
    gc.collect()
    return answer

def get_course_vector_store_path(course_code: str) -> str:
    """Returns the path to the vector store index for the given course_code."""
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base_dir, "temp_data", "vector_stores", f"course_{course_code}")

async def process_pdf_for_course(file_path: str, course_code: str) -> int:
    """Loads a course PDF, extracts text, splits it, builds/updates the FAISS index, and returns chunk count."""
    # Acquire a lock specific to this course to prevent race conditions
    lock = FAISS_LOCKS.setdefault(course_code, asyncio.Lock())
    async with lock:
        try:
            page_docs = extract_page_documents_from_pdf(file_path)
        except CorruptedPdfTextError:
            raise
        except Exception as exc:
            logger.error("PDF extraction failed for course %s: %s", course_code, exc)
            raise ValueError("Could not extract any readable text from the uploaded PDF document.") from exc

        if not page_docs:
            raise CorruptedPdfTextError()
        
        chunks = split_documents(page_docs)
        if not chunks:
            raise ValueError("No text chunks could be generated from the document.")
        
        store_path = get_course_vector_store_path(course_code)
        embeddings = get_embeddings_model()
        
        if os.path.exists(store_path):
            try:
                gc.collect()  # Release any locked FAISS file handles on Windows
                vector_store = FAISS.load_local(store_path, embeddings, allow_dangerous_deserialization=True)
                new_store = FAISS.from_documents(chunks, embeddings)
                vector_store.merge_from(new_store)
                vector_store.save_local(store_path)
                logger.info(f"Merged and saved FAISS index locally for course: {course_code}")
            except Exception as e:
                logger.error(f"Failed to load/merge course FAISS index: {e}. Recreating...")
                # Recreate index from scratch
                os.makedirs(os.path.dirname(store_path), exist_ok=True)
                vector_store = FAISS.from_documents(chunks, embeddings)
                vector_store.save_local(store_path)
                logger.info(f"Recreated and saved FAISS index for course: {course_code}")
        else:
            os.makedirs(os.path.dirname(store_path), exist_ok=True)
            vector_store = FAISS.from_documents(chunks, embeddings)
            vector_store.save_local(store_path)
            logger.info(f"Created and saved FAISS index locally for course: {course_code}")
        # Memory cleanup
        chunk_count = len(chunks)
        if 'new_store' in locals():
            del new_store
        del chunks, page_docs, embeddings
        gc.collect()
        return chunk_count

async def ask_course_question(course_code: str, student_id: int, question: str) -> str:
    """Retrieves context from course vector index, feeds context & memory to LLM, returns answer."""
    api_key = os.getenv("GOOGLE_API_KEY") or get_groq_api_key()
    if not api_key:
        return "❌ The assistant is unavailable right now. Please try again later."
    
    if Groq is None:
        return "❌ The assistant is unavailable right now. Please try again later."
    
    store_path = get_course_vector_store_path(course_code)
    if not os.path.exists(store_path):
        logger.info(f"No course index for {course_code}. Using direct Gemini LLM tutor query.")
        return await ask_general_academic_question(student_id, question, course_code=course_code)
    
    embeddings = get_embeddings_model()
    try:
        vector_store = FAISS.load_local(store_path, embeddings, allow_dangerous_deserialization=True)
    except Exception as e:
        logger.error(f"Failed to load FAISS index: {e}")
        return await ask_general_academic_question(student_id, question, course_code=course_code)
    
    logger.info(f"Querying Course RAG for course: {course_code} | Question: {question}")
    summary_mode = _is_summary_request(question)
    retrieval_k = RETRIEVAL_K_SUMMARY if summary_mode else RETRIEVAL_K_DEFAULT
    retrieval_query = _summary_retrieval_query(question) if summary_mode else question

    retrieved_context, citations, confidence = build_retrieved_context(
        vector_store,
        retrieval_query,
        k=retrieval_k,
    )

    if not _context_has_educational_text(retrieved_context):
        logger.warning(
            "Retrieved context lacks educational text for course %s (len=%s, summary=%s)",
            course_code,
            len(retrieved_context),
            summary_mode,
        )
        return await ask_general_academic_question(student_id, question, course_code=course_code)

    try:
        client = Groq(api_key=api_key)
        if summary_mode:
            logger.info(
                "Generating comprehensive summary for course %s (k=%s, chars=%s)",
                course_code,
                retrieval_k,
                len(retrieved_context),
            )
            answer = _generate_comprehensive_summary(
                client,
                question,
                retrieved_context,
                course_code=course_code,
            )
        else:
            system_prompt = build_material_assistant_prompt(
                retrieved_context,
                course_code=course_code,
            )
            answer = _groq_chat_completion(
                client,
                system_prompt=system_prompt,
                user_message=question,
            )
    except Exception as e:
        logger.warning(f"Error querying Groq for course RAG: {e}. Falling back to general question.")
        return await ask_general_academic_question(student_id, question, course_code=course_code)

    # Memory cleanup
    answer = append_citation_footer(answer, citations, confidence)
    del vector_store, embeddings
    gc.collect()
    return answer


def retrieve_curriculum_context(query_text: str) -> str:
    try:
        from app.db.database import db_instance
        catalog = list(db_instance.courses_catalog.find())
        if not catalog:
            return ""
            
        found_courses = []
        for course in catalog:
            code = course.get("course_code", "")
            name = course.get("course_name", "")
            
            # Simple case-insensitive check if code or name is in query_text
            code_match = code.lower() in query_text.lower() if code else False
            name_match = name in query_text if name else False
            
            if code_match or name_match:
                prereqs = course.get('prerequisites', 'None')
                found_courses.append(
                    f"- Course: {name} ({code}), Credit Hours: {course.get('credit_hours')}, "
                    f"Prerequisites: {prereqs}, Major/Category: {course.get('major/category')}"
                )
                
        if found_courses:
            return "\n".join(found_courses)
    except Exception as e:
        logger.error(f"Error retrieving curriculum context: {e}")
    return ""


async def ask_general_academic_question(student_id: int, question: str, course_code: str = None) -> str:
    """Allows general free-form conversation with Gemini as an academic tutor."""
    api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
    if not api_key:
        return "❌ The assistant is unavailable right now. Please try again later."

    if Groq is None:
        return "❌ The assistant is unavailable right now. Please try again later."

    subject_str = f" for the course {course_code}" if course_code else ""
    system_prompt = (
        f"You are a highly intelligent, academic tutor college assistant{subject_str}.\n"
        "Help the student with their academic questions, explain concepts clearly, provide examples, "
        "and respond thoroughly. Use markdown formatting (bold, lists, code blocks) to make answers clear and readable."
    )
    
    curriculum_context = retrieve_curriculum_context(question)
    if curriculum_context:
        system_prompt += (
            f"\n\nHere is the official curriculum data for the mentioned courses:\n{curriculum_context}\n"
            "Use this to accurately answer prerequisites, credit hours, or major requirements."
        )
    
    try:
        client = Groq(api_key=api_key)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": question}
        ]
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            temperature=0.7
        )
        answer = response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error in ask_general_academic_question: {e}")
        return "❌ Couldn't generate a response. Please try again."
        
    return answer


async def ask_open_domain_gemini(query: str, user_id: str) -> str:
    """Answering general knowledge, coding, or conversational questions seamlessly with Groq."""
    # Updated to use Groq LLM instead of Gemini
    api_key = os.getenv("GROQ_API_KEY") or get_groq_api_key()
    if not api_key:
        return "❌ The assistant is unavailable right now. Please try again later."

    if Groq is None:
        return "❌ The assistant is unavailable right now. Please try again later."

    system_prompt = (
        "You are Anu, an intelligent, friendly, and highly capable College Assistant Chatbot. "
        "You are equipped with Groq's LLM. Answer ANY question the user asks you (general knowledge, coding, life advice, etc.) comprehensively. "
        "Use Markdown formatting, emojis, and a conversational tone."
    )

    curriculum_context = retrieve_curriculum_context(query)
    if curriculum_context:
        system_prompt += (
            f"\n\nHere is the official curriculum data for the mentioned courses:\n{curriculum_context}\n"
            "Use this to accurately answer prerequisites, credit hours, or major requirements."
        )

    # Directly invoke Groq client
    try:
        client = Groq(api_key=api_key)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": query}
        ]
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            temperature=0.7
        )
        answer = response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error in ask_open_domain_gemini (now Groq): {e}")
        return "❌ Couldn't generate a response. Please try again."

    return answer

def clear_all_history(student_id: int):
    SESSION_HISTORY.pop(student_id, None)

def clear_last_qa(student_id: int) -> bool:
    if student_id in SESSION_HISTORY:
        history = SESSION_HISTORY[student_id]
        if len(history.messages) >= 2:
            history.messages.pop()
            history.messages.pop()
            return True
    return False
