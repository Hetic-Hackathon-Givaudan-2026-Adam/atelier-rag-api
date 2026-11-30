"""Generation step of the RAG, one proposal at a time: the LLM explains ONE blend, the code validates.

No real Ollama: llm._explain_call (the raw Ollama answer) or ollama.Client is replaced, so the
real checks of llm.explain / llm.check_explanation run on every answer.
"""
import json
import threading

import pytest

from app import llm, main, vocab
from conftest import chat

FIXED = "Voici l'assemblage qui correspond le mieux à votre projet."
DEMO = {"firstName": "Claire", "existingClient": False, "product": "Gel douche", "target": "Sportifs",
        "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes", "Menthe", "Notes vertes"],
        "constraints": ["Naturel", "Vegan"], "intensity": "Modérée", "blends": []}
BUSINESS = {"type": "groups", "values": {"market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois"}}


def first_note(blend):
    return blend["top"].split(",")[0].split("(")[0].strip()


def good_answer(brief, blend):
    return {"why": f"Sa tête de {first_note(blend)} apporte la fraîcheur recherchée.", "notes": [first_note(blend)]}


@pytest.fixture
def llm_on(monkeypatch):
    """LLM path enabled; extraction returns nothing; explain() calls are recorded."""
    monkeypatch.setattr(main.services, "use_llm", True)
    monkeypatch.setattr(main.services.engine, "use_llm", True)
    monkeypatch.setattr(llm, "extract", lambda text, **kw: {})
    calls = []
    real_explain = llm.explain

    def spy(brief, blend, intro, **kw):
        calls.append((blend["name"], intro))
        return real_explain(brief, blend, intro, **kw)

    monkeypatch.setattr(llm, "explain", spy)
    return calls


def reveal(client):
    return chat(client, {**DEMO, "step": "business"}, BUSINESS)


# ---------------------------------------------------------------- in the conversation
def test_valid_explanation_follows_the_fixed_intro(client, llm_on, monkeypatch):
    monkeypatch.setattr(llm, "_explain_call", lambda brief, blend, timeout: good_answer(brief, blend))
    t = reveal(client)
    b = t["blends"][0]
    assert t["step"] == "reveal" and len(t["blends"]) == 1
    assert t["message"] == f"{vocab.REVEAL_INTRO}\n\nSa tête de {first_note(b)} apporte la fraîcheur recherchée."
    assert "élevé" not in t["message"] and "potentiel" not in t["message"].lower()
    assert t["projectUpdates"]["potential"] == "élevé"  # internal value unchanged
    assert llm_on == [(b["name"], vocab.REVEAL_INTRO)]
    assert client.get("/health").json()["last_explanation"]["path"] == "llm"


def test_same_blend_with_and_without_explanation(client, llm_on, monkeypatch):
    monkeypatch.setattr(llm, "_explain_call", lambda brief, blend, timeout: good_answer(brief, blend))
    with_llm = reveal(client)
    monkeypatch.setattr(main.services.engine, "use_llm", False)
    without = reveal(client)
    assert with_llm["blends"] == without["blends"] and without["message"] == FIXED
    assert set(with_llm) == set(without)


def invented_note(brief, blend):
    return {**good_answer(brief, blend), "notes": [first_note(blend), "truffe noire"]}


def price_in_text(brief, blend):
    return {**good_answer(brief, blend), "why": f"Sa note de {first_note(blend)} offre un potentiel en trois mois."}


def three_notes(brief, blend):
    notes = [n.split("(")[0].strip() for n in f"{blend['top']}, {blend['heart']}".split(",")][:3]
    return {"why": f"Sa tête de {notes[0]} apporte la fraîcheur recherchée.", "notes": notes}


def no_note_cited(brief, blend):
    return {**good_answer(brief, blend), "why": "Une fraîcheur subtile et lumineuse, très élégante."}


def other_product_named(brief, blend):
    return {**good_answer(brief, blend), "why": f"Sa note de {first_note(blend)} parfume délicatement la bougie."}


@pytest.mark.parametrize("answer, reason", [
    (invented_note, "note not in"),
    (price_in_text, "invalid text"),
    (three_notes, "too many notes"),
    (no_note_cited, "text cites no note of"),
    (other_product_named, "another product"),
    (lambda brief, blend: ["pas", "un", "objet"], "not an object"),
    (lambda brief, blend: {"why": "Une phrase sans notes.", "notes": []}, "no cited note"),
])
def test_refused_explanation_keeps_the_fixed_message(client, llm_on, monkeypatch, answer, reason):
    monkeypatch.setattr(llm, "_explain_call", lambda brief, blend, timeout: answer(brief, blend))
    t = reveal(client)
    assert t["message"] == FIXED and len(t["blends"]) == 1
    last = client.get("/health").json()["last_explanation"]
    assert last["path"] == "fallback" and reason in last["reason"]


