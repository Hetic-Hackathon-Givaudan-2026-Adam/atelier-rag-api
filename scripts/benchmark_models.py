"""Benchmark of the chat models for the LLM extraction.

Sends 5 realistic French messages to POST /atelier/chat and 1 brief import to
POST /atelier/brief/import, with each installed model among qwen2.5:3b and
qwen2.5:7b, and prints the average response time and whether the fields are right.
The API runs in-process (FastAPI TestClient) so the model can be switched.

Usage:  .venv\\Scripts\\python.exe scripts\\benchmark_models.py [--models qwen2.5:3b,qwen2.5:7b]
"""
from __future__ import annotations

import argparse
import io
import logging
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.disable(logging.WARNING)

from fastapi.testclient import TestClient  # noqa: E402

from app import llm, main  # noqa: E402

BASE = {"firstName": "Claire", "existingClient": False, "ambiance": [], "notes": [], "constraints": [], "blends": []}
DEMO = {**BASE, "product": "Gel douche", "target": "Sportifs", "ambiance": ["Énergie", "Fraîcheur"],
        "notes": ["Agrumes", "Menthe"], "constraints": ["Vegan"], "intensity": "Modérée"}

# (state, message, expected values in the response)
CASES = [
    ({**BASE, "step": "product"},
     "Nous développons un gel douche pour une nouvelle gamme destinée aux sportifs.",
     {"product": "Gel douche", "target": "Sportifs"}),
    ({**BASE, "step": "ambiance", "product": "Gel douche"},
     "On aimerait une sensation qui réveille, très fraîche, avec du pamplemousse et de la menthe.",
     {"ambiance": {"Fraîcheur", "Énergie"}, "notes": {"Agrumes", "Menthe"}}),
    ({**BASE, "step": "constraints", "product": "Gel douche"},
     "La formule doit être vegan et sans allergène majeur.",
     {"constraints": {"Vegan", "Sans allergène majeur"}}),
    ({**DEMO, "step": "business"},
     "Distribution dans toute l'Europe, environ 15 tonnes par an, lancement prévu dans 10 mois.",
     {"market": "Europe", "volume": "Plus de 10 t", "launch": "6 à 12 mois"}),
    ({**DEMO, "step": "reveal", "market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois"},
     "Est-ce que je pourrais en discuter avec un parfumeur ?",
     {"step": "done", "status": "expert"}),
]

BRIEF = ("Brief – projet Aqua Sport\nProduit : gel douche pour les sportifs, distribué en Europe.\n"
         "Ambiance : énergisante et fraîche, notes de bergamote et de menthe.\n"
         "Exigences : formule vegan et naturelle. Intensité modérée.\nVolume annuel : 5 tonnes. Lancement dans 8 mois.")
BRIEF_EXPECTED = {"product": "Gel douche", "target": "Sportifs", "market": "Europe", "intensity": "Modérée",
                  "volume": "1 à 10 t", "launch": "6 à 12 mois", "constraints": {"Vegan", "Naturel"},
                  "ambiance": {"Énergie", "Fraîcheur"}}


def value_of(turn: dict, key: str):
    if key == "step":
        return turn.get("step")
    return (turn.get("projectUpdates") or {}).get(key)


def check(got_getter, expected: dict) -> list[str]:
    errors = []
    for k, want in expected.items():
        got = got_getter(k)
        ok = (set(got or []) >= want) if isinstance(want, set) else got == want
        if not ok:
            errors.append(f"{k}: attendu {sorted(want) if isinstance(want, set) else want}, obtenu {got}")
    return errors


def docx_bytes(text: str) -> bytes:
    import docx
    d = docx.Document()
    for line in text.split("\n"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def run_model(client: TestClient, model: str) -> dict:
    llm.CHAT_MODEL = model
    t0 = time.perf_counter()
    llm.warm_up()
    print(f"\n=== {model} (chargement : {time.perf_counter() - t0:.1f} s) ===")
    times, ok, llm_ok = [], 0, 0
    for state, text, expected in CASES:
        t = time.perf_counter()
        r = client.post("/atelier/chat", json={"projectState": state, "userInput": {"type": "text", "text": text}})
        dt = time.perf_counter() - t
        times.append(dt)
        turn = r.json()
        errors = check(lambda k: value_of(turn, k), expected)
        path = llm.LAST_PATH["path"]
        ok += not errors
        llm_ok += path == "llm"
        print(f"  [{dt:5.1f} s] [{path:8}] {'OK ' if not errors else 'ERR'} {text[:60]!r}"
              + ("" if not errors else f"  -> {'; '.join(errors)}"))
    t = time.perf_counter()
    r = client.post("/atelier/brief/import", files={"file": ("Brief_Aqua_Sport.docx", docx_bytes(BRIEF))})
    dt_import = time.perf_counter() - t
    j = r.json()
    errors = check(lambda k: j["fields"].get(k), BRIEF_EXPECTED)
    print(f"  [{dt_import:5.1f} s] [{llm.LAST_PATH['path']:8}] {'OK ' if not errors else 'ERR'} import du brief "
          f"(nom : {j.get('projectName')!r})" + ("" if not errors else f"  -> {'; '.join(errors)}"))
    return {"model": model, "avg_chat": statistics.mean(times), "max_chat": max(times), "import": dt_import,
            "correct": ok + (not errors), "total": len(CASES) + 1, "llm_used": llm_ok}


def main_() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--models", default="qwen2.5:3b,qwen2.5:7b")
    args = p.parse_args()
    installed = llm.installed_models()
    if installed is None:
        print("Ollama ne répond pas. Lancez Ollama puis relancez ce script.")
        return
    results = []
    with TestClient(main.app) as client:
        main.services.engine.use_llm = True
        for model in [m.strip() for m in args.models.split(",") if m.strip()]:
            if not llm.model_installed(model, installed):
                print(f"\n=== {model} : non installé, ignoré. Pour l'installer :  ollama pull {model}")
                continue
            results.append(run_model(client, model))
    print("\n=== Résumé ===")
    for r in results:
        print(f"  {r['model']:12} conversation : {r['avg_chat']:.1f} s en moyenne (max {r['max_chat']:.1f} s) · "
              f"import : {r['import']:.1f} s · résultats corrects : {r['correct']}/{r['total']} · "
              f"LLM utilisé : {r['llm_used']}/{len(CASES)}")


if __name__ == "__main__":
    main_()
