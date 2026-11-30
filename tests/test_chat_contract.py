"""One test per turn type of getAssistantTurn() (js/assistant.js): keys and values."""
from app import vocab
from conftest import chat

ASK_KEYS = {"message", "chips", "multiple", "groups", "placeholder", "step", "projectUpdates"}
BLEND_REQUIRED = {"id", "name", "family", "top", "heart", "base", "tags"}
BLEND_ALLOWED = BLEND_REQUIRED | {"match", "liked", "toConfirm", "technicalName"}

DEMO = {"firstName": "Claire", "existingClient": False, "product": "Gel douche", "target": "Sportifs",
        "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes", "Menthe", "Notes vertes"],
        "constraints": ["Naturel", "Vegan"], "intensity": "Modérée", "market": "Europe", "volume": "1 à 10 t",
        "launch": "6 à 12 mois", "blends": []}

PROJECTS = [
    {"id": "sample-gel-douche-sport-intense", "name": "Gel douche Sport Intense", "product": "Gel douche",
     "date": "2026-11-18T10:00:00", "status": "shipped",
     "brief": {"target": "Sportifs", "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes", "Notes vertes"],
               "constraints": ["Vegan"], "intensity": "Intense", "market": "Europe", "volume": "Plus de 10 t",
               "launch": "Moins de 6 mois"},
     "blend": {"id": "brise-de-calabre", "name": "Brise de Calabre"}, "favorite": None, "blends": [],
     "potential": "élevé"},
    {"id": "sample-bougie-cocooning", "name": "Bougie Cocooning", "product": "Bougie", "date": "2026-11-15T10:00:00",
     "status": "proposed",
     "brief": {"target": "Intérieur cosy", "ambiance": ["Douceur", "Évasion"], "notes": ["Vanille", "Ambre"],
               "constraints": ["Vegan", "Biodégradable"], "intensity": "Intense", "market": "France",
               "volume": "1 à 10 t", "launch": "6 à 12 mois"},
     "blend": None, "favorite": "ambre-dore",
     "blends": [{"id": "ambre-dore", "name": "Ambre Doré", "family": "Oriental – ambré", "top": "mandarine",
                 "heart": "labdanum, benjoin", "base": "vanille, fève tonka", "tags": "Conforme IFRA"}],
     "potential": "moyen"},
    {"id": "p-3", "name": "Savon Provence", "product": "Savon", "brief": {"constraints": ["Naturel"]}},
]


def assert_blends(blends):
    assert len(blends) <= vocab.BLENDS_SHOWN
    for b in blends:
        assert BLEND_REQUIRED <= set(b) <= BLEND_ALLOWED, b


def test_first_turn_entry(client):
    t = chat(client, {"firstName": "Claire", "existingClient": False})
    assert set(t) == ASK_KEYS | {"entry"}
    assert t["entry"] is True and t["step"] == "product"
    assert t["message"] == "Bonjour Claire. Parlons de votre projet. Quel produit souhaitez-vous parfumer ?"
    assert t["chips"] == ["Parfum fin", "Soin du corps", "Bain & douche", "Maison", "Bougie", "Linge", "Autre"]
    assert t["groups"] is None and t["multiple"] is False


def test_first_turn_returning_client(client):
    t = chat(client, {"firstName": "Claire", "existingClient": True}, None, {"projects": PROJECTS})
    assert t["entryOptions"] == ["project", "chat", "import"]
    assert t["message"] == ("Bonjour Claire. Je vois que vous avez déjà travaillé avec nous sur "
                            "*Gel douche Sport Intense*, *Bougie Cocooning* et d'autres projets.")


def test_product_chip_then_ambiance(client):
    t = chat(client, {"step": "product"}, {"type": "chips", "values": ["Maison"]})
    assert set(t) == ASK_KEYS
    assert t["step"] == "ambiance" and t["projectUpdates"] == {"product": "Parfum d'ambiance"}
    assert t["multiple"] is True and t["message"] == "Quelle sensation voulez-vous offrir ?"


