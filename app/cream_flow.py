"""Targeted cream clarification rules. This does not train model weights."""
import re

from . import vocab


def scent_notes(text):
    if re.search(r"barbapapa|barbe\s*(?:[àa]\s*)?papa", text, re.I):
        return ["Barbe à papa"]
    explicit = re.search(r"\b(?:sent(?:ent|ir|ant)?|senteur|odeur)\s+(.+)", text, re.I)
    if explicit:
        value = re.split(r"[,;.!?]|\s+(?:mais|avec|pour|sans)\s+", explicit[1], maxsplit=1, flags=re.I)[0]
        value = re.sub(r"^(?:(?:de|du|des|la|le|les|une?|[àa])\s+|[dl][’'])+", "", value, flags=re.I).strip()
        if value:
            return [value[0].upper() + value[1:]]
    notes = [value for rx, value in vocab.KEYWORDS["notes"] if rx.search(text)]
    if re.search(r"\bfraises?\b", text, re.I):
        notes.append("Fraise")
    return list(dict.fromkeys(notes))


def application(text):
    for zone, pattern in [("visage", r"\bvisage\b"), ("mains", r"\bmains?\b"),
                          ("corps", r"\bcorps\b|corporell?e?")]:
        if re.search(pattern, text, re.I):
            return zone
    return None


def product(zone):
    return "Crème pour les mains" if zone == "mains" else f"Crème pour le {zone}"


def question(state, updates=None):
    return {"step": "cream-application", "projectUpdates": updates or {}, "multiple": False,
            "message": (f"Une crème à la senteur {', '.join(state['notes'])}, c’est noté. " if state.get("notes")
                        else "Vous souhaitez créer une crème. ")
                       + "Est-elle destinée au visage, aux mains ou au corps ?",
            "chips": ["Visage", "Mains", "Corps"],
            "placeholder": "Précisez où la crème sera appliquée…"}


def profile(state, updates):
    care = {"huile": "cette huile", "lait": "ce lait corporel", "autre": "ce soin"}.get(state.get("careKind"), "cette crème")
    project_product = f"votre {state['product'].lower()}" if re.search(r"cr[èe]me", state.get("product") or "", re.I) else care
    if state.get("notes") and "Fraise" not in state["notes"]:
        return {"step": "cream-profile", "projectUpdates": updates, "multiple": False,
                "message": f"Vous avez évoqué {', '.join(state['notes'])}. Pour {care}, préférez-vous une direction fraîche, douce ou gourmande ?",
                "chips": ["Fraîcheur", "Douceur", "Gourmand", "Je ne sais pas encore"],
                "placeholder": "Décrivez le caractère que vous imaginez…"}
    if "Fraise" not in state.get("notes", []):
        return {"step": "ambiance", "projectUpdates": updates, "multiple": True,
                "message": f"Quelle direction parfumée souhaitez-vous donner à {project_product} ? Vous pouvez décrire une senteur, une ambiance ou l’expérience souhaitée pour vos consommateurs.",
                "placeholder": "Décrivez votre intention parfumée, même si elle est encore à préciser…",
                "chips": list(vocab.STEPS["ambiance"]["chips"])}
    return {"step": "cream-profile", "projectUpdates": updates, "multiple": False,
            "message": "Pour la senteur fraise, imaginez-vous un fruit frais, une note sucrée façon bonbon ou quelque chose de doux et crémeux ?",
            "chips": ["Fraise fraîche", "Fraise façon bonbon", "Fraise douce et crémeuse", "Je ne sais pas encore"],
            "placeholder": "Décrivez la fraise que vous imaginez…"}


def explore(state=None):
    care = {"huile": "cette huile", "lait": "ce lait corporel", "autre": "ce soin"}.get((state or {}).get("careKind"), "cette crème")
    return {"step": "cream-explore", "projectUpdates": {}, "multiple": False,
            "message": "Aucun souci. Quelle impression souhaitez-vous que vos consommateurs retiennent : de la douceur, de la fraîcheur, une touche gourmande ou autre chose ? Vous pouvez aussi laisser ce point à préciser plus tard.",
            "placeholder": "Ex. : un moment de calme après la douche…",
            "chips": ["Du calme et de la douceur", "De la fraîcheur", "Une touche gourmande", "À préciser plus tard"]}


