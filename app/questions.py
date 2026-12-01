"""General question answering, separated from extraction and recommendations."""
import json

import ollama

from . import llm

FALLBACK = "Je ne peux pas répondre à cette question pour le moment. Votre brief est conservé : vous pouvez reformuler votre question ou reprendre votre projet."


def answer(question, state):
    # No account identifiers, saved customer history or tokens are sent to the model.
    brief = {key: state.get(key) for key in ("product", "target", "notes", "ambiance", "constraints", "intensity") if state.get(key)}
    system = (
        "Tu aides un client à préparer un brief de fragrance. Réponds en français, en 3 phrases maximum, "
        "à sa question, sans enchaîner un questionnaire. Le brief fourni sert uniquement de contexte. "
        "Tu ne peux ni modifier le brief, ni enregistrer une commande, ni contacter quelqu'un. "
        "Tu n'as pas accès au catalogue dans cet appel : n'invente aucune référence, prix, disponibilité, "
        "certification, compatibilité ou dosage. Pour une information propre à une composition, "
        "indique qu'il faut consulter sa fiche ou un parfumeur. Ne donne pas de conseil médical ou réglementaire. "
        "Si tu ne sais pas, dis-le. Renvoie uniquement un JSON avec une chaîne non vide dans la clé answer."
    )
    try:
        response = ollama.Client(timeout=12).chat(
            model=llm.CHAT_MODEL, messages=[{"role": "system", "content": system},
                {"role": "user", "content": json.dumps({"brief": brief, "question": question}, ensure_ascii=False)}],
            format="json", options={"temperature": 0, "num_predict": 350}, keep_alive="30m")
        value = json.loads(response["message"]["content"]).get("answer")
        if not isinstance(value, str) or not value.strip() or len(value) > 2500:
            raise ValueError("Invalid answer")
        return {"answer": value.strip(), "answered": True}
    except Exception:
        return {"answer": FALLBACK, "answered": False}
