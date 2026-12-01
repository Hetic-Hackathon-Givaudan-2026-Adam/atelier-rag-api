"""Allowed values, keyword rules, step templates and the potential rule.

Ported from js/scenario.js of the site (designGivaudan). The French texts are the
exact texts shown to the client. Everything the LLM extracts is validated
against the lists defined here.
"""
from __future__ import annotations

import re
import unicodedata

I = re.IGNORECASE


def strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFD", text or "")
    return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


# ----------------------------------------------------------------------------
# Steps of the main scenario (same messages, chips and placeholders as the site)
# ----------------------------------------------------------------------------
def _product_message(s: dict) -> str:
    name = s.get("firstName")
    hello = f"Bonjour {name}." if name else "Bonjour."
    return f"{hello} Parlons de votre projet. Quel produit souhaitez-vous parfumer ?"


def _ambiance_message(s: dict) -> str:
    if re.search(r"douche", s.get("product") or "", I):
        return "Quelle sensation voulez-vous offrir sous la douche ?"
    return "Quelle sensation voulez-vous offrir ?"


DEFAULT_PLACEHOLDER = "Décrivez votre projet…"

STEPS: dict[str, dict] = {
    "product": {
        "message": _product_message,
        "chips": ["Parfum", "Soin du corps", "Bain & douche", "Maison", "Linge", "Autre"],
        "multiple": False,
        "placeholder": "Ex. : Un gel douche pour une nouvelle gamme destinée aux sportifs.",
    },
    "ambiance": {
        "message": _ambiance_message,
        "chips": ["Fraîcheur", "Énergie", "Douceur", "Évasion", "Sensualité", "Je ne sais pas"],
        "multiple": True,
        "placeholder": "Ex. : Quelque chose de frais et tonique, avec des agrumes.",
    },
    "constraints": {
        "message": lambda s: "Avez-vous des exigences particulières ?",
        "chips": ["Naturel", "Vegan", "Sans allergène majeur", "Biodégradable", "Aucune"],
        "multiple": True,
        "placeholder": "Ex. : Une formule naturelle et vegan.",
    },
    "intensity": {
        "message": lambda s: "Quelle intensité recherchez-vous ?",
        "chips": ["Subtile", "Modérée", "Intense"],
        "multiple": False,
        "placeholder": DEFAULT_PLACEHOLDER,
    },
    "business": {
        "message": lambda s: "Dernière étape pour préparer votre échantillon :",
        "groups": [
            {"key": "market", "label": "Marché", "chips": ["France", "Europe", "Monde"]},
            {"key": "volume", "label": "Volume annuel estimé", "chips": ["Moins d'1 t", "1 à 10 t", "Plus de 10 t"]},
            {"key": "launch", "label": "Lancement", "chips": ["Moins de 6 mois", "6 à 12 mois", "Plus de 12 mois"]},
        ],
        "placeholder": "Ex. : Europe, environ 5 tonnes, lancement dans 9 mois.",
    },
    "reveal": {
        # fixed message (plan B) when the LLM explanation is unavailable or refused
        "message": lambda s: "Voici l'assemblage qui correspond le mieux à votre projet.",
        "placeholder": "Une question ? Ou une autre proposition ?",
    },
}

ORDER = ["product", "ambiance", "constraints", "intensity", "business", "reveal"]

# One proposal at a time, like an advisor: ONE card per reveal (the best match), then the client
# can ask for another one in free text ("vous avez autre chose ?"), up to MAX_PROPOSALS, then an
# expert. On a PC without a GPU, qwen2.5:3b explains one blend well, not two at once.
BLENDS_SHOWN = 1
MAX_PROPOSALS = 3

# Intros of the explained proposal (written by the code; the LLM only writes the sentence after).
# Plan B: the same sentence, ending with a period, without generated text.
REVEAL_INTRO = "Voici l'assemblage qui correspond le mieux à votre projet :"
ANOTHER_INTRO = "Une autre proposition pour votre projet serait :"
ANOTHER_FIXED = "Voici une autre proposition pour votre projet."

