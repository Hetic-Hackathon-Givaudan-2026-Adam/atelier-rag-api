"""Conversation engine — Python port of getAssistantTurn() in js/assistant.js.

Same steps, same French messages, same chips and same field names. Only two
things change compared with the site:
  (a) validated LLM extraction combined with explicit keyword rules, with the
      keyword rules alone when the LLM is slow or unavailable;
  (b) fixed blend sets -> retrieval in the composition bank (app/retrieval.py).
Stateless: the site sends projectState + context on every call.
"""
from __future__ import annotations

import copy
import json
import logging
import re

from . import cream_flow, llm, retrieval, vocab
from .retrieval import Bank, label_liked
from .vocab import EDIT as E, KEYWORDS as K, STEPS

log = logging.getLogger("atelier.engine")


# ----------------------------------------------------------------------------
# keyword helpers (same as the site)
# ----------------------------------------------------------------------------
def first(rules, text):
    for rx, value in rules:
        if rx.search(text or ""):
            return value
    return None


def all_matches(rules, text):
    out = []
    for rx, value in rules:
        if rx.search(text or "") and value not in out:
            out.append(value)
    return out


def volume_from(text: str):
    t = (text or "").replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:t\b|tonnes?)", t, re.I)
    tons = float(m.group(1)) if m else None
    if tons is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*kg", t, re.I)
        if m:
            tons = float(m.group(1)) / 1000
    if tons is None:
        return None
    return "Moins d'1 t" if tons < 1 else "1 à 10 t" if tons <= 10 else "Plus de 10 t"


def launch_from(text: str):
    m = re.search(r"(\d+)\s*mois", text or "", re.I)
    months = int(m.group(1)) if m else None
    if months is None:
        m = re.search(r"(\d+)\s*ans?\b", text or "", re.I)
        if m:
            months = int(m.group(1)) * 12
    if months is None:
        return None
    return "Moins de 6 mois" if months < 6 else "6 à 12 mois" if months <= 12 else "Plus de 12 mois"


def notes_for(ambiances, text_notes=()):
    out = list(text_notes or [])
    for a in ambiances or []:
        for n in vocab.AMBIANCE_NOTES.get(a, []):
            if n not in out:
                out.append(n)
    return out[: vocab.MAX_NOTES]


def project_name(s: dict) -> str:
    product = s.get("product") or vocab.DEFAULTS["product"]
    main = next((a for a in (s.get("ambiance") or []) if a != "Je ne sais pas"), None)
    return f"{'Projet' if product == 'Autre produit' else product} {main or 'Signature'}"


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


# ----------------------------------------------------------------------------
# Detection in free text: LLM (validated) merged with the keyword rules
# ----------------------------------------------------------------------------
def keyword_detect(text: str) -> dict:
    t = re.sub(r"intensit[ée]s?", " ", text or "", flags=re.I)  # "intensité modérée" != "intense"
    d = {
        "product": first(K["product"], text),
        "target": first(K["target"], text),
        "ambiance": all_matches(K["ambiance"], text),
        "notes": all_matches(K["notes"], text),
        "constraints": all_matches(K["constraints"], text),
        "intensity": first(K["intensity"], t),
        "market": first(K["market"], text),
        "volume": volume_from(text),
        "launch": launch_from(text),
        "intent": None,
    }
    t_n = vocab.strip_accents(text or "")
    another = vocab.ANOTHER_WORDS.search(t_n)
    # « ça ne me parle pas » = « it does not appeal to me », not « parler à un expert »
    if vocab.EXPERT_WORDS.search(re.sub(r"ne me parle pas", " ", t_n)):
        d["intent"] = "expert"
    elif another and not vocab.EXPLICIT_SAMPLE_WORDS.search(t_n):
        # before SAMPLE_WORDS: « je voudrais essayer autre chose » asks for another blend
        d["intent"] = "another"
    elif vocab.SAMPLE_WORDS.search(text or ""):
        d["intent"] = "sample"
    return d


# Field(s) of the keyword detection that answer each conversation step.
STEP_FIELDS = {
    "product": ("product",),
    "ambiance": ("ambiance",),
    "constraints": ("constraints", "no_constraint"),
    "intensity": ("intensity",),
    "business": ("market", "volume", "launch"),
}
FAST_PATH_MAX_WORDS = 3


