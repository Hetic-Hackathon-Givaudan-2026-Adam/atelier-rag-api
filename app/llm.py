"""Ollama calls: validated extraction, and a validated explanation at the reveal.

1. Extraction (extract): the LLM turns the client's free text into a JSON object
   restricted to the allowed values of vocab.py. Every value must come with a "quote"
   copied from the client's text; the code keeps a value only if the quote really
   appears in that text.
2. Explanation (explain), the "Generation" step of the RAG: one proposal at a time. The
   LLM receives the brief and the ONE blend found by the retrieval, and writes one
   sentence on why it fits, in a JSON schema imposed by Ollama (structured outputs). The
   intro is fixed (vocab.py). The code checks the answer before it reaches the client:
   every cited note (1 or 2) must exist in the top / heart / base notes of the blend, the
   sentence must cite one of them, may not give the blend a note of the brief that it does
   not contain, may not name another product, and no price, delay or internal data may appear.

The LLM never chooses a blend, a price or a delay. If Ollama is down, too slow, returns
invalid JSON or an answer that fails a check, the caller falls back to the keyword rules
(extraction) or to the fixed reveal message (explanation).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from . import vocab
from .vocab import strip_accents

log = logging.getLogger("atelier.llm")

CHAT_MODEL = os.getenv("CHAT_MODEL", "qwen2.5:3b")
# no GPU on the demo machine: qwen2.5:3b can need 20-40 s for a long message
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "45"))
# a whole document gives a longer answer than a chat message
LLM_IMPORT_TIMEOUT = float(os.getenv("LLM_IMPORT_TIMEOUT", "60"))
# Explanation of the proposed blend (one blend per call, ~15 s on CPU for one sentence).
# TIME BUDGET OF ONE TURN: the site gives up after 90 s (chatTimeoutMs in designGivaudan).
# In the same turn the extraction may take up to LLM_TIMEOUT (45 s) and then the explanation
# up to EXPLAIN_TIMEOUT (40 s): 85 s at worst, plus the search. Keep
# LLM_TIMEOUT + EXPLAIN_TIMEOUT below 90 s, otherwise the site shows an error instead of
# the fixed message.
EXPLAIN_TIMEOUT = float(os.getenv("EXPLAIN_TIMEOUT", "40"))
MAX_INPUT_CHARS = 6000

LAST_PATH = {"path": None, "reason": None, "seconds": None}  # for logs / benchmark
LAST_EXPLAIN = {"path": None, "reason": None, "seconds": None}  # "llm" or "fallback", for logs / /health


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
        "edit = veut modifier son brief ; question = pose une question ; "
        "another = veut voir une autre proposition d'assemblage (la précédente ne lui convient pas).",
        "project_name (un seul) : nom du projet ou de la gamme, s'il est écrit.",
        'Format : {"champ simple": {"value": "...", "quote": "..."}, "champ liste": [{"value": "...", "quote": "..."}]}',
        'Exemple 1 : "un gel douche frais pour les sportifs, vegan" -> {"product": {"value": "Gel douche", '
        '"quote": "gel douche"}, "target": {"value": "Sportifs", "quote": "sportifs"}, "ambiance": '
        '[{"value": "Fraîcheur", "quote": "frais"}], "constraints": [{"value": "Vegan", "quote": "vegan"}]}',
        'Exemple 2 : "je préfère voir ça avec quelqu\'un de chez vous" -> {"intent": {"value": "expert", '
        '"quote": "voir ça avec quelqu\'un de chez vous"}}',
        'Exemple 3 : "vous avez autre chose ?" -> {"intent": {"value": "another", "quote": "autre chose"}}',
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
        log.warning("LLM unavailable (%s) -> keyword fallback", type(e).__name__)
        return None
    out = validate(raw, text, extra_notes)
    LAST_PATH.update(path="llm", reason=None, seconds=round(time.perf_counter() - start, 2))
    log.info("LLM extraction (%s, %.2fs)", CHAT_MODEL, LAST_PATH["seconds"])
    return out


# ----------------------------------------------------------------------------
# Explanation of ONE blend at the reveal (Generation step of the RAG)
# ----------------------------------------------------------------------------
# One proposal at a time, like an advisor: qwen2.5:3b on CPU handled two blends in one call
# badly (identical or generic sentences, 1 answer accepted out of 3). One blend per call.
BRIEF_FIELDS = ["product", "target", "ambiance", "notes", "constraints", "intensity"]
BLEND_FIELDS = ["name", "family", "top", "heart", "base", "tags"]
# A cut answer is invalid JSON -> fixed message. One sentence + 1-2 notes in the schema below is
# ~60-70 tokens (measured ~130 tokens for two blends), so 120 leaves a comfortable margin.
EXPLAIN_MAX_TOKENS = 120
EXPLAIN_MAX_NOTES = 2  # notes cited by the sentence
# Tried and removed: a JSON schema "pattern" imposing the start of the sentence (« Sa », « Son »,
# « Avec »…). Ollama applies it, but qwen2.5:3b then wrote « Sa composition… » — the same template in
# worse French (« Sa composition bois de cèdre distingue ce Gel douche en homme »).

# nothing commercial or internal may reach the client, whatever the LLM writes
# (checked on the text without accents / capitals)
_FORBIDDEN = re.compile(r"\d|€|\$|\bprix\b|\btarif|\bcout|\bdelai|\bpotentiel|\bmarge\b|\bvolume|\btonne|"
                        r"\bsemaine|\bmois\b|\bbudget|chiffre d.affaires")


def _explain_prompt() -> str:
    """ONE fixed prompt for every explanation (same reason as _system_prompt: Ollama cache)."""
    return "\n".join([
        "Tu es conseiller en parfumerie pour Givaudan Atelier. Tu expliques à un client professionnel, en une "
        "phrase, pourquoi la composition proposée correspond à son brief. Réponds UNIQUEMENT en JSON.",
        "Règles :",
        "- en français, en vouvoyant le client, ton élégant et sobre (parfumerie premium) ;",
        "- \"why\" = UNE seule phrase, vingt-cinq mots au maximum ; ne récite pas toute la pyramide ;",
        "- \"notes\" = une ou deux notes au maximum, copiées telles qu'elles apparaissent dans top, heart ou base "
        "de la composition ; privilégie celles de \"notes_du_brief_presentes\" quand il y en a ;",
        "- la phrase parle des notes PROPRES à la composition et cite au moins une des notes du champ \"notes\" ;",
        "- ne mentionne JAMAIS une note qui n'est pas dans la composition, même pour dire qu'elle est absente ;",
        "- appuie-toi UNIQUEMENT sur les notes (top = tête, heart = cœur, base = fond), la famille et les tags "
        "fournis ; n'invente aucune note ni aucun ingrédient ;",
        "- dis ce qui distingue cette composition ; ne répète pas le produit ni le brief mot pour mot ;",
        "- décris la composition avec SA famille (\"family\") et SES notes ; n'utilise JAMAIS une ambiance du brief "
        "(floral, doux, frais, boisé…) qui ne correspond ni à sa famille ni à ses notes ;",
        "- ne commence pas la phrase par « Cette composition » et n'écris pas « votre brief » ; varie le début "
        "de la phrase (une note, la famille, une sensation…) ;",
        # no example sentence on purpose: qwen2.5:3b copied the examples word for word, even
        # with fictitious notes and an explicit "never copy" rule (measured on 3 briefs)
        "- écris en français correct : accorde bien les articles avec le genre et le nombre de chaque note ;",
        "- ne nomme aucun autre produit que celui du brief ;",
        "- n'écris JAMAIS de chiffre : écris les nombres en toutes lettres ;",
        "- ne cite jamais de prix, de délai, de volume, de potentiel commercial ni de donnée interne.",
        'Format : {"why": "...", "notes": ["..."]}',
    ])


def explain_schema() -> dict:
    """JSON schema passed to Ollama's `format` (structured outputs): Ollama constrains the
    generation to it, so the answer is compact and has exactly the expected shape."""
    return {
        "type": "object",
        "properties": {
            "why": {"type": "string"},
            "notes": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": EXPLAIN_MAX_NOTES},
        },
        "required": ["why", "notes"],
    }


def _explain_input(brief: dict, blend: dict) -> str:
    # the brief's raw notes are NOT sent: the LLM copied them into blends lacking them. It only
    # receives the brief notes the code found in this blend (absent ones stay in the code, for
    # misattributed_note).
    b = {k: brief.get(k) for k in BRIEF_FIELDS if k != "notes" and brief.get(k)}
    c = {k: blend.get(k) or "" for k in BLEND_FIELDS}
    c["notes_du_brief_presentes"] = brief_notes_in_blend(brief, blend)[0]
    return json.dumps({"brief": b, "composition": c}, ensure_ascii=False)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(text or "")).strip(" .,;:!?\"'")


def note_in_blend(note, blend: dict) -> bool:
    """The note really appears (whole words, without accents / capitals) in top, heart or base of this blend."""
    if not isinstance(note, str):
        return False
    n = _norm(note)
    if len(n) < 3:
        return False
    notes_text = _norm(" , ".join(blend.get(k) or "" for k in ("top", "heart", "base")))
    return re.search(rf"(?<!\w){re.escape(n)}(?!\w)", notes_text) is not None


def note_in_sentence(note, why: str) -> bool:
    """The sentence cites this note: its head (« notes vertes » for « notes vertes (galbanum,
    feuilles) ») starts a word of the sentence, without accents / capitals."""
    if not isinstance(note, str):
        return False
    head = _norm(note.split("(")[0])
    return len(head) >= 3 and re.search(rf"(?<!\w){re.escape(head)}", _norm(why)) is not None


def _blend_notes_text(blend: dict) -> str:
    """top + heart + base without accents / capitals, compound notes reduced (« poivre rose » -> « poivre »)."""
    text = _norm(" , ".join(blend.get(k) or "" for k in ("top", "heart", "base")))
    for compound, kept in vocab.NOTE_COMPOUNDS.items():
        text = re.sub(rf"(?<!\w){re.escape(compound)}(?!\w)", kept, text)
    return text


def cites_a_blend_note(why: str, blend: dict) -> bool:
    """The sentence cites at least ONE note of the blend (top / heart / base), not necessarily one of
    its "notes" list: a whole note (« notes vertes » for « notes vertes (galbanum, feuilles) ») or a
    precise word of it (« cèdre » for « bois de cèdre »), never a vague word (« bois », « notes »)."""
    why_n = _norm(why)
    for segment in re.split(r"[,()]", _blend_notes_text(blend)):
        segment = segment.strip()
        if not segment:
            continue
        if note_in_sentence(segment, why):
            return True
        for word in segment.split():
            if len(word) >= 4 and word not in vocab.GENERIC_NOTE_WORDS \
                    and re.search(rf"(?<!\w){re.escape(word)}", why_n):
                return True
    return False


def misleading_ambiance(why: str, brief: dict, blend: dict) -> str | None:
    """An ambiance of the brief that the sentence gives to the blend although neither its family
    nor its notes support it (« floral et douce » for a resinous oriental blend)."""
    why_n = _norm(why)
    evidence = f"{_norm(blend.get('family') or '')} , {_blend_notes_text(blend)}"
    for ambiance in brief.get("ambiance") or []:
        said = vocab.AMBIANCE_TEXT_WORDS.get(ambiance)
        if not said or not re.search(rf"(?<!\w)(?:{said})", why_n):
            continue
        if not re.search(rf"(?<!\w)(?:{vocab.AMBIANCE_EVIDENCE[ambiance]})", evidence):
            return ambiance
    return None


def unconfirmed_constraint(why: str, blend: dict) -> str | None:
    """A requirement the sentence claims although it is still « à confirmer » for this blend
    (blend["toConfirm"]), found with the same words as the data (vocab.CONSTRAINT_DATA)."""
    why_n = strip_accents(why or "")
    for rx, value in vocab.CONSTRAINT_DATA:
        if value in (blend.get("toConfirm") or []) and rx.search(why_n):
            return value
    return None


def project_not_brief(why: str) -> str:
    """« votre brief » -> « votre projet » (the client speaks of a project), capital kept."""
    return re.sub(r"\b([vV])otre\s+brief\b", lambda m: f"{m.group(1)}otre projet", why, flags=re.I)


def _product_pattern(product: str) -> str:
    """« Bain & douche » -> bain (& | et) douche, singular or plural, whole words, without accents."""
    words = [re.escape(w) for w in strip_accents(product).split()]
    body = r"\s+".join(r"(?:&|et)" if w == r"\&" else w for w in words)
    return rf"(?<!\w){body}s?(?!\w)"


def other_product(why: str, brief: dict) -> str | None:
    """A product of vocab.PRODUCTS named in the sentence that is not the brief's product."""
    why_n = strip_accents(why or "")
    own = brief.get("product")
    for product in vocab.PRODUCTS:
        if product in (own, "Autre produit"):
            continue
        if re.search(_product_pattern(product), why_n):
            return product
    return None