# defaults used when a free-text answer gives no usable keyword (same as the site)
DEFAULTS = {
    "product": "Gel douche",
    "ambiance": ["Énergie", "Fraîcheur"],
    "constraints": ["Naturel", "Vegan"],
    "intensity": "Modérée",
    "market": "Europe",
    "volume": "1 à 10 t",
    "launch": "6 à 12 mois",
}

# product chips -> label shown on the project card
PRODUCT_CHIPS = {
    "Parfum": "Parfum fin",
    "Parfum fin": "Parfum fin",
    "Soin du corps": "Soin du corps",
    "Bain & douche": "Bain & douche",
    "Maison": "Parfum d'ambiance",
    "Bougie": "Bougie",
    "Linge": "Soin du linge",
    "Autre": "Autre produit",
}

# ----------------------------------------------------------------------------
# Keyword dictionaries: (regex, value). First match wins for single values.
# ----------------------------------------------------------------------------
def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, I)


KEYWORDS: dict[str, list[tuple[re.Pattern, str]]] = {
    "product": [
        (_rx(r"gel[s]? douche|douche"), "Gel douche"),
        (_rx(r"shamp"), "Shampooing"),
        (_rx(r"savon"), "Savon"),
        (_rx(r"bain"), "Bain & douche"),
        (_rx(r"bougie"), "Bougie"),
        (_rx(r"lessive|adoucissant|assouplissant|linge"), "Soin du linge"),
        (_rx(r"diffuseur|ambiance|maison|spray d.int"), "Parfum d'ambiance"),
        (_rx(r"d[ée]odorant"), "Déodorant"),
        (_rx(r"cr[èe]me (pour les )?mains"), "Crème mains"),
        (_rx(r"cr[èe]me|lotion|lait|soin"), "Soin du corps"),
        (_rx(r"eau de (parfum|toilette)|parfum fin|parfum"), "Parfum fin"),
    ],
    "target": [
        (_rx(r"sporti|sport"), "Sportifs"),
        (_rx(r"b[ée]b[ée]|enfant"), "Enfants"),
        (_rx(r"\bados?\b|jeune"), "Jeunes adultes"),
        (_rx(r"homme|masculin"), "Hommes"),
        (_rx(r"femme|f[ée]minin"), "Femmes"),
        (_rx(r"senior"), "Seniors"),
        (_rx(r"famil"), "Familles"),
    ],
    "ambiance": [
        (_rx(r"fra[iî]ch|frais|givr|agrume|citron|bergamote|marin|\bmer\b|oc[ée]an"), "Fraîcheur"),
        (_rx(r"[ée]nerg|tonique|dynam|vitalit|r[ée]veil|boost"), "Énergie"),
        (_rx(r"doux|douce|douceur|cocoon|r[ée]confort|apais"), "Douceur"),
        (_rx(r"[ée]vasion|voyage|exoti|vacance|soleil|\b[ée]t[ée]\b"), "Évasion"),
        (_rx(r"sensuel|s[ée]duct|chaleur|envo[uû]t"), "Sensualité"),
        (_rx(r"bois|c[eè]dre|santal|v[ée]tiver"), "Boisé"),
        (_rx(r"floral|fleur|\brose\b|jasmin|pivoine"), "Floral"),
        (_rx(r"gourmand|vanill|caramel|sucr"), "Gourmand"),
        (_rx(r"[ée]pic|cannelle|poivr"), "Épicé"),
        (_rx(r"ambr[ée]|oriental|r[ée]sine|encens"), "Ambré"),
    ],
    "constraints": [
        (_rx(r"naturel|nature\b|\bbio\b|biologique"), "Naturel"),
        (_rx(r"vegan|v[ée]g[ée]tal"), "Vegan"),
        (_rx(r"allerg"), "Sans allergène majeur"),
        (_rx(r"biod[ée]grad"), "Biodégradable"),
    ],
    "intensity": [
        (_rx(r"subtil|l[ée]g[eè]r|discr[eè]t|d[ée]licat"), "Subtile"),
        (_rx(r"intens|\bfort|puissant|marqu[ée]"), "Intense"),
        (_rx(r"mod[ée]r|moyen|[ée]quilibr|normal"), "Modérée"),
    ],
    "market": [
        (_rx(r"monde|international|global|export"), "Monde"),
        (_rx(r"europ"), "Europe"),
        (_rx(r"france|fran[cç]ais|national"), "France"),
    ],
    # notes mentioned directly in free text
    "notes": [
        (_rx(r"agrume|citron|bergamote|orange|pamplemousse|mandarine"), "Agrumes"),
        (_rx(r"menthe"), "Menthe"),
        (_rx(r"\bverte?s?\b|herbe|feuille"), "Notes vertes"),
        (_rx(r"marin|\bmer\b|oc[ée]an"), "Notes marines"),
        (_rx(r"vanill"), "Vanille"),
        (_rx(r"c[eè]dre"), "Bois de cèdre"),
        (_rx(r"santal"), "Santal"),
        (_rx(r"v[ée]tiver"), "Vétiver"),
        (_rx(r"\brose\b"), "Rose"),
        (_rx(r"jasmin"), "Jasmin"),
        (_rx(r"caramel"), "Caramel"),
        (_rx(r"cannelle"), "Cannelle"),
        (_rx(r"musc"), "Muscs blancs"),
    ],
}
NO_CONSTRAINT = _rx(r"\b(aucune?|rien|pas d.exigence|non)\b")

