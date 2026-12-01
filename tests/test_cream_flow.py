"""Deterministic dialogue checks: not measurements of Ollama accuracy."""
import json
from pathlib import Path

import pytest

from app.cream_flow import turn

CASES = json.loads((Path(__file__).parents[1] / "evaluation" / "cream_cases.json").read_text(encoding="utf-8"))


def test_cotton_candy_and_unlisted_scent_are_not_replaced_by_defaults():
    result = turn({"step": "product"}, {"type": "text", "text": "j’aimerai une creme qui sentent de la barbapapa"})
    assert result["projectUpdates"]["notes"] == ["Barbe à papa"]
    assert "ambiance" not in result["projectUpdates"]
    result = turn({"step": "product"}, {"type": "text", "text": "Une crème pour le visage qui sent l’orange"})
    assert result["projectUpdates"]["notes"] == ["Orange"]
    result = turn({"step": "constraints", "product": "Crème", "notes": ["Menthe"], "ambiance": ["Énergie"]},
                  {"type": "text", "text": "Je veux une senteur barbe à papa"})
    assert result["projectUpdates"] == {"notes": ["Barbe à papa"], "ambiance": []}


def test_body_care_card_then_cream():
    result = turn({"step": "product"}, {"type": "chips", "values": ["Soin du corps"]})
    assert result["step"] == "body-product"
    result = turn({"step": "body-product"}, {"type": "chips", "values": ["Crème"]})
    assert result["step"] == "cream-application"


def test_no_scent_exploration_and_defer_without_inventing():
    result = turn({"step": "cream-application", "notes": []}, {"type": "chips", "values": ["Visage"]})
    assert "crème pour le visage" in result["message"]
    assert "vos consommateurs" in result["message"]
    state = {"step": "ambiance", "product": "Crème pour le visage", "notes": []}
    result = turn(state, {"type": "text", "text": "Je ne sais pas"})
    assert result["step"] == "cream-explore" and not result["projectUpdates"]
    state["step"] = result["step"]
    result = turn(state, {"type": "text", "text": "Un moment de calme et de détente"})
    assert result["projectUpdates"] == {"ambiance": ["Douceur"]}
    result = turn(state, {"type": "text", "text": "À préciser plus tard"})
    assert result["step"] == "constraints" and not result["projectUpdates"]


@pytest.mark.parametrize("label,kind,word", [("Huile pour le corps", "huile", "massage"),
                                           ("Lait corporel", "lait", "lait corporel")])
def test_care_use_questions(label, kind, word):
    result = turn({"step": "body-product"}, {"type": "chips", "values": [label]})
    assert result["step"] == "care-use" and word in result["message"]
    assert result["projectUpdates"]["careKind"] == kind
    result = turn({"step": "care-use", **result["projectUpdates"]}, {"type": "text", "text": "Après la douche"})
    assert result["projectUpdates"]["careUse"] == "Après la douche"


def test_other_care_and_known_use():
    result = turn({"step": "body-product"}, {"type": "chips", "values": ["Autre soin"]})
    assert result["step"] == "care-detail"
    result = turn({"step": "care-detail"}, {"type": "text", "text": "Un baume"})
    assert result["projectUpdates"]["product"] == "Un baume"
    result = turn({"step": "product"}, {"type": "text", "text": "Une huile de massage à la vanille, vegan"})
    assert result["step"] == "cream-profile"
    assert result["projectUpdates"]["notes"] == ["Vanille"]
    assert result["projectUpdates"]["careUse"] == "Massage"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_annotated_cream_cases(case):
    result = turn(case["state"], case["input"])
    if case["expected"] is None:
        assert result is None
        return
    assert result["step"] == case["expected"]["step"]
    assert result["projectUpdates"] == case["expected"]["updates"]