def test_ollama_down_keeps_the_fixed_message_and_the_conversation_goes_on(client, llm_on, monkeypatch):
    def down(brief, blend, timeout):
        raise ConnectionError("Failed to connect to Ollama")
    monkeypatch.setattr(llm, "_explain_call", down)
    t = reveal(client)
    assert t["message"] == FIXED and len(t["blends"]) == 1
    assert "ConnectionError" in client.get("/health").json()["last_explanation"]["reason"]
    nxt = chat(client, {**DEMO, "step": "reveal", "blends": t["blends"]}, {"type": "text", "text": "Merci beaucoup"})
    assert nxt["step"] == "reveal"


def test_explain_wait_is_bounded_by_explain_timeout(client, llm_on, monkeypatch):
    release = threading.Event()

    def slow(brief, blend, timeout):
        release.wait(5)  # Ollama still writing
        return good_answer(brief, blend)

    monkeypatch.setattr(llm, "_explain_call", slow)
    monkeypatch.setattr(llm, "EXPLAIN_TIMEOUT", 0.2)
    try:
        t = reveal(client)
    finally:
        release.set()
    assert t["message"] == FIXED
    last = client.get("/health").json()["last_explanation"]
    assert last["path"] == "fallback" and last["reason"].startswith("timeout") and last["seconds"] < 2


def test_explain_returning_none_keeps_the_fixed_message(client, llm_on, monkeypatch):
    monkeypatch.setattr(llm, "explain", lambda brief, blend, intro, **kw: None)
    t = reveal(client)
    assert t["message"] == FIXED and len(t["blends"]) == 1


def test_llm_disabled_never_calls_explain(client, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "explain", lambda *a, **kw: calls.append(a))
    t = reveal(client)  # conftest: use_llm = False
    assert calls == [] and t["message"] == FIXED


def test_no_match_never_calls_explain(client, llm_on):
    state = {**DEMO, "step": "business", "constraints": ["Naturel", "Biodégradable"]}
    t = chat(client, state, {"type": "groups", "values": {"market": "Monde", "volume": "Plus de 10 t"}})
    assert t["noMatch"] is True and t["blends"] == []
    assert llm_on == []


def test_custom_message_never_calls_explain(client, llm_on):
    from app.engine import Detector, _Turn
    turn = _Turn(main.services.bank, Detector(use_llm=True), {}, {})
    t = turn.reveal_turn({**DEMO, "market": "Europe"}, {}, message="Message personnalisé.")
    assert llm_on == [] and t["message"] == "Message personnalisé." and len(t["blends"]) == 1


# ---------------------------------------------------------------- what is sent to Ollama
class FakeOllama:
    """ollama.Client stand-in: returns `content` as the model's answer and records the call."""
    content = ""
    calls: list = []

    def __init__(self, timeout=None):
        pass

    def chat(self, **kw):
        FakeOllama.calls.append(kw)
        return {"message": {"content": FakeOllama.content}}


@pytest.fixture
def fake_ollama(monkeypatch):
    import ollama
    FakeOllama.content, FakeOllama.calls = "", []
    monkeypatch.setattr(ollama, "Client", FakeOllama)
    return FakeOllama


def test_cut_answer_keeps_the_fixed_message(client, llm_on, fake_ollama):
    fake_ollama.content = '{"why": "Sa tête de citron apporte'
    t = reveal(client)
    assert t["message"] == FIXED and len(t["blends"]) == 1
    last = client.get("/health").json()["last_explanation"]
    assert last["path"] == "fallback" and "JSONDecodeError" in last["reason"]
    assert fake_ollama.calls[0]["options"]["num_predict"] == llm.EXPLAIN_MAX_TOKENS == 120


def test_valid_answer_through_the_ollama_client(client, llm_on, fake_ollama):
    fake_ollama.content = "pas du JSON"
    blend = reveal(client)["blends"][0]  # first turn only to know the blend (fixed message)
    fake_ollama.content = json.dumps(good_answer({}, blend), ensure_ascii=False)
    t = reveal(client)
    assert t["message"].startswith(vocab.REVEAL_INTRO + "\n\n") and first_note(blend) in t["message"]


