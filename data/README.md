# Données (non publiées)

Les données de compositions viennent du **challenge Givaudan** (Hackathon HETIC × Givaudan 2026).
Elles appartiennent à Givaudan et **ne sont pas publiées** dans ce dépôt (elles sont dans `.gitignore`).

Pour faire tourner l'API, déposez dans ce dossier `data/` :

| Fichier | Format | Rôle |
|---|---|---|
| `compositions_parfumees.json` | JSON (UTF-8), liste de 50 objets `{ id, texte_recherche, champs_recherche, filtres, metadonnees }` (nom, famille, notes de tête / cœur / fond, contraintes, intensité, applications, statut, `proposable`…) | **Utilisé** par l'API : banque des créations proposables |
| `compositions_parfumees.csv` | CSV, même contenu que le JSON | Gardé pour référence (non lu par l'API) |
| `referentiel_ingredients.csv` | CSV (UTF-8, séparateur `;`) : `nom;famille;origine;description_olfactive;origine_verifiee;source_origine` | Validation des notes citées dans un brief importé |

Fichiers présents dans le dépôt ou créés automatiquement :

- `display_names.json` : **publié**, c'est notre fichier. Il donne un nom d'affichage élégant à chaque
  composition dont le nom est technique (voir le README principal).
- `embeddings_cache.npz` : **créé au premier démarrage** (cache des embeddings `bge-m3`), non publié.

Sans les deux premiers fichiers, l'API ne démarre pas et les tests qui en ont besoin sont ignorés
(`pytest` affiche la raison).

Un autre dossier peut être utilisé avec la variable d'environnement `ATELIER_DATA_DIR`.