# ambiance -> notes shown in "Notes pressenties"
AMBIANCE_NOTES = {
    "Énergie": ["Agrumes", "Menthe"],
    "Fraîcheur": ["Notes vertes", "Agrumes"],
    "Douceur": ["Muscs blancs", "Fleur de coton", "Vanille"],
    "Évasion": ["Notes marines", "Fruits exotiques", "Fleur de tiaré"],
    "Sensualité": ["Ambre", "Bois de santal", "Vanille"],
    "Boisé": ["Bois de cèdre", "Vétiver", "Santal"],
    "Floral": ["Rose", "Jasmin", "Pivoine"],
    "Gourmand": ["Vanille", "Caramel", "Fève tonka"],
    "Épicé": ["Cannelle", "Cardamome", "Poivre"],
    "Ambré": ["Ambre", "Benjoin", "Vanille"],
    "Je ne sais pas": ["Agrumes", "Muscs blancs"],
}
MAX_NOTES = 4

# ----------------------------------------------------------------------------
# "Modifier mon brief"
# ----------------------------------------------------------------------------
EDIT = {
    "ask": "Bien sûr. Que souhaitez-vous modifier ?",
    "notUnderstood": "Je n'ai pas bien saisi. Que souhaitez-vous modifier ?",
    "updated": "C'est noté. Voici les assemblages qui correspondent à votre brief mis à jour.",
    "restartAll": "Reprenons votre brief.",
    "topics": [
        ("Ambiance", "ambiance"),
        ("Exigences", "constraints"),
        ("Intensité", "intensity"),
        ("Marché, volume et lancement", "business"),
        ("Tout reprendre", "all"),
    ],
    "intro": {
        "ambiance": "Modifions l'ambiance.",
        "constraints": "Modifions vos exigences.",
        "intensity": "Modifions l'intensité.",
        "business": "Modifions le marché, le volume et le lancement.",
    },
    "placeholder": "Ex. : Je voudrais quelque chose de plus boisé.",
    "topicWords": [
        (_rx(r"ambiance|sensation|odeur|senteur|olfacti|\bnotes?\b"), "ambiance"),
        (_rx(r"exigence|contrainte|certif"), "constraints"),
        (_rx(r"intensit"), "intensity"),
        (_rx(r"march[ée]|volume|lancement|d[ée]lai|tonnage|quantit"), "business"),
    ],
    "restartWords": _rx(r"tout (reprendre|recommencer|refaire)|depuis le d[ée]but|recommencer"),
}

