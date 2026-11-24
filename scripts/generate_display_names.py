"""Generate elegant French display names for compositions with technical names.

Fills data/display_names.json ONCE (existing entries are never overwritten, so the
file can be edited by hand). Uses the local Ollama chat model; every proposal is
checked (2-3 words, no brand, no product type, no duplicate) and a deterministic
name is used if the model gives nothing valid.

Usage:  .venv\\Scripts\\python.exe scripts\\generate_display_names.py [--all] [--model qwen2.5:3b]
        --all  also name the compositions that are not proposable (never shown today)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import llm, retrieval  # noqa: E402
from app.vocab import strip_accents  # noqa: E402

FORBIDDEN = ["givaudan", "gel", "douche", "shower", "shampo", "cream", "creme", "fabric", "conditioner", "roll",
             "masculine", "feminine", "savon", "lessive", "parfum", "bougie", "deodorant", "lotion", "skincare",
             "assouplissant", "accord", "fragrance"]
SMALL = {"de", "du", "des", "d", "la", "le", "les", "l", "et", "aux", "au", "en"}


def words(name: str) -> list[str]:
    return [w for w in re.split(r"[\s'’-]+", strip_accents(name)) if w]


def valid(name: str, taken: set[str]) -> str | None:
    """None if the name is acceptable, else the reason."""
    if not isinstance(name, str) or not name.strip():
        return "vide"
    w = words(name)
    main = [x for x in w if x not in SMALL]
    if not 2 <= len(main) <= 3 or len(w) > 5:
        return "longueur"
    if any(f in x for x in w for f in FORBIDDEN):
        return "marque ou type de produit"
    if re.search(r"\d|[A-Z]{2,}", name):
        return "code technique"
    if strip_accents(name) in taken:
        return "doublon"
    return None


def tidy(name: str) -> str:
    name = re.sub(r"\s+", " ", name.strip().strip(".\"'"))
    return name[:1].upper() + name[1:]


def ask_llm(c: retrieval.Composition, taken_names: list[str], model: str) -> list[str]:
    import ollama
    prompt = (
        "Propose 4 noms de parfum en français, élégants et évocateurs, dans le style : \"Brise de Calabre\", "
        "\"Menthe Givrée\", \"Ambre Doré\", \"Jardin de Grasse\", \"Écume Marine\".\n"
        "Règles : 2 ou 3 mots (hors petits mots comme de, du, la) ; aucune marque ; aucun type de produit "
        "(gel douche, shampooing, crème…) ; aucun code ; inspiré de la famille et des notes principales.\n"
        f"Noms déjà utilisés (interdits) : {', '.join(taken_names)}.\n"
        f"Famille : {c.family}. Notes de tête : {c.top}. Notes de cœur : {c.heart}. Notes de fond : {c.base}.\n"
        'Réponds en JSON : {"noms": ["...", "...", "...", "..."]}'
    )
    try:
        r = ollama.Client(timeout=120).chat(model=model, messages=[{"role": "user", "content": prompt}],
                                            format="json", options={"temperature": 0.4, "num_predict": 120})
        data = json.loads(r["message"]["content"])
        names = data.get("noms") or data.get("names") or []
        return [tidy(n) for n in names if isinstance(n, str)]
    except Exception as e:  # noqa: BLE001
        print(f"  LLM indisponible ({type(e).__name__}) -> nom de secours")
        return []


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--all", action="store_true")
    p.add_argument("--model", default=llm.CHAT_MODEL)
    args = p.parse_args()

    path = retrieval.DISPLAY_NAMES_JSON
    existing = retrieval.load_display_names(path)
    with open(retrieval.COMPOSITIONS_JSON, encoding="utf-8") as f:
        items = json.load(f)
    comps = [retrieval.normalize(it) for it in items]
    # names already shown to clients (fictive compositions) + names already in the file
    taken = {strip_accents(c.name) for c in comps if not retrieval.needs_display_name(c)}
    taken |= {strip_accents(e["displayName"]) for e in existing.values() if e.get("displayName")}

    for c in comps:
        if not retrieval.needs_display_name(c) or c.source_id in existing:
            continue
        if not c.proposable and not args.all:
            continue
        candidates = ask_llm(c, sorted({n.title() for n in taken}), args.model)
        chosen, source = None, "llm"
        for n in candidates:
            reason = valid(n, taken)
            if reason is None:
                chosen = n
                break
            print(f"  rejeté pour {c.source_id} : {n!r} ({reason})")
        if not chosen:
            chosen, source = retrieval.fallback_display_name(c), "secours"
        taken.add(strip_accents(chosen))
        existing[c.source_id] = {"technicalName": c.technical_name, "displayName": chosen, "source": source}
        print(f"{c.source_id}  {c.technical_name:32} -> {chosen}  ({source})")

    ordered = dict(sorted(existing.items()))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ordered, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"\n{len(ordered)} noms dans {path}")


if __name__ == "__main__":
    main()