def usage(text):
    for pattern, label in [(r"massage", "Massage"), (r"apr[èe]s.*douche", "Après la douche"),
                           (r"quotidien|tous les jours", "Soin quotidien")]:
        if re.search(pattern, text, re.I):
            return label
    return None


def use_question(state, updates=None):
    messages = {
        "huile": "Cette huile sera-t-elle utilisée pour un massage, après la douche ou pour un soin quotidien ?",
        "lait": "À quel moment imaginez-vous utiliser ce lait corporel : après la douche, au quotidien ou à une autre occasion ?",
    }
    return {"step": "care-use", "projectUpdates": updates or {}, "multiple": False,
            "message": messages.get(state.get("careKind"), "Comment et à quel moment ce soin sera-t-il utilisé ?"),
            "chips": ["Massage", "Après la douche", "Soin quotidien", "À préciser plus tard"],
            "placeholder": "Décrivez son usage, ou laissez ce point à préciser…"}


def start_care(state, text, kind):
    updates = {"product": text, "careKind": kind}
    notes = scent_notes(text)
    updates["notes"] = list(dict.fromkeys([*(state.get("notes") or []), *notes]))
    constraints = [value for rx, value in vocab.KEYWORDS["constraints"] if rx.search(text)]
    if constraints:
        updates["constraints"] = constraints
    known_use = usage(text)
    if known_use:
        updates["careUse"] = known_use
    next_state = {**state, **updates}
    return profile(next_state, updates) if known_use else use_question(next_state, updates)


