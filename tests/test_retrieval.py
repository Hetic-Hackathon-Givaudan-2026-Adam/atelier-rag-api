"""Retrieval: filters, rejected / liked blends, no-match path, data normalisation."""
import pytest

from app import retrieval, vocab

BRIEFS = [
    {"product": "Gel douche", "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes"], "constraints": ["Vegan"]},
    {"product": "Parfum fin", "ambiance": ["Floral"], "notes": ["Rose", "Jasmin"], "constraints": []},
    {"product": "Bougie", "ambiance": ["Douceur", "Gourmand"], "notes": ["Vanille"], "constraints": ["Aucune"]},
    {"product": "Parfum fin", "ambiance": ["Boisé"], "notes": ["Vétiver"], "intensity": "Intense"},
    {"product": "Soin du linge", "ambiance": ["Fraîcheur"], "constraints": ["Biodégradable"]},
]


@pytest.fixture(autouse=True)
def thresholds(monkeypatch):
    monkeypatch.setattr(retrieval, "NO_MATCH_THRESHOLD", 0.0)
    monkeypatch.setattr(retrieval, "MATCH_THRESHOLD", 0.0)


def test_kept_and_excluded_counts(bank):
    assert len(bank.compositions) == 38
    assert len(bank.excluded) == 12
    statuses = {e["status"] for e in bank.excluded}
    assert statuses == {"vendue", "à reformuler"}


def test_normalised_blend_shape(bank):
    c = bank.find("brise-de-calabre")
    assert c.blend() == {"id": "brise-de-calabre", "name": "Brise de Calabre", "family": "Frais – hespéridé",
                         "top": "bergamote, citron, mandarine verte", "heart": "néroli, thé vert",
                         "base": "muscs blancs, cèdre", "tags": "Naturel à 85 % · Vegan · Conforme IFRA"}
    assert c.constraints == ["Naturel", "Vegan"] and c.intensity == "Subtile"
    assert bank.find("vert-de-figue-basilic").tags == ""  # "inconnu" -> no tag


@pytest.mark.parametrize("brief", BRIEFS)
def test_only_proposable_and_max_shown(bank, brief):
    excluded = {e["name"] for e in bank.excluded}
    r = bank.search(brief)
    assert len(r.blends) <= vocab.BLENDS_SHOWN
    assert not {b["name"] for b in r.blends} & excluded


@pytest.mark.parametrize("brief", BRIEFS)
def test_required_constraints_never_contradicted(bank, brief):
    req = retrieval.required_constraints(brief)
    for b in bank.search(brief).blends:
        c = bank.find(b["id"])
        if c.constraints_known:
            assert all(x in c.constraints for x in req), (b["name"], req)


def test_unknown_constraints_excluded_in_strict_mode(bank, monkeypatch):
    monkeypatch.setattr(retrieval, "STRICT_CONSTRAINTS", True)
    r = bank.search(BRIEFS[0])
    assert all(bank.find(b["id"]).constraints_known for b in r.blends)


def test_rejected_never_returned(bank):
    first = bank.search(BRIEFS[0]).blends
    rejected = [b["name"] for b in first]
    again = bank.search(BRIEFS[0], rejected=rejected).blends
    assert again and not {b["name"] for b in again} & set(rejected)


def test_liked_label(bank):
    name = bank.search(BRIEFS[1], k=2).blends[1]["name"]
    blends = bank.search(BRIEFS[1], liked={name: "Parfum Rose 2025"}, k=2).blends
    assert blends[1]["liked"] == "Parfum Rose 2025"
    assert "liked" not in blends[0]


def test_match_label_only_first_and_above_threshold(bank, monkeypatch):
    blends = bank.search(BRIEFS[1], k=2).blends
    assert blends[0]["match"] == "Très proche de votre brief"
    assert all("match" not in b for b in blends[1:])
    monkeypatch.setattr(retrieval, "MATCH_THRESHOLD", 99.0)
    assert "match" not in bank.search(BRIEFS[1]).blends[0]


def test_no_match_when_no_composition_confirms_constraints(bank):
    r = bank.search({"product": "Soin du linge", "ambiance": ["Fraîcheur"], "constraints": ["Naturel", "Biodégradable"]})
    assert r.no_match and r.blends == []


