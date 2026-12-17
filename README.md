# Atelier VSM

Atelier VSM aide un analyste à construire une cartographie de l'état actuel d'un processus à partir d'une réunion enregistrée. À partir de la transcription, l'application propose des étapes, des mesures et des flux d'information. L'analyste vérifie le brouillon avant de publier la carte.

| Composant | Responsabilité | Fichiers |
| --- | --- | --- |
| Portail et stockage | Authentifier les utilisateurs, traiter les analyses en arrière-plan et sauvegarder les projets et leurs révisions dans SQLite | `serveur.py`, `portail.js` |
| Transcription | Reconnaître la parole, produire des segments horodatés et attribuer les voix selon les réglages | `audio/transcribe.py` |
| Extraction | Proposer des faits structurés, vérifier leurs citations, harmoniser les unités et assembler le brouillon | `extraction_structuree.py`, `extraction_globale.py`, `extraction_vsm.py` |
| Vérification et rendu | Résoudre les points signalés, calculer les indicateurs et générer les exports | `verification_vsm.py`, `modele.js`, `carte.js`, `atelier.js` |

## Démonstration de soutenance

Dans un terminal PowerShell ouvert à la racine du projet, utiliser le même identifiant que pour la connexion. Au premier lancement, créer le compte avec la commande `init-admin` décrite plus bas. Le portail de démonstration utilise uniquement la bibliothèque standard Python.

```powershell
.\.venv\Scripts\python.exe serveur.py demo --login ilyas
.\.venv\Scripts\python.exe serveur.py run
```

Se connecter puis ouvrir **Démonstration — Assemblage de pompes** dans les cartographies. Ce cas fictif est chargé depuis [exemple-pompes.json](exemple-pompes.json) et peut être modifié, validé et exporté. La commande conserve les modifications si l'exemple existe déjà pour ce compte. Si le serveur tourne déjà, la première commande suffit.

1. Montrer d'où viennent les données sur un enregistrement de répétition déjà traité. Ouvrir une mesure, retrouver sa citation horodatée et expliquer comment l'analyste tranche un conflit.
2. Sur la carte des pompes, expliquer le takt. Avec 420 minutes nettes par jour et une demande de 80 unités par jour, il vaut **315 s/unité**. Les trois cycles totalisent 450 s et les attentes 90 min, soit un temps de traversée de **97 min 30 s** pour ce parcours séquentiel.
3. Modifier une mesure, enregistrer le brouillon, traiter les points de vérification et exporter la carte. Le cas fictif permet de réaliser cette partie sans transcription ni service externe.

### Présenter les résultats

Les tests du portail contrôlent les droits, les révisions et la publication. Les scénarios d'extraction rejoués vérifient la transformation des réponses enregistrées en faits et en cartes. Ils mesurent la régression sur des cas connus. Une évaluation de bout en bout doit repartir des enregistrements et comparer séparément la transcription et les faits extraits à une annotation humaine. Voir [le protocole et les résultats](tests/EVALUATION.md).

Un champ inconnu reste vide. Pour un parcours ramifié, le takt peut être calculé si la demande et le temps disponible sont connus. Les totaux de cycle et de traversée du parcours séquentiel sont alors omis, car les branches demandent de définir un trajet de référence.

## Démarrer sous Windows