def turn(state, inp):
    if not inp or inp.get("type") == "action":
        return None
    text = (inp.get("text") or "").strip() if inp.get("type") == "text" else " ".join(inp.get("values") or [])
    step = state.get("step")
    uncertain = bool(re.search(r"(?:je\s+)?(?:ne\s+)?sais pas|aucune id[ée]e|pas d.id[ée]e|explor|aide[rz]?|guide[rz]?", text, re.I))
    if step in ("product", "product-detail", "body-product") and re.search(r"\bhuile\b|\blait\b", text, re.I):
        return start_care(state, text, "huile" if re.search(r"\bhuile\b", text, re.I) else "lait")
    if step == "care-detail":
        if not text or text.lower() == "autre soin" or uncertain:
            return {"step": "care-detail", "projectUpdates": {},
                    "message": "Quel soin souhaitez-vous créer ? Décrivez le produit avec vos propres mots, même brièvement.", "chips": None}
        if re.search(r"\bcr[èe]me\b", text, re.I):
            return turn({**state, "step": "product"}, {"type": "text", "text": text})
        kind = "huile" if re.search(r"\bhuile\b", text, re.I) else "lait" if re.search(r"\blait\b", text, re.I) else "autre"
        return start_care(state, text, kind)
    if step == "care-use":
        updates = {} if uncertain or re.search(r"plus tard", text, re.I) else {"careUse": usage(text) or text}
        return profile({**state, **updates}, updates)
    if ((step == "ambiance" and (re.search(r"cr[èe]me", state.get("product") or "", re.I) or state.get("careKind"))) or step == "cream-profile") and uncertain:
        return explore(state)
    if step == "cream-explore":
        later = re.search(r"plus tard|pas de pr[ée]f[ée]rence|passer|passe cette", text, re.I)
        rules = [(r"fra[iî]che|\bfrais\b|tonique", "Fraîcheur"), (r"doux|douce|apais", "Douceur"),
                 (r"gourmand|vanill|sucr", "Gourmand"), (r"fleur|floral", "Floral"), (r"bois[ée]?|santal", "Boisé"),
                 (r"[ée]nerg|dynam|vitalit", "Énergie"), (r"[ée]vasion|voyage|vacances?", "Évasion"),
                 (r"sensuel|sensual", "Sensualité")]
        matches = [value for pattern, value in rules if re.search(pattern, text, re.I)]
        if re.search(r"calme|relax|repos|d[ée]tente", text, re.I) and "Douceur" not in matches:
            matches.append("Douceur")
        if not later and not matches:
            return explore(state)
        return {"step": "constraints", "projectUpdates": {"ambiance": matches} if not later and matches else {},
                "message": "Avez-vous des exigences particulières pour la fragrance de ce soin ?",
                "chips": list(vocab.STEPS["constraints"]["chips"]), "multiple": True,
                "placeholder": "Dites-moi ce qui compte pour vous, ou indiquez que vous n’avez pas d’exigence."}
    if step == "product" and text.lower() == "soin du corps":
        return {"step": "body-product", "projectUpdates": {}, "multiple": False,
                "message": "Quel soin souhaitez-vous créer ?",
                "chips": ["Crème", "Lait corporel", "Huile pour le corps", "Autre soin"],
                "placeholder": "Ex. : une crème pour les mains qui sent la fraise."}
    if step == "body-product":
        if re.search(r"\bcr[èe]me\b", text, re.I):
            return turn({**state, "step": "product"}, {"type": "text", "text": text})
        if text.lower() == "autre soin":
            return {"step": "care-detail", "projectUpdates": {}, "multiple": False,
                    "message": "Quel soin souhaitez-vous parfumer ? Décrivez-le avec vos propres mots.",
                    "placeholder": "Précisez le type de soin…", "chips": None}
        if not re.search(r"lait|huile", text, re.I):
            return turn({**state, "step": "product"}, {"type": "text", "text": "Soin du corps"})
        return start_care(state, text, "huile" if re.search(r"huile", text, re.I) else "lait")
    is_care = bool(re.search(r"cr[èe]me", state.get("product") or "", re.I) or state.get("careKind"))
    if step == "ambiance" and is_care:
        notes = scent_notes(text)
        if notes:
            updates = {"notes": list(dict.fromkeys([*(state.get("notes") or []), *notes]))}
            return profile({**state, **updates}, updates)
        ambiance = [value for value in vocab.STEPS["ambiance"]["chips"] if value.lower() in text.lower()]
        if ambiance:
            return {"step": "constraints", "projectUpdates": {"ambiance": ambiance}, "multiple": True,
                    "message": "Avez-vous des exigences particulières pour la fragrance de ce soin ?",
                    "chips": list(vocab.STEPS["constraints"]["chips"])}
        if text.strip() and not re.fullmatch(r"(oui|non|ok|d.accord)[.!]?", text, re.I):
            updates = {"notes": [text.strip()]}
            return profile({**state, **updates}, updates)
        return profile(state, {})
    if step in ("constraints", "intensity", "business", "cream-profile") and is_care and re.search(r"sent(?:ent|ir)?\b|senteur|odeur|barbapapa|barbe\s*[àa]?\s*papa", text, re.I):
        notes = scent_notes(text)
        if not notes:
            return profile(state, {})
        updates = {"notes": notes, "ambiance": []}
        return profile({**state, **updates}, updates)
    if step in ("product", "product-detail") and re.search(r"\bcr[èe]me\b", text, re.I):
        zone = application(text)
        notes = list(state.get("notes") or [])
        notes = list(dict.fromkeys([*notes, *scent_notes(text)]))
        updates = {"product": product(zone) if zone else "Crème", "notes": notes}
        constraints = [value for rx, value in vocab.KEYWORDS["constraints"] if rx.search(text)]
        if constraints:
            updates["constraints"] = constraints
        next_state = {**state, **updates}
        return profile(next_state, updates) if zone else question(next_state, updates)
    if step == "cream-application":
        zone = application(text)
        if not zone:
            return question(state)
        updates = {"product": product(zone)}
        return profile({**state, **updates}, updates)
    if step == "cream-profile":
        ambiance = next((value for pattern, value in [
            (r"bonbon|sucr|gourmand", "Gourmand"), (r"doux|douce|cr[ée]meu", "Douceur"),
            (r"fra[iî]che", "Fraîcheur")] if re.search(pattern, text, re.I)), None)
        if not ambiance and not re.search(r"ne sais pas|aucune id[ée]e", text, re.I):
            return profile(state, {})
        return {"step": "constraints", "projectUpdates": {"ambiance": [ambiance]} if ambiance else {},
                "message": "Avez-vous des exigences particulières pour la fragrance de ce soin ?",
                "chips": list(vocab.STEPS["constraints"]["chips"]), "multiple": True,
                "placeholder": "Ex. : une préférence pour des ingrédients d’origine naturelle."}
    return None