def test_product_free_text_keywords(client):
    t = chat(client, {"step": "product"}, {"type": "text", "text": "Un gel douche pour une gamme destinée aux sportifs"})
    assert t["projectUpdates"] == {"product": "Gel douche", "target": "Sportifs"}
    assert t["message"] == "Quelle sensation voulez-vous offrir sous la douche ?"


def test_product_free_text_llm_mocked(client, fake_llm):
    text = "On prépare un soin pour les mains"
    fake_llm({text: {"product": "Crème mains"}})
    t = chat(client, {"step": "product"}, {"type": "text", "text": text})
    assert t["projectUpdates"]["product"] == "Crème mains"


def test_ambiance_text_gives_notes(client):
    t = chat(client, {"step": "ambiance", "product": "Gel douche"},
             {"type": "text", "text": "Quelque chose de frais et tonique, avec des agrumes."})
    u = t["projectUpdates"]
    assert u["ambiance"] == ["Fraîcheur", "Énergie"]
    assert u["notes"] == ["Agrumes", "Notes vertes", "Menthe"]
    assert t["step"] == "constraints"


def test_constraints_preselected_for_returning_client(client):
    t = chat(client, {"step": "ambiance", "existingClient": True}, {"type": "chips", "values": ["Douceur"]},
             {"projects": PROJECTS})
    assert t["step"] == "constraints"
    assert t["selected"] == ["Vegan"]
    assert t["hint"] == "Pré-sélectionné comme pour vos projets précédents."


def test_no_constraint_text(client):
    t = chat(client, {"step": "constraints"}, {"type": "text", "text": "Non, aucune"})
    assert t["projectUpdates"] == {"constraints": ["Aucune"]} and t["step"] == "intensity"


def test_intensity_then_business_groups(client):
    t = chat(client, {"step": "intensity"}, {"type": "chips", "values": ["Intense"]})
    assert t["step"] == "business" and t["chips"] is None
    assert [g["key"] for g in t["groups"]] == ["market", "volume", "launch"]


def test_business_text_and_reveal(client):
    state = {**DEMO, "step": "business", "market": None, "volume": None, "launch": None}
    t = chat(client, state, {"type": "text", "text": "Europe, environ 5 tonnes, lancement dans 9 mois."})
    assert set(t) == ASK_KEYS | {"blends"}
    assert t["step"] == "reveal"
    assert t["message"] == "Voici l'assemblage qui correspond le mieux à votre projet."  # LLM off: fixed message
    u = t["projectUpdates"]
    assert (u["market"], u["volume"], u["launch"], u["potential"]) == ("Europe", "1 à 10 t", "6 à 12 mois", "élevé")
    assert "élevé" not in t["message"]  # the potential is never shown
    assert len(t["blends"]) == vocab.BLENDS_SHOWN == 1 and u["blends"] == t["blends"]
    assert u["proposedBlends"] == t["blends"]  # memory of the proposals, kept by the site
    assert_blends(t["blends"])
    assert t["blends"][0]["match"] == "Très proche de votre brief"


def test_business_groups_potential(client):
    state = {**DEMO, "step": "business"}
    t = chat(client, state, {"type": "groups", "values": {"market": "France", "volume": "Moins d'1 t",
                                                          "launch": "Plus de 12 mois"}})
    assert t["projectUpdates"]["potential"] == "faible"


def test_reveal_sample_by_text(client):
    first = chat(client, {**DEMO, "step": "business"}, {"type": "groups", "values": {"market": "Europe"}})
    state = {**DEMO, "step": "reveal", **first["projectUpdates"]}
    second = chat(client, state, {"type": "text", "text": "Vous avez autre chose ?"})
    state.update(second["projectUpdates"])
    # the card on screen is the second proposal; the client names the FIRST one, still in the chat
    old = first["blends"][0]
    assert state["blends"] != [old] and old in state["proposedBlends"]
    t = chat(client, state, {"type": "text", "text": f"Je voudrais essayer {old['name']}"})
    assert set(t) == {"message", "step", "projectUpdates", "action"}
    assert t["action"] == {"type": "sample", "blendId": old["id"]}
    assert t["message"] == f"Très bien. Voici le récapitulatif pour {old['name']}."


