# Givaudan Atelier — API RAG locale

> Projet réalisé pour le **Hackathon HETIC × Givaudan 2026**.
> Site associé : [atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site)

## En bref

- **But** : comprendre le brief d'un client (conversation ou document importé) et lui proposer
  **un assemblage à la fois** (3 au plus) tiré de la banque de créations invendues de Givaudan, ou transmettre son brief à un expert.
- **Stack** : Python, **FastAPI**, **Ollama en local** avec `bge-m3` (recherche) et `qwen2.5:3b` (extraction et explication des assemblages).
- **Données** : l’IA tourne en local. Supabase Auth vérifie les sessions et PostgreSQL conserve les données métier.
- **Documentation interactive (Swagger)** : http://127.0.0.1:8001/docs une fois l'API lancée.

## Démarrage rapide

Depuis `atelier-rag-api`, créer l’environnement Python et installer les dépendances :

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Exporter les variables d’environnement avant de démarrer FastAPI. Le fichier `.env.example`
sert de modèle. Un lancement direct avec Uvicorn utilise l’environnement du processus.

```bash
export SUPABASE_URL='https://votre-projet.supabase.co'
export SUPABASE_ANON_KEY='votre-clé-publique'
export ALLOWED_ORIGINS='http://localhost:5500,http://127.0.0.1:5500'
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Sous Windows, utiliser `python -m venv .venv`, remplacer `.venv/bin/python` par
`.venv\Scripts\python.exe` et définir les variables avec `$env:NOM = "valeur"` dans PowerShell.

- Utiliser le même projet Supabase que le frontend, avec les migrations SQL d’Atelier appliquées.
- `SUPABASE_ANON_KEY` accepte une clé publiable ou une clé `anon` legacy.
  Renseigner `SUPABASE_SERVICE_ROLE_KEY` dans l’environnement **serveur** pour activer la suppression de compte.
- Le site lancé avec `python3 server.py` écoute sur le port **5500**. Ajouter son origine exacte
  à `ALLOWED_ORIGINS` si elle diffère des valeurs ci-dessus.
- Vérifier le démarrage sur **http://127.0.0.1:8001/health** et ouvrir Swagger sur **http://127.0.0.1:8001/docs**.
- Pour activer l’IA et la recommandation, lancer Ollama avec `qwen2.5:3b` et `bge-m3` installés et
  placer les fichiers du challenge dans `data/` ou définir `ATELIER_DATA_DIR`.
  [Format du catalogue](data/README.md)

## Équipe

À compléter

---

## Présentation détaillée

API qui donne son « intelligence » au site **Givaudan Atelier**
([atelier-site](https://github.com/Hetic-Hackathon-Givaudan-2026-Adam/atelier-site)).

- Elle **comprend le besoin du client** (conversation « Créer un projet » ou brief importé).
- Elle **propose un assemblage à la fois**, comme un conseiller : la meilleure correspondance, puis une autre
  si le client la demande (au plus 3), tirées de la banque de créations invendues de Givaudan.
- Le client demande ensuite un échantillon ou un échange avec un expert.
- Si rien ne correspond, elle **propose de transmettre le brief à un expert**. Un score de potentiel
  interne est calculé pour l'équipe commerciale : il n'est **jamais montré au client**.
- Les assemblages refusés par le client ne sont **jamais reproposés**. Ceux qu'il a aimés portent une étiquette.

FastAPI vérifie les jetons auprès de Supabase Auth. Les requêtes PostgREST utilisent
le jeton de l’utilisateur pour appliquer les politiques RLS. Ollama traite le texte libre en local.

## Comment ça marche

| Qui | Fait quoi |
|---|---|
| **Le LLM** (Ollama, `qwen2.5:3b` par défaut) | **Extrait** les informations du texte libre du client : produit, cible, ambiances, notes, exigences, intensité, marché, volume, lancement, intention. Il doit choisir dans les **listes autorisées** (les mêmes que les chips du site) et **citer les mots exacts** du client. À chaque proposition, il **explique** en une phrase pourquoi l’assemblage correspond au brief. |
| **Le code** | Vérifie chaque valeur : elle est rejetée si elle n'est pas dans la liste ou si la citation n'apparaît pas dans le message. Vérifie aussi l'explication avant de l'afficher (voir ci-dessous). Le code décide des étapes, des questions (textes repris du site), des assemblages et des résumés. |
| **La recherche** (embeddings `bge-m3`) | Classe les compositions proposables les plus proches du brief. |

Le LLM ne choisit jamais d'assemblage. Il n'invente ni note, ni prix, ni délai, ni promesse.

### Une proposition à la fois, comme un conseiller

1. **Révélation** : l’API montre **une seule carte**, la meilleure correspondance (`BLENDS_SHOWN = 1`
   dans `app/vocab.py`). Elle confirme toujours les exigences du client.
2. **« Vous avez autre chose ? »** : le client demande une autre proposition **en texte libre** dans le chat,
   sans nouveau bouton. L’intention `another` est reconnue par mots-clés (« une autre », « autre chose »,
   « pas celle-ci », « ça ne me plaît pas », « vous avez d’autres assemblages ? »…, sans accents ni majuscules)
   et par le LLM d’extraction, toujours avec la citation exacte. Les autres intentions gardent la priorité :
   le mot « expert » l’emporte, « échantillon » aussi ; « un autre produit », « un autre projet » ou le chip
   « Autre » ne déclenchent rien. Si la demande change aussi le brief (« autre chose de plus boisé »),
   c’est une modification du brief.
3. L’API propose alors la composition **suivante** dans le classement de `Bank.search` pour le brief actuel,
   en excluant toutes celles déjà montrées dans ce projet. La première du classement confirme les exigences ;
   les suivantes peuvent être « à confirmer par nos experts » (`toConfirm`) et ne portent alors jamais
   l’étiquette « Très proche de votre brief ».
4. **Au plus 3 propositions** (`MAX_PROPOSALS = 3`). Une nouvelle demande, ou plus aucune composition
   disponible, mène au message « Je vous propose d’échanger avec l’un de nos experts… », avec la même forme
   que le chemin « aucun assemblage » (`blends: []`, `noMatch: true`) : le site affiche son bouton expert.

**Mémoire des propositions.** L’API reste sans état. Chaque proposition ajoute la carte à
`projectUpdates.proposedBlends`. Le site garde cette clé dans son état, la renvoie dans `projectState` au tour
suivant et l’enregistre avec le projet (`progressFields`). Un échantillon ou un expert demandé sur une
proposition précédente, encore visible dans le chat, porte bien sur cette composition. Un projet enregistré
avant ce parcours (2 ou 3 assemblages, sans `proposedBlends`) compte ses assemblages comme déjà proposés ;
ses données ne sont pas modifiées.

### Un RAG complet

1. **Retrieval** : `bge-m3` classe les compositions de la banque (`app/retrieval.py`).
2. **Augmentation** : le brief (produit, cible, ambiance, exigences, intensité) et **la** composition proposée
   (nom, famille, notes de tête / cœur / fond, tags) sont placés dans le prompt. Le code y ajoute les notes
   du brief présentes dans cette composition (`notes_du_brief_presentes`). Les notes brutes du brief ne sont
   pas envoyées : le modèle les recopiait dans des compositions qui ne les ont pas.
3. **Génération** : `qwen2.5:3b` rédige, en vouvoyant le client, **une seule phrase** (25 mots au plus) qui cite
   1 ou 2 notes de la composition (`llm.explain`). Ollama impose la forme de la réponse avec un **schéma JSON**
   (*structured outputs*) : `{"why": "...", "notes": ["..."]}`, 1 à 2 notes. Le prompt est fixe (cache
   Ollama) et ne contient **aucune phrase d’exemple** : le modèle 3b les recopiait mot pour mot.
   L’introduction est **fixe**, écrite dans le code :

   ```text
   Voici l'assemblage qui correspond le mieux à votre projet :      (1re proposition)
   Une autre proposition pour votre projet serait :                 (propositions suivantes)

   phrase générée
   ```

**Pourquoi une composition par appel et 40 s ?** Le PC de démonstration n’a pas de carte graphique. Avec
2 compositions dans un même appel, `qwen2.5:3b` écrivait des phrases identiques ou génériques (1 explication
acceptée sur 3). Avec une composition, la réponse fait environ 55 tokens (limite `EXPLAIN_MAX_TOKENS` = 120) et
prend 4 à 7 s sur CPU. Au pire, un tour cumule l’extraction (`LLM_TIMEOUT`, 45 s) et l’explication
(`EXPLAIN_TIMEOUT`, 40 s), soit 85 s : la somme doit rester sous les **90 s** d’attente du site.

Garde-fous, appliqués par le code et non confiés au LLM :

- 1 ou 2 notes citées, et chacune doit exister dans les notes de tête, de cœur ou de fond de la composition
  (comparaison sans accents ni majuscules) ;
- la phrase doit citer au moins une note de la composition : une note entière ou un mot précis
  (« cèdre » pour « bois de cèdre »), jamais un mot vague (« bois », « notes ») ;
- **ambiance** : si la phrase donne à la composition une ambiance du brief (« floral », « doux », « frais »,
  « boisé »…) que ni sa famille ni ses notes ne justifient, la réponse est refusée. Exemple réel : « subtilement
  floral et douce » pour Encens Sacré (oriental, résineux). Les listes de mots sont dans `app/vocab.py`
  (`AMBIANCE_TEXT_WORDS`, `AMBIANCE_EVIDENCE`) ;
- **vérification du texte** : si la phrase mentionne une note du brief (avec les mêmes synonymes que la
  recherche, `NOTE_SYNONYMS`) que la composition ne contient pas, même pour dire qu’elle est absente, la
  réponse est refusée. Exemple réel : « grâce à ses notes vertes » pour Pétales Poudrés. Seules les notes sont
  contrôlées, pas les mots d’ambiance comme « fraîcheur » ;
- aucun autre produit que celui du brief (exemple réel : « enveloppe la bougie » pour un gel douche) ;
- aucun chiffre, prix, délai, volume ni potentiel commercial dans le texte ;
- réponse coupée ou JSON invalide : plan B ;
- attente limitée à `EXPLAIN_TIMEOUT` (40 s par défaut), même si l’extraction a déjà appelé le LLM dans le même tour.

Si une seule vérification échoue, si Ollama est arrêté ou trop lent, le message garde l’introduction sous forme
de phrase fixe (plan B) : « Voici l’assemblage qui correspond le mieux à votre projet. » ou « Voici une autre
proposition pour votre projet. ». La carte et la forme de la réponse ne changent pas. Le log indique
`Explanation path: llm` ou `Explanation path: fallback` avec la raison, et `/health` le reprend dans
`last_explanation`.

Pour mesurer sur sa machine : `.venv\Scripts\python.exe scripts\measure_explain.py` (3 briefs, 1re et
2e proposition : temps, verdict, réponse brute, texte final). `scripts\debug_explain_raw.py [rang]` affiche la
réponse brute du LLM pour une composition, le nombre de tokens et le verdict de `check_explanation`.

Le LLM est un complément, pas un point de blocage. Quand Ollama ne répond pas à temps
(`LLM_TIMEOUT`), est arrêté ou renvoie un JSON invalide, l’API analyse le texte avec les
**mots-clés** (les mêmes règles que le site) et la conversation continue normalement :
le log indique `Detection path: keywords` avec la raison. Une réponse courte (3 mots ou moins)
déjà reconnue par les mots-clés pour l’étape en cours (« Floral », « Modérée », « Europe »)
n’appelle pas le LLM. L’import de brief suit la même règle : sans réponse du LLM, les champs
sont lus par mots-clés et ceux qui manquent restent « À compléter ». Le seul 503 de la
conversation est le catalogue de compositions indisponible. `USE_LLM=0` utilise uniquement
les mots-clés. Le démarrage ne télécharge aucun modèle.

### Changer de modèle

```powershell
$env:CHAT_MODEL = "qwen2.5:7b"; .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

