# Givaudan Atelier — API RAG locale

> Projet réalisé pour le **Hackathon HETIC × Givaudan 2026**.
> Site associé : [atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site)

## En bref

- **But** : comprendre le brief d'un client (conversation ou document importé) et lui proposer
  **3 assemblages** tirés de la banque de créations invendues de Givaudan, ou transmettre son brief à un expert.
- **Stack** : Python, **FastAPI**, **Ollama en local** avec `bge-m3` (recherche) et `qwen2.5:3b` (extraction).
- **Aucune API externe, aucune donnée envoyée à l'extérieur** : tout tourne sur l'ordinateur.
- **Documentation interactive (Swagger)** : http://127.0.0.1:8001/docs une fois l'API lancée.

### Démarrage rapide (Windows)

1. Installer [Python 3.10+](https://www.python.org) et [Ollama](https://ollama.com), puis les deux modèles :
   `ollama pull bge-m3` et `ollama pull qwen2.5:3b`.
2. Dans le dossier du projet : `python -m venv .venv` puis
   `.venv\Scripts\python.exe -m pip install -r requirements.txt`.
3. Déposer les fichiers de données du challenge dans `data/` (ils ne sont **pas publiés** : voir
   [data/README.md](data/README.md)).
4. Lancer : `.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001`.
5. Ouvrir le site [atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site) sur
   `http://localhost:3000` : la pastille passe à « IA locale connectée ».

Le détail de chaque étape est plus bas.

## Équipe

À compléter

---

## Présentation détaillée

API qui donne son « intelligence » au site **Givaudan Atelier**
([atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site)).

- Elle **comprend le besoin du client** (conversation « Créer un projet » ou brief importé).
- Elle **propose 3 assemblages** tirés de la banque de créations invendues de Givaudan.
- Le client demande ensuite un échantillon ou un échange avec un expert.
- Si rien ne correspond, elle **propose de transmettre le brief à un expert**. Un score de potentiel
  interne est calculé pour l'équipe commerciale : il n'est **jamais montré au client**.
- Les assemblages refusés par le client ne sont **jamais reproposés**. Ceux qu'il a aimés portent une étiquette.

**Tout tourne sur l'ordinateur** avec Ollama : aucune API externe, aucune donnée envoyée à l'extérieur.

L'API renvoie exactement les mêmes formes de données que les deux fonctions simulées du site
(`getAssistantTurn` et `analyzeBrief`) : le site l'utilise quand elle répond, et garde sa simulation sinon
(voir « Branchement du site »).

## Comment ça marche

| Qui | Fait quoi |
|---|---|
| **Le LLM** (Ollama, `qwen2.5:3b` par défaut) | **Extrait seulement** les informations du texte libre du client : produit, cible, ambiances, notes, exigences, intensité, marché, volume, lancement, intention. Il doit choisir dans les **listes autorisées** (les mêmes que les chips du site) et **citer les mots exacts** du client. |
| **Le code** | Vérifie chaque valeur : elle est rejetée si elle n'est pas dans la liste ou si la citation n'apparaît pas dans le message. Le code décide aussi des étapes, des questions (textes repris du site), des assemblages et des résumés. |
| **La recherche** (embeddings `bge-m3`) | Classe les compositions proposables les plus proches du brief. |

Le LLM n'écrit jamais de message au client. Il n'invente ni assemblage, ni note, ni prix, ni délai, ni promesse.

**Plan B automatique** : si Ollama est arrêté, trop lent (délai `LLM_TIMEOUT`, 20 s par défaut) ou
renvoie un JSON invalide, l'API utilise les **règles de mots-clés du site** (même comportement qu'aujourd'hui).
Le chemin utilisé (`llm` ou `keywords`) est écrit dans le journal et visible dans `GET /health`.

## Installation (Windows, une seule fois)

Prérequis : Python 3.10 ou plus, et [Ollama](https://ollama.com) lancé avec les deux modèles :

```powershell
ollama pull qwen2.5:3b
```
```powershell
ollama pull bge-m3
```

Dans le dossier du projet :

```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Lancer l'API

```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

- Swagger (documentation et essais) : **http://127.0.0.1:8001/docs**
- Le port **8001** évite tout conflit avec l'ancienne API (8000) et le site (3000).
- Au premier démarrage, les embeddings des compositions sont calculés puis mis en cache
  (`data/embeddings_cache.npz`). Ils ne sont recalculés que si les données ou le modèle changent.
- Au démarrage, le modèle de chat est préchargé (environ 20 s sur ce PC) pour que le premier message ne
  dépasse pas le délai. Attendre la ligne `Chat model qwen2.5:3b loaded` dans le terminal avant la démo.
- Si un modèle manque, l'API ne le télécharge pas : elle affiche dans le journal la commande `ollama pull …` à lancer.

### Changer de modèle

```powershell
$env:CHAT_MODEL = "qwen2.5:7b"; .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

(dans l'invite `cmd` : `set CHAT_MODEL=qwen2.5:7b`). Le 7b doit d'abord être installé : `ollama pull qwen2.5:7b`.

### Autres réglages (variables d'environnement)

| Variable | Par défaut | Rôle |
|---|---|---|
| `CHAT_MODEL` | `qwen2.5:3b` | Modèle d'extraction |
| `EMBED_MODEL` | `bge-m3` | Modèle d'embeddings |
| `LLM_TIMEOUT` | `20` | Délai maximum (s) pour un message ; au-delà → mots-clés |
| `LLM_IMPORT_TIMEOUT` | `60` | Délai maximum (s) pour lire un document entier |
| `MATCH_THRESHOLD` | `0.80` | Score minimum pour l'étiquette « Très proche de votre brief » |
| `NO_MATCH_THRESHOLD` | `0.55` | En dessous : « aucun assemblage ne correspond » → expert |
| `STRICT_CONSTRAINTS` | `0` | `1` = ne jamais proposer une composition dont les exigences sont inconnues |
| `ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Sites autorisés à appeler l'API (CORS) |
| `USE_LLM` | `1` | `0` = mots-clés uniquement |

## Les données

Fichiers fournis par Givaudan pour le challenge, **non publiés** dans ce dépôt (voir [data/README.md](data/README.md)) :
`compositions_parfumees.json` (utilisé), `compositions_parfumees.csv` (même contenu, gardé pour référence)
et `referentiel_ingredients.csv`. Sans eux, l'API ne démarre pas et les tests qui en dépendent sont ignorés.

- **50 compositions**, dont **38 gardées**. Les **12 exclues** ont `proposable = non` :
  8 sont « vendue » et 4 « à reformuler » (elles contiennent du Lilial).
- Chaque composition est convertie en assemblage au format du site :
  `{ id, name, family, top, heart, base, tags }`, plus `match`, `liked`, `toConfirm` et `technicalName` si besoin.
  - `top`, `heart` et `base` viennent des notes de tête, de cœur et de fond du fichier. Aucune note n'est inventée.
  - `tags` vient des contraintes, par exemple « Naturel à 85 % · Vegan · Conforme IFRA ». Le tag est vide si les contraintes sont « inconnu ».

### Noms d'affichage (`data/display_names.json`)

Les compositions « réelles » ont un nom technique ou anglais (« Shower gel GM1006 », « Mango peach ») qui ne doit
pas être montré au client. Chacune reçoit un **nom d'affichage** élégant (« Rosée Fruitée », « Mangue Solaire ») :

- `name` = le nom d'affichage, montré au client ;
- `technicalName` = le nom de la banque, pour l'équipe commerciale. Ce champ est absent quand le nom est déjà élégant ;
- l'`id` reste calculé à partir du nom technique : il ne change pas si l'on modifie un nom d'affichage.

Le fichier `data/display_names.json` **se modifie à la main**. Seul le champ `displayName` compte ; `source` et
`llmProposal` sont gardés pour la traçabilité. Après une modification, redémarrer l'API.

Pour une nouvelle composition sans nom, lancer le script :

```powershell
.venv\Scripts\python.exe scripts\generate_display_names.py
```

- Le script propose des noms avec le LLM local et vérifie chacun : 2 ou 3 mots, ni marque, ni type de produit,
  ni code, ni doublon. Il ne réécrit jamais une entrée existante.
- **Relisez toujours les noms générés** : le 3b en propose souvent de fades ou d'hors sujet.
- Tant qu'une composition n'a pas de nom, l'API affiche un nom de secours (« famille + note principale ») et
  l'écrit dans le journal, mais jamais le nom technique.

## La recherche des assemblages

1. **Requête** construite à partir du brief : produit, cible, ambiances (et leurs notes), notes, intensité, exigences.
2. **Score** = similarité cosinus (bge-m3), plus de petits bonus :
   - +0,10 si les applications de la composition contiennent le produit (ou « polyvalent ») ;
   - +0,05 si l'intensité correspond ;
   - +0,05 par note demandée retrouvée dans la pyramide (+0,15 maximum).
3. **Filtres stricts** :
   - seules les compositions proposables sont gardées ;
   - une composition dont les contraintes **connues** contredisent une exigence du client
     (Vegan, Naturel, Biodégradable, Sans allergène majeur) est écartée ;
   - un assemblage refusé par le client (`context.rejectedBlends`) n'est jamais renvoyé.
4. **Contraintes inconnues** : la composition reste possible pour compléter la liste, avec une pénalité de −0,10.
   Elle n'est **jamais en 1re position** et n'est **jamais présentée comme conforme** :
   - l'assemblage reçoit `toConfirm: ["Vegan"]` (les exigences du client qui sont inconnues) ;
   - ses tags se terminent par « Vegan à confirmer par nos experts », une mention par exigence, séparées par « · ».

   Avec `STRICT_CONSTRAINTS=1`, ces compositions ne sont jamais proposées.
5. **Aucun résultat** si l'un de ces cas se présente :
   - aucune composition ne passe les filtres ;
   - aucune composition ne **confirme** les exigences du client ;
   - le meilleur score est sous 0,55.

   Le tour « reveal » dit alors : « Aucun assemblage de notre banque ne correspond assez à votre brief… »,
   avec `blends: []` et `noMatch: true`. Le site affiche déjà, dans ce cas, le lien « échanger avec un expert ».
   Le potentiel est quand même calculé.

**Seuils** (mesurés avec bge-m3 sur la banque réelle) :
- un bon brief donne un premier score de 0,88 à 1,0, d'où l'étiquette « Très proche » à partir de **0,80** ;
- un brief sans aucune information utile donne environ 0,48, d'où « aucun résultat » sous **0,55**.

## Les routes

| Route | Rôle |
|---|---|
| `GET /health` | État de l'API, d'Ollama, des modèles installés, nombre de compositions gardées / exclues |
| `POST /atelier/chat` | Un tour de conversation (contrat de `getAssistantTurn`) |
| `POST /atelier/brief/import` | Lecture d'un brief `.pdf`, `.docx` ou `.txt` (contrat de `analyzeBrief`) |
| `POST /atelier/summary` | Résumé du brief : `{ fields, voice: "client" \| "sales" }` → `{ summary }` |
| `GET /atelier/compositions` | Compositions proposables (`?famille=bois`, `?application=gel douche`) |
| `GET /atelier/compositions/{id}` | Détail d'une composition (ex. `brise-de-calabre`) |

### `POST /atelier/chat`

**Sans état** : le site envoie tout à chaque appel, et le serveur ne garde aucune session.

```json
{
  "projectState": { "step": "business", "firstName": "Claire", "existingClient": false,
                    "product": "Gel douche", "target": "Sportifs", "ambiance": ["Énergie", "Fraîcheur"],
                    "notes": ["Agrumes", "Menthe"], "constraints": ["Naturel", "Vegan"],
                    "intensity": "Modérée", "blends": [] },
  "userInput": { "type": "groups", "values": { "market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois" } },
  "context": {
    "rejectedBlends": ["Écume Marine"],
    "likedBlends": { "Brise de Calabre": "Gel douche Sport Intense" },
    "projects": []
  }
}
```

Réponse (raccourcie) :

```json
{
  "message": "Merci. Voici trois assemblages sélectionnés pour votre projet.",
  "chips": null, "multiple": false, "groups": null,
  "placeholder": "Une question sur ces assemblages ?",
  "step": "reveal",
  "projectUpdates": { "market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois",
                      "potential": "élevé", "blends": ["…"] },
  "blends": [
    { "id": "menthe-givree", "name": "Menthe Givrée", "family": "Frais – aromatique",
      "top": "menthe poivrée, eucalyptus, citron vert", "heart": "concombre, feuille de violette",
      "base": "musc, vétiver", "tags": "Naturel à 90 % · Vegan", "match": "Très proche de votre brief" },
    { "id": "brise-de-calabre", "name": "Brise de Calabre", "…": "…", "liked": "Gel douche Sport Intense" }
  ]
}
```

- `userInput` : `null` (premier tour), `{type:"chips", values:[…]}`, `{type:"groups", values:{market, volume, launch}}`,
  `{type:"text", text}` ou `{type:"action", action}`.
  - Actions possibles : `resume`, `sample`, `expert`, `edit_brief`, `edit_topic`, `start_chat`,
    `import_validated`, `choose_project`, `start_from_project`.
  - Champs qui accompagnent une action : `blendId`, `projectId`, `topic`, `orderNumber`, `name`, `address`,
    `fields`, `projectName`.
- Toutes les étapes du site sont reprises :
  - parcours principal : `product`, `ambiance`, `constraints`, `intensity`, `business`, `reveal`, `done` ;
  - modification du brief : `edit`, `edit-<sujet>` ;
  - reprise d'un projet existant : `choose-project`, `from-ambiance`, `from-newambiance`, `from-intensity`.
- La réponse n'a que les champs que la fonction du site renvoie pour ce cas. Les champs possibles sont :
  `message, chips, multiple, groups, placeholder, step, projectUpdates, blends, action, confirmation, recap,
  resume, entry, entryOptions, selected, selectedGroups, hint, changed, projectChoices, prefilled, prefilledFrom`.
- Un seul champ est **ajouté** : `noMatch: true` quand aucun assemblage ne convient. Le site peut l'ignorer.
- Pour `sample`, le numéro envoyé par le site (`orderNumber`) est conservé.

### `POST /atelier/brief/import`

Envoi d'un fichier (champ `file`, en `multipart`). Réponse identique à `analyzeBrief()` :

```json
{
  "fileName": "Brief_Aqua_Sport.docx",
  "summary": "Un gel douche pour sportifs, vendu en Europe. Vous recherchez une fragrance énergisante et fraîche, autour des agrumes et de la menthe, avec une formule vegan et naturelle.",
  "projectName": "Aqua Sport",
  "fields": { "product": "Gel douche", "target": "Sportifs", "ambiance": ["Énergie", "Fraîcheur"],
              "notes": ["Agrumes", "Menthe"], "constraints": ["Vegan", "Naturel"], "intensity": "Modérée",
              "market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois" },
  "found": ["product", "target", "ambiance", "notes", "constraints", "intensity", "market", "volume", "launch"],
  "missing": []
}
```

- **Notes** : si le document cite des notes, elles sont gardées (validées par rapport aux notes connues du site
  et à `referentiel_ingredients.csv`). Sinon, elles sont déduites de l'ambiance, comme sur le site.
- **Erreurs (messages en français)** :
  - `.doc` ou autre format → **415** « Ce format n'est pas pris en charge… » ;
  - plus de 10 Mo → **413** ;
  - fichier vide → **422** « Ce fichier est vide. » ;
  - PDF scanné sans texte → **422** « Nous n'avons pas pu lire de texte dans ce document. S'agit-il d'un scan ? ».

## Confidentialité (RGPD)

- **100 % local** : Ollama tourne sur l'ordinateur ; aucune donnée ne sort de la machine.
- **Les documents importés ne sont jamais enregistrés** : ils sont lus en mémoire puis oubliés.
  Ni le fichier ni son texte n'apparaissent dans les journaux, qui ne contiennent que la taille et les champs trouvés.
- **Aucune session côté serveur** : la conversation reste dans le navigateur du client.
- **Le potentiel (élevé / moyen / faible) est interne** : il est renvoyé dans `projectUpdates.potential`
  pour l'équipe commerciale, mais n'est jamais écrit dans un message au client.
- CORS : seul le site local (`localhost:3000`) peut appeler l'API.

## Tests et benchmark

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Dans les tests, le LLM est simulé et les embeddings sont lexicaux et déterministes : aucun appel à Ollama.
Ils couvrent un test par type de tour du site, la recherche (filtres, refus, « liked », aucun résultat,
3 maximum) et l'import (`.txt`, `.docx`, `.pdf` générés, et les cas d'erreur).
Sans les fichiers de données (clone neuf), les tests qui en dépendent sont **ignorés** (`skipped`) avec la raison.

```powershell
.venv\Scripts\python.exe scripts\benchmark_models.py
```

Le benchmark envoie 5 messages réalistes et 1 brief à chaque modèle installé (`qwen2.5:3b`, `qwen2.5:7b`).
Il affiche le temps moyen et vérifie si les champs extraits sont justes. Un modèle absent est ignoré, avec la
commande `ollama pull` à lancer.

## Limites du prototype

- Sur un PC sans carte graphique, `qwen2.5:3b` répond en **environ 7 s par message** et **25 s pour un brief**.
- La qualité de la recherche dépend des données. Par exemple, aucune composition n'est à la fois
  « naturelle » et « biodégradable » : ce brief part donc vers un expert.
- Beaucoup de compositions ont des contraintes et une intensité « inconnu ».
- Les noms d'affichage des compositions « réelles » ont été proposés par le LLM puis relus à la main.
  Ils restent modifiables dans `data/display_names.json`.
- Le référentiel d'ingrédients n'indique pas le niveau (tête, cœur, fond). Si une composition n'avait pas de notes,
  sa pyramide resterait vide plutôt que d'être inventée (ce cas n'existe pas dans les données actuelles).
- Pas d'authentification : l'API est faite pour tourner sur le poste de démonstration.

## Branchement du site

Le site [atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site) est branché sur
cette API (adresse dans `js/config.js` du site, `http://127.0.0.1:8001` par défaut) :

- au chargement, il appelle `GET /health` ; une pastille indique « IA locale connectée » ou « Mode simulation » ;
- `getAssistantTurn` appelle `POST /atelier/chat`, et l'import de brief appelle `POST /atelier/brief/import` ;
- l'historique du client (assemblages refusés ou aimés, projets existants) est envoyé dans `context` ;
- si l'API ou Ollama ne répond pas (arrêt, délai dépassé), le site **repasse automatiquement en simulation**,
  sans erreur visible pour le client.