def test_reveal_expert_by_text(client):
    t = chat(client, {**DEMO, "step": "reveal", "existingClient": True}, {"type": "text", "text": "Je préfère parler à un expert"})
    assert t["step"] == "done" and t["projectUpdates"]["status"] == "expert"
    assert "Claire Martin" in t["message"]


def test_reveal_free_text_edit(client):
    state = {**DEMO, "step": "reveal", "constraints": ["Aucune"]}
    t = chat(client, state, {"type": "text", "text": "Je voudrais quelque chose de plus boisé"})
    assert set(t) == {"message", "step", "projectUpdates", "changed", "blends", "placeholder"}
    assert t["message"] == "C'est noté. Voici les assemblages qui correspondent à votre brief mis à jour."
    assert t["projectUpdates"]["ambiance"] == ["Boisé"] and "ambiance" in t["changed"]
    assert_blends(t["blends"])


def test_reveal_help(client):
    t = chat(client, {**DEMO, "step": "reveal"}, {"type": "text", "text": "Merci beaucoup"})
    assert t == {"message": "Vous pouvez demander un échantillon, me demander une autre proposition, ou échanger avec un expert.",
                 "step": "reveal", "projectUpdates": {}}


def test_edit_menu_and_topic(client):
    t = chat(client, {**DEMO, "step": "reveal"}, {"type": "action", "action": "edit_brief"})
    assert set(t) == {"message", "chips", "multiple", "step", "projectUpdates", "placeholder"}
    assert t["step"] == "edit" and t["chips"][-1] == "Tout reprendre"
    t = chat(client, {**DEMO, "step": "edit"}, {"type": "chips", "values": ["Intensité"]})
    assert t["step"] == "edit-intensity" and t["selected"] == ["Modérée"]
    t = chat(client, {**DEMO, "step": "edit-intensity"}, {"type": "chips", "values": ["Subtile"]})
    assert t["step"] == "reveal" and t["changed"] == ["intensity"]


def test_edit_business_selected_groups(client):
    t = chat(client, {**DEMO, "step": "edit"}, {"type": "chips", "values": ["Marché, volume et lancement"]})
    assert t["selectedGroups"] == {"market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois"}
    t = chat(client, {**DEMO, "step": "edit-business"}, {"type": "text", "text": "plutôt le monde entier, 20 tonnes"})
    assert t["projectUpdates"]["market"] == "Monde" and t["projectUpdates"]["volume"] == "Plus de 10 t"
    assert t["projectUpdates"]["potential"] == "élevé" and "potential" not in t["changed"]


def test_edit_topic_pencil(client):
    t = chat(client, {**DEMO, "step": "reveal", "ambiance": ["Boisé"]}, {"type": "action", "action": "edit_topic", "topic": "ambiance"})
    assert t["step"] == "edit-ambiance"
    assert t["message"].startswith("Modifions l'ambiance. ")
    assert "Boisé" in t["chips"] and t["chips"][-1] == "Je ne sais pas" and t["selected"] == ["Boisé"]


def test_edit_not_understood_and_restart(client):
    t = chat(client, {**DEMO, "step": "edit"}, {"type": "text", "text": "euh"})
    assert t["message"] == "Je n'ai pas bien saisi. Que souhaitez-vous modifier ?"
    t = chat(client, {**DEMO, "step": "edit"}, {"type": "chips", "values": ["Tout reprendre"]})
    assert t["step"] == "ambiance" and t["message"].startswith("Reprenons votre brief.")
    assert t["projectUpdates"]["ambiance"] == [] and t["projectUpdates"]["potential"] is None


