# Givaudan Atelier — API RAG locale

> Projet réalisé pour le **Hackathon HETIC × Givaudan 2026**.
> Site associé : [atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site)

## En bref

- **But** : comprendre le brief d'un client (conversation ou document importé) et lui proposer
  **3 assemblages** tirés de la banque de créations invendues de Givaudan, ou transmettre son brief à un expert.
- **Stack** : Python, **FastAPI**, **Ollama en local** avec `bge-m3` (recherche) et `qwen2.5:3b` (extraction).
- **Données** : l’IA tourne en local. Supabase Auth vérifie les sessions et PostgreSQL conserve les données métier.
- **Documentation interactive (Swagger)** : http://127.0.0.1:8001/docs une fois l'API lancée.

## Démarrage rapide

### Linux ou WSL

Depuis `atelier-rag-api` :

```bash
cp -n .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### Windows (PowerShell)

Depuis `atelier-rag-api` :

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Configurer et charger le fichier .env

Modifier `.env` dans le dépôt backend. Utiliser des lignes `NOM=valeur`, avec des
guillemets autour des chemins contenant des espaces. Ce fichier est ignoré par Git.
Les variables déjà présentes dans l’environnement ont priorité lors du lancement
avec Uvicorn et `--env-file`.

```dotenv
SUPABASE_URL=https://votre-projet.supabase.co
SUPABASE_ANON_KEY=votre-cle-publique
ALLOWED_ORIGINS=http://localhost:5500,http://127.0.0.1:5500
OLLAMA_HOST=http://127.0.0.1:11434
```

- Utiliser le même projet Supabase que le frontend, avec les migrations Atelier appliquées.
- `SUPABASE_ANON_KEY` accepte une clé publiable ou une clé `anon` legacy.
  `SUPABASE_SERVICE_ROLE_KEY` est facultative et reste dans le `.env` backend. Elle active la suppression de compte.
- Pour une autre adresse de frontend, ajouter son origine exacte à `ALLOWED_ORIGINS`.
- Les scripts Linux dans `atelier-site/scripts/` chargent le même fichier. Conserver un fichier
  compatible Bash avec des fins de ligne LF pour ces scripts.

### Ollama et catalogue

Après installation d’Ollama, démarrer son service si nécessaire. Si une instance tourne
déjà, utiliser cette instance. Dans un second terminal, installer les modèles pour
la démonstration complète :

```text
ollama serve
```

```text
ollama pull qwen2.5:3b
ollama pull bge-m3
ollama list
```

Ces commandes s’utilisent sous Linux et Windows. Avec un service Ollama distant ou un port
différent, renseigner `OLLAMA_HOST`. Pour la recommandation, placer les fichiers du challenge
dans `data/` ou définir `ATELIER_DATA_DIR`. Avec le catalogue, l’API utilise l’index vectoriel
si le modèle d’embeddings est disponible et la recherche lexicale sinon.
[Format du catalogue](data/README.md)

Sans catalogue, FastAPI démarre avec une banque vide. Les parcours Supabase et les tours
guidés restent disponibles, et le frontend peut proposer de transmettre le brief à un expert.
Sans Ollama, les tours qui nécessitent l’extraction IA peuvent passer en simulation sur le site.
`USE_LLM=0` active explicitement l’extraction par mots-clés côté API.

### Lancer FastAPI

Linux ou WSL :

```bash
.venv/bin/python -m uvicorn app.main:app --env-file .env --host 127.0.0.1 --port 8001
```

Windows (PowerShell) :

```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --env-file .env --host 127.0.0.1 --port 8001
```

Vérifier [l’état de l’API](http://127.0.0.1:8001/health) ou ouvrir
[Swagger](http://127.0.0.1:8001/docs). Le frontend écoute sur http://localhost:5500.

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

FastAPI vérifie les jetons auprès de Supabase Auth. Les requêtes PostgREST utilisent
le jeton de l’utilisateur pour appliquer les politiques RLS. Ollama traite le texte libre en local.

## Comment ça marche

| Qui | Fait quoi |
|---|---|
| **Le LLM** (Ollama, `qwen2.5:3b` par défaut) | **Extrait seulement** les informations du texte libre du client : produit, cible, ambiances, notes, exigences, intensité, marché, volume, lancement, intention. Il doit choisir dans les **listes autorisées** (les mêmes que les chips du site) et **citer les mots exacts** du client. |
| **Le code** | Vérifie chaque valeur : elle est rejetée si elle n'est pas dans la liste ou si la citation n'apparaît pas dans le message. Le code décide aussi des étapes, des questions (textes repris du site), des assemblages et des résumés. |
| **La recherche** (embeddings `bge-m3`) | Classe les compositions proposables les plus proches du brief. |

Le LLM n'écrit jamais de message au client. Il n'invente ni assemblage, ni note, ni prix, ni délai, ni promesse.

Quand Ollama ne peut pas analyser un tour de conversation, l’API renvoie un statut 503 avec
le code `ollama_unavailable`. Le site peut alors simuler la conversation. Le choix explicite
`USE_LLM=0` utilise les mots-clés côté API. Le démarrage ne télécharge aucun modèle.

### Changer de modèle

```powershell
$env:CHAT_MODEL = "qwen2.5:7b"; .venv\Scripts\python.exe -m uvicorn app.main:app --env-file .env --host 127.0.0.1 --port 8001
```

(dans l'invite `cmd` : `set CHAT_MODEL=qwen2.5:7b`). Le 7b doit d'abord être installé : `ollama pull qwen2.5:7b`.

### Autres réglages (variables d'environnement)

| Variable | Par défaut | Rôle |
|---|---|---|
| `CHAT_MODEL` | `qwen2.5:3b` | Modèle d'extraction |
| `EMBED_MODEL` | `bge-m3` | Modèle d'embeddings |
| `LLM_TIMEOUT` | `20` | Délai maximum (s) pour un message ; au-delà, Ollama est signalé indisponible |
| `LLM_IMPORT_TIMEOUT` | `60` | Délai maximum (s) pour lire un document entier |
| `MATCH_THRESHOLD` | `0.80` | Score minimum pour l'étiquette « Très proche de votre brief » |
| `NO_MATCH_THRESHOLD` | `0.55` | En dessous : « aucun assemblage ne correspond » → expert |
| `STRICT_CONSTRAINTS` | `0` | `1` = ne jamais proposer une composition dont les exigences sont inconnues |
| `ALLOWED_ORIGINS` | `http://localhost:5500,http://127.0.0.1:5500` | Sites autorisés à appeler l'API (CORS) |
| `SUPABASE_URL` | Requis | URL du projet Supabase |
| `SUPABASE_ANON_KEY` | Requis | Clé publique pour Auth et PostgREST |
| `SUPABASE_SERVICE_ROLE_KEY` | Facultatif | Clé privée du serveur pour la suppression de compte |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | URL du service Ollama |
| `ATELIER_DATA_DIR` | `data/` du dépôt | Répertoire des fichiers du catalogue. Préférer un chemin absolu en configuration |
| `USE_LLM` | `1` | `0` = mots-clés uniquement |

