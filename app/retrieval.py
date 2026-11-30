"""Composition bank: loading, normalisation, embeddings (Ollama bge-m3) and search.

Only compositions with proposable = "oui" (and a status that is not "à reformuler"
or "vendue") are indexed and can ever be proposed.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import vocab
from .vocab import strip_accents

log = logging.getLogger("atelier.retrieval")

DATA_DIR = Path(os.getenv("ATELIER_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
COMPOSITIONS_JSON = DATA_DIR / "compositions_parfumees.json"
REFERENTIEL_CSV = DATA_DIR / "referentiel_ingredients.csv"
CACHE_PATH = DATA_DIR / "embeddings_cache.npz"
DISPLAY_NAMES_JSON = DATA_DIR / "display_names.json"
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")

# Thresholds tuned on the real bank with bge-m3 (see README, "Seuils").
# Good briefs score 0.85-1.0 (cosine + bonuses); a brief with no usable information ~0.48.
MATCH_THRESHOLD = float(os.getenv("MATCH_THRESHOLD", "0.80"))
NO_MATCH_THRESHOLD = float(os.getenv("NO_MATCH_THRESHOLD", "0.55"))
# penalty for a composition whose constraints are unknown when the client requires some
UNKNOWN_CONSTRAINTS_PENALTY = 0.10
# STRICT_CONSTRAINTS=1: never propose a composition whose constraints are unknown
STRICT_CONSTRAINTS = os.getenv("STRICT_CONSTRAINTS", "0") == "1"

EXCLUDED_STATUSES = ("reformuler", "vendu", "retire", "indisponible", "archive")


# ----------------------------------------------------------------------------
# Normalised model
# ----------------------------------------------------------------------------
@dataclass
class Composition:
    id: str
    source_id: str
    name: str
    family: str
    top: str
    heart: str
    base: str
    tags: str
    applications: list[str]
    constraints: list[str]
    constraints_known: bool
    intensity: str | None
    proposable: bool
    status: str
    source_url: str
    search_text: str
    excluded_applications: list[str] = field(default_factory=list)
    technical_name: str = ""  # name in the data file (e.g. "Shower gel GM1006"), for the sales team
    type_source: str = ""

    def notes_text(self) -> str:
        return strip_accents(" ".join([self.top, self.heart, self.base]))

    def blend(self) -> dict:
        """The blend shape used by the site: { id, name, family, top, heart, base, tags } (+ technicalName)."""
        b = {"id": self.id, "name": self.name, "family": self.family, "top": self.top,
             "heart": self.heart, "base": self.base, "tags": self.tags}
        if self.technical_name and self.technical_name != self.name:
            b["technicalName"] = self.technical_name
        return b

    def public(self) -> dict:
        return {**self.blend(), "technicalName": self.technical_name, "applications": self.applications,
                "constraints": self.constraints, "intensity": self.intensity, "status": self.status,
                "source_url": self.source_url, "source_id": self.source_id}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", strip_accents(text)).strip("-")


def _capitalize(text: str) -> str:
    text = (text or "").strip()
    return text[:1].upper() + text[1:]


def _clean_name(name: str) -> str:
    # "Vert de figue basilic (Givaudan)" -> "Vert de figue basilic"
    return re.sub(r"\s*\(Givaudan\)\s*$", "", name or "").strip()


def _yes(value) -> bool:
    return strip_accents(str(value)).strip() in ("oui", "true", "1", "yes")


def _constraint_parts(text: str) -> list[str]:
    # "naturel à 85 %, vegan ; contient …" -> ["naturel à 85 %", "vegan"]; "inconnu" -> []
    main = (text or "").split(";")[0]
    return [p.strip() for p in main.split(",") if p.strip() and strip_accents(p.strip()) != "inconnu"]


def load_referentiel(path: Path = REFERENTIEL_CSV) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _notes_from_raw_materials(raw: str, referentiel: list[dict]) -> list[str]:
    """Ingredient names of the referentiel found in the raw-material list (no level known)."""
    raw_n = strip_accents(raw)
    found = []
    for row in referentiel:
        base = strip_accents(row["nom"].split("(")[0].strip())
        if base and base in raw_n:
            found.append(row["nom"].split("(")[0].strip())
    return found


def normalize(item: dict, referentiel: list[dict] | None = None) -> Composition:
    fields = item.get("champs_recherche", {})
    filters = item.get("filtres", {})
    meta = item.get("metadonnees", {})
    name = _clean_name(fields.get("nom_commercial") or item.get("nom") or item.get("id", ""))
    top, heart, base = (fields.get("notes_tete") or "", fields.get("notes_coeur") or "", fields.get("notes_fond") or "")
    if not (top or heart or base) and referentiel:
        # Notes are never invented: the referentiel has no head/heart/base level, so the
        # ingredients found are only logged; the pyramid stays empty.
        log.warning("No notes for %s; ingredients found: %s", item.get("id"),
                    _notes_from_raw_materials(meta.get("matieres_premieres", ""), referentiel))
    parts = _constraint_parts(filters.get("contraintes", ""))
    constraints = [value for rx, value in vocab.CONSTRAINT_DATA if any(rx.search(p) for p in parts)]
    intensity_raw = strip_accents(filters.get("intensite") or "")
    status = filters.get("statut") or ""
    proposable = _yes(filters.get("proposable", "non")) and not any(
        s in strip_accents(status) for s in EXCLUDED_STATUSES)
    family = _capitalize(fields.get("famille_olfactive") or filters.get("famille") or "")
    text = item.get("texte_recherche") or ""
    if name and name.lower() not in text.lower():
        text = f"{name}. Famille : {family}. {text}"
    return Composition(
        id=slugify(name) or slugify(item.get("id", "")),
        source_id=item.get("id", ""),
        name=name,
        family=family,
        top=top, heart=heart, base=base,
        tags=" · ".join(_capitalize(p) for p in parts),
        applications=[a.strip().lower() for a in filters.get("applications", []) if a],
        constraints=constraints,
        constraints_known=bool(parts),
        intensity=vocab.INTENSITY_DATA.get(intensity_raw),
        proposable=proposable,
        status=status,
        source_url=meta.get("source_url", ""),
        search_text=text,
        excluded_applications=[a.lower() for a in filters.get("applications_exclues", [])],
        technical_name=name,
        type_source=filters.get("type_source", ""),
    )


def needs_display_name(c: Composition) -> bool:
    """Real compositions keep a technical / English name ("Shower gel GM1006", "Mango peach")."""
    return strip_accents(c.type_source) == "reelle"


def load_display_names(path: Path = DISPLAY_NAMES_JSON) -> dict:
    """{source id: {"technicalName", "displayName"}} — written by scripts/generate_display_names.py,
    editable by hand."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