def test_resume(client):
    state = {**DEMO, "step": "reveal", "projectName": "Gel douche Aqua",
             "blends": [{"id": "menthe-givree", "name": "Menthe Givrée", "family": "Frais – aromatique", "top": "a",
                         "heart": "b", "base": "c", "tags": "Vegan"}]}
    t = chat(client, state, {"type": "action", "action": "resume"})
    assert set(t) == {"message", "step", "projectUpdates", "recap", "resume", "blends", "placeholder"}
    assert t["message"] == "Bon retour, Claire. Voici où nous en étions pour votre projet *Gel douche Aqua*."
    assert t["blends"][0]["name"] == "Menthe Givrée"


def test_sample_action_keeps_order_number(client):
    state = {**DEMO, "step": "reveal"}
    t = chat(client, state, {"type": "action", "action": "sample", "blendId": "brise-de-calabre",
                             "orderNumber": "GA-2026-0151", "name": "Gel douche Aqua"})
    assert set(t) == {"message", "step", "projectUpdates", "confirmation"}
    assert t["confirmation"] == {"number": "GA-2026-0151", "delivery": "Livraison estimée sous 5 jours ouvrés"}
    u = t["projectUpdates"]
    assert u["orderNumber"] == "GA-2026-0151" and u["status"] == "requested" and u["projectName"] == "Gel douche Aqua"
    assert u["format"] == "Échantillon 50 ml" and u["address"] == "12 rue de la Paix, 75002 Paris"


def test_expert_action(client):
    t = chat(client, {**DEMO, "step": "reveal"}, {"type": "action", "action": "expert", "blendId": None})
    assert t == {"message": "Bien sûr. Votre brief a été transmis à l'un de nos experts. Il vous recontacte sous 48 h.",
                 "step": "done", "projectUpdates": {"status": "expert", "blend": None, "projectName": "Gel douche Énergie"}}


def test_done(client):
    t = chat(client, {**DEMO, "step": "done"}, {"type": "text", "text": "merci"})
    assert t["message"] == "Votre projet est enregistré. Vous le retrouverez dans Mes projets."


def test_start_chat(client):
    t = chat(client, {"step": None}, {"type": "action", "action": "start_chat"})
    assert set(t) == ASK_KEYS and t["message"] == "Très bien, discutons. Quel produit souhaitez-vous parfumer ?"


def test_import_validated(client):
    fields = {k: DEMO[k] for k in ("product", "target", "ambiance", "notes", "constraints", "intensity", "market")}
    fields.update(volume=None, launch=None)
    t = chat(client, {"firstName": "Claire"}, {"type": "action", "action": "import_validated", "fields": fields,
                                               "projectName": "Gel douche Aqua Sport"})
    assert set(t) == {"message", "step", "projectUpdates", "blends", "placeholder"}
    assert t["step"] == "reveal" and t["projectUpdates"]["projectName"] == "Gel douche Aqua Sport"
    assert t["projectUpdates"]["potential"] == "faible"
    assert_blends(t["blends"])


def test_choose_and_start_from_project(client):
    ctx = {"projects": PROJECTS}
    t = chat(client, {"existingClient": True}, {"type": "action", "action": "choose_project"}, ctx)
    assert set(t) == {"message", "step", "projectUpdates", "projectChoices", "placeholder"}
    choices = {c["id"]: c for c in t["projectChoices"]}
    assert choices["sample-gel-douche-sport-intense"]["blend"] == "Brise de Calabre"
    assert choices["sample-gel-douche-sport-intense"]["blendFlag"] == "choisi"
    assert choices["sample-bougie-cocooning"]["blend"] == "Ambre Doré"
    assert choices["sample-bougie-cocooning"]["blendFlag"] == "favori"

    t = chat(client, {"existingClient": True, "step": "choose-project"},
             {"type": "action", "action": "start_from_project", "projectId": "sample-gel-douche-sport-intense"}, ctx)
    assert t["step"] == "from-ambiance" and t["chips"] == ["Même ambiance", "Nouvelle direction"]
    assert t["prefilled"] == ["product", "target", "constraints", "market", "volume", "launch"]
    assert t["prefilledFrom"] == "Gel douche Sport Intense"
    u = t["projectUpdates"]
    assert u["projectName"] == "Gel douche — nouvelle version" and u["potential"] == "élevé"
    assert u["fromProject"]["intensity"] == "Intense"

    t = chat(client, {"step": "choose-project"}, {"type": "text", "text": "bougie cocooning"}, ctx)
    assert t["step"] == "from-ambiance" and t["prefilledFrom"] == "Bougie Cocooning"


