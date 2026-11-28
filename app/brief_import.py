"""Brief import: text extraction (PDF / DOCX / TXT) and field extraction.

The document is processed in memory only: it is never written to disk and its
content is never logged (only its size and the fields found).
"""
from __future__ import annotations

import io
import logging
import re

from . import llm, vocab
from .engine import keyword_detect, notes_for, project_name
from .retrieval import load_referentiel
from .summary import build_brief_summary
from .vocab import strip_accents

log = logging.getLogger("atelier.brief_import")

MAX_BYTES = 10 * 1024 * 1024  # 10 Mo
SUPPORTED = ("pdf", "docx", "txt")

MSG_FORMAT = "Ce format n'est pas pris en charge. Déposez un PDF, un fichier Word (.docx) ou un texte."
MSG_TOO_BIG = "Ce fichier dépasse 10 Mo."
MSG_EMPTY = "Ce fichier est vide."
MSG_NO_TEXT = "Nous n'avons pas pu lire de texte dans ce document. S'agit-il d'un scan ?"


class ImportError_(Exception):
    """Error with an HTTP status and a French message for the client."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def extension(filename: str) -> str:
    name = filename or ""
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def check(filename: str, size: int) -> None:
    if extension(filename) not in SUPPORTED:
        raise ImportError_(415, MSG_FORMAT)
    if size > MAX_BYTES:
        raise ImportError_(413, MSG_TOO_BIG)
    if size == 0:
        raise ImportError_(422, MSG_EMPTY)


def extract_text(filename: str, data: bytes) -> str:
    ext = extension(filename)
    try:
        if ext == "pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        elif ext == "docx":
            import docx
            d = docx.Document(io.BytesIO(data))
            parts = [p.text for p in d.paragraphs]
            for table in d.tables:
                for row in table.rows:
                    parts.append(" ; ".join(cell.text for cell in row.cells))
            text = "\n".join(parts)
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("latin-1")
    except ImportError_:
        raise
    except Exception as e:  # noqa: BLE001 — corrupted file
        log.warning("Could not read the %s document (%s)", ext, type(e).__name__)
        raise ImportError_(422, MSG_NO_TEXT) from e
    if len(re.sub(r"\s+", "", text)) < 10:
        raise ImportError_(422, MSG_NO_TEXT)
    return text


# ---------------------------------------------------------------------------
# notes: site notes + ingredient names of referentiel_ingredients.csv
# ---------------------------------------------------------------------------
_REFERENTIEL_NOTES: list[str] | None = None


def referentiel_notes() -> list[str]:
    global _REFERENTIEL_NOTES
    if _REFERENTIEL_NOTES is None:
        try:
            names = [r["nom"].split("(")[0].strip() for r in load_referentiel()]
        except OSError:
            names = []
        _REFERENTIEL_NOTES = [n[:1].upper() + n[1:] for n in names if n]
    return _REFERENTIEL_NOTES


def notes_in_text(text: str) -> list[str]:
    """Notes named in the document: site keywords first, then referentiel ingredients."""
    found = list(keyword_detect(text)["notes"])
    text_n = strip_accents(text)
    covered = " ".join(strip_accents(n) for n in found)
    for name in referentiel_notes():
        n = strip_accents(name)
        if re.search(r"\b" + re.escape(n) + r"\b", text_n) and n not in covered and name not in found:
            found.append(name)
    return found


def analyze(filename: str, data: bytes, use_llm: bool = True) -> dict:
    check(filename, len(data))
    text = extract_text(filename, data)
    log.info("Brief import: %s file, %d bytes, %d characters (content not logged)",
             extension(filename), len(data), len(text))

    kw = keyword_detect(text)
    ex = llm.extract(text, extra_notes=referentiel_notes(), timeout=llm.LLM_IMPORT_TIMEOUT) if use_llm else None
    if use_llm and ex is None:
        log.warning("Brief import: LLM failed (%s) -> keyword analysis", llm.LAST_PATH.get("reason"))
    log.info("Brief import path: %s", "llm" if ex is not None else "keywords")
    ex = ex or {}

    fields = {
        "product": ex.get("product") or kw["product"],
        "target": ex.get("target") or kw["target"],
        "ambiance": [a for a in (ex.get("ambiance") or []) + kw["ambiance"] if a in vocab.AMBIANCES],
        "notes": [],
        "constraints": [c for c in (ex.get("constraints") or []) + kw["constraints"] if c in vocab.CONSTRAINTS],
        "intensity": ex.get("intensity") or kw["intensity"],
        "market": ex.get("market") or kw["market"],
        "volume": kw["volume"] or ex.get("volume"),
        "launch": kw["launch"] or ex.get("launch"),
    }
    fields["ambiance"] = list(dict.fromkeys(fields["ambiance"]))
    fields["constraints"] = list(dict.fromkeys(fields["constraints"]))
    named = list(dict.fromkeys(notes_in_text(text) + [n for n in ex.get("notes", []) if n]))
    # notes named in the document are kept; otherwise derived from the ambiance (like the site)
    fields["notes"] = named[: vocab.MAX_NOTES] if named else notes_for(fields["ambiance"])

    def has(k):
        v = fields[k]
        return bool(v) if not isinstance(v, list) else len(v) > 0

    # no product in the document -> "Projet <ambiance>" (never the site's default product)
    name = ex.get("project_name") or project_name({**fields, "product": fields["product"] or "Autre produit"})
    return {
        "fileName": filename,
        "summary": build_brief_summary(fields, voice="client"),
        "projectName": name,
        "fields": fields,
        "found": [k for k in vocab.FIELD_KEYS if has(k)],
        "missing": [k for k in vocab.FIELD_KEYS if not has(k)],
    }