# after the reveal: free text asking for an expert / a sample (same as the site)
EXPERT_WORDS = _rx(r"expert|conseill|parfumeur|humain|parler|appel")
SAMPLE_WORDS = _rx(r"[ée]chantillon|command|tester|essayer|recevoir")
EXPLICIT_SAMPLE_WORDS = _rx(r"[ée]chantillon|command")  # wins over a request for another blend
SAME_AMBIANCE_WORDS = _rx(r"m[êe]me|garde|pareil|identique")
# after the reveal: free text asking for ANOTHER proposal. Checked on the text without accents /
# capitals. « un autre produit / projet » is NOT a request for another blend.
ANOTHER_WORDS = re.compile(
    r"\b(une|un) autre\b(?! (produit|projet|parfum d.ambiance|question))"
    r"|\bautre(s)? (chose|proposition|assemblage|composition|option|suggestion|idee)"
    r"|\bpas (celle|celui)[ -]ci\b|\bpas (celle|celui)[ -]la\b"
    r"|\bne me (plait|convient|parle) pas\b|\bme plait pas\b|\bpas convaincu"
    r"|\b(la |une )?suivante?\b|\bencore une\b|\bautre que\b"
    r"|\bvous avez (autre|d.autres?)\b|\bd.autres? (propositions?|assemblages?|compositions?|idees?)\b")

# ----------------------------------------------------------------------------
# Internal lead score, for the sales team only — never displayed to the client
# ----------------------------------------------------------------------------
POTENTIAL = {
    "volume": {"Moins d'1 t": 0, "1 à 10 t": 1, "Plus de 10 t": 2},
    "launch": {"Moins de 6 mois": 1, "6 à 12 mois": 1, "Plus de 12 mois": 0},
    "market": {"France": 0, "Europe": 1, "Monde": 2},
}


def potential_of(s: dict) -> str:
    score = (POTENTIAL["volume"].get(s.get("volume"), 0)
             + POTENTIAL["launch"].get(s.get("launch"), 0)
             + POTENTIAL["market"].get(s.get("market"), 0))
    return "élevé" if score >= 3 else "moyen" if score == 2 else "faible"


MESSAGES = {
    "sampleConfirmed": "C'est noté. Votre échantillon est en préparation.",
    "revealHelp": ("Vous pouvez demander un échantillon, me demander une autre proposition, "
                   "ou échanger avec un expert."),
    # after MAX_PROPOSALS proposals, or when no other blend passes the filters (same path as noMatch)
    "expertAfterProposals": ("Je vous propose d'échanger avec l'un de nos experts, qui pourra créer avec vous "
                             "un assemblage sur mesure à partir de votre brief."),
    "done": "Votre projet est enregistré. Vous le retrouverez dans Mes projets.",
    "noMatch": ("Aucun assemblage de notre banque ne correspond assez à votre brief. Je vous propose de le "
                "transmettre à un expert, qui reviendra vers vous sous 48 h."),
}


def expert_message(s: dict) -> str:
    if s.get("existingClient"):
        return ("Bien sûr. Votre brief a été transmis à Claire Martin, votre interlocutrice dédiée. "
                "Elle vous recontacte sous 48 h.")
    return "Bien sûr. Votre brief a été transmis à l'un de nos experts. Il vous recontacte sous 48 h."


DEFAULT_ADDRESS = "12 rue de la Paix, 75002 Paris"
ORDER_BASE = 147
MATCH_LABEL = "Très proche de votre brief"