def test_schema_and_input_sent_to_ollama(client, llm_on, fake_ollama):
    fake_ollama.content = "{}"
    t = reveal(client)
    sent = fake_ollama.calls[0]
    assert sent["format"] == llm.explain_schema() == {
        "type": "object",
        "properties": {"why": {"type": "string"},
                       "notes": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 2}},
        "required": ["why", "notes"]}
    user = json.loads(sent["messages"][1]["content"])
    assert set(user) == {"brief", "composition"} and user["composition"]["name"] == t["blends"][0]["name"]
    assert "notes" not in user["brief"] and "notes_du_brief_absentes" not in user["composition"]
    assert "potential" not in sent["messages"][1]["content"] and "market" not in user["brief"]
    assert sent["messages"][0]["content"] == llm._explain_prompt()


def test_default_explain_timeout_fits_the_site_limit():
    assert llm.EXPLAIN_TIMEOUT == 40 and llm.LLM_TIMEOUT + llm.EXPLAIN_TIMEOUT < 90


def test_system_prompt_is_fixed_has_no_example_and_speaks_of_one_blend():
    prompt = llm._explain_prompt()
    assert prompt == llm._explain_prompt()  # one prompt for every call (Ollama cache)
    assert "la composition proposée" in prompt and "deux compositions" not in prompt
    assert "exemple" not in prompt.lower() and "Sa tête de" not in prompt  # qwen2.5:3b copied the examples
    assert "SA famille" in prompt and "ne commence pas la phrase par « Cette composition »" in prompt
    assert "n'écris pas « votre brief »" in prompt
    assert "notes_du_brief_presentes" in prompt and "même pour dire qu'elle est absente" in prompt
    assert "français correct" in prompt and "ne nomme aucun autre produit" in prompt
    assert "JAMAIS de chiffre" in prompt
    assert '{"why": "...", "notes": ["..."]}' in prompt


# ---------------------------------------------------------------- the checks (real cases measured)
REAL_BRIEF = {"product": "Bougie", "ambiance": ["Fraîcheur"], "notes": ["Notes vertes", "Agrumes"],
              "constraints": ["Vegan", "Sans allergène majeur"], "intensity": "Subtile"}
PETALES = {"id": "petales-poudres", "name": "Pétales Poudrés", "family": "Floral – poudré",
           "top": "bergamote, poire", "heart": "iris, violette, rose", "base": "héliotrope, musc blanc", "tags": ""}
FIGUIER = {"id": "vert-de-figue-basilic", "name": "Figuier Basilic", "family": "Vert – aromatique",
           "top": "citron, notes vertes (galbanum, feuilles), anis",
           "heart": "feuille de figuier, basilic, jasmin, rose, clou de girofle",
           "base": "accord lacté, notes balsamiques douces", "tags": ""}


def check(raw, blend=PETALES, brief=REAL_BRIEF):
    return llm.check_explanation(raw, blend, brief)


def test_sentence_citing_a_note_really_present_is_accepted():
    why = "Sa bergamote apporte la fraîcheur demandée, adoucie par un cœur d'iris poudré."
    assert check({"why": why, "notes": ["bergamote", "iris"]}) == (why, None)


def test_real_case_notes_vertes_given_to_petales_poudres_is_refused():
    raw = {"why": "Une fraîcheur subtile grâce à sa bergamote, ses notes vertes et agrumes.", "notes": ["bergamote"]}
    assert check(raw) == (None, "text gives 'Notes vertes' to 'Pétales Poudrés'")


def test_real_case_negative_mention_is_still_refused():
    raw = {"why": "Sa bergamote apporte une fraîcheur subtile, sans notes vertes.", "notes": ["bergamote"]}
    assert check(raw) == (None, "text gives 'Notes vertes' to 'Pétales Poudrés'")


def test_real_case_sentence_citing_none_of_its_notes_is_refused():
    raw = {"why": "Pour apporter une fraîcheur subtile aux bougies.", "notes": ["bergamote", "poire"]}
    assert check(raw) == (None, "text cites no note of 'Pétales Poudrés'")


def test_real_case_other_product_is_refused():
    cedre = {"name": "Cèdre de l'Atlas", "top": "pamplemousse, cyprès", "heart": "cèdre, poivre", "base": "vétiver, ambre"}
    brief = {"product": "Gel douche", "notes": ["Bois de cèdre", "Poivre", "Cardamome"]}
    raw = {"why": "Son cœur de cèdre et de poivre enveloppe la bougie d'une douceur solaire.", "notes": ["cèdre", "poivre"]}
    assert check(raw, cedre, brief) == (None, "text names another product for \"Cèdre de l'Atlas\": 'Bougie'")


