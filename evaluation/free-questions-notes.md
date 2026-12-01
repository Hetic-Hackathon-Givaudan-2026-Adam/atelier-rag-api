# Questions libres et dix situations crème

Les dix situations de `cream_use_cases.json` décrivent les comportements attendus. Ce sont des exemples synthétiques à évaluer, pas des conversations imposées ni des résultats de test réussis. En particulier, la généralisation des senteurs et les corrections restent à évaluer.

## Séparation des intentions

Le site distingue une question d'une réponse au brief. Un tour de question conserve l'étape et renvoie `projectUpdates: {}`. Une question contenant « vegan » ne sélectionne donc pas cette exigence. Les formulations sans marque interrogative peuvent encore être mal classées : les exemples et tests ne couvrent pas toute la langue française.

Quelques explications usuelles sont fournies par un glossaire local. Pour les autres questions, le site appelle `POST /atelier/question`, protégé par Supabase Auth comme le chat. Ce point d'entrée utilise Ollama avec un contexte de brief limité et sans accès au catalogue ; il ne recommande donc pas de référence. Les instructions seules ne garantissent pas la véracité de toutes les réponses du modèle. Une évaluation manuelle avec des questions inédites reste nécessaire.

Le serveur ngrok doit exécuter cette version de l'API pour que les questions hors glossaire fonctionnent. Aucun push ou redémarrage du serveur distant n'est effectué ici. Si la route manque ou le modèle est indisponible, le site indique qu'il ne peut pas répondre et conserve le brief.

## Vérification

`node --test tests/free-questions.test.cjs` dans atelier-site : 4 tests isolant les questions du brief.

`.\.venv\Scripts\python.exe -m pytest tests/test_questions.py -q` dans atelier-rag-api : 2 tests avec modèle simulé, vérifiant le contexte réduit et le repli en cas d'indisponibilité. Ils ne mesurent pas la qualité du vrai modèle.

Aucun entraînement des poids n'a été réalisé.
