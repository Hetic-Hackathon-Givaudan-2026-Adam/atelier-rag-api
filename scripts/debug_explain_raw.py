r"""Temporaire : affiche la réponse BRUTE du LLM pour l'explication d'UNE composition, puis le verdict du code.

Même prompt, même `format` (schéma JSON) et même limite de tokens que llm.explain ; seul le délai
est large (180 s) pour voir la réponse même quand elle est lente.
Lancer depuis atelier-rag-api :  .venv\Scripts\python.exe scripts\debug_explain_raw.py [rang]
(rang 1 = la meilleure composition, 2 = la suivante…)
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ollama  # noqa: E402
from app import llm, retrieval  # noqa: E402

RANK = int(sys.argv[1]) if len(sys.argv) > 1 else 1
brief = {"product": "Bougie", "ambiance": ["Fraîcheur"], "notes": ["Notes vertes", "Agrumes"],
         "constraints": ["Vegan", "Sans allergène majeur"], "intensity": "Subtile"}
bank = retrieval.Bank.from_files(retrieval.OllamaEmbedder())
blends = bank.search(brief, k=RANK).blends
if len(blends) < RANK:
    sys.exit(f"Pas de composition au rang {RANK}.")
blend = blends[RANK - 1]
print(f"Composition (rang {RANK}) : {blend['name']} | tête : {blend['top']} | cœur : {blend['heart']} "
      f"| fond : {blend['base']}")
print("Message envoyé au LLM :", llm._explain_input(brief, blend))
start = time.perf_counter()
r = ollama.Client(timeout=180).chat(
    model=llm.CHAT_MODEL,
    messages=[{"role": "system", "content": llm._explain_prompt()},
              {"role": "user", "content": llm._explain_input(brief, blend)}],
    format=llm.explain_schema(),
    options={"temperature": 0, "num_predict": llm.EXPLAIN_MAX_TOKENS},
)
content = r["message"]["content"]
print(f"Temps : {time.perf_counter() - start:.1f} s | tokens produits : {r.get('eval_count')} "
      f"/ limite {llm.EXPLAIN_MAX_TOKENS} | caractères : {len(content)}")
print("----- RÉPONSE BRUTE -----")
print(content[:3000])
print("----- VERDICT DU CODE (check_explanation) -----")
try:
    raw = json.loads(content)
except json.JSONDecodeError as e:
    print(f"REFUSÉE : JSON invalide ({e}) -> plan B")
else:
    why, reason = llm.check_explanation(raw, blend, brief)
    print(f"ACCEPTÉE : {why}" if why else f"REFUSÉE : {reason} -> plan B")
