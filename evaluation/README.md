# Évaluation ciblée : crème à la fraise

## Objectif

Conserver le produit et la senteur exprimés par le client, préciser l'application, puis affiner le profil de senteur sans inventer une préférence.

## Nature des données et de l'expérience

`cream_cases.json` contient 8 exemples synthétiques annotés pour les tests. Ils ne proviennent pas de clients et n'ont pas encore été validés par un parfumeur. Ce fichier est un jeu de référence initial, pas un corpus d'entraînement.

Les questions sont sélectionnées par des règles Python et JavaScript. Aucun poids de modèle n'est modifié. Les tests ne mesurent ni la performance d'Ollama, ni la pertinence des recommandations du catalogue, ni la compatibilité technique d'une fragrance avec une crème.

## Critères observables

- Produit et note fraise conservés dans le brief.
- Zone déjà précisée : pas de question répétée.
- Zone inconnue : rester sur la clarification.
- Profil choisi : ambiance correspondante conservée.
- Hésitation : ne pas inventer d'ambiance.
- Demande sans crème : passage au parcours habituel.

## Exécution

Depuis `atelier-rag-api` :

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_cream_flow.py -q
```

Depuis `atelier-site` :

```powershell
node --test tests/cream-flow.test.cjs
```

Vérification du 1 décembre 2026 : 8/8 cas Python et 5/5 tests ciblés JavaScript réussis. Ces cas ont servi au développement des règles : ce n'est pas une évaluation indépendante de généralisation.

## Limites et prochaines étapes

Le scénario est ciblé sur les crèmes et la fraise. Il ne couvre pas encore les négations, les corrections de senteur, les questions générales ou tous les ingrédients. Préparer d'autres exemples validés et réserver des formulations inédites pour une évaluation indépendante avant d'envisager un entraînement.

Le site applique ces règles avant l'appel à l'API distante. Les changements Python doivent être partagés et le serveur redémarré pour être actifs sur l'API ngrok de l'équipe. Aucun push n'a été effectué pour cette modification.