def _note_words(note: str) -> list[str]:
    """Words that mean this brief note — the same list as Bank.score_all (vocab.NOTE_SYNONYMS)."""
    return vocab.NOTE_SYNONYMS.get(note, [strip_accents(note)])


def misattributed_note(why: str, brief: dict, blend: dict) -> str | None:
    """A note of the brief that the text gives to this blend although the blend does not contain it.

    Only the brief's NOTES are checked (never ambiance words like « fraîcheur »). In the text a
    synonym must start a word (« vert » matches « verte », not « ouverture »); in the blend the
    test is the same as in Bank.score_all.
    """
    why_n = strip_accents(why or "")
    _, absent = brief_notes_in_blend(brief, blend)
    for note in absent:
        if any(re.search(rf"(?<!\w){re.escape(w)}", why_n) for w in _note_words(note)):
            return note
    return None


def brief_notes_in_blend(brief: dict, blend: dict) -> tuple[list[str], list[str]]:
    """(brief notes this blend contains, brief notes it lacks) — computed by the code, same test
    as Bank.score_all. Sent to the LLM (Augmentation) so that it does not have to compare itself."""
    blend_n = strip_accents(" ".join(blend.get(k) or "" for k in ("top", "heart", "base")))
    present, absent = [], []
    for note in brief.get("notes") or []:
        (present if any(w in blend_n for w in _note_words(note)) else absent).append(note)
    return present, absent