def fallback_display_name(c: Composition) -> str:
    """Deterministic name used only when data/display_names.json has no entry."""
    family = c.family.split("–")[0].strip().split("/")[0].strip()
    note = (c.top.split(",")[0] or c.heart.split(",")[0]).strip()
    return _capitalize(f"{family} {note}".strip()) or c.technical_name


def load_compositions(path: Path = COMPOSITIONS_JSON, names_path: Path = DISPLAY_NAMES_JSON
                      ) -> tuple[list[Composition], list[dict]]:
    """Returns (kept, excluded) — excluded = [{id, name, status, reason}]."""
    with open(path, encoding="utf-8") as f:
        items = json.load(f)
    try:
        referentiel = load_referentiel()
    except OSError:
        referentiel = []
    display_names = load_display_names(names_path)
    kept, excluded = [], []
    seen = set()
    for item in items:
        c = normalize(item, referentiel)
        if needs_display_name(c):
            entry = display_names.get(c.source_id) or {}
            if entry.get("displayName"):
                c.name = entry["displayName"].strip()
            elif c.proposable:
                c.name = fallback_display_name(c)
                log.warning("No display name for %s (%s): run scripts/generate_display_names.py",
                            c.source_id, c.technical_name)
        if not c.proposable:
            excluded.append({"id": c.source_id, "name": c.name, "status": c.status,
                             "reason": f"proposable = {item.get('filtres', {}).get('proposable')}, statut = {c.status}"})
            continue
        if c.id in seen:  # keep ids unique
            c.id = f"{c.id}-{slugify(c.source_id)}"
        seen.add(c.id)
        kept.append(c)
    return kept, excluded