# ----------------------------------------------------------------------------
# Allowed values (the LLM output is restricted to these lists)
# ----------------------------------------------------------------------------
def _unique(values) -> list[str]:
    out: list[str] = []
    for v in values:
        if v not in out:
            out.append(v)
    return out


PRODUCTS = _unique([v for _, v in KEYWORDS["product"]] + list(PRODUCT_CHIPS.values()))
TARGETS = _unique(v for _, v in KEYWORDS["target"])
AMBIANCES = _unique([a for a in AMBIANCE_NOTES if a != "Je ne sais pas"])
CONSTRAINTS = ["Naturel", "Vegan", "Sans allergène majeur", "Biodégradable"]
INTENSITIES = list(STEPS["intensity"]["chips"])
MARKETS = list(STEPS["business"]["groups"][0]["chips"])
VOLUMES = list(STEPS["business"]["groups"][1]["chips"])
LAUNCHES = list(STEPS["business"]["groups"][2]["chips"])
KNOWN_NOTES = _unique([v for _, v in KEYWORDS["notes"]] + [n for ns in AMBIANCE_NOTES.values() for n in ns])
INTENTS = ["sample", "expert", "edit", "question", "another"]

FIELD_KEYS = ["product", "target", "ambiance", "notes", "constraints", "intensity", "market", "volume", "launch"]

# ----------------------------------------------------------------------------
# Retrieval helpers: site product labels -> application categories of the data
# ----------------------------------------------------------------------------
PRODUCT_APPLICATIONS = {
    "Gel douche": ["gel douche"],
    "Bain & douche": ["gel douche", "huile corps"],
    "Soin du corps": ["crème corps", "huile corps", "crème", "crème mains", "crème visage"],
    "Crème mains": ["crème mains", "crème corps", "crème"],
    "Parfum fin": ["parfum fin"],
    "Parfum d'ambiance": ["diffuseur", "bougie"],
    "Bougie": ["bougie"],
    "Soin du linge": ["lessive", "assouplissant", "spray textile"],
    "Savon": ["savon"],
    "Shampooing": ["shampoing", "après-shampoing"],
    "Déodorant": ["déodorant"],
    "Autre produit": [],
}

# words that reveal a note inside the composition pyramid (accent-free, lower case)
NOTE_SYNONYMS = {
    "Agrumes": ["agrume", "bergamote", "citron", "orange", "mandarine", "pamplemousse", "yuzu", "hesperid"],
    "Menthe": ["menthe"],
    "Notes vertes": ["notes vertes", "vert", "feuille", "galbanum", "herbe", "the vert"],
    "Notes marines": ["marin", "algue", "ocean", "iode"],
    "Vanille": ["vanill"],
    "Bois de cèdre": ["cedre"],
    "Santal": ["santal"],
    "Bois de santal": ["santal"],
    "Vétiver": ["vetiver"],
    "Rose": ["rose"],
    "Jasmin": ["jasmin"],
    "Pivoine": ["pivoine"],
    "Caramel": ["caramel", "praline"],
    "Cannelle": ["cannelle"],
    "Cardamome": ["cardamome"],
    "Poivre": ["poivre"],
    "Muscs blancs": ["musc"],
    "Fleur de coton": ["coton"],
    "Fruits exotiques": ["exotique", "mangue", "passion", "coco", "ananas", "tropical"],
    "Fleur de tiaré": ["tiare"],
    "Ambre": ["ambre"],
    "Benjoin": ["benjoin"],
    "Fève tonka": ["tonka", "coumarine"],
}