## Les données

Fichiers fournis par Givaudan pour le challenge, **non publiés** dans ce dépôt (voir [data/README.md](data/README.md)) :
`compositions_parfumees.json` (utilisé), `compositions_parfumees.csv` (même contenu, gardé pour référence)
et `referentiel_ingredients.csv`. L’API démarre sans catalogue et les tests qui en dépendent sont ignorés.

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
| `POST /atelier/projects/save` | Création ou mise à jour d’un projet client avec contrôle de révision |
| `POST /atelier/account/delete` | Suppression du compte de la session cliente, après confirmation et vérification du mot de passe |
| `POST /atelier/chat` | Un tour de conversation (contrat de `getAssistantTurn`) |
| `POST /atelier/brief/import` | Lecture d'un brief `.pdf`, `.docx` ou `.txt` (contrat de `analyzeBrief`) |
| `POST /atelier/summary` | Résumé du brief : `{ fields, voice: "client" \| "sales" }` → `{ summary }` |
| `GET /atelier/compositions` | Compositions proposables (`?famille=bois`, `?application=gel douche`) |
| `GET /atelier/compositions/{id}` | Détail d'une composition (ex. `brise-de-calabre`) |

### Authentification

`GET /health` est public. Toutes les routes `/atelier/*` exigent le jeton d’accès
de la session Supabase dans l’en-tête HTTP :

```http
Authorization: Bearer <jeton-acces-supabase>
```

Dans Swagger, utiliser **Authorize** avec le jeton d’un compte de test. Une session
manquante ou invalide renvoie 401. Un compte sans le rôle requis renvoie 403.
Les routes de conversation, d’import, de sauvegarde et de suppression exigent un compte client.

### `POST /atelier/projects/save`

Corps JSON avec `project` (UUID), `expected_revision` et `snapshot` (état du projet).
Utiliser `expected_revision: -1` pour la création. Pour une mise à jour, transmettre la
dernière révision lue. La réponse contient le projet sauvegardé avec sa nouvelle révision.
Une révision périmée renvoie 409. Recharger le projet avant de réessayer.

### `POST /atelier/account/delete`

Le corps JSON contient `password` et `confirm: true`. FastAPI revalide le mot de passe
auprès de Supabase Auth et supprime le compte identifié par le jeton. En cas de succès,
l’API répond `{"deleted": true}`. La suppression est définitive. Une confirmation absente
ou invalide renvoie 422, un mot de passe incorrect renvoie 403 et un secret serveur manquant
rend le service indisponible (503). Les comptes avec MFA vérifié passent par l’assistance.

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

- **Traitement local du document** : le fichier est lu en mémoire par l’API et l’analyse Ollama reste locale. La validation du brief peut enregistrer les champs extraits et le nom du fichier dans Supabase.
- **Les documents importés ne sont jamais enregistrés** : ils sont lus en mémoire puis oubliés.
  Ni le fichier ni son texte n'apparaissent dans les journaux, qui ne contiennent que la taille et les champs trouvés.
- **Aucune session côté serveur** : la conversation reste dans le navigateur du client.
- **Le potentiel (élevé / moyen / faible) est interne** : il est renvoyé dans `projectUpdates.potential`
  pour l'équipe commerciale, mais n'est jamais écrit dans un message au client.
- CORS : les origines du navigateur sont configurées dans `ALLOWED_ORIGINS`.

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

## Branchement du site

Le frontend utilise `ATELIER_API_URL` (par défaut `http://127.0.0.1:8001`).
Il appelle `GET /health` pour afficher l’état du service. Les routes de conversation et d’import
exigent un jeton Supabase. Les projets visibles par la conversation sont chargés par le backend
via PostgREST selon le compte authentifié.

Si la conversation ne peut pas joindre l’API ou qu’Ollama renvoie le code d’indisponibilité prévu,
le site vérifie la session Supabase avant de passer en simulation. Chaque tour simulé est identifié
et reste en mémoire dans le navigateur. Les erreurs d’authentification, de droits et de stockage
restent visibles. L’import de fichiers reste traité par l’API.
