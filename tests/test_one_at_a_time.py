"""One proposal at a time, like an advisor: 1 card, « une autre » in free text, at most 3, then an expert.

The site keeps projectUpdates.proposedBlends in its state and sends it back in projectState
(js/creer-projet.js: applyUpdates + progressFields), so the API stays stateless.
"""
import pytest

from app import llm, main, retrieval, vocab
from app.engine import keyword_detect
from conftest import chat

DEMO = {"firstName": "Claire", "existingClient": False, "product": "Gel douche", "target": "Sportifs",
        "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes", "Menthe", "Notes vertes"],
        "constraints": ["Naturel", "Vegan"], "intensity": "Modérée", "market": "Europe", "volume": "1 à 10 t",
        "launch": "6 à 12 mois", "blends": []}
ANOTHER = {"type": "text", "text": "Vous avez autre chose ?"}


def first_reveal(client):
    t = chat(client, {**DEMO, "step": "business"}, {"type": "groups", "values": {"market": "Europe"}})
    return t, {**DEMO, "step": "reveal", **t["projectUpdates"]}


def ask_another(client, state, text="Vous avez autre chose ?"):
    t = chat(client, state, {"type": "text", "text": text})
    return t, {**state, **t["projectUpdates"], "step": t["step"], **({"noMatch": True} if t.get("noMatch") else {})}


def ranking(state, k=5):
    """Ranking of Bank.search for this brief (no proposal excluded)."""
    return [b["name"] for b in main.services.bank.search(state, k=k).blends]


@pytest.fixture
def explained(monkeypatch):
    """LLM path on, extraction empty, a valid explanation for any blend."""
    monkeypatch.setattr(main.services, "use_llm", True)
    monkeypatch.setattr(main.services.engine, "use_llm", True)
    monkeypatch.setattr(llm, "extract", lambda text, **kw: {})

    def answer(brief, blend, timeout):
        note = blend["top"].split(",")[0].split("(")[0].strip()
        return {"why": f"Sa tête de {note} apporte une belle fraîcheur.", "notes": [note]}

    monkeypatch.setattr(llm, "_explain_call", answer)


# ---------------------------------------------------------------- reveal: one card
def test_reveal_returns_exactly_one_blend_with_the_fixed_intro(client, explained):
    t, state = first_reveal(client)
    assert len(t["blends"]) == 1 and vocab.BLENDS_SHOWN == 1
    assert t["message"].startswith(vocab.REVEAL_INTRO + "\n\n")
    assert t["blends"][0]["name"] == ranking(state)[0]  # the best match
    assert t["projectUpdates"]["proposedBlends"] == t["blends"]


def test_reveal_plan_b_keeps_the_fixed_sentence(client):
    t, _ = first_reveal(client)  # LLM off
    assert t["message"] == "Voici l'assemblage qui correspond le mieux à votre projet."


# ---------------------------------------------------------------- « une autre »
def test_another_gives_the_second_of_the_ranking_with_its_intro(client, explained):
    first, state = first_reveal(client)
    t, state = ask_another(client, state)
    assert t["step"] == "reveal" and len(t["blends"]) == 1
    assert t["blends"][0]["name"] == ranking(state)[1]
    assert t["message"].startswith(vocab.ANOTHER_INTRO + "\n\n") and "Sa tête de" in t["message"]
    assert t["projectUpdates"]["blends"] == t["blends"]
    assert t["projectUpdates"]["proposedBlends"] == first["blends"] + t["blends"]
    assert "noMatch" not in t


def test_another_plan_b_keeps_its_own_fixed_sentence(client):
    _, state = first_reveal(client)
    t, _ = ask_another(client, state)  # LLM off
    assert t["message"] == vocab.ANOTHER_FIXED == "Voici une autre proposition pour votre projet."


def test_another_refused_explanation_uses_the_another_plan_b(client, explained, monkeypatch):
    _, state = first_reveal(client)
    monkeypatch.setattr(llm, "_explain_call", lambda brief, blend, timeout: {"why": "Rien de précis ici.", "notes": ["x"]})
    t, _ = ask_another(client, state)
    assert t["message"] == vocab.ANOTHER_FIXED and len(t["blends"]) == 1


def test_a_proposed_blend_is_never_proposed_again(client):
    _, state = first_reveal(client)
    names = [state["blends"][0]["name"]]
    for _ in range(vocab.MAX_PROPOSALS - 1):
        t, state = ask_another(client, state)
        names.append(t["blends"][0]["name"])
    assert len(set(names)) == len(names) == vocab.MAX_PROPOSALS == 3
    assert names == ranking(state)[:3]  # in the order of the ranking
    assert [b["name"] for b in state["proposedBlends"]] == names


def test_next_proposals_may_be_to_confirm_but_never_labelled(client):
    _, state = first_reveal(client)  # DEMO requires Naturel + Vegan
    assert "toConfirm" not in state["blends"][0]  # the first proposal confirms the requirements
    later = []
    for _ in range(2):
        t, state = ask_another(client, state)
        later += t["blends"]
    assert any(b.get("toConfirm") == ["Naturel", "Vegan"] for b in later)  # « à confirmer par nos experts »
    assert all("match" not in b for b in later if b.get("toConfirm"))


def test_after_three_proposals_another_request_goes_to_the_expert(client):
    _, state = first_reveal(client)
    for _ in range(2):
        _, state = ask_another(client, state)
    t, _ = ask_another(client, state, "Je n'aime pas, vous avez d'autres propositions ?")
    assert t["message"] == vocab.MESSAGES["expertAfterProposals"]
    assert t["blends"] == [] and t["noMatch"] is True and t["step"] == "reveal"
    assert t["projectUpdates"]["blends"] == []
    assert len(t["projectUpdates"]["proposedBlends"]) == 3  # the earlier cards stay clickable