def test_from_ambiance_same_then_intensity_then_reveal(client):
    state = {**DEMO, "step": "from-ambiance", "ambiance": [], "notes": [], "intensity": None,
             "fromProject": {"id": "x", "name": "X", "ambiance": ["Boisé"], "notes": ["Vétiver"], "intensity": "Intense"}}
    t = chat(client, state, {"type": "chips", "values": ["Même ambiance"]})
    assert t["step"] == "from-intensity" and t["selected"] == ["Intense"]
    assert t["projectUpdates"] == {"ambiance": ["Boisé"], "notes": ["Vétiver"]}
    state.update(step="from-intensity", ambiance=["Boisé"], notes=["Vétiver"], constraints=["Aucune"])
    t = chat(client, state, {"type": "chips", "values": ["Intense"]})
    assert t["step"] == "reveal" and "blends" in t and "potential" in t["projectUpdates"]
    assert_blends(t["blends"])


def test_from_ambiance_new_direction(client):
    state = {"step": "from-ambiance", "fromProject": {"ambiance": ["Boisé"], "notes": [], "intensity": None}}
    t = chat(client, state, {"type": "chips", "values": ["Nouvelle direction"]})
    assert t["step"] == "from-newambiance"
    t = chat(client, {**state, "step": "from-newambiance"}, {"type": "chips", "values": ["Douceur"]})
    assert t["step"] == "from-intensity" and t["projectUpdates"]["ambiance"] == ["Douceur"]
    t = chat(client, state, {"type": "text", "text": "plutôt quelque chose de floral"})
    assert t["step"] == "from-intensity" and t["projectUpdates"]["ambiance"] == ["Floral"]


def test_rejected_blends_never_in_reveal(client):
    state = {**DEMO, "step": "business"}
    ctx = {"rejectedBlends": ["Menthe Givrée", "Brise de Calabre"], "likedBlends": {}}
    t = chat(client, state, {"type": "groups", "values": {"market": "Europe"}}, ctx)
    assert not {b["name"] for b in t["blends"]} & set(ctx["rejectedBlends"])


def test_liked_label(client):
    state = {**DEMO, "step": "business"}
    first = chat(client, state, {"type": "groups", "values": {"market": "Europe"}})["blends"][0]["name"]
    t = chat(client, state, {"type": "groups", "values": {"market": "Europe"}},
             {"likedBlends": {first: "Gel douche Sport Intense"}})
    assert t["blends"][0]["liked"] == "Gel douche Sport Intense"


def test_no_match_reveal(client):
    state = {**DEMO, "step": "business", "constraints": ["Naturel", "Biodégradable"]}
    t = chat(client, state, {"type": "groups", "values": {"market": "Monde", "volume": "Plus de 10 t"}})
    assert t["step"] == "reveal" and t["blends"] == [] and t["noMatch"] is True
    assert t["message"].startswith("Aucun assemblage de notre banque ne correspond assez à votre brief.")
    assert t["projectUpdates"]["potential"] == "élevé"


def test_llm_value_without_quote_is_dropped():
    from app import llm
    raw = {"product": {"value": "Bougie", "quote": "bougie"}, "ambiance": [{"value": "Floral", "quote": "rose"},
           {"value": "Gourmand", "quote": "chocolat"}], "intensity": {"value": "Très fort", "quote": "fort"}}
    out = llm.validate(raw, "Une bougie à la rose")
    assert out == {"product": "Bougie", "ambiance": ["Floral"]}