# ----------------------------------------------------------------------------
# Embedders
# ----------------------------------------------------------------------------
def _normalize_rows(m) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    norms = np.linalg.norm(m, axis=-1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class OllamaEmbedder:
    name = EMBED_MODEL

    def __init__(self, model: str = EMBED_MODEL, timeout: float = 60.0):
        import ollama
        self.model = model
        self.name = model
        self.client = ollama.Client(timeout=timeout)

    def embed(self, texts: list[str]) -> np.ndarray:
        r = self.client.embed(model=self.model, input=texts)
        return _normalize_rows(r["embeddings"])


class LexicalEmbedder:
    """Deterministic bag-of-words hashing. Used by the tests, and as a last resort
    when Ollama embeddings are unavailable (lower quality: logged)."""
    name = "lexical"

    def __init__(self, dims: int = 1024):
        self.dims = dims

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dims), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in re.findall(r"[a-z]{3,}", strip_accents(t)):
                w = w[:6]  # crude stemming: "fraiche"/"fraicheur" share a bucket
                h = int(hashlib.md5(w.encode()).hexdigest(), 16)
                out[i, h % self.dims] += 1.0
        return _normalize_rows(out)


# ----------------------------------------------------------------------------
# Search
# ----------------------------------------------------------------------------
def required_constraints(brief: dict) -> list[str]:
    return [c for c in (brief.get("constraints") or []) if c in vocab.CONSTRAINTS]


def query_text(brief: dict) -> str:
    parts = []
    if brief.get("product"):
        parts.append(f"Produit : {brief['product']}.")
    if brief.get("target"):
        parts.append(f"Cible : {brief['target']}.")
    amb = [a for a in (brief.get("ambiance") or []) if a != "Je ne sais pas"]
    if amb:
        desc = [f"{a.lower()} ({', '.join(vocab.AMBIANCE_NOTES.get(a, [])).lower()})" for a in amb]
        parts.append(f"Ambiance : {', '.join(desc)}.")
    if brief.get("notes"):
        parts.append(f"Notes : {', '.join(brief['notes']).lower()}.")
    if brief.get("intensity"):
        parts.append(f"Intensité : {brief['intensity'].lower()}.")
    req = required_constraints(brief)
    if req:
        parts.append(f"Exigences : {', '.join(req).lower()}.")
    return " ".join(parts) or "Fragrance fraîche et polyvalente."


@dataclass
class SearchResult:
    blends: list[dict]
    scores: list[float]
    no_match: bool
    best_score: float | None
    candidates: int


class CatalogUnavailable(RuntimeError):
    pass