def _clean_sentence(text) -> str | None:
    if not isinstance(text, str):
        return None
    t = re.sub(r"\s+", " ", text).strip()
    if not 10 <= len(t) <= 400 or _FORBIDDEN.search(strip_accents(t)):
        return None
    return t


def check_explanation(raw, blend: dict, brief: dict | None = None) -> tuple[str | None, str | None]:
    """Anti-invention checks on the answer for ONE blend, done by the code -> (sentence, None) or (None, reason)."""
    if not isinstance(raw, dict):
        return None, "JSON is not an object"
    name = blend.get("name")
    notes = raw.get("notes")
    if not isinstance(notes, list) or not notes:
        return None, f"no cited note for {name!r}"[:120]
    if len(notes) > EXPLAIN_MAX_NOTES:  # in case the schema was not applied
        return None, f"too many notes for {name!r}: {len(notes)}"[:120]
    bad = [n for n in notes if not note_in_blend(n, blend)]
    if bad:
        return None, f"note not in {name!r}: {bad[0]!r}"[:120]
    why = _clean_sentence(raw.get("why"))
    if not why:
        return None, f"invalid text for {name!r}"[:120]
    if not cites_a_blend_note(why, blend):
        return None, f"text cites no note of {name!r}"[:120]
    ambiance = misleading_ambiance(why, brief or {}, blend)
    if ambiance:
        return None, f"text gives the ambiance {ambiance!r} to {name!r}"[:120]
    product = other_product(why, brief or {})
    if product:
        return None, f"text names another product for {name!r}: {product!r}"[:120]
    wrong = misattributed_note(why, brief or {}, blend)
    if wrong:
        return None, f"text gives {wrong!r} to {name!r}"[:120]
    unconfirmed = unconfirmed_constraint(why, blend)
    if unconfirmed:
        return None, f"text claims {unconfirmed!r}, still to confirm for {name!r}"[:120]
    return project_not_brief(why), None


