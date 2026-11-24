"""French brief summary, ported from buildBriefSummary() in js/brief-import.js.

voice "client" (default): "Vous recherchez…" · voice "sales" (Espace commercial):
"Le client recherche…". The internal potential is never part of the summary.
"""
from __future__ import annotations

import re

ADJECTIVES = {
    "Énergie": "énergisante", "Fraîcheur": "fraîche", "Douceur": "douce", "Évasion": "évasive",
    "Sensualité": "sensuelle", "Boisé": "boisée", "Floral": "florale", "Gourmand": "gourmande",
    "Épicé": "épicée", "Ambré": "ambrée",
}
NOTE_ARTICLES = {
    "agrumes": "des agrumes", "menthe": "de la menthe", "notes vertes": "des notes vertes",
    "bois de cèdre": "du bois de cèdre", "vétiver": "du vétiver", "santal": "du santal",
    "bois de santal": "du bois de santal", "vanille": "de la vanille", "rose": "de la rose",
    "jasmin": "du jasmin", "pivoine": "de la pivoine", "caramel": "du caramel",
    "fève tonka": "de la fève tonka", "cannelle": "de la cannelle", "cardamome": "de la cardamome",
    "poivre": "du poivre", "ambre": "de l'ambre", "benjoin": "du benjoin", "muscs blancs": "des muscs blancs",
    "fleur de coton": "de la fleur de coton", "notes marines": "des notes marines",
    "fruits exotiques": "des fruits exotiques", "fleur de tiaré": "de la fleur de tiaré",
    "fleur d'oranger": "de la fleur d'oranger", "amande": "de l'amande", "notes poudrées": "des notes poudrées",
}
CONSTRAINT_WORDS = {
    "Naturel": "naturelle", "Vegan": "vegan", "Biodégradable": "biodégradable",
    "Sans allergène majeur": "sans allergène majeur",
}
FEMININE = re.compile(r"^(bougie|crème|lessive|lotion|eau|huile|brume|poudre|mousse|lingette)", re.IGNORECASE)


def join_fr(items: list[str]) -> str:
    """["a", "b", "c"] -> "a, b et c"."""
    if len(items) > 1:
        return f"{', '.join(items[:-1])} et {items[-1]}"
    return items[0] if items else ""


def note_with_article(note: str) -> str:
    n = note.lower()
    if n in NOTE_ARTICLES:
        return NOTE_ARTICLES[n]
    return f"de l'{n}" if re.match(r"^[aeiouyhéèêàâîôû]", n, re.IGNORECASE) else f"de {n}"


def build_brief_summary(fields: dict | None = None, voice: str = "client") -> str:
    fields = fields or {}
    product = (fields.get("product") or "produit").lower()
    feminine = bool(FEMININE.match(product))
    first = f"{'Une' if feminine else 'Un'} {product}"
    if fields.get("target"):
        first += f" pour {fields['target'].lower()}"
    if fields.get("market"):
        where = "dans le monde entier" if fields["market"] == "Monde" else f"en {fields['market']}"
        first += f", {'vendue' if feminine else 'vendu'} {where}"

    adjectives = [ADJECTIVES[a] for a in (fields.get("ambiance") or []) if a in ADJECTIVES]
    notes = [note_with_article(n) for n in (fields.get("notes") or [])[:2]]
    constraints = [CONSTRAINT_WORDS.get(c, c.lower()) for c in (fields.get("constraints") or []) if c != "Aucune"]
    second = ""
    if adjectives or notes or constraints:
        second = f"{'Le client recherche' if voice == 'sales' else 'Vous recherchez'} une fragrance"
        if adjectives:
            second += f" {join_fr(adjectives)}"
        if notes:
            second += f"{',' if adjectives else ''} autour {' et '.join(notes)}"
        if constraints:
            second += f", avec une formule {join_fr(constraints)}"
        second += "."
    return f"{first}.{' ' + second if second else ''}"
