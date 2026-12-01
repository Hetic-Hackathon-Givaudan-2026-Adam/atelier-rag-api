r"""Évaluation de compréhension sans catalogue ; ne modifie pas les poids du modèle.

Exemples synthétiques, distincts des données Givaudan.
Usage : .venv\Scripts\python.exe scripts/evaluate_extraction.py --model qwen3.5:4b
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import llm  # noqa: E402

CASES = [
    ("Produit et cible", "Je développe un gel douche pour les sportifs.",
     {"product": "Gel douche", "target": "Sportifs"}),
    ("Exigences", "La formule doit être vegan et naturelle.",
     {"constraints": ["Vegan", "Naturel"]}),
    ("Marché et intensité", "Je veux une senteur subtile pour le marché français.",
     {"market": "France", "intensity": "Subtile"}),
    ("Demande humaine", "Je souhaite parler à un expert.", {"intent": "expert"}),
    ("Salutation sans invention", "Bonjour", {}),
]


def discrepancies(expected, actual):
    if not expected:
        return [] if not actual else ["Informations inventées à partir d’une salutation"]
    errors = []
    for field, value in expected.items():
        found = actual.get(field)
        good = set(value).issubset(found or []) if isinstance(value, list) else found == value
        if not good:
            errors.append(f"{field} : attendu {value!r}, obtenu {found!r}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=llm.CHAT_MODEL)
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument("--limit", type=int, default=len(CASES), choices=range(1, len(CASES) + 1))
    parser.add_argument("--output", type=Path, default=Path("logs/evaluation_extraction.json"))
    args = parser.parse_args()
    models = llm.installed_models()
    if models is None or not llm.model_installed(args.model, models):
        parser.exit(2, f"Ollama indisponible ou modèle non installé : {args.model}\n")
    llm.CHAT_MODEL = args.model
    report = {"type": "evaluation_sans_entrainement", "model": args.model,
              "created_at": datetime.now(timezone.utc).isoformat(), "cases": []}
    for label, message, expected in CASES[:args.limit]:
        print(f"Test : {label}…", flush=True)
        actual = llm.extract(message, timeout=args.timeout)
        used_llm = llm.LAST_PATH["path"] == "llm"
        errors = discrepancies(expected, actual or {}) if used_llm else ["Le modèle n’a pas fourni de réponse exploitable"]
        row = {"label": label, "message": message, "expected": expected, "actual": actual,
               "runtime": dict(llm.LAST_PATH), "passed": used_llm and not errors, "errors": errors}
        report["cases"].append(row)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{'OK' if row['passed'] else 'ÉCHEC'} · {llm.LAST_PATH['seconds']} s · {actual}", flush=True)
        for error in errors:
            print(f"  {error}", flush=True)
    passed = sum(row["passed"] for row in report["cases"])
    print(f"Résultat : {passed}/{len(report['cases'])} · {args.output.resolve()}", flush=True)
    return 0 if passed == len(report["cases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
