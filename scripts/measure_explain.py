r"""Temporaire : mesure llm.explain() en conditions réelles, une composition par appel.

3 briefs ; pour chacun, la 1re proposition (révélation) ET la 2e (« vous avez autre chose ? »),
choisies comme dans l'API : classement de Bank.search (bge-m3), sans les compositions déjà montrées.
Même délai (EXPLAIN_TIMEOUT), même prompt, même schéma. Affiche : composition, temps, verdict,
réponse brute et texte final.
Lancer depuis atelier-rag-api :  .venv\Scripts\python.exe scripts\measure_explain.py
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import llm, retrieval, vocab  # noqa: E402

BRIEFS = {
    "Bougie fraîcheur": {"product": "Bougie", "ambiance": ["Fraîcheur"], "notes": ["Notes vertes", "Agrumes"],
                         "constraints": ["Vegan", "Sans allergène majeur"], "intensity": "Subtile"},
    "Gel douche boisé épicé": {"product": "Gel douche", "target": "Hommes", "ambiance": ["Boisé", "Épicé"],
                               "notes": ["Bois de cèdre", "Poivre", "Cardamome"], "constraints": ["Aucune"],
                               "intensity": "Intense"},
    "Parfum d'ambiance floral": {"product": "Parfum d'ambiance", "ambiance": ["Floral", "Douceur"],
                                 "notes": ["Rose", "Pivoine", "Muscs blancs"], "constraints": ["Naturel"],
                                 "intensity": "Subtile"},
}
PROPOSALS = [("1re proposition", vocab.REVEAL_INTRO, vocab.STEPS["reveal"]["message"]({})),
             ("2e proposition", vocab.ANOTHER_INTRO, vocab.ANOTHER_FIXED)]

# keep the raw answer of each call to show it (explain() only returns the validated text)
_raw_answers: list = []
_real_call = llm._explain_call


def _recording_call(brief, blend, timeout):
    raw = _real_call(brief, blend, timeout)
    _raw_answers.append(raw)
    return raw


llm._explain_call = _recording_call

print(f"Modèle : {llm.CHAT_MODEL} | délai : {llm.EXPLAIN_TIMEOUT:g} s | max tokens : {llm.EXPLAIN_MAX_TOKENS}")
bank = retrieval.Bank.from_files(retrieval.OllamaEmbedder())
summary = []
for title, brief in BRIEFS.items():
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")
    r = bank.search(brief, k=len(PROPOSALS))  # same ranking as the API: 1st = reveal, 2nd = « une autre »
    if r.no_match or not r.blends:
        print(f"Aucune composition (no_match, meilleur score {r.best_score}) : pas d'explication.")
        summary.append((title, "-", "no_match", None))
        continue
    for (label, intro, fixed), blend in zip(PROPOSALS, r.blends):
        present, _ = llm.brief_notes_in_blend(brief, blend)
        print(f"\n--- {label} : {blend['name']}")
        print(f"tête : {blend['top']} | cœur : {blend['heart']} | fond : {blend['base']}"
              f" | notes du brief présentes : {present or '-'}" + (f" | à confirmer : {blend['toConfirm']}"
                                                                    if blend.get("toConfirm") else ""))
        _raw_answers.clear()
        start = time.perf_counter()
        message = llm.explain(brief, blend, intro)
        wall = time.perf_counter() - start
        last = dict(llm.LAST_EXPLAIN)
        print(f"Temps   : {wall:.1f} s")
        print(f"Verdict : {last['path']}" + (f" ({last['reason']})" if last["reason"] else ""))
        print("Réponse brute : " + (json.dumps(_raw_answers[0], ensure_ascii=False) if _raw_answers
                                    else "(aucune : erreur ou délai dépassé)"))
        print("Texte final :")
        print(message or f"{fixed}   (plan B : texte fixe)")
        summary.append((title, label, last["path"], wall))

print(f"\n{'=' * 70}\nRésumé")
for title, label, path, wall in summary:
    print(f"- {title} / {label} : {path}" + (f" ({wall:.1f} s)" if wall is not None else ""))
ok = sum(1 for *_, path, _ in summary if path == "llm")
print(f"{ok}/{len(summary)} explications acceptées")