def test_no_match_when_score_too_low(bank, monkeypatch):
    monkeypatch.setattr(retrieval, "NO_MATCH_THRESHOLD", 99.0)
    r = bank.search(BRIEFS[1])
    assert r.no_match and r.blends == []


def test_application_bonus(bank):
    scored = dict((c.name, s) for c, s in bank.score_all({"product": "Soin du linge", "ambiance": ["Fraîcheur"]}))
    plain = dict((c.name, s) for c, s in bank.score_all({"product": "Autre produit", "ambiance": ["Fraîcheur"]}))
    # "Linge au Soleil" is made for laundry: +0.10 only when the product is "Soin du linge"
    assert scored["Linge au Soleil"] > plain["Linge au Soleil"]


# ---------------------------------------------------------------------------
# Honesty: unknown constraints are "à confirmer", never presented as compliant
# ---------------------------------------------------------------------------
def test_unknown_constraints_marked_to_confirm(bank):
    brief = {"product": "Gel douche", "ambiance": ["Fraîcheur"], "constraints": ["Naturel", "Vegan"]}
    blends = bank.search(brief, k=38).blends
    unknown = [b for b in blends if not bank.find(b["id"]).constraints_known]
    assert unknown, "the bank has compositions with unknown constraints"
    for b in unknown:
        assert b["toConfirm"] == ["Naturel", "Vegan"]
        assert b["tags"].endswith("Naturel à confirmer par nos experts · Vegan à confirmer par nos experts")
    for b in blends:
        if bank.find(b["id"]).constraints_known:
            assert "toConfirm" not in b and "à confirmer" not in b["tags"]


def test_to_confirm_never_first(bank, monkeypatch):
    brief = {"product": "Gel douche", "ambiance": ["Fraîcheur"], "constraints": ["Vegan"]}
    # make every unknown composition score higher than the confirmed ones
    monkeypatch.setattr(retrieval, "UNKNOWN_CONSTRAINTS_PENALTY", -5.0)
    r = bank.search(brief, k=3)
    assert "toConfirm" not in r.blends[0] and bank.find(r.blends[0]["id"]).constraints_known
    assert any("toConfirm" in b for b in r.blends[1:])


def test_no_to_confirm_without_requirements(bank):
    for b in bank.search({"product": "Gel douche", "ambiance": ["Fraîcheur"], "constraints": ["Aucune"]}, k=38).blends:
        assert "toConfirm" not in b


# ---------------------------------------------------------------------------
# Display names: technical names are never shown to the client
# ---------------------------------------------------------------------------
TECHNICAL = ["Vert de figue basilic", "Blueberry muffin", "Fabric conditioner LR1007", "Key Lime cream",
             "Mango peach", "Quince rum", "Shampoo HR1009", "Shower gel GM1006", "Masculine MG1006",
             "AP Roll-on UR1007"]


def test_display_names_replace_technical_names(bank):
    names = [c.name for c in bank.compositions]
    assert not set(TECHNICAL) & set(names)
    assert len(names) == len(set(names))  # no duplicate
    c = bank.find("shower-gel-gm1006")  # the id stays stable
    assert c.name == "Rosée Fruitée"
    assert c.blend()["name"] == "Rosée Fruitée" and c.blend()["technicalName"] == "Shower gel GM1006"
    assert bank.find("Shower gel GM1006") is c and bank.find("Rosée Fruitée") is c
    assert "technicalName" not in bank.find("brise-de-calabre").blend()  # already an elegant name


def test_rejected_by_display_or_technical_name(bank):
    brief = {"product": "Gel douche", "ambiance": ["Fraîcheur"]}
    for name in ("Rosée Fruitée", "Shower gel GM1006"):
        assert "Rosée Fruitée" not in [b["name"] for b in bank.search(brief, rejected=[name], k=38).blends]


@pytest.mark.skipif(not retrieval.COMPOSITIONS_JSON.exists(),
                    reason="Données Givaudan absentes de data/ : voir data/README.md")
def test_fallback_display_name_when_file_missing(tmp_path):
    kept, _ = retrieval.load_compositions(names_path=tmp_path / "absent.json")
    shown = {c.name for c in kept}
    # deterministic "family + main note" names, never the technical ones
    assert not set(TECHNICAL) & shown
    assert retrieval.fallback_display_name(next(c for c in kept if c.id == "shower-gel-gm1006")) == "Floral citron"
