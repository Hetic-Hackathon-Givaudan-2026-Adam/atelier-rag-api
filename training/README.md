# Préparer les conversations du modèle

## État actuel

`conversations-a-valider.json` contient 18 exemples **synthétiques et non validés** : 12 destinés à une future préparation d'entraînement et 6 réservés à l'évaluation. Aucun client réel, catalogue interne ou historique personnel n'est inclus. Ce petit lot sert à définir le comportement souhaité ; il ne suffit pas à démontrer qu'un entraînement sera utile.

Aucun poids de modèle n'a été modifié. Ce fichier n'est pas chargé automatiquement par l'application. Les réponses proposées sont des cibles de conversation, pas des résultats mesurés. Les catégories train/test sont fixées avant l'évaluation : conserver les 6 tests hors des futurs exemples d'entraînement ou de prompt.

## Relire ensemble

Pour chaque exemple, relire la demande et la réponse attendue. Corriger le contenu, puis remplacer `a_valider` par `valide` uniquement après validation par l'équipe. Vérifier :

- les informations déjà données sont conservées ;
- une seule question utile au maximum est posée ;
- les suggestions restent des pistes à confirmer ;
- aucune référence ou validation technique n'est inventée ;
- l'utilisateur peut poser une question et demander un récapitulatif.

Les formulations « je remplace » décrivent le récapitulatif conversationnel attendu : le code doit toujours valider et enregistrer séparément les changements du brief.

## Suite du travail

1. Valider ce premier lot, puis enrichir avec des cas variés et des conversations à plusieurs tours. Ne pas considérer les variantes d'une même phrase comme des tests indépendants.
2. Mesurer le modèle actuel sur les tests réservés : conservation des informations, absence d'invention, réponse à la question, pertinence de la relance et temps de réponse. Faire une revue humaine ; la formulation n'a pas besoin d'être identique mot pour mot.
3. Comparer d'abord un meilleur prompt et l'accès au catalogue. Le script `scripts/evaluate_extraction.py` existant évalue uniquement l'extraction structurée, pas ces réponses conversationnelles.
4. Si les erreurs restantes justifient un ajustement des poids, choisir le modèle de base et un environnement d'entraînement adapté au matériel disponible, puis exporter uniquement les exemples validés dans son format requis.
5. Comparer le modèle ajusté au modèle initial avant de l'utiliser dans l'API. Les réponses du modèle ne remplacent pas les contrôles du catalogue et du brief.

Le contrat actuel de `app/llm.py` attend du JSON d'extraction : ces réponses textuelles visent une future composante de dialogue. Elles ne doivent pas être utilisées pour remplacer directement l'extracteur existant.