# ----------------------------------------------------------------------------
# Explanation check: an ambiance of the brief may be given to a blend only if its family or
# notes support it (llm.misleading_ambiance). Regexes on text without accents / capitals;
# each word must START a word of the text (« frais » ≠ « fraise », « bois » = « boisé »).
# ----------------------------------------------------------------------------
# words of the sentence that claim the ambiance
AMBIANCE_TEXT_WORDS = {
    "Fraîcheur": r"frais\b|fraiche|fraicheur|rafraich",
    "Douceur": r"doux\b|douce\b|douces\b|douceur|adouci",
    "Floral": r"floral|fleuri",
    "Boisé": r"boise",
    "Épicé": r"epice",
    "Gourmand": r"gourmand",
    "Ambré": r"ambre\b|ambree|ambres\b",
    "Sensualité": r"sensuel|sensualite",
    "Énergie": r"energi|tonique|tonifi|dynami|vitalite|vivifi",
    "Évasion": r"evasion|exotique|depays",
}
# words of the blend's family / notes that support the ambiance
AMBIANCE_EVIDENCE = {
    "Fraîcheur": r"frais\b|fraich|hesperid|marin|propre|agrume|citron|bergamote|mandarine|pamplemousse|orange\b|"
                 r"yuzu|lime\b|menthe|eucalyptus|concombre|vert|galbanum|aldehyd|ozon|aquati",
    "Douceur": r"doux|douce|poudr|musc|vanill|lacte|tonka|coumarine|coton|cremeu|iris|heliotrope|amande",
    "Floral": r"floral|fleur|rose|jasmin|iris|violette|pivoine|muguet|neroli|tiare|ylang|tubereuse|"
              r"lilas|geranium|lavande|heliotrope|osmanthus|freesia|gardenia|magnolia|mimosa|frangipan",
    "Boisé": r"bois|cedre|santal|vetiver|patchouli|gaiac|oud\b|cypres|mousse|pin\b",
    "Épicé": r"epic|poivre|cannelle|cardamome|girofle|gingembre|muscade|safran|badiane|cumin",
    "Gourmand": r"gourmand|vanill|caramel|pralin|tonka|coumarine|chocolat|cacao|lacte|miel\b|cafe\b|amand|coco|"
                r"torref|rhum",
    "Ambré": r"ambr|benjoin|labdanum|resin|encens|myrrhe|oriental|elemi|oliban",
    "Sensualité": r"musc|ambr|santal|vanill|oud\b|cuir|jasmin|tubereuse|ylang|oriental|patchouli",
    "Énergie": r"energi|agrume|citron|bergamote|pamplemousse|mandarine|orange\b|menthe|gingembre|hesperid|yuzu|lime\b",
    "Évasion": r"exotique|tropical|mangue|ananas|coco|passion|tiare|marin|monoi|frangipan",
}
# compound notes where a word does NOT mean that note (« poivre rose » is a spice, not a rose)
NOTE_COMPOUNDS = {"poivre rose": "poivre", "baies roses": "baies", "feuille de violette": "feuille",
                  "feuilles de violette": "feuilles"}
# words of a note too vague to count as « citing a note » (« une touche boisée » ≠ « bois de cèdre »)
GENERIC_NOTE_WORDS = {"notes", "note", "accord", "bois", "fleur", "fleurs", "feuille", "feuilles", "douce", "douces",
                      "doux", "blanc", "blancs", "blanche", "blanches", "clair", "clairs", "claire", "claires",
                      "leger", "legers", "legere", "legeres", "vert", "verte", "vertes", "verts", "fruitee",
                      "fruitees", "florale", "florales", "fraiche", "fraiches", "sucree", "sucrees", "seche",
                      "seches", "epices", "chaude", "chaudes", "grillees"}

INTENSITY_DATA = {"subtile": "Subtile", "modérée": "Modérée", "moderee": "Modérée", "intense": "Intense"}

# constraint words in the data -> chip value of the site
CONSTRAINT_DATA = [
    (_rx(r"naturel"), "Naturel"),
    (_rx(r"vegan"), "Vegan"),
    (_rx(r"biod[ée]grad"), "Biodégradable"),
    (_rx(r"sans allerg"), "Sans allergène majeur"),
]
