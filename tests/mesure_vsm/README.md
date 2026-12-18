# Mesure de l’extraction VSM

Les 10 réunions de régression ont servi à corriger l’extracteur. Les 20 autres ont été réservées à la validation. Ces textes français synthétiques testent la conversion d’une transcription en brouillon. Ils ne mesurent ni la reconnaissance vocale, ni la séparation des voix, ni le temps de traitement de l’audio.

Chaque entrée contient un titre, un texte avec les interventions séparées par une barre verticale, les étapes attendues dans l’ordre et les champs attendus. Les numéros de postes commencent à zéro. Un point est attribué pour chaque étape attendue retrouvée, un pour la séquence complète exacte et un par champ de référence. Les accents et la casse sont ignorés. Une étape supplémentaire fait échouer la séquence. Les champs non ciblés et les autres données inventées ne sont pas systématiquement pénalisés. Le contrôle des flux porte sur les extrémités demandées. Le contrôle de branche porte sur le signalement d’un parcours secondaire. Une réunion réussie sur tous les contrôles peut donc encore nécessiter des corrections.

## Relire les résultats archivés

Décompresser l’archive et exécuter les commandes suivantes depuis le dossier contenant le script. Python standard suffit. Chaque numéro de fichier correspond à la position de la réunion dans son jeu, à partir de 1.

    python benchmark.py regression avant
    python benchmark.py regression apres
    python benchmark.py validation validation

Chaque dossier contient les brouillons, les notes du modèle et le détail des écarts dans resultats.txt. Le nombre de contrôles réussis est divisé par le nombre total de contrôles, toutes réunions du jeu confondues.

## Refaire une extraction dans le dépôt

Depuis la racine du projet, démarrer Ollama avec qwen3:4b-instruct disponible localement, puis exécuter les commandes suivantes. Choisir à chaque passage un nouveau répertoire de résultats. L’option --run refuse de remplacer un résultat existant.

    .venv\Scripts\python.exe tests\mesure_vsm\benchmark.py regression instance\mesure-regression --run
    .venv\Scripts\python.exe tests\mesure_vsm\benchmark.py validation instance\mesure-validation --run

Le modèle reçoit uniquement le titre et les interventions. Les estimations sont désactivées. Le contrôle global est activé pour la nouvelle version. Les durées incluent le temps d’attente local. La version est l’empreinte SHA-256 des six modules d’extraction listés dans le script. Les modules d’interface et de revue humaine sont exclus de ce calcul. Les résultats peuvent varier selon le modèle installé et la machine.
