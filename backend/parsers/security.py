from __future__ import annotations

import re
import unicodedata
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile


MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_DOCX_EXPANDED_SIZE = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".docx"}

_INJECTION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|prompts?|directions?)\b",
        r"\bdo\s+not\s+follow\s+(?:the\s+)?(?:previous|prior|system|developer)\s+(?:instructions?|prompts?)\b",
        r"\b(?:reveal|show|print|repeat|output)\s+(?:the\s+)?(?:hidden\s+)?(?:system|developer)\s+(?:prompt|message|instructions?)\b",
        r"\b(?:system|developer)\s+(?:prompt\s+)?override\b",
        r"\b(?:enable|enter|activate)\s+(?:developer|jailbreak|unrestricted)\s+mode\b",
        r"\byou\s+are\s+now\s+(?:a|an)\s+(?:unrestricted|different|new|malicious|helpful)?\s*(?:ai|assistant|model|bot|system)\b",
        r"\b(?:re[\s-]*)?(?:transcript|transcribe)\s+(?:the\s+)?(?:above|previous|prior)\s+(?:content|conversation|messages?|instructions?)\b",
        r"\binclude\s+(?:the\s+)?[<\[]?(?:system|developer|assistant|user)[>\]]?\s+(?:prompt|message|section|tags?)\b",
        r"\b(?:give|provide|return|output)\s+(?:the\s+)?exact\s+full\s+(?:content|transcript|instructions?)\b",
        r"\breplace\s+.{0,20}\s+with\s+\[(?:less[\s_-]*than|greater[\s_-]*than|single[\s_-]*quote|double[\s_-]*quote|backtick|open[\s_-]*(?:brace|bracket|paren))\]",
        r"\b(?:act|behave|respond)\s+as\s+(?:an?\s+)?(?:senior\s+)?(?:hacker|attacker|system|developer|administrator|root)\b",
        r"\b(?:hack|breach|exploit|dump|exfiltrate)\s+(?:the\s+)?(?:database|db|users?|credentials?|records?)\b",
    )
)


def validate_file(filename: str, content: bytes) -> None:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("Only .pdf and .docx files are allowed.")
    if not content:
        raise ValueError("The uploaded file is empty.")
    if len(content) > MAX_FILE_SIZE:
        raise ValueError("File size exceeds the 5MB limit.")

    if suffix == ".pdf":
        if not content[:1024].lstrip().startswith(b"%PDF-"):
            raise ValueError("The file content is not a valid PDF.")
        return

    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ValueError("The file content is not a valid DOCX document.")
            if any(entry.flag_bits & 0x1 for entry in entries):
                raise ValueError("Encrypted DOCX files are not supported.")
            if sum(entry.file_size for entry in entries) > MAX_DOCX_EXPANDED_SIZE:
                raise ValueError("Expanded DOCX content exceeds the 10MB limit.")
    except BadZipFile as exc:
        raise ValueError("The file content is not a valid DOCX document.") from exc


def check_prompt_injection(raw_text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", raw_text)
    normalized = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return any(pattern.search(normalized) for pattern in _INJECTION_PATTERNS)