def test_no_other_blend_available_before_three_goes_to_the_expert(client, monkeypatch):
    _, state = first_reveal(client)
    monkeypatch.setattr(retrieval, "NO_MATCH_THRESHOLD", 99.0)  # nothing else passes any more
    t, _ = ask_another(client, state)
    assert t["message"] == vocab.MESSAGES["expertAfterProposals"]
    assert t["blends"] == [] and t["noMatch"] is True
    assert t["projectUpdates"]["proposedBlends"] == state["proposedBlends"]


def test_another_with_a_brief_change_is_an_edit(client):
    _, state = first_reveal(client)
    t = chat(client, {**state, "constraints": ["Aucune"]}, {"type": "text", "text": "Vous avez autre chose de plus boisé ?"})
    assert t["projectUpdates"]["ambiance"] == ["Boisé"] and "ambiance" in t["changed"]


def test_llm_intent_another_without_keyword(client, fake_llm):
    _, state = first_reveal(client)
    fake_llm({"Montrez-moi la prochaine piste": {"intent": "another"}})
    t = chat(client, state, {"type": "text", "text": "Montrez-moi la prochaine piste"})
    assert t["blends"][0]["name"] != state["blends"][0]["name"] and len(t["projectUpdates"]["proposedBlends"]) == 2


# ---------------------------------------------------------------- older projects (2 or 3 saved blends)
def test_older_project_with_three_blends_goes_to_the_expert(client):
    saved = main.services.bank.search(DEMO, k=3).blends
    t = chat(client, {**DEMO, "step": "reveal", "blends": saved}, ANOTHER)
    assert t["noMatch"] is True and t["blends"] == []
    assert t["projectUpdates"]["proposedBlends"] == saved  # the saved blends are not lost


def test_older_project_with_two_blends_gets_a_third_new_one(client):
    saved = main.services.bank.search(DEMO, k=2).blends
    t = chat(client, {**DEMO, "step": "reveal", "blends": saved}, ANOTHER)
    assert len(t["blends"]) == 1 and t["blends"][0]["id"] not in {b["id"] for b in saved}
    assert t["projectUpdates"]["proposedBlends"] == saved + t["blends"]


# ---------------------------------------------------------------- sample / expert on an earlier card
def two_proposals(client):
    first, state = first_reveal(client)
    _, state = ask_another(client, state)
    return first["blends"][0], state


def test_sample_on_an_earlier_card(client):
    old, state = two_proposals(client)
    assert state["blends"][0]["id"] != old["id"]
    t = chat(client, state, {"type": "action", "action": "sample", "blendId": old["id"], "orderNumber": "GA-2026-0001"})
    assert t["step"] == "done" and t["projectUpdates"]["blend"] == old["id"]


def test_expert_on_an_earlier_card(client):
    old, state = two_proposals(client)
    t = chat(client, state, {"type": "action", "action": "expert", "blendId": old["id"]})
    assert t["step"] == "done" and t["projectUpdates"]["blend"] == old["id"]


def test_sample_on_an_earlier_card_after_the_expert_message(client):
    old, state = two_proposals(client)
    _, state = ask_another(client, state)
    _, state = ask_another(client, state)  # 3 already shown -> expert message, blends = []
    assert state["blends"] == [] and state["noMatch"] is True
    t = chat(client, state, {"type": "action", "action": "sample", "blendId": old["id"], "orderNumber": "GA-2026-0002"})
    assert t["step"] == "done" and t["projectUpdates"]["blend"] == old["id"]


# ---------------------------------------------------------------- the intention, without false positives
@pytest.mark.parametrize("text, intent", [
    ("Vous avez autre chose ?", "another"),
    ("vous avez AUTRE CHOSE", "another"),
    ("Une autre proposition, s'il vous plaît", "another"),
    ("Pas celle-ci", "another"),
    ("Ça ne me plaît pas", "another"),
    ("ca ne me plait pas trop", "another"),
    ("Ça ne me parle pas", "another"),                         # not « parler à un expert »
    ("Je voudrais essayer autre chose", "another"),            # not a sample (« essayer »)
    ("La suivante", "another"),
    ("Vous avez d'autres assemblages ?", "another"),
    ("Je voudrais un échantillon d'une autre", "sample"),      # an explicit sample wins
    ("Je voudrais un échantillon", "sample"),
    ("Je préfère parler à un expert", "expert"),
    ("Une autre, ou sinon un expert", "expert"),               # the expert keyword wins, as before
    ("Autre", None),                                           # the product chip « Autre »
    ("C'est pour un autre produit", None),
    ("C'est pour un autre projet", None),
    ("J'ai une autre question", None),
    ("Merci beaucoup", None),
])
def test_intent_keywords(text, intent):
    assert keyword_detect(text)["intent"] == intent


def test_product_autre_is_unchanged(client):
    t = chat(client, {"step": "product"}, {"type": "chips", "values": ["Autre"]})
    assert t["projectUpdates"]["product"] == "Autre produit" and t["step"] == "ambiance"


def test_extraction_prompt_knows_the_another_intent():
    prompt = llm._system_prompt()
    assert "another = veut voir une autre proposition" in prompt
    assert '"intent": {"value": "another", "quote": "autre chose"}' in prompt
    assert "another" in vocab.INTENTS
    assert llm.validate({"intent": {"value": "another", "quote": "autre chose"}}, "Vous avez autre chose ?") == {
        "intent": "another"}
    assert llm.validate({"intent": {"value": "another", "quote": "une autre"}}, "Merci") == {}  # quote required