def keyword_answers_step(kw: dict, text: str, step: str | None) -> bool:
    """True when a short answer is already understood by the keywords for the step asked."""
    if not step or step not in STEP_FIELDS or len(text.split()) > FAST_PATH_MAX_WORDS:
        return False
    return any(kw.get(field) for field in STEP_FIELDS[step])


class Detector:
    """Runs the detection once per text (one LLM call at most per turn).

    The LLM is only a refinement: if it is disabled, too slow, unreachable or returns
    invalid JSON, the keyword rules answer alone and the turn continues normally.
    """

    def __init__(self, use_llm: bool = True):
        self.use_llm = use_llm
        self._cache: dict[str, dict] = {}
        self.path = None

    def __call__(self, text: str, step: str | None = None) -> dict:
        if text in self._cache:
            return self._cache[text]
        kw = keyword_detect(text)
        kw["no_constraint"] = bool(text and vocab.NO_CONSTRAINT.search(text))
        ex, failed = None, False
        if not self.use_llm or not (text and text.strip()):
            reason = "LLM disabled" if text and text.strip() else "empty text"
        elif keyword_answers_step(kw, text, step):
            reason = f"fast path: short answer recognised at step {step}"
        else:
            ex = llm.extract(text)
            failed = ex is None
            reason = f"LLM failed ({llm.LAST_PATH.get('reason') or 'no answer'})" if failed else None
        self.path = "llm" if ex is not None else "keywords"
        if failed:
            llm.LAST_PATH.update(path="keywords", reason=reason)
            log.warning("Detection path: keywords (%s)", reason)
        elif ex is None:
            llm.LAST_PATH.update(path="keywords", reason=reason, seconds=None)
            log.info("Detection path: keywords (%s)", reason)
        else:
            log.info("Detection path: llm")
        d = dict(kw)
        if ex:
            for key in ("product", "target", "market", "volume", "launch"):
                # numbers parsed by the code win for volume / launch
                if key in ex and not (key in ("volume", "launch") and kw[key]):
                    d[key] = ex[key]
            if "intensity" in ex:
                d["intensity"] = ex["intensity"]
            for key in ("ambiance", "notes", "constraints"):
                for v in ex.get(key, []):
                    if v not in d[key]:
                        d[key].append(v)
            # an explicit keyword for expert/sample wins (same as the site); else the LLM intent
            if not kw["intent"] and ex.get("intent"):
                d["intent"] = ex["intent"]
        self._cache[text] = d
        return d


# ----------------------------------------------------------------------------
# Engine
# ----------------------------------------------------------------------------
class Engine:
    def __init__(self, bank: Bank, use_llm: bool = True):
        self.bank = bank
        self.use_llm = use_llm

    def turn(self, project_state: dict | None, user_input: dict | None, context: dict | None = None) -> dict:
        return _Turn(self.bank, Detector(self.use_llm), project_state or {}, context or {}).run(user_input)