def test_a_name_or_intro_written_by_the_llm_is_ignored():
    raw = {"intro": "Veuillez permettre.", "name": "Autre nom", "why": "Sa bergamote apporte une fraîcheur douce.",
           "notes": ["bergamote"]}
    assert check(raw) == ("Sa bergamote apporte une fraîcheur douce.", None)


def test_explain_assembles_intro_and_sentence(monkeypatch):
    monkeypatch.setattr(llm, "_explain_call", lambda brief, blend, timeout: {
        "why": "Ses notes vertes et son citron offrent une fraîcheur nette.", "notes": ["notes vertes", "citron"]})
    assert llm.explain(REAL_BRIEF, FIGUIER, vocab.ANOTHER_INTRO) == (
        "Une autre proposition pour votre projet serait :\n\nSes notes vertes et son citron offrent une fraîcheur nette.")
    assert llm.explain(REAL_BRIEF, None, vocab.REVEAL_INTRO) is None and llm.LAST_EXPLAIN["reason"] == "no blend"


def test_brief_notes_present_and_absent_are_computed_by_the_code():
    assert llm.brief_notes_in_blend(REAL_BRIEF, PETALES) == (["Agrumes"], ["Notes vertes"])
    assert llm.brief_notes_in_blend(REAL_BRIEF, FIGUIER) == (["Notes vertes", "Agrumes"], [])
    sent = json.loads(llm._explain_input(REAL_BRIEF, PETALES))
    assert sent["composition"]["notes_du_brief_presentes"] == ["Agrumes"]
    assert "Notes vertes" not in json.dumps(sent, ensure_ascii=False)  # neither absent list nor raw brief notes
    assert sent["brief"] == {"product": "Bougie", "ambiance": ["Fraîcheur"],
                             "constraints": ["Vegan", "Sans allergène majeur"], "intensity": "Subtile"}


@pytest.mark.parametrize("why, ok", [
    ("Une ouverture lumineuse et une fraîcheur délicate.", True),       # « ouverture » is not « vert »
    ("Une fraîcheur poudrée, sans notes vertes mais très douce.", False),  # still gives the note: refused
    ("Un accord frais et subtil autour de la poire.", True),           # ambiance words are not checked
    ("Un cœur de rose et d'iris, très délicat.", True),               # rose is not a note of this brief
])
def test_text_check_only_looks_at_the_brief_notes(why, ok):
    assert (llm.misattributed_note(why, REAL_BRIEF, PETALES) is None) is ok


@pytest.mark.parametrize("note, why, ok", [
    ("notes vertes (galbanum, feuilles)", "Ses notes vertes lui donnent un éclat végétal.", True),  # head only
    ("Bergamote", "Sa BERGAMOTE pétillante ouvre la composition.", True),           # capitals
    ("héliotrope", "Un fond d'heliotrope tendre et poudré.", True),                  # accents
    ("poire", "Une fraîcheur lumineuse et délicate.", False),
    ("anis", "Une note de cannelle.", False),
    ("galbanum", "Ses notes vertes lui donnent un éclat végétal.", False),
    (None, "Sa bergamote.", False),
])
def test_note_in_sentence(note, why, ok):
    assert llm.note_in_sentence(note, why) is ok


@pytest.mark.parametrize("note, ok", [
    ("Galbanum", True), ("notes vertes", True), ("feuille de figuier", True), ("accord lacté", True),
    ("figue", False), ("vanille", False), ("ro", False), (None, False),
])
def test_note_in_blend(note, ok):
    assert llm.note_in_blend(note, FIGUIER) is ok


@pytest.mark.parametrize("why, product, found", [
    ("Son cèdre accompagne vos bougies parfumées.", "Gel douche", "Bougie"),             # plural
    ("Son cèdre donne du caractère à votre gel douche.", "Gel douche", None),            # its own product
    ("Son cèdre parfume la BOUGIE avec élégance.", "Bougie", None),                       # capitals
    ("Un sillage idéal pour un bain et douche.", "Gel douche", "Bain & douche"),          # « & » written « et »
    ("Une fraîcheur digne d'un déodorant.", "Bougie", "Déodorant"),                        # accents
    ("Son cèdre apporte un parfum boisé et profond.", "Bougie", None),                     # « parfum » alone
    ("Un parfum fin et poudré autour de l'iris.", "Parfum d'ambiance", "Parfum fin"),
    ("Une note savonneuse et propre.", "Bougie", None),                                    # not « savon »
    ("Un cœur de cèdre, net et lumineux.", None, None),
])
def test_other_product(why, product, found):
    assert llm.other_product(why, {"product": product} if product else {}) == found


