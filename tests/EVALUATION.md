# Vérification de l'extraction — 7 décembre 2026

Le moteur local utilisé est `qwen3:4b-instruct`, via Ollama, avec extraction structurée et validation des sources. Les corrections portent sur le code et les consignes ; aucun poids du modèle n'a été entraîné.

| Jeu | Réunions | Contrôles réussis |
| --- | ---: | ---: |
| Développement | 8 | 171 / 171 |
| Validation devenue régression | 4 | 78 / 78 |
| Scénarios complémentaires | 3 | 63 / 63 |
| Réunion longue, cinq blocs | 1 | 44 / 44 |
| Script original K42 | 1 | 31 / 31 |
| Total | 17 | 387 / 387 |

Les premières exécutions ont interrogé le vrai modèle local. Les vérifications finales réutilisent ses réponses enregistrées, en appliquant le moteur corrigé. Les scénarios qui ont révélé des défauts ont servi à corriger le moteur : ces résultats sont des résultats de régression, pas un score sur un jeu indépendant ni une estimation de précision en production.

Les 59 tests automatiques passent. Ils incluent les tests du portail, des adaptateurs existants, les cas numériques et contextuels du nouveau moteur, ainsi qu'un rejeu des 16 réunions annotées. Les réponses brutes synthétiques sont conservées dans `model_responses.json`. Les valeurs attendues restent dans les fichiers de scénarios et ne sont jamais données au moteur.

Défauts corrigés : nombres français composés et décimaux ; confusion entre secondes et minutes ; mélange cycle/valeur ajoutée ; changement de série pris pour un cycle ; confusion entre temps de présence et temps net ; stock nul confondu avec donnée manquante ; attente en sortie attribuée à une étape ; fournisseur pris pour un responsable ; noms de postes raccourcis ou transformés en identifiants ; corrections et répétitions ; conflits localisés ; objectifs et références hors périmètre ; flux matériels confondus avec informations ; sens, destinataires et doublons des flux d'information ; incertitude de retouche appliquée au parcours normal.

Les champs ambigus restent vides et sourcés. L'échec de tous les appels au modèle est une erreur explicite permettant une nouvelle tentative ; il ne devient pas un brouillon vide présenté comme une extraction réussie.

## Rejouer rapidement

Depuis le dossier du projet :

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Les commandes d'évaluation avec Ollama figurent dans le README. Les diagnostics détaillés de cette exécution sont dans `instance/evaluation-*-verified/`.

## Limites

Ces réunions sont synthétiques. Cette campagne vérifie l'extraction à partir du texte, sans refaire la reconnaissance audio. Elle ne garantit pas le résultat sur une réunion réelle inconnue. Les branches de retouche sont signalées mais ne sont pas dessinées par la carte linéaire actuelle. Le brouillon et les passages sources doivent rester vérifiables avant validation par l'utilisateur.

## Correction après le test K42

Le script K42 original passait 19 contrôles sur 31. Le moteur corrigé passe les 31 contrôles sur les anciennes réponses et sur une nouvelle extraction Ollama. La vérification finale rejoue ces nouvelles réponses avec les derniers contrôles. Aucun chiffre attendu ni nom de poste K42 n’est codé dans le moteur. Les corrections concernent les durées composées, le périmètre produit sans le mot référence, les responsables explicitement identifiés par le lecteur, le stock nul, les relations entre services et les transmissions explicites omises par le modèle. Les deux séries de réponses sont conservées dans k42_regression.json. Le résultat structuré accepté par le portail est dans instance/test-k42-script/vsm-corrige.json.

Cette validation concerne le script texte. La diarisation et la chaîne complète du fichier audio ne sont pas validées par cette correction.