class _Turn:
    def __init__(self, bank: Bank, detect: Detector, s: dict, context: dict):
        self.bank = bank
        self.detect = detect
        self.s = copy.deepcopy(s)
        self.projects = list(context.get("projects") or [])
        self.rejected = list(context.get("rejectedBlends") or [])
        self.liked = dict(context.get("likedBlends") or {})

    # ---------------- one question ----------------
    def ask(self, step: str, s: dict, extra: dict | None = None) -> dict:
        d = STEPS[step]
        t = {
            "message": d["message"](s),
            "chips": list(d["chips"]) if d.get("chips") else None,
            "multiple": bool(d.get("multiple")),
            "groups": copy.deepcopy(d["groups"]) if d.get("groups") else None,
            "placeholder": d.get("placeholder") or vocab.DEFAULT_PLACEHOLDER,
            "step": step,
            "projectUpdates": {},
        }
        t.update(extra or {})
        return t

    # ---------------- read the answer to the current step ----------------
    def read(self, step: str, inp: dict, s: dict) -> dict:
        text = (inp.get("text") or "") if inp.get("type") == "text" else ""
        picked = list(inp.get("values") or []) if inp.get("type") == "chips" else []
        det = self.detect(text, step=step) if text else None
        u: dict = {}
        if step == "product":
            u["product"] = (vocab.PRODUCT_CHIPS.get(picked[0], picked[0]) if picked
                            else (det and det["product"]) or vocab.DEFAULTS["product"])
        elif step == "ambiance":
            amb = picked if picked else (list(det["ambiance"]) if det else [])
            if len(amb) > 1:
                amb = [a for a in amb if a != "Je ne sais pas"]
            if not amb:
                amb = list(vocab.DEFAULTS["ambiance"])
            u["ambiance"] = amb
            u["notes"] = notes_for(amb, det["notes"] if det else [])
        elif step == "constraints":
            c = picked if picked else (list(det["constraints"]) if det else [])
            if len(c) > 1:
                c = [x for x in c if x != "Aucune"]
            if not c:
                c = ["Aucune"] if (text and det["no_constraint"]) else list(vocab.DEFAULTS["constraints"])
            u["constraints"] = c
        elif step == "intensity":
            u["intensity"] = (picked[0] if picked else None) or (det and det["intensity"]) or vocab.DEFAULTS["intensity"]
        elif step == "business":
            g = inp.get("values") if inp.get("type") == "groups" and isinstance(inp.get("values"), dict) else {}
            u["market"] = g.get("market") or (det and det["market"]) or vocab.DEFAULTS["market"]
            u["volume"] = g.get("volume") or (det and det["volume"]) or vocab.DEFAULTS["volume"]
            u["launch"] = g.get("launch") or (det and det["launch"]) or vocab.DEFAULTS["launch"]
            u["potential"] = vocab.potential_of(u)  # internal only — never shown to the customer
        # free text can also reveal the target or the requirements at any time
        if text:
            if det["target"] and not s.get("target"):
                u["target"] = det["target"]
            if step != "constraints" and not (s.get("constraints") or []):
                if det["constraints"]:
                    u["constraints"] = list(det["constraints"])
        return u

    # ---------------- blends ----------------
    def search(self, s: dict, exclude_ids=()):
        return self.bank.search(s, rejected=self.rejected, liked=self.liked, exclude_ids=exclude_ids)

    def blend_set(self, s: dict):
        """Blends of the bank for this brief -> (blends, no_match)."""
        r = self.search(s)
        log.info("Retrieval: %d candidates, best=%s, no_match=%s, scores=%s",
                 r.candidates, r.best_score, r.no_match, r.scores)
        return r.blends, r.no_match

    def without_rejected(self, blends: list[dict], s: dict) -> list[dict]:
        rejected = {n.lower() for n in self.rejected}
        if not rejected:
            return blends
        kept = [b for b in blends if b.get("name", "").lower() not in rejected]
        if len(kept) == len(blends):
            return blends
        # no exclude_ids here: if the kept blend was the only one CONFIRMING the requirements,
        # excluding it would turn the search into a no-match and leave a single card
        kept_ids = {b.get("id") for b in kept}
        found = self.bank.search(s, rejected=self.rejected, liked=self.liked,
                                 k=vocab.BLENDS_SHOWN + len(kept)).blends
        extra = [b for b in found if b.get("id") not in kept_ids]
        out = [{k: v for k, v in b.items() if k != "match"} for b in (kept + extra)[:vocab.BLENDS_SHOWN]]
        # honesty: "Très proche de votre brief" only on a first blend that really meets the
        # client's requirements — never on one whose requirements are still "à confirmer"
        if out and not out[0].get("toConfirm"):
            out[0]["match"] = vocab.MATCH_LABEL
        return out

    def offered(self, s: dict) -> list[dict]:
        """Blends currently offered: the project's own, else the bank's — never a rejected one."""
        if s.get("blends"):
            return label_liked(self.without_rejected(list(s["blends"]), s), self.liked)
        if s.get("noMatch"):
            return []
        return self.blend_set(s)[0]

    # ---------------- one proposal at a time ----------------
    @staticmethod
    def proposed(s: dict) -> list[dict]:
        """Blends already proposed in this project, oldest first (projectState.proposedBlends, kept by
        the site). A project saved before this key existed: its blends count as already proposed."""
        if s.get("proposedBlends") is not None:
            return list(s.get("proposedBlends") or [])
        return list(s.get("blends") or [])

    def with_proposed(self, s: dict, blends: list[dict]) -> list[dict]:
        out = self.proposed(s)
        ids = {b.get("id") for b in out}
        return out + [b for b in blends if b.get("id") not in ids]

    def all_offered(self, s: dict) -> list[dict]:
        """Blends the client can still click: the card on screen + the earlier proposals of the chat."""
        offered = self.offered(s)
        ids = {b.get("id") for b in offered}
        return offered + [b for b in self.proposed(s) if b.get("id") not in ids]

    def explain(self, s: dict, blend: dict, intro: str) -> str | None:
        """Generation step of the RAG: intro + validated sentence, or None (fixed message).
        Bounded by llm.EXPLAIN_TIMEOUT: with the extraction of this same turn it must stay
        under the site's 90 s limit (see the comment on EXPLAIN_TIMEOUT in app/llm.py)."""
        return llm.explain(s, blend, intro) if self.detect.use_llm else None

    def expert_after_proposals(self, shown: list[dict]) -> dict:
        """No further proposal (MAX_PROPOSALS reached or nothing left): same shape as the noMatch path,
        so that the site shows its existing expert button. proposedBlends is sent again: blends becomes
        [] and an older project (no proposedBlends yet) would otherwise forget its proposals."""
        return {"message": vocab.MESSAGES["expertAfterProposals"], "step": "reveal",
                "projectUpdates": {"blends": [], "proposedBlends": shown}, "blends": [], "noMatch": True,
                "placeholder": STEPS["reveal"]["placeholder"]}

    def another(self, s: dict) -> dict:
        """« Vous avez autre chose ? » -> the NEXT blend of the ranking for the current brief, never one
        already proposed in this project; after MAX_PROPOSALS (or when none is left) -> expert."""
        shown = self.proposed(s)
        if len(shown) >= vocab.MAX_PROPOSALS:
            return self.expert_after_proposals(shown)
        shown_ids = {b.get("id") for b in shown}
        try:
            # the ranking of Bank.search for the current brief, WITHOUT excluding the shown blends
            # (excluding them would remove the one that confirms the requirements -> no-match): its
            # first blend confirms the requirements, the next ones may be « à confirmer » (toConfirm,
            # never labelled MATCH_LABEL) — the same blends as cards 2 and 3 of the former reveal.
            r = self.bank.search(s, rejected=self.rejected, liked=self.liked,
                                 k=len(shown) + vocab.BLENDS_SHOWN)
        except retrieval.CatalogUnavailable:
            return {"message": "Le catalogue Givaudan est indisponible. Vous pouvez transmettre votre brief à l’équipe.",
                    "step": "reveal", "projectUpdates": {"blends": [], "proposedBlends": shown}, "blends": [],
                    "noMatch": True, "placeholder": STEPS["reveal"]["placeholder"]}
        log.info("Another proposal: %d already shown, %d candidates, no_match=%s, scores=%s",
                 len(shown), r.candidates, r.no_match, r.scores)
        blends = [b for b in r.blends if b.get("id") not in shown_ids][:vocab.BLENDS_SHOWN]
        if r.no_match or not blends:
            return self.expert_after_proposals(shown)
        message = self.explain(s, blends[0], vocab.ANOTHER_INTRO) or vocab.ANOTHER_FIXED
        return {"message": message, "step": "reveal",
                "projectUpdates": {"blends": blends, "proposedBlends": self.with_proposed(s, blends)},
                "blends": blends, "placeholder": STEPS["reveal"]["placeholder"]}

    def reveal_turn(self, s: dict, updates: dict, message: str | None = None, extra: dict | None = None) -> dict:
        """Reveal with fresh blends from the bank, or the no-match path (expert)."""
        try:
            blends, no_match = self.blend_set(s)
        except retrieval.CatalogUnavailable:
            blends, no_match = [], True
            explanation = "Le catalogue Givaudan est indisponible. Vous pouvez transmettre votre brief à l’équipe."
        else:
            explanation = vocab.MESSAGES["noMatch"] if no_match else (message or STEPS["reveal"]["message"](s))
            if blends and not no_match and message is None:
                explanation = self.explain(s, blends[0], vocab.REVEAL_INTRO) or explanation
        t = {
            "message": explanation,
            "step": "reveal",
            "projectUpdates": {**updates, "blends": blends},
            "blends": blends,
            "placeholder": STEPS["reveal"]["placeholder"],
        }
        if blends:
            t["projectUpdates"]["proposedBlends"] = self.with_proposed(s, blends)
        if no_match:
            t["noMatch"] = True  # blends = [] -> the site shows "Aucun ne me convient — échanger avec un expert"
        t.update(extra or {})
        return t

    # ---------------- client's history ----------------
    def usual_constraints(self) -> list[str]:
        count: dict[str, int] = {}
        for p in self.projects:
            for c in (p.get("brief") or {}).get("constraints") or []:
                if c != "Aucune":
                    count[c] = count.get(c, 0) + 1
        return [c for c, n in count.items() if n >= 2]

    def _blend_name(self, ref, p: dict):
        if not ref:
            return None
        if isinstance(ref, dict) and ref.get("name"):
            return ref["name"]
        rid = ref.get("id") if isinstance(ref, dict) else ref
        for b in p.get("blends") or []:
            if isinstance(b, dict) and b.get("id") == rid:
                return b.get("name")
        c = self.bank.find(rid)
        return c.name if c else None

    def project_choices(self) -> list[dict]:
        out = []
        for p in self.projects:
            chosen = self._blend_name(p.get("blend"), p)
            fav = self._blend_name(p.get("favorite"), p)
            out.append({"id": p.get("id"), "name": p.get("name"), "product": p.get("product"), "date": p.get("date"),
                        "blend": chosen or fav or None, "blendFlag": "choisi" if chosen else "favori" if fav else None})
        return out

    def choose_project(self, message="Avec plaisir. Quel projet souhaitez-vous reprendre ?") -> dict:
        return {"message": message, "step": "choose-project", "projectUpdates": {},
                "projectChoices": self.project_choices(), "placeholder": "Ou écrivez le nom du projet…"}

    PREFILLED = ["product", "target", "constraints", "market", "volume", "launch"]

    def start_from_project(self, s: dict, p: dict) -> dict:
        b = p.get("brief") or {}
        updates = {
            "projectId": None, "created": None, "blends": [], "favorite": None, "blend": None, "status": None,
            "source": None,
            "product": p.get("product") or None, "target": b.get("target") or None,
            "constraints": list(b.get("constraints") or []),
            "market": b.get("market") or None, "volume": b.get("volume") or None, "launch": b.get("launch") or None,
            "ambiance": [], "notes": [], "intensity": None,
            "projectName": f"{p.get('product') or 'Projet'} — nouvelle version",
            "fromProject": {"id": p.get("id"), "name": p.get("name"), "ambiance": list(b.get("ambiance") or []),
                            "notes": list(b.get("notes") or []), "intensity": b.get("intensity") or None},
        }
        updates["potential"] = vocab.potential_of({**s, **updates})
        amb = updates["fromProject"]["ambiance"]
        return {
            "message": (f"Gardons-nous la même ambiance ({', '.join(amb)}), ou souhaitez-vous une nouvelle direction ?"
                        if amb else "Souhaitez-vous garder la même direction, ou en explorer une nouvelle ?"),
            "chips": ["Même ambiance", "Nouvelle direction"],
            "multiple": False,
            "step": "from-ambiance",
            "projectUpdates": updates,
            "prefilled": [k for k in self.PREFILLED if updates.get(k)],
            "prefilledFrom": p.get("name"),
            "placeholder": "Ex. : la même ambiance, en un peu plus intense.",
        }

    def ask_intensity_from(self, s: dict, updates: dict | None = None) -> dict:
        updates = updates or {}
        t = self.ask("intensity", {**s, **updates}, {"projectUpdates": updates})
        prev = (s.get("fromProject") or {}).get("intensity")
        if prev:
            t["selected"] = [prev]
        t["step"] = "from-intensity"
        return t

    # ---------------- "Modifier mon brief" ----------------
    def edit_menu(self, message=E["ask"]) -> dict:
        return {"message": message, "chips": [label for label, _ in E["topics"]], "multiple": False,
                "step": "edit", "projectUpdates": {}, "placeholder": E["placeholder"]}

    def ask_topic(self, topic: str, s: dict, intro: str = "") -> dict:
        t = self.ask(topic, s)
        t["step"] = f"edit-{topic}"
        if intro:
            t["message"] = f"{intro} {t['message']}"
        if topic == "ambiance":
            current = [a for a in (s.get("ambiance") or []) if a not in t["chips"]]
            t["chips"] = t["chips"][:-1] + current + [t["chips"][-1]]
            t["selected"] = list(s.get("ambiance") or [])
            t["placeholder"] = E["placeholder"]
        if topic == "constraints":
            t["selected"] = list(s.get("constraints") or [])
        if topic == "intensity":
            t["selected"] = [s["intensity"]] if s.get("intensity") else []
        if topic == "business":
            t["selectedGroups"] = {"market": s.get("market"), "volume": s.get("volume"), "launch": s.get("launch")}
        return t

    def restart_brief(self, s: dict) -> dict:
        cleared = {"ambiance": [], "notes": [], "constraints": [], "intensity": None, "market": None, "volume": None,
                   "launch": None, "potential": None, "blend": None, "status": None}
        t = self.ask("ambiance", {**s, **cleared})
        t["message"] = f"{E['restartAll']} {t['message']}"
        t["projectUpdates"] = cleared
        return t

    def detect_edit(self, text: str, only_topic: str | None = None) -> tuple[dict, list[str]]:
        det = self.detect(text)
        u: dict = {}

        def want(topic):
            return not only_topic or only_topic == topic

        if want("ambiance") and det["ambiance"]:
            u["ambiance"] = list(det["ambiance"])
            u["notes"] = notes_for(det["ambiance"], det["notes"])
        if want("constraints"):
            if det["constraints"]:
                u["constraints"] = list(det["constraints"])
            elif only_topic and det["no_constraint"]:
                u["constraints"] = ["Aucune"]
        if want("intensity") and det["intensity"]:
            u["intensity"] = det["intensity"]
        if want("business"):
            for k in ("market", "volume", "launch"):
                if det[k]:
                    u[k] = det[k]
        topics = [topic for rx, topic in E["topicWords"] if rx.search(text or "")]
        return u, topics

    def apply_edit(self, s: dict, updates: dict) -> dict:
        nxt = {**s, **updates}
        u = dict(updates)
        if any(k in u for k in ("market", "volume", "launch")):
            u["potential"] = vocab.potential_of(nxt)  # internal
        changed = [k for k in u if k != "potential" and not _same(u[k], s.get(k))]
        # the olfactory brief changed -> new search; only business changed -> same blends
        olfactory = {"product", "ambiance", "notes", "constraints", "intensity", "target"}
        if any(k in olfactory for k in changed):
            blends, no_match = self.blend_set({**nxt, "blends": []})
        else:
            blends, no_match = self.offered(s), False
        u["blends"] = blends
        if blends:
            u["proposedBlends"] = self.with_proposed(s, blends)  # a new card in the chat counts as proposed
        t = {"message": vocab.MESSAGES["noMatch"] if no_match else E["updated"], "step": "reveal",
             "projectUpdates": u, "changed": changed, "blends": blends,
             "placeholder": STEPS["reveal"]["placeholder"]}
        if no_match:
            t["noMatch"] = True
        return t

    def chips_to_topic(self, label):
        return next((topic for l, topic in E["topics"] if l == label), None)

    def read_edit_answer(self, s: dict, inp: dict, fallback_to_menu: bool):
        if inp.get("type") == "chips":
            topic = self.chips_to_topic((inp.get("values") or [None])[0])
            if topic == "all":
                return self.restart_brief(s)
            if topic:
                return self.ask_topic(topic, s)
        text = inp.get("text") or ""
        if E["restartWords"].search(text):
            return self.restart_brief(s)
        updates, topics = self.detect_edit(text) if text else ({}, [])
        if updates:
            return self.apply_edit(s, updates)
        if topics:
            return self.ask_topic(topics[0], s)
        return self.edit_menu(E["notUnderstood"]) if fallback_to_menu else None

    # ---------------- actions (buttons outside the chips) ----------------
    def act(self, s: dict, inp: dict) -> dict:
        action = inp.get("action")
        name = s.get("projectName") or project_name(s)  # a resumed project keeps its name

        if action == "choose_project":
            return self.choose_project()
        if action == "start_from_project":
            p = next((x for x in self.projects if x.get("id") == inp.get("projectId")), None)
            return (self.start_from_project(s, p) if p
                    else self.choose_project("Je ne retrouve pas ce projet. Lequel souhaitez-vous reprendre ?"))
        if action == "start_chat":
            t = self.ask("product", s)
            t["message"] = "Très bien, discutons. Quel produit souhaitez-vous parfumer ?"
            return t
        if action == "import_validated":
            fields = dict(inp.get("fields") or {})
            nxt = {**s, **fields, "blends": []}
            return self.reveal_turn(nxt, {
                **fields,
                "projectName": inp.get("projectName") or s.get("projectName") or project_name(nxt),
                "potential": vocab.potential_of(nxt),  # internal, for the sales team
            })
        if action == "resume":
            return {
                "message": f"Bon retour, {s.get('firstName') or ''}. Voici où nous en étions pour votre projet *{name}*.".replace(" ,", ","),
                "step": "reveal",
                "projectUpdates": {},
                "recap": True,
                "resume": True,
                "blends": self.offered(s),
                "placeholder": STEPS["reveal"]["placeholder"],
            }
        offered = None
        if action in ("expert", "sample"):
            offered = self.offered(s)
        # the card on screen, or an earlier proposal still clickable in the chat (proposedBlends)
        clickable = self.all_offered(s) if offered is not None else []
        blend = next((b for b in clickable if b.get("id") == inp.get("blendId")), None)
        if action == "expert":
            return {"message": vocab.expert_message(s), "step": "done",
                    "projectUpdates": {"status": "expert", "blend": blend["id"] if blend else None, "projectName": name}}
        if action == "sample":
            if not blend and not offered:
                # nothing to sample (no-match brief): offer the expert path again
                return {"message": vocab.MESSAGES["noMatch"], "step": s.get("step"), "projectUpdates": {},
                        "blends": [], "noMatch": True}
            number = inp.get("orderNumber") or f"GA-2026-{str(vocab.ORDER_BASE + int(inp.get('sequence') or 0)).zfill(4)}"
            return {
                "message": vocab.MESSAGES["sampleConfirmed"],
                "step": "done",
                "projectUpdates": {
                    "status": "requested",
                    "blend": blend["id"] if blend else offered[0]["id"],
                    "format": inp.get("format") or "Échantillon 50 ml",
                    "projectName": (inp.get("name") or "").strip() or name,
                    "address": inp.get("address") or vocab.DEFAULT_ADDRESS,
                    "orderNumber": number,
                },
                "confirmation": {"number": number, "delivery": "Livraison estimée sous 5 jours ouvrés"},
            }
        if action == "edit_brief":
            return self.edit_menu()
        if action == "edit_topic" and inp.get("topic") in E["intro"]:
            return self.ask_topic(inp["topic"], s, E["intro"][inp["topic"]])
        return {"message": vocab.MESSAGES["revealHelp"], "step": s.get("step"), "projectUpdates": {}}

    # ---------------- the single entry point ----------------
    def run(self, user_input: dict | None) -> dict:
        s = self.s
        if not user_input:
            t = {**self.ask("product", s), "entry": True}
            history = self.projects if s.get("existingClient") else []
            if history:
                names = [f"*{p.get('name')}*" for p in history[:2]]
                lst = f"{', '.join(names)} et d'autres projets" if len(history) > 2 else " et ".join(names)
                hello = f"Bonjour {s['firstName']}." if s.get("firstName") else "Bonjour."
                t["message"] = f"{hello} Je vois que vous avez déjà travaillé avec nous sur {lst}."
                t["entryOptions"] = ["project", "chat", "import"]
            return t
        inp = user_input
        cream_turn = cream_flow.turn(s, inp)
        if cream_turn is not None:
            return cream_turn
        if inp.get("type") == "action":
            return self.act(s, inp)

        step = s.get("step")
        text = (inp.get("text") or "").strip()
        other = inp.get("type") == "chips" and (inp.get("values") or []) == ["Autre"]
        if (step == "product" and (other or text.lower().rstrip(".!?") == "autre")) or (
            step == "product-detail" and (not text or text.lower().rstrip(".!?") == "autre")
        ):
            return {"message": "Quel produit souhaitez-vous parfumer ? Décrivez-le avec vos propres mots.",
                    "placeholder": "Ex. : Un shampoing, un déodorant ou un produit d’entretien.",
                    "step": "product-detail", "chips": None, "multiple": False, "projectUpdates": {}}
        if step == "product-detail" and inp.get("type") == "text" and text:
            updates = {"product": text}
            return self.ask("ambiance", {**s, **updates}, {"projectUpdates": updates})
        # after the reveal: free text can ask for a sample or an expert
        if step == "reveal":
            text = inp.get("text") or ""
            det = self.detect(text) if text else None
            if det and det["intent"] == "expert":
                return self.act(s, {"action": "expert"})
            if det and det["intent"] == "another":
                # « autre chose de plus boisé » changes the brief: the edit path answers
                return self.read_edit_answer(s, inp, False) or self.another(s)
            offered = self.offered(s)
            clickable = self.all_offered(s)  # also an earlier proposal still visible in the chat
            named = next((b for b in clickable if text and b["name"].lower() in text.lower()), None)
            if named or (det and det["intent"] == "sample"):
                blend = named or (offered[0] if offered else (clickable[-1] if clickable else None))
                if blend:
                    return {"message": f"Très bien. Voici le récapitulatif pour {blend['name']}.", "step": "reveal",
                            "projectUpdates": {}, "action": {"type": "sample", "blendId": blend["id"]}}
                return {"message": vocab.MESSAGES["noMatch"], "step": "reveal", "projectUpdates": {},
                        "blends": [], "noMatch": True}
            # "plus boisé", "finalement subtile"… typed after the reveal = a brief modification
            edit = self.read_edit_answer(s, inp, False)
            if edit:
                return edit
            return {"message": vocab.MESSAGES["revealHelp"], "step": "reveal", "projectUpdates": {}}
        if step == "done":
            return {"message": vocab.MESSAGES["done"], "step": "done", "projectUpdates": {}}

        # "Partir d'un projet existant"
        if step == "choose-project":
            text = (inp.get("text") or "").lower()
            p = next((x for x in self.projects if text and (text in (x.get("name") or "").lower()
                                                             or (x.get("name") or "").lower() in text)), None)
            return (self.start_from_project(s, p) if p
                    else self.choose_project("Je n'ai pas trouvé ce projet. Lequel souhaitez-vous reprendre ?"))
        if step == "from-ambiance":
            pick = (inp.get("values") or [""])[0] if inp.get("type") == "chips" else ""
            text = inp.get("text") or ""
            frm = s.get("fromProject") or {"ambiance": [], "notes": []}
            if pick == "Même ambiance" or vocab.SAME_AMBIANCE_WORDS.search(text):
                return self.ask_intensity_from(s, {"ambiance": list(frm.get("ambiance") or []),
                                                   "notes": list(frm.get("notes") or [])})
            if text:
                updates = self.read("ambiance", inp, s)
                if self.detect(text)["ambiance"]:
                    return self.ask_intensity_from(s, updates)
            t = self.ask("ambiance", s)
            t["step"] = "from-newambiance"
            return t
        if step == "from-newambiance":
            return self.ask_intensity_from(s, self.read("ambiance", inp, s))
        if step == "from-intensity":
            updates = self.read("intensity", inp, s)
            updates.pop("target", None)
            nxt = {**s, **updates, "blends": []}
            t = self.ask("reveal", nxt)
            r = self.reveal_turn(nxt, {**updates, "potential": vocab.potential_of(nxt)})
            t.update(r)
            return t

        if step == "edit":
            return self.read_edit_answer(s, inp, True)
        if isinstance(step, str) and step.startswith("edit-"):
            topic = step[5:]
            if inp.get("type") == "text":
                updates = self.detect_edit(inp.get("text") or "", topic)[0]
            else:
                updates = self.read(topic, inp, s)
                updates.pop("target", None)  # chips never change the target
            return self.apply_edit(s, updates)

        updates = self.read(step, inp, s)
        nxt = {**s, **updates}
        idx = vocab.ORDER.index(step) if step in vocab.ORDER else -1
        next_step = vocab.ORDER[idx + 1] if idx + 1 < len(vocab.ORDER) else "reveal"
        turn = self.ask(next_step, nxt, {"projectUpdates": updates})
        if next_step == "constraints" and s.get("existingClient"):
            usual = self.usual_constraints()
            if usual:
                turn["selected"] = usual
                turn["hint"] = "Pré-sélectionné comme pour vos projets précédents."
        if next_step == "reveal":
            if nxt.get("blends"):
                # a resumed project whose brief was edited gets its own proposed blends again
                turn["blends"] = self.offered(nxt)
                turn["projectUpdates"]["blends"] = turn["blends"]
            else:
                r = self.reveal_turn(nxt, updates)
                turn.update({k: r[k] for k in ("message", "blends", "projectUpdates") if k in r})
                if r.get("noMatch"):
                    turn["noMatch"] = True
        return turn
