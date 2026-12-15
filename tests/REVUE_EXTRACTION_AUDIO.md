# Revue du 7 décembre 2026

72 tests automatiques passent. Ils couvrent le portail, les anciennes régressions et les nouveaux cas d'échec. Les diagnostics détaillés des appels réels restent dans `instance/test-k42-audio-fp32/`.

## Résultats observés

- Le script K42 passe ses 31 contrôles sur deux séries de réponses du modèle.
- Le texte réellement reconnu dans `final test.mp3` passe les 31 contrôles adaptés aux informations audibles, sur les réponses du vrai modèle local et après application des corrections finales.
- Le modèle de diarisation détecte cinq voix en FP32 contre une seule en FP16, sans imposer le nombre de voix. Ce constat mesure le nombre détecté, pas une précision complète de chaque frontière de parole.
- La VSM obtenue contient trois étapes, des cycles de 120/70/45 secondes, des valeurs ajoutées de 80/inconnue/30 secondes, des stocks de 48/16/0 et des attentes de 35/12/0 minutes. La demande est de 120 kits/jour, le temps net de 410 minutes/jour et la sortie de 24 kits avec 75 minutes d'attente. Les modes poussé/FIFO et les trois flux d'information sont présents. La boucle de retouche reste signalée.

## Corrections

Le texte Whisper original sert à l'extraction. Le découpage par voix sert à l'affichage des intervenants et ne doit pas modifier les phrases interprétées pour la VSM. Les fragments incomplets sont regroupés avec conservation des positions d'origine et des horodatages.

La diarisation utilise FP32 ; sa clé de cache a changé pour ne pas réutiliser les résultats FP16 erronés. L'alignement acoustique conserve son réglage existant.

Une organisation de pilotage ne devient plus une opération. Un nombre seul ou un simple début de mot ne constitue pas un nom d'étape. Les mesures négatives sont refusées. Les mesures et transferts sont rattachés au poste cité ; le sens des transferts suit l'ordre des postes dans la phrase. Une citation tronquée ne peut pas réduire une durée composée. Les incertitudes sont vérifiées dans la proposition concernant le champ, sans contaminer les autres champs du paragraphe.

Les réponses du modèle sont limitées à 1 500 tokens. Une réponse tronquée est subdivisée et relancée. Les blocs déjà connus comme trop longs sont mémorisés pour éviter de répéter leur génération complète. Un échec non récupéré conserve le traitement en erreur et garde l'audio, la transcription et les diagnostics pour une relance. Le lecteur du résultat audio utilise le vrai nom du fichier.

## Limites

Les données du script et de cet audio ont servi à corriger le moteur : ce sont désormais des tests de régression, pas une garantie sur des réunions inconnues. Les vérifications finales rejouent les réponses enregistrées des appels réels. Les noms non prononcés ne sont pas inventés ; les descriptions génériques du type « responsable de la fermeture » ne remplacent pas une identité. La transcription conserve la variante « composant Atlas », phonétiquement proche du nom écrit « Composants Atlas ». Le calcul local reste de plusieurs minutes selon les blocs.

Avant le prochain upload, redémarrer le serveur afin de charger les modules corrigés.
