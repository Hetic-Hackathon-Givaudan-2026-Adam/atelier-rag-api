"""Pydantic models = the contract between the site and the API.

Field names are the ones of js/assistant.js and js/brief-import.js (camelCase).
Unknown extra fields sent by the site are accepted and kept.
"""
from __future__ import annotations

from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class Open(BaseModel):
    model_config = ConfigDict(extra="allow")


# ----------------------------------------------------------------------------
# Blend (exact shape used by the site's blend cards)
# ----------------------------------------------------------------------------
class Blend(Open):
    id: str
    name: str
    family: str
    top: str
    heart: str
    base: str
    tags: str
    match: Optional[str] = None
    liked: Optional[str] = None
    toConfirm: Optional[list[str]] = Field(None, description="Exigences du client inconnues pour cette composition "
                                                             "(à confirmer par les experts).")
    technicalName: Optional[str] = Field(None, description="Nom technique de la banque (pour l'équipe commerciale).")


# ----------------------------------------------------------------------------
# POST /atelier/chat
# ----------------------------------------------------------------------------
class ProjectState(Open):
    step: Optional[str] = None
    firstName: Optional[str] = None
    existingClient: bool = False
    product: Optional[str] = None
    target: Optional[str] = None
    ambiance: list[str] = []
    notes: list[str] = []
    constraints: list[str] = []
    intensity: Optional[str] = None
    market: Optional[str] = None
    volume: Optional[str] = None
    launch: Optional[str] = None
    potential: Optional[str] = None
    blend: Optional[Union[str, dict]] = None
    status: Optional[str] = None
    projectId: Optional[str] = None
    projectName: Optional[str] = None
    blends: list[dict] = []
    favorite: Optional[Union[str, dict]] = None
    fromProject: Optional[dict] = None


class UserInput(Open):
    type: Literal["chips", "groups", "text", "action"]
    values: Optional[Union[list[str], dict[str, Optional[str]]]] = None
    text: Optional[str] = None
    action: Optional[Literal["resume", "sample", "expert", "edit_brief", "edit_topic", "start_chat",
                             "import_validated", "choose_project", "start_from_project"]] = None
    blendId: Optional[str] = None
    projectId: Optional[str] = None
    topic: Optional[str] = None
    orderNumber: Optional[str] = None
    sequence: Optional[int] = None
    format: Optional[str] = None
    name: Optional[str] = None
    address: Optional[str] = None
    fields: Optional[dict] = None
    projectName: Optional[str] = None


class ClientProject(Open):
    id: str
    name: str
    product: Optional[str] = None
    date: Optional[str] = None
    status: Optional[str] = None
    brief: dict = {}
    blend: Optional[Union[str, dict]] = None
    favorite: Optional[Union[str, dict]] = None
    blends: list[dict] = []
    potential: Optional[str] = None


class ChatContext(Open):
    rejectedBlends: list[str] = Field(default=[], description="Noms des assemblages notés « ne convient pas ».")
    likedBlends: dict[str, str] = Field(default={}, description="{ nom de l'assemblage: nom du projet } notés « il convient ».")
    projects: list[ClientProject] = Field(default=[], description="Projets du client connecté (Mes projets).")


class ChatRequest(BaseModel):
    projectState: ProjectState = ProjectState()
    userInput: Optional[UserInput] = None
    context: ChatContext = ChatContext()

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"projectState": {"step": None, "firstName": "Claire", "existingClient": False}, "userInput": None,
         "context": {"rejectedBlends": [], "likedBlends": {}, "projects": []}},
        {"projectState": {"step": "product", "firstName": "Claire", "existingClient": False, "ambiance": [],
                          "notes": [], "constraints": [], "blends": []},
         "userInput": {"type": "text", "text": "Un gel douche pour une nouvelle gamme destinée aux sportifs."},
         "context": {"rejectedBlends": [], "likedBlends": {}, "projects": []}},
        {"projectState": {"step": "business", "firstName": "Claire", "product": "Gel douche", "target": "Sportifs",
                          "ambiance": ["Énergie", "Fraîcheur"], "notes": ["Agrumes", "Menthe", "Notes vertes"],
                          "constraints": ["Naturel", "Vegan"], "intensity": "Modérée", "blends": []},
         "userInput": {"type": "groups", "values": {"market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois"}},
         "context": {"rejectedBlends": ["Écume Marine"], "likedBlends": {"Brise de Calabre": "Gel douche Sport Intense"},
                     "projects": []}},
    ]})


class Group(Open):
    key: str
    label: str
    chips: list[str]


class ProjectChoice(Open):
    id: str
    name: str
    product: Optional[str] = None
    date: Optional[str] = None
    blend: Optional[str] = None
    blendFlag: Optional[Literal["choisi", "favori"]] = None


class Turn(Open):
    """One assistant turn — exactly what getAssistantTurn() returns in js/assistant.js."""
    message: str
    step: Optional[str] = None
    projectUpdates: dict[str, Any] = {}
    chips: Optional[list[str]] = None
    multiple: Optional[bool] = None
    groups: Optional[list[Group]] = None
    placeholder: Optional[str] = None
    blends: Optional[list[Blend]] = None
    action: Optional[dict] = None
    confirmation: Optional[dict] = None
    recap: Optional[bool] = None
    resume: Optional[bool] = None
    entry: Optional[bool] = None
    entryOptions: Optional[list[str]] = None
    selected: Optional[list[str]] = None
    selectedGroups: Optional[dict] = None
    hint: Optional[str] = None
    changed: Optional[list[str]] = None
    projectChoices: Optional[list[ProjectChoice]] = None
    prefilled: Optional[list[str]] = None
    prefilledFrom: Optional[str] = None
    noMatch: Optional[bool] = Field(None, description="Ajout de l'API : aucun assemblage assez proche (blends vide → parcours expert).")


# ----------------------------------------------------------------------------
# Brief import / summary
# ----------------------------------------------------------------------------
class BriefFields(Open):
    product: Optional[str] = None
    target: Optional[str] = None
    ambiance: list[str] = []
    notes: list[str] = []
    constraints: list[str] = []
    intensity: Optional[str] = None
    market: Optional[str] = None
    volume: Optional[str] = None
    launch: Optional[str] = None


class BriefAnalysis(BaseModel):
    """Exactly what analyzeBrief() returns in js/brief-import.js."""
    fileName: str
    summary: str
    projectName: str
    fields: BriefFields
    found: list[str]
    missing: list[str]


class SummaryRequest(BaseModel):
    fields: BriefFields
    voice: Literal["client", "sales"] = "client"

    model_config = ConfigDict(json_schema_extra={"examples": [{
        "fields": {"product": "Gel douche", "target": "Sportifs", "ambiance": ["Énergie", "Fraîcheur"],
                   "notes": ["Agrumes", "Menthe"], "constraints": ["Naturel", "Vegan"], "intensity": "Modérée",
                   "market": "Europe", "volume": None, "launch": None},
        "voice": "sales"}]})


class SummaryResponse(BaseModel):
    summary: str


class Composition(BaseModel):
    id: str
    name: str
    family: str
    top: str
    heart: str
    base: str
    tags: str
    technicalName: str
    applications: list[str]
    constraints: list[str]
    intensity: Optional[str] = None
    status: str
    source_url: str
    source_id: str


class ErrorResponse(BaseModel):
    detail: str