# ---------------------------------------------------------------- « cite une note » (any note of the blend)
BAIES = {"name": "Baies Sauvages", "family": "Fruité – baies", "top": "cassis, framboise", "heart": "mûre, rose",
         "base": "bois de cèdre, musc", "tags": "Vegan"}
ENCENS = {"name": "Encens Sacré", "family": "Oriental/ambré – résineux", "top": "élémi, poivre rose",
          "heart": "encens, myrrhe", "base": "ambre, bois de cèdre", "tags": "Naturel à 90 %"}
CEDRE = {"name": "Cèdre de l'Atlas", "family": "Boisé – sec", "top": "pamplemousse, cyprès", "heart": "cèdre, poivre",
         "base": "vétiver, ambre", "tags": ""}
GEL_DOUCHE = {"product": "Gel douche", "target": "Hommes", "ambiance": ["Boisé", "Épicé"],
              "notes": ["Bois de cèdre", "Poivre", "Cardamome"], "constraints": ["Aucune"], "intensity": "Intense"}
FLORAL = {"product": "Parfum d'ambiance", "ambiance": ["Floral", "Douceur"], "notes": ["Rose", "Pivoine", "Muscs blancs"],
          "constraints": ["Naturel"], "intensity": "Subtile"}


def test_real_case_figuier_basilic_unconfirmed_requirement_is_refused():
    # measured answer: « notes vertes » is now accepted as a note of the blend, but « sans allergène
    # majeur » is still « à confirmer » for Figuier Basilic in this brief
    why = "Cette composition privilégie les notes vertes et agrumes pour offrir une fraîcheur subtile sans allergène majeur."
    to_confirm = {**FIGUIER, "toConfirm": ["Vegan", "Sans allergène majeur"]}
    assert check({"why": why, "notes": ["galbanum", "feuilles"]}, to_confirm) == (
        None, "text claims 'Sans allergène majeur', still to confirm for 'Figuier Basilic'")
    # the same sentence for a blend whose requirements are confirmed: accepted
    assert check({"why": why, "notes": ["galbanum", "feuilles"]}, FIGUIER) == (why, None)


@pytest.mark.parametrize("why, to_confirm, found", [
    ("Ses notes vertes, sans allergène majeur.", ["Sans allergène majeur"], "Sans allergène majeur"),
    ("Ses notes vertes, SANS ALLERGENE.", ["Sans allergène majeur"], "Sans allergène majeur"),
    ("Un citron vegan et lumineux.", ["Vegan"], "Vegan"),
    ("Un citron naturel et vif.", ["Naturel", "Vegan"], "Naturel"),
    ("Une formule biodégradable au citron.", ["Biodégradable"], "Biodégradable"),
    ("Un citron vegan et lumineux.", ["Naturel"], None),        # Vegan is confirmed for this blend
    ("Un citron vegan et lumineux.", [], None),                   # nothing to confirm
    ("Son citron lumineux et vif.", ["Vegan", "Naturel"], None),  # no requirement claimed
])
def test_unconfirmed_constraint(why, to_confirm, found):
    assert llm.unconfirmed_constraint(why, {**FIGUIER, "toConfirm": to_confirm}) == found


@pytest.mark.parametrize("why, expected", [
    ("Son citron répond à votre brief avec éclat.", "Son citron répond à votre projet avec éclat."),
    ("Votre brief trouve ici son citron.", "Votre projet trouve ici son citron."),
    ("Son citron sert VOTRE BRIEF.", "Son citron sert Votre projet."),     # first capital kept
    ("Son citron sert votre  brief.", "Son citron sert votre projet."),
    ("Son citron, fidèle au brief.", "Son citron, fidèle au brief."),   # only « votre brief »
    ("Son citron, briefing compris.", "Son citron, briefing compris."),
])
def test_project_not_brief(why, expected):
    assert llm.project_not_brief(why) == expected


def test_votre_brief_becomes_votre_projet_in_the_accepted_text():
    why = "Sa bergamote répond à votre brief avec une fraîcheur lumineuse."
    assert check({"why": why, "notes": ["bergamote"]}) == (
        "Sa bergamote répond à votre projet avec une fraîcheur lumineuse.", None)