def _explain_call(brief: dict, blend: dict, timeout: float):
    import ollama
    r = ollama.Client(timeout=timeout).chat(
        model=CHAT_MODEL,
        messages=[{"role": "system", "content": _explain_prompt()},
                  {"role": "user", "content": _explain_input(brief, blend)}],
        format=explain_schema(),  # structured outputs: needs the ollama package >= 0.4 and Ollama >= 0.5
        options={"temperature": 0, "num_predict": EXPLAIN_MAX_TOKENS},
        keep_alive="30m",
    )
    return json.loads(r["message"]["content"])


_EXPLAIN_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="explain")


def explain(brief: dict, blend: dict | None, intro: str, timeout: float | None = None) -> str | None:
    """« intro » + empty line + the validated sentence for this blend, or None (the caller keeps
    its fixed message).

    The wait is strictly bounded by EXPLAIN_TIMEOUT: past it the answer is ignored, even if
    Ollama is still writing (the background call then stops on its own client timeout).
    """
    start = time.perf_counter()
    limit = timeout or EXPLAIN_TIMEOUT

    def done(path: str, reason: str | None = None) -> None:
        LAST_EXPLAIN.update(path=path, reason=reason, seconds=round(time.perf_counter() - start, 2))
        if path == "llm":
            log.info("Explanation path: llm (%s, %.2fs)", CHAT_MODEL, LAST_EXPLAIN["seconds"])
        else:
            log.warning("Explanation path: fallback (%s)", reason)

    if not blend:
        done("fallback", "no blend")
        return None
    try:
        raw = _EXPLAIN_POOL.submit(_explain_call, brief, blend, limit).result(timeout=limit)
    except FutureTimeout:
        done("fallback", f"timeout after {limit:g}s")
        return None
    except Exception as e:  # noqa: BLE001 — Ollama down, invalid JSON…
        done("fallback", f"{type(e).__name__}: {e}"[:200])
        return None
    why, reason = check_explanation(raw, blend, brief)
    done("llm" if why else "fallback", reason)
    return f"{intro}\n\n{why}" if why else None
