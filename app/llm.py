"""Ollama calls: structured extraction only.

The LLM never writes a message, a blend, a note, a price or a delay. It turns the
client's free text into a JSON object restricted to the allowed values of vocab.py.
Every value must come with a "quote" copied from the client's text; the code
keeps a value only if the quote really appears in that text. If Ollama is down,
too slow, or returns invalid JSON, the caller falls back to the keyword rules.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

from . import vocab
from .vocab import strip_accents

log = logging.getLogger("atelier.llm")

CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen2.5:3b")
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))
# a whole document gives a longer answer than a chat message
LLM_IMPORT_TIMEOUT = float(os.getenv("LLM_IMPORT_TIMEOUT", "60"))
MAX_INPUT_CHARS = 6000

LAST_PATH = {"path": None, "reason": None, "seconds": None}  # for logs / benchmark


def installed_models() -> list[str] | None:
    """Names of the installed Ollama models, or None if Ollama is unreachable."""
    try:
        import ollama
        r = ollama.Client(timeout=3).list()
        models = r.get("models", []) if isinstance(r, dict) else getattr(r, "models", [])
        out = []
        for m in models:
            name = m.get("model") or m.get("name") if isinstance(m, dict) else (getattr(m, "model", None) or getattr(m, "name", None))
            if name:
                out.append(name)
        return out
    except Exception:  # noqa: BLE001 — any failure means "not reachable"
        return None


def warm_up() -> None:
    """Load the chat model in memory so that the first client message does not time out."""
    try:
        import ollama
        # same system prompt as the real calls -> its evaluation stays in Ollama's cache
        ollama.Client(timeout=180).chat(model=CHAT_MODEL, messages=[{"role": "system", "content": _system_prompt()},
                                                                    {"role": "user", "content": "Bonjour"}],
                                        format="json", options={"temperature": 0, "num_predict": 1}, keep_alive="30m")
        log.info("Chat model %s loaded", CHAT_MODEL)
    except Exception as e:  # noqa: BLE001
        log.warning("Warm-up of %s failed: %s", CHAT_MODEL, e)


def model_installed(model: str, models: list[str] | None) -> bool:
    if not models:
        return False
    wanted = model if ":" in model else f"{model}:latest"
    return wanted in models or model in models


SINGLE = {
    "product": vocab.PRODUCTS, "target": vocab.TARGETS, "intensity": vocab.INTENSITIES,
    "market": vocab.MARKETS, "volume": vocab.VOLUMES, "launch": vocab.LAUNCHES, "intent": vocab.INTENTS,
}
MULTI = {"ambiance": vocab.AMBIANCES, "notes": vocab.KNOWN_NOTES, "constraints": vocab.CONSTRAINTS}


ALL_FIELDS = ["product", "target", "ambiance", "notes", "constraints", "intensity", "market", "volume", "launch", "intent"]


def _system_prompt() -> str:
    """ONE fixed prompt for every call: Ollama keeps its evaluation in cache, so only the
    client's message has to be read (a different prompt per step costs ~10 s on CPU)."""
    from .brief_import import referentiel_notes  # lazy: avoids a circular import
    notes = vocab.KNOWN_NOTES + [n for n in referentiel_notes() if n not in vocab.KNOWN_NOTES]
    return "\n".join([
        "Tu extrais des informations d'un message ou d'un document client (parfumerie B2B). Réponds UNIQUEMENT en JSON.",
        "Chaque valeur est choisie dans la liste autorisée, avec \"quote\" = les mots EXACTS copiés du message "
        "qui la justifient. N'écris QUE les champs présents dans le message. N'invente rien.",
        "Champs :",
        f"product (un seul) : {vocab.PRODUCTS}",
        f"target (un seul) : {vocab.TARGETS}",
        f"ambiance (liste) : {vocab.AMBIANCES}",
        f"notes (liste) : {notes}",
        f"constraints (liste) : {vocab.CONSTRAINTS}",
        f"intensity (un seul) : {vocab.INTENSITIES}",
        f"market (un seul) : {vocab.MARKETS}",
        f"volume (un seul, volume annuel) : {vocab.VOLUMES}",
        f"launch (un seul, délai de lancement) : {vocab.LAUNCHES}",
        "intent (un seul) : sample = veut un échantillon ; expert = veut parler à un expert ou un humain ; "
        "edit = veut modifier son brief ; question = pose une question.",
        "project_name (un seul) : nom du projet ou de la gamme, s'il est écrit.",
        'Format : {"champ simple": {"value": "...", "quote": "..."}, "champ liste": [{"value": "...", "quote": "..."}]}',
        'Exemple 1 : "un gel douche frais pour les sportifs, vegan" -> {"product": {"value": "Gel douche", '
        '"quote": "gel douche"}, "target": {"value": "Sportifs", "quote": "sportifs"}, "ambiance": '
        '[{"value": "Fraîcheur", "quote": "frais"}], "constraints": [{"value": "Vegan", "quote": "vegan"}]}',
        'Exemple 2 : "je préfère voir ça avec quelqu\'un de chez vous" -> {"intent": {"value": "expert", '
        '"quote": "voir ça avec quelqu\'un de chez vous"}}',
    ])