def test_no_pattern_on_the_sentence_start():
    # tried: Ollama applies it, but qwen2.5:3b wrote « Sa composition… » in worse French
    assert "pattern" not in llm.explain_schema()["properties"]["why"]
    assert not hasattr(llm, "EXPLAIN_START_WORDS")


def test_real_case_baies_sauvages_is_now_accepted():
    # measured answer: « le cèdre » for the note « bois de cèdre »
    why = "Cette composition privilégie le cèdre pour offrir une touche boisée intense au gel douche homme."
    assert check({"why": why, "notes": ["bois de cèdre"]}, BAIES, GEL_DOUCHE) == (why, None)


def test_real_case_encens_sacre_floral_and_soft_is_refused():
    why = ("Cette composition subtilement floral et douce s'harmonise parfaitement avec votre parfum d'ambiance "
           "grâce à son cœur d'encens et de myrrhe.")
    assert check({"why": why, "notes": ["encens", "myrrhe"]}, ENCENS, FLORAL) == (
        None, "text gives the ambiance 'Floral' to 'Encens Sacré'")
    # without « floral », « douce » alone is refused too: nothing soft in a resinous oriental blend
    why2 = "Son cœur d'encens et de myrrhe offre une présence douce et enveloppante."
    assert check({"why": why2, "notes": ["encens"]}, ENCENS, FLORAL) == (
        None, "text gives the ambiance 'Douceur' to 'Encens Sacré'")
    # what the blend really is: accepted
    why3 = "Son cœur d'encens et de myrrhe déploie un sillage ambré et résineux."
    assert check({"why": why3, "notes": ["encens", "myrrhe"]}, ENCENS, FLORAL) == (why3, None)


@pytest.mark.parametrize("why, blend, ok", [
    ("Le cèdre domine son fond.", BAIES, True),                 # precise word of « bois de cèdre »
    ("Une touche boisée et profonde.", BAIES, False),           # « bois » alone is too vague
    ("Ses notes vertes respirent.", FIGUIER, True),             # whole note « notes vertes (…) »
    ("Une pointe de galbanum.", FIGUIER, True),                 # inside the parentheses
    ("Une note de poivre en tête.", ENCENS, True),              # « poivre rose » -> poivre
    ("Un cœur de rose.", ENCENS, False),                        # « poivre rose » is not a rose
    ("Une fraîcheur subtile et lumineuse.", PETALES, False),
    ("Un musc blanc tendre.", PETALES, True),
])
def test_cites_a_blend_note(why, blend, ok):
    assert llm.cites_a_blend_note(why, blend) is ok


@pytest.mark.parametrize("why, brief, blend, wrong", [
    ("Sa bergamote apporte une fraîcheur lumineuse.", REAL_BRIEF, PETALES, None),      # bergamote = fresh
    ("Ses notes vertes offrent une grande fraîcheur.", REAL_BRIEF, FIGUIER, None),
    ("Une fraîcheur nette autour de l'encens.", REAL_BRIEF, ENCENS, "Fraîcheur"),
    ("Son iris poudré offre une grande douceur.", FLORAL, PETALES, None),               # poudré, iris
    ("Un cœur floral de rose et d'iris.", FLORAL, PETALES, None),
    ("Un sillage floral autour de l'encens.", FLORAL, ENCENS, "Floral"),                # poivre rose ≠ flower
    ("Une framboise et une mûre fraîches.", REAL_BRIEF, BAIES, "Fraîcheur"),
    ("Sa framboise fruitée et sa fraise.", REAL_BRIEF, {**BAIES, "top": "fraise, framboise"}, None),  # fraise ≠ frais
    ("Son cèdre sec et boisé.", GEL_DOUCHE, CEDRE, None),
    ("Son poivre apporte une touche épicée.", GEL_DOUCHE, CEDRE, None),
    ("Le cèdre domine, boisé et intense.", GEL_DOUCHE, BAIES, None),                    # bois de cèdre
    ("Une touche épicée autour du cèdre.", GEL_DOUCHE, BAIES, "Épicé"),                 # no spice in Baies
    ("Un sillage floral et ambré.", GEL_DOUCHE, ENCENS, None),                          # not ambiances of this brief
])
def test_misleading_ambiance(why, brief, blend, wrong):
    assert llm.misleading_ambiance(why, brief, blend) == wrong
