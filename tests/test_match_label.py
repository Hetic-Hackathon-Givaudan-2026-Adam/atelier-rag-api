"""« Très proche de votre brief » (vocab.MATCH_LABEL) never on a blend whose requirements are « à confirmer »."""
from app import vocab
from conftest import chat

DEMO = {"firstName": "Claire", "existingClient": False, "product": "Gel douche", "target": "Sportifs",
        "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes", "Menthe", "Notes vertes"],
        "constraints": ["Naturel", "Vegan"], "intensity": "Modérée", "market": "Europe", "volume": "1 à 10 t",
        "launch": "6 à 12 mois"}

CONFIRMED = {"id": "brise-de-calabre", "name": "Brise de Calabre", "family": "Frais – hespéridé",
             "top": "bergamote, citron, mandarine verte", "heart": "néroli, thé vert", "base": "muscs blancs, cèdre",
             "tags": "Naturel à 85 % · Vegan · Conforme IFRA", "match": vocab.MATCH_LABEL}
TO_CONFIRM = {"id": "vert-de-figue-basilic", "name": "Figuier Basilic", "family": "Vert – aromatique",
              "top": "citron, notes vertes", "heart": "feuille de figuier, basilic", "base": "accord lacté",
              "tags": "Naturel à confirmer par nos experts · Vegan à confirmer par nos experts",
              "toConfirm": ["Naturel", "Vegan"]}
COMPLIANT = {"id": "menthe-givree", "name": "Menthe Givrée", "family": "Frais – aromatique",
             "top": "menthe poivrée, eucalyptus, citron vert", "heart": "concombre, feuille de violette",
             "base": "musc, vétiver", "tags": "Naturel à 90 % · Vegan"}


def resume(client, state, rejected):
    return chat(client, {**state, "step": "reveal"}, {"type": "action", "action": "resume"},
                {"rejectedBlends": rejected})["blends"]


def test_refused_first_new_first_to_confirm_has_no_label(client):
    blends = resume(client, {**DEMO, "blends": [CONFIRMED, TO_CONFIRM]}, [CONFIRMED["name"]])
    assert blends[0]["name"] == TO_CONFIRM["name"] and blends[0]["toConfirm"] == ["Naturel", "Vegan"]
    assert all("match" not in b for b in blends)
    assert len(blends) == vocab.BLENDS_SHOWN


def test_refused_first_new_first_compliant_has_the_label(client):
    blends = resume(client, {**DEMO, "blends": [CONFIRMED, COMPLIANT]}, [CONFIRMED["name"]])
    assert blends[0]["name"] == COMPLIANT["name"] and blends[0]["match"] == vocab.MATCH_LABEL
    assert all("match" not in b for b in blends[1:])


def test_empty_to_confirm_counts_as_compliant(client):
    blends = resume(client, {**DEMO, "blends": [CONFIRMED, {**COMPLIANT, "toConfirm": []}]}, [CONFIRMED["name"]])
    assert blends[0]["match"] == vocab.MATCH_LABEL


def test_no_requirement_behaviour_unchanged(client):
    state = {**DEMO, "constraints": ["Aucune"], "step": "business"}
    shown = chat(client, state, {"type": "groups", "values": {"market": "Europe"}})["blends"]
    assert all("toConfirm" not in b for b in shown)
    blends = resume(client, {**DEMO, "constraints": ["Aucune"], "blends": shown}, [shown[0]["name"]])
    assert len(blends) == vocab.BLENDS_SHOWN == 1
    assert blends[0]["name"] != shown[0]["name"] and blends[0]["match"] == vocab.MATCH_LABEL