class Bank:
    def __init__(self, compositions: list[Composition], embedder, excluded: list[dict] | None = None,
                 cache_path: Path | None = CACHE_PATH, data_path: Path | None = COMPOSITIONS_JSON):
        self.compositions = compositions
        self.excluded = excluded or []
        self.by_id = {c.id: c for c in compositions}
        self.by_name = {c.technical_name.lower(): c for c in compositions}
        self.by_name.update({c.name.lower(): c for c in compositions})
        self.embedder = embedder
        self.embedder_name = getattr(embedder, "name", "unknown")
        self.vectors = self._vectors(cache_path, data_path)

    @classmethod
    def from_files(cls, embedder, path: Path = COMPOSITIONS_JSON, cache_path: Path | None = CACHE_PATH):
        kept, excluded = load_compositions(path)
        return cls(kept, embedder, excluded, cache_path, path)

    def _vectors(self, cache_path, data_path) -> np.ndarray:
        texts = [c.search_text for c in self.compositions]
        if not texts:
            return np.zeros((0, 1), dtype=np.float32)
        key = hashlib.sha256()
        if data_path and Path(data_path).exists():
            key.update(Path(data_path).read_bytes())
        key.update(self.embedder_name.encode())
        key.update(json.dumps(texts, ensure_ascii=False).encode())
        digest = key.hexdigest()
        use_cache = cache_path is not None and self.embedder_name != "lexical"
        if use_cache and Path(cache_path).exists():
            cache = np.load(cache_path)
            if str(cache["key"]) == digest:
                log.info("Embeddings loaded from cache (%s)", cache_path)
                return cache["vectors"]
        log.info("Computing embeddings for %d compositions with %s…", len(texts), self.embedder_name)
        vectors = self.embedder.embed(texts)
        if use_cache:
            np.savez(cache_path, vectors=vectors, key=np.array(digest))
        return vectors

    def find(self, ref) -> Composition | None:
        if isinstance(ref, dict):
            ref = ref.get("id") or ref.get("name")
        if not ref:
            return None
        return self.by_id.get(ref) or self.by_name.get(str(ref).lower())

    def score_all(self, brief: dict) -> list[tuple[Composition, float]]:
        """(composition, score) for every composition passing the hard filters."""
        q = self.embedder.embed([query_text(brief)])[0]
        sims = self.vectors @ q
        apps = vocab.PRODUCT_APPLICATIONS.get(brief.get("product") or "", [])
        notes = brief.get("notes") or []
        req = required_constraints(brief)
        out = []
        for c, sim in zip(self.compositions, sims):
            if not c.proposable:
                continue
            if apps and any(a in c.excluded_applications for a in apps):
                continue  # application explicitly excluded for this product
            if req and c.constraints_known and not all(r in c.constraints for r in req):
                continue  # a required constraint is known to be missing
            if req and not c.constraints_known and STRICT_CONSTRAINTS:
                continue
            score = float(sim)
            if apps and (any(a in c.applications for a in apps) or "polyvalent" in c.applications):
                score += 0.10
            if brief.get("intensity") and c.intensity == brief.get("intensity"):
                score += 0.05
            notes_n = c.notes_text()
            hits = sum(1 for n in notes if any(w in notes_n for w in vocab.NOTE_SYNONYMS.get(n, [strip_accents(n)])))
            score += min(0.05 * hits, 0.15)
            if req and not c.constraints_known:
                score -= UNKNOWN_CONSTRAINTS_PENALTY
            out.append((c, score))
        out.sort(key=lambda x: x[1], reverse=True)
        return out

    def search(self, brief: dict, rejected=(), liked: dict | None = None, k: int = vocab.BLENDS_SHOWN,
               exclude_ids=()) -> SearchResult:
        if not self.compositions:
            raise CatalogUnavailable("Le catalogue de compositions Givaudan est indisponible.")
        rejected_l = {str(n).lower() for n in (rejected or [])}
        scored = [(c, s) for c, s in self.score_all(brief)
                  if c.name.lower() not in rejected_l and c.technical_name.lower() not in rejected_l
                  and c.id not in exclude_ids]
        req = required_constraints(brief)
        confirmed = [x for x in scored if not req or x[0].constraints_known]
        best = scored[0][1] if scored else None
        # No match: nothing passes the filters, no composition CONFIRMS the required
        # constraints (unknown ones are only fillers), or the best score is too low.
        no_match = not scored or not confirmed or (best is not None and best < NO_MATCH_THRESHOLD)
        if no_match:
            return SearchResult([], [], True, best, len(scored))
        # the first blend always CONFIRMS the client's requirements; unknown ones only complete the list
        head = confirmed[0]
        top = [head] + [x for x in scored if x[0] is not head[0]][: k - 1]
        blends = []
        for i, (c, s) in enumerate(top):
            b = c.blend()
            if req and not c.constraints_known:
                # honesty: never presented as compliant
                b["toConfirm"] = list(req)
                note = " · ".join(f"{r} à confirmer par nos experts" for r in req)
                b["tags"] = f"{b['tags']} · {note}" if b["tags"] else note
            if i == 0 and s >= MATCH_THRESHOLD:
                b["match"] = vocab.MATCH_LABEL
            blends.append(b)
        return SearchResult(label_liked(blends, liked), [round(s, 4) for _, s in top], False, best, len(scored))


def label_liked(blends: list[dict], liked: dict | None) -> list[dict]:
    """liked = {"<blend name>": "<project name>"} -> blend["liked"] = project name."""
    liked_l = {str(k).lower(): v for k, v in (liked or {}).items()}
    out = []
    for b in blends:
        b = {k: v for k, v in b.items() if k != "liked"}
        for key in (b.get("name", ""), b.get("technicalName", "")):
            if key and key.lower() in liked_l:
                b["liked"] = liked_l[key.lower()]
                break
        out.append(b)
    return out