Depuis le dossier du dépôt sur `main`, avec Python 3.12 installé :

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r audio/requirements.txt
.\.venv\Scripts\python.exe serveur.py init-admin --login ilyas
```

Choisir le mot de passe au clavier. Avant la première transcription, accepter les conditions du [modèle de séparation des intervenants](https://huggingface.co/pyannote/speaker-diarization-community-1) avec un compte Hugging Face et utiliser un jeton de lecture de ce compte. Dans PowerShell 7 :

```powershell
$env:HF_TOKEN = Read-Host "Jeton Hugging Face" -MaskInput
.\.venv\Scripts\python.exe serveur.py run
```

Ouvrir [Atelier VSM](http://127.0.0.1:8000). Le serveur lie son port à l’interface locale. La première transcription télécharge les poids des modèles. Le traitement s’effectue ensuite sur la machine. Si un environnement audio fonctionne déjà, définir `VSM_AUDIO_PYTHON` avec le chemin absolu de son exécutable Python avant de lancer le serveur. Le portail et les tests utilisent uniquement la bibliothèque standard Python et peuvent démarrer avant l’installation des modèles.

## Comptes

| Rôle | Accès |
| --- | --- |
| Administrateur | Crée les comptes depuis le portail, consulte et modifie tous les projets et relance les traitements en échec. |
| Analyste | Charge les réunions, relance ses traitements, corrige et valide ses projets. Consulte aussi les cartes validées de l’équipe. |
| Lecteur | Consulte et exporte les cartes validées. |

Les cartes validées sont partagées avec les comptes du même atelier. Les transcriptions sont réservées au propriétaire analyste et aux administrateurs. Les mots de passe sont salés et dérivés avec PBKDF2. La session expire après douze heures ou à la déconnexion.

## De l’audio à la carte

1. Sélectionner un enregistrement, puis la qualité **Rapide** (small), **Équilibrée** (medium) ou **Haute précision** (large-v3). Les largeurs de faisceau sont respectivement 1, 3 et 5. Utiliser Rapide pour un premier essai sur CPU.
2. Lancer le traitement. Le serveur exécute `audio/transcribe.py` en arrière-plan puis appelle le convertisseur sur le JSON horodaté. On peut quitter le portail et retrouver le travail après reconnexion. Les tâches en cours reprennent après redémarrage du serveur.
3. Ouvrir la cartographie et le volet **Transcription et points à vérifier**. Le convertisseur reconnaît les formulations françaises documentées dans [CONVERSION.md](CONVERSION.md). Un entretien sans étape reconnue ouvre un brouillon vide avec sa transcription pour la saisie manuelle.
4. Corriger les valeurs, enregistrer le brouillon ou **Valider la carte**. La validation la rend visible aux lecteurs. Réenregistrer en brouillon retire cette visibilité. Les modifications simultanées sont détectées par un numéro de révision.
5. Exporter en SVG, en JSON ou imprimer en PDF depuis le même éditeur. Les mesures inconnues restent indiquées « n.r. ».

Les données privées sont stockées dans `instance/` ou le chemin défini par `VSM_DATA`. L’audio est conservé pour la réécoute et la relance. Utiliser un seul processus serveur par dossier de données. Les réglages GPU et les dépendances audio figurent dans [audio/README.md](audio/README.md).

## Vérifier l’intégration

### Analyse contextuelle avec Ollama

L’extraction locale rapproche les fragments voisins et affiche leurs passages horodatés dans **Transcription et points à vérifier**. Par exemple, après « Montage : cycle 4 minutes », « Non, je corrige : 3 minutes » donne un cycle de 180 secondes. Deux valeurs incompatibles sans correction explicite laissent le champ vide. Une question, un objectif ou une mesure par lot reconnus restent dans les points à vérifier. Ces règles fonctionnent sans Ollama.

Le modèle local configuré est `qwen3:4b-instruct`. Sur cette installation, le lanceur démarre automatiquement Ollama puis le site :

```powershell
powershell -ExecutionPolicy Bypass -File .\start-vsm.ps1
```

Le moteur et ses modèles sont dans `../.runtime-ollama/`. Aucune clé API payante n'est nécessaire. Le premier téléchargement nécessite Internet. La transcription et l'extraction se font ensuite sur la machine serveur. Les utilisateurs du site n'installent aucun logiciel.

Le moteur par défaut est `structured-v2` dans `extraction_structuree.py`. Il demande un objet JSON par champ, puis vérifie les nombres, unités, citations et statuts avant de construire la carte. `nombres_fr.py` normalise les nombres français. Des mesures explicitement étiquetées peuvent compléter les omissions du modèle, à partir du texte source et des postes reconnus. Un conflit non résolu laisse le champ concerné vide. Les liaisons physiques identifiées peuvent former un graphe. Les parcours incertains sont signalés dans le brouillon.

Les blocs font environ 1 400 caractères avec deux fragments de recouvrement et un contexte de 4 096 tokens. Une RTX 3050 Ti de 4 Go peut déporter une partie du calcul sur le CPU. Le modèle reste chargé dix minutes et est déchargé avant la transcription pour libérer la VRAM. Les réponses identiques sont réutilisées depuis `instance/structured-cache/` ; `VSM_STRUCTURED_CACHE` remplace ce dossier. Effacer ce cache après un changement de poids du modèle. L'échec de tous les blocs fait échouer explicitement le traitement et conserve l'audio pour une nouvelle tentative. En cas d’échec partiel, les résultats exploitables peuvent être présentés en brouillon pour vérification.

`extraction_config.json` sélectionne le modèle ; `VSM_OLLAMA_MODEL` le remplace pour un lancement. Une valeur vide utilise les anciennes règles sans LLM. `VSM_EXTRACTION_ENGINE=legacy` sélectionne explicitement l'ancien moteur ; ses paramètres de seconde lecture et son cache `llm-cache` ne concernent pas le moteur structuré.

Pour chaque nouveau traitement, `instance/<id>/transcript.json`, `extraction.json` et `processing/traitement.log` sont conservés pour diagnostic. Le fichier audio importé reste accessible aux personnes habilitées à modifier la carte. Ces diagnostics peuvent contenir des informations de réunion et restent locaux au serveur. Ils doivent être supprimés lorsqu'ils ne sont plus nécessaires.

Relancer uniquement l'extraction d'une transcription conservée :

```powershell
.\.venv\Scripts\python.exe reextract.py instance/<id>/transcript.json --output instance/<id>/nouveau-vsm.json
```

Le JSON obtenu peut être importé dans l'éditeur. Cette commande ne remplace pas le brouillon existant.

Évaluer le modèle local sur les réunions annotées :

```powershell
.\.venv\Scripts\python.exe evaluate_extraction.py --cases tests/scenario_development.json --output instance/evaluation-development
.\.venv\Scripts\python.exe evaluate_extraction.py --cases tests/scenario_validation.json --output instance/evaluation-validation
.\.venv\Scripts\python.exe evaluate_extraction.py --cases tests/scenario_holdout.json --output instance/evaluation-holdout
.\.venv\Scripts\python.exe evaluate_extraction.py --cases tests/stress_meeting.json --output instance/evaluation-stress
```

Chaque fichier contient le texte et les valeurs attendues annotées manuellement. Le moteur d'extraction ne lit jamais ces valeurs attendues. Le mode strict contrôle aussi les champs non mentionnés, l'ordre, les doublons et les flux d'information. Une erreur fait sortir la commande avec le code 1. Les diagnostics conservent les réponses brutes et les faits retenus. `--replay chemin/diagnostics` rejoue ces réponses pour vérifier une correction sans relancer le modèle ; ce rejeu ne constitue pas une nouvelle inférence.

Les exemples de validation utilisés pour corriger le moteur deviennent des tests de régression. Ces petits jeux synthétiques ne garantissent pas la fiabilité sur toutes les réunions ; les tests texte ne mesurent pas la transcription audio. Vérifier le brouillon et ses sources avant publication.

Le [rapport d'évaluation](tests/EVALUATION.md) décrit les résultats et leurs limites. `tests/model_responses.json` conserve les réponses synthétiques du modèle ; les tests automatiques les rejouent sans Ollama pour vérifier les corrections contre les annotations.

```powershell
python -m unittest discover -s tests -v
```

Les tests utilisent une base temporaire. Ils contrôlent les permissions et la publication et utilisent un résultat de reconnaissance déjà calculé pour tester le passage du script audio au convertisseur sans télécharger les modèles.

### Optimisations locales

La transcription haute précision conserve large-v3, beam 5, VAD, diarisation et alignement français. Le périphérique Whisper est détecté automatiquement ; un échec GPU provoque une nouvelle tentative CPU. Les bibliothèques CUDA du moteur Ollama local sont détectées automatiquement. VSM_WHISPER_DEVICE=cpu force le CPU.

Le script setup-gpu.ps1 installe facultativement Torch et TorchAudio CUDA 12.8 dans .gpu-packages, sans remplacer les paquets CPU de .venv. Le marqueur ready.json n'est créé qu'après vérification de CUDA, Pyannote et de l'alignement. VSM_GPU_PACKAGES=0 désactive ce complément. Les modèles audio sont exécutés successivement et le processus audio se ferme avant le chargement du LLM. La diarisation utilise des lots de 2 sur GPU et 8 sur CPU (VSM_SPEAKER_BATCH permet de les ajuster). La diarisation et le réseau acoustique d’alignement utilisent la précision mixte FP16 sur GPU ; les scores CTC sont reconvertis en FP32. Les erreurs numériques ne sont pas une garantie de résultats identiques bit à bit au CPU.

Les résultats intermédiaires audio sont conservés dans instance/audio-cache et réutilisés pour un même enregistrement et les mêmes réglages. Les temps audio, extraction et total sont conservés dans instance/<id>/timings.json et affichés dans les notes du brouillon. Le cache contient les données des enregistrements et reste privé au serveur.

Mesurer toute la chaîne haute précision sans réutiliser les résultats d'un précédent audio :

```powershell
.\.venv\Scripts\python.exe benchmark_pipeline.py "chemin\reunion.mp3" --output instance/benchmark-nouveau
```

Le dossier de sortie doit être nouveau. Il contient les temps, le journal audio et les faits sourcés. Les modèles déjà installés restent réutilisés.

### Citations fragmentées et faits regroupés

Les citations sont vérifiées sur leurs mots et nombres, en neutralisant ponctuation, espaces, accents et écriture en chiffres ou lettres des nombres reconnus. Une citation découpée peut être rattachée aux deux fragments voisins de ses références initiales ; les passages retrouvés conservent leurs vrais horodatages. Les nombres différents et les citations inventées restent rejetés. Il n'y a pas de rapprochement approximatif de phrases.

Les objets contenant plusieurs champs explicitement étiquetés (par exemple fournisseur et client, attente et stock) sont séparés avant validation et conversion. Une fréquence hebdomadaire sans preuve dans la source est rejetée. Un test de régression utilise la transcription fragmentée du script de réunion pour vérifier cycles, stocks, attentes, demande et temps disponible.

### Revue audio du 7 décembre

Voir [la revue des corrections audio et extraction](tests/REVUE_EXTRACTION_AUDIO.md). Le moteur privilégie les segments Whisper originaux pour le texte VSM, conserve les étiquettes de voix séparément et subdivise les sorties LLM tronquées. Les réponses sont limitées à 1 500 tokens ; les blocs trop longs sont mémorisés pour éviter une nouvelle tentative identique.

### Vérification humaine du brouillon

La carte est une proposition à vérifier. Les conflits et les champs manquants apparaissent dans une liste dédiée : citations de la transcription, horodatages, valeurs proposées, saisie manuelle et choix « Laisser non renseigné ». Les données absentes peuvent être laissées non renseignées en une seule action ; les conflits restent ouverts jusqu'à une décision explicite.

Le brouillon peut être enregistré à tout moment. La validation finale exige une réponse aux points signalés, y compris au serveur. Les choix sont conservés avec leur auteur et leur date. Modifier une valeur déjà vérifiée rouvre sa question. La réécoute de l'enregistrement est réservée aux personnes qui peuvent modifier ce projet ; les nouveaux traitements conservent donc le fichier source. Un ancien traitement dont l'audio a été supprimé reste consultable par ses citations.

L'extraction fournit d'abord le contexte des postes et responsables aux blocs du LLM, puis contrôle chaque mesure et son périmètre. Une durée seule ne peut pas devenir une étape. Les données en sortie restent séparées des données en entrée. Le champ `transfert` d'une étape décrit la liaison qui **entre** dans cette étape, conformément au dessin et à l'éditeur.

Les erreurs de blocs LLM disposant d'un résultat partiel permettent d'ouvrir un brouillon à vérifier au lieu de perdre toutes les données. Un échec total sans résultat exploitable reste relançable. Aucune valeur manquante n'est remplacée par zéro.

Les vérifications et limites sont décrites dans [tests/VERIFICATION_HUMAINE.md](tests/VERIFICATION_HUMAINE.md). Après modification du code :

```powershell
.\.venv\Scripts\python.exe serveur.py run
```

### Espace de travail et préférences

La page d’accueil affiche les comptes réels des projets accessibles, la recherche, les filtres par statut et les analyses récentes. La navigation comprend l’accueil, les cartographies, l’analyse, les paramètres et le guide de démarrage.

Les préférences sont privées au compte : qualité par défaut, nombre de voix, récupération des passages de parole omis et vocabulaire métier (1 000 caractères maximum). Elles sont enregistrées dans SQLite et copiées dans chaque nouveau traitement ; leur modification ne change pas les analyses déjà lancées. Le vocabulaire est transmis au paramètre `initial_prompt` de Whisper et entre dans sa clé de cache. Le nombre de voix est transmis à Pyannote. Ces réglages ne garantissent pas la justesse des noms propres.

Un titre peut être donné à un projet avant l’envoi. Les étapes du traitement affichées correspondent à l’état enregistré par le serveur ; aucun pourcentage de progression ni délai de fin n’est inventé. Sur grand écran, la carte et les points à vérifier sont présentés côte à côte.

Après mise à jour, redémarrer avec `.\.venv\Scripts\python.exe serveur.py run`. L’initialisation ajoute les tables et colonnes nécessaires sans effacer les comptes ou les projets.

### Mode expérimental de lecture de la réunion entière

Sous PowerShell, définir le mode dans le même terminal avant de démarrer le serveur.

```powershell
$env:VSM_EXTRACTION_ENGINE = 'global'
```

Le mode global appelle le modèle Ollama local une fois pour toute la transcription. Il conserve le format de carte, le contrôle des citations et les calculs existants. Pour revenir au traitement par blocs, sélectionner `structured`. Le mode local global refuse les transcriptions de plus de 16 000 caractères.

Un service compatible Chat Completions peut aussi être configuré avec `VSM_EXTRACTION_ENGINE=api`. Renseigner `VSM_API_URL` avec la racine HTTPS de l’API (avant `/chat/completions`), `VSM_API_MODEL` et `VSM_API_KEY` dans l’environnement. Ce mode envoie la transcription au fournisseur configuré.