def _canon(value, allowed: list[str]):
    if not isinstance(value, str):
        return None
    v = strip_accents(value).strip()
    for a in allowed:
        if strip_accents(a) == v:
            return a
    return None


def _quote_ok(quote, text_n: str) -> bool:
    if not isinstance(quote, str):
        return False
    q = re.sub(r"\s+", " ", strip_accents(quote)).strip(" .,;:!?\"'")
    return len(q) >= 2 and q in text_n


def _item(raw):
    """{"value", "quote"} or a bare string -> (value, quote)."""
    if isinstance(raw, dict):
        return raw.get("value"), raw.get("quote")
    return raw, None


def validate(raw: dict, text: str, extra_notes: list[str] | None = None) -> dict:
    """Keep only allowed values whose quote really appears in the client's text."""
    from .brief_import import referentiel_notes  # lazy: avoids a circular import
    text_n = re.sub(r"\s+", " ", strip_accents(text))
    out: dict = {}
    # tolerance: {"intent": "expert", "quote": "..."} (flat answer with a single value)
    flat_quote = raw.get("quote") if isinstance(raw.get("quote"), str) else None
    for key, allowed in SINGLE.items():
        value, quote = _item(raw.get(key))
        if quote is None and flat_quote and isinstance(value, str):
            quote = flat_quote
        v = _canon(value, allowed)
        if v and _quote_ok(quote, text_n):
            out[key] = v
    notes_allowed = vocab.KNOWN_NOTES + referentiel_notes() + list(extra_notes or [])
    for key, allowed in MULTI.items():
        items = raw.get(key) or []
        if not isinstance(items, list):
            items = [items]
        vals = []
        for it in items:
            value, quote = _item(it)
            v = _canon(value, notes_allowed if key == "notes" else allowed)
            if v and _quote_ok(quote, text_n) and v not in vals:
                vals.append(v)
        if vals:
            out[key] = vals
    value, quote = _item(raw.get("project_name"))
    if isinstance(value, str) and 2 < len(value) <= 60 and _quote_ok(quote or value, text_n):
        out["project_name"] = value.strip()
    return out


class Unavailable(RuntimeError):
    def __init__(self):
        super().__init__("Le modèle Ollama n’a pas pu analyser cette demande. Réessayez.")


def extract(text: str, extra_notes: list[str] | None = None, timeout: float | None = None) -> dict | None:
    """Validated extraction, or None if the LLM could not be used (caller falls back)."""
    if not text or not text.strip():
        return None
    start = time.perf_counter()
    try:
        import ollama
        client = ollama.Client(timeout=timeout or LLM_TIMEOUT)
        r = client.chat(
            model=CHAT_MODEL,
            messages=[{"role": "system", "content": _system_prompt()},
                      {"role": "user", "content": text[:MAX_INPUT_CHARS]}],
            format="json",
            options={"temperature": 0, "num_predict": 400},
            keep_alive="30m",
        )
        content = r["message"]["content"]
        raw = json.loads(content)
        if not isinstance(raw, dict):
            raise ValueError("JSON is not an object")
    except Exception as e:  # noqa: BLE001 — Ollama down, timeout, invalid JSON…
        LAST_PATH.update(path="keywords", reason=f"{type(e).__name__}: {e}"[:200],
                         seconds=round(time.perf_counter() - start, 2))
        log.warning("LLM unavailable (%s)", type(e).__name__)
        return None
    out = validate(raw, text, extra_notes)
    LAST_PATH.update(path="llm", reason=None, seconds=round(time.perf_counter() - start, 2))
    log.info("LLM extraction (%s, %.2fs)", CHAT_MODEL, LAST_PATH["seconds"])
    return out