(dans l'invite `cmd` : `set CHAT_MODEL=qwen2.5:7b`). Le 7b doit d'abord être installé : `ollama pull qwen2.5:7b`.

### Autres réglages (variables d'environnement)

| Variable | Par défaut | Rôle |
|---|---|---|
| `CHAT_MODEL` | `qwen2.5:3b` | Modèle d'extraction et d'explication |
| `EMBED_MODEL` | `bge-m3` | Modèle d'embeddings |
| `LLM_TIMEOUT` | `45` | Délai maximum (s) pour un message ; au-delà, l’analyse se fait par mots-clés |
| `LLM_IMPORT_TIMEOUT` | `60` | Délai maximum (s) pour lire un document entier ; au-delà, analyse par mots-clés |
| `EXPLAIN_TIMEOUT` | `40` | Délai maximum (s) pour l’explication de l’assemblage proposé ; au-delà, texte fixe. `LLM_TIMEOUT` + `EXPLAIN_TIMEOUT` doit rester sous 90 s |
| `MATCH_THRESHOLD` | `0.80` | Score minimum pour l'étiquette « Très proche de votre brief » |
| `NO_MATCH_THRESHOLD` | `0.55` | En dessous : « aucun assemblage ne correspond » → expert |
| `STRICT_CONSTRAINTS` | `0` | `1` = ne jamais proposer une composition dont les exigences sont inconnues |
| `ALLOWED_ORIGINS` | `http://localhost:5500,http://127.0.0.1:5500` | Sites autorisés à appeler l'API (CORS) |
| `SUPABASE_URL` | Requis | URL du projet Supabase |
| `SUPABASE_ANON_KEY` | Requis | Clé publique pour Auth et PostgREST |
| `SUPABASE_SERVICE_ROLE_KEY` | Facultatif | Clé privée du serveur pour la suppression de compte |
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
| `GET /health` | État de l'API, d'Ollama, des modèles installés, nombre de compositions gardées / exclues, dernière analyse (`last_extraction` : `llm` ou `keywords` et la raison), dernière explication (`last_explanation` : `llm` ou `fallback`, la raison et la durée) |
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
  "message": "Voici l'assemblage qui correspond le mieux à votre projet.",
  "chips": null, "multiple": false, "groups": null,
  "placeholder": "Une question sur ces assemblages ?",
  "step": "reveal",
  "projectUpdates": { "market": "Europe", "volume": "1 à 10 t", "launch": "6 à 12 mois",
                      "potential": "élevé", "blends": ["…"], "proposedBlends": ["…"] },
  "blends": [
    { "id": "menthe-givree", "name": "Menthe Givrée", "family": "Frais – aromatique",
      "top": "menthe poivrée, eucalyptus, citron vert", "heart": "concombre, feuille de violette",
      "base": "musc, vétiver", "tags": "Naturel à 90 % · Vegan", "match": "Très proche de votre brief" }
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
- Un seul champ est **ajouté** à la réponse : `noMatch: true` quand aucun assemblage ne convient (ou après
  3 propositions). Le site peut l'ignorer.
- Une seule clé est **ajoutée** dans `projectUpdates` : `proposedBlends`, les assemblages déjà proposés dans ce
  projet, que le site renvoie dans `projectState` (voir « Une proposition à la fois »).
- En texte libre à l’étape `reveal`, « vous avez autre chose ? » donne la proposition suivante.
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
3 maximum), l'import (`.txt`, `.docx`, `.pdf` générés, et les cas d'erreur) et le repli par mots-clés
quand le LLM ne répond pas.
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

Le frontend utilise `ATELIER_API_URL` (par défaut `http://127.0.0.1:8001`).
Il appelle `GET /health` pour afficher l’état du service. Les routes de conversation et d’import
exigent un jeton Supabase. Les projets visibles par la conversation sont chargés par le backend
via PostgREST selon le compte authentifié.

Si la conversation ne peut pas joindre l’API (une lenteur d’Ollama ne provoque plus d’erreur : voir plus haut),
le site vérifie la session Supabase avant de passer en simulation. Chaque tour simulé est identifié
et reste en mémoire dans le navigateur. Les erreurs d’authentification, de droits et de stockage
restent visibles. L’import de fichiers reste traité par l’API.
