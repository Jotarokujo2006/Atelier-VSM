# Atelier VSM

La branche [`main`](https://github.com/Jotarokujo2006/Atelier-VSM/tree/main) contient la version de référence du projet.

Atelier VSM transforme une réunion de terrain en brouillon de cartographie des flux de valeur. L’analyste peut retrouver les passages sources, corriger les mesures, puis valider et exporter la carte.

| Pour tester | À préparer | Résultat |
| --- | --- | --- |
| [Essayer le portail et l’éditeur](#2-essayer-le-portail-et-léditeur) | Python 3.12 | Une carte fictive à modifier, valider et exporter |
| [Rejouer la démonstration avec un audio](#3-rejouer-la-démonstration-avec-un-audio) | Dépendances audio, jeton Hugging Face et clé Groq ou Ollama | Un brouillon produit à partir de l’enregistrement, avec transcription et justificatifs |

## 1. Installation sous Windows

Avoir [Git](https://git-scm.com/downloads/win), [Python 3.12](https://www.python.org/downloads/) et un accès GitHub au dépôt. Dans PowerShell :

```powershell
git clone --branch main https://github.com/Jotarokujo2006/Atelier-VSM.git
cd Atelier-VSM
py -3.12 -m venv .venv
```

## 2. Essayer le portail et l’éditeur

```powershell
.\.venv\Scripts\python.exe serveur.py run
```

Sur une installation neuve, le lancement normal demande de choisir un mot de passe administrateur (12 caractères minimum) dans une invite masquée. Si un compte existe déjà, se connecter avec ses identifiants habituels. Si vous avez utilisé un ancien mot de passe de démonstration, changez-le immédiatement.

1. Ouvrir [Atelier VSM](http://127.0.0.1:8000). Pour charger l’exemple fictif, ouvrir un second PowerShell dans le dossier du projet et lancer `.\.venv\Scripts\python.exe serveur.py demo --login admin`. Si le compte porte un autre nom, remplacer `admin` par son identifiant.
2. Dans **Cartographies**, ouvrir **Démonstration — Assemblage de pompes**.
3. Vérifier le takt de **315 s/unité** et le temps de traversée de **97 min 30 s**. Modifier une mesure pour observer le recalcul.
4. Examiner les points à vérifier. Laisser explicitement **non renseignées** les données inconnues, valider la carte, puis l’exporter en SVG ou JSON. L’impression du navigateur permet aussi un export PDF.

Ce scénario fonctionne sans modèles audio ni clé API. Pour choisir les identifiants avant le premier démarrage, utiliser `serveur.py init-admin`.

## 3. Rejouer la démonstration avec un audio

Arrêter d’abord le portail avec **Ctrl+C** s’il est ouvert. Dans un PowerShell ouvert à la racine du dépôt, installer les dépendances audio :

```powershell
.\.venv\Scripts\python.exe -m pip install -r audio/requirements.txt
```

Accepter les conditions du [modèle de séparation des locuteurs Pyannote](https://huggingface.co/pyannote/speaker-diarization-community-1), puis créer un [jeton de lecture Hugging Face](https://huggingface.co/settings/tokens). Saisir le jeton dans l’invite masquée ci-dessous. Laisser ce PowerShell ouvert pour y lancer le portail.

```powershell
$env:HF_TOKEN = [System.Net.NetworkCredential]::new(
    '', (Read-Host 'Jeton Hugging Face' -AsSecureString)
).Password
```

### Avec Groq

1. Créer une clé dans la [console Groq](https://console.groq.com/keys).
2. Depuis le même PowerShell, lancer `.\lancer-vsm-groq.cmd`. Saisir la clé dans l’invite masquée. Le lancement vérifie l’accès sur une phrase fictive. Si Ollama est absent, un avertissement peut précéder le démarrage en mode Groq.
3. Ouvrir [Atelier VSM](http://127.0.0.1:8000), se connecter et choisir **Groq** dans **Nouvelle analyse → Modèle d’extraction**.

### Avec Qwen en local

Installer [Ollama](https://ollama.com/download/windows), puis ouvrir un nouveau PowerShell si l’installation vient de modifier le PATH. Réexporter le jeton Hugging Face dans ce terminal au besoin.

```powershell
ollama pull qwen3:4b-instruct
.\lancer-vsm.cmd
```

Dans **Nouvelle analyse**, choisir **Qwen**. Une fois les modèles Ollama, Whisper et Pyannote téléchargés, ce mode peut fonctionner hors ligne. Si Groq perd sa connexion en cours d’analyse et que Qwen est disponible, le serveur peut reprendre l’extraction à partir de la transcription déjà obtenue.

### Audio d’essai et résultat attendu

Enregistrer et importer ces quatre répliques. Une personne peut lire toutes les répliques pour tester la VSM. Quatre voix distinctes permettent aussi de tester la diarisation.

> **Planification** — Le parcours est le suivant : impression, puis pliage, puis emballage. La demande du client est de quatre cents brochures par jour. Le temps net disponible est de quatre cents minutes par jour.
>
> **Impression** — Au poste d’impression, le temps de cycle est de trente secondes par brochure. Avant le pliage, le stock est de huit brochures. Le temps d’attente avant le pliage est de quatre minutes.
>
> **Pliage** — Au poste de pliage, le temps de cycle est de vingt secondes par brochure. Le temps à valeur ajoutée au pliage est de quinze secondes par brochure.
>
> **Emballage** — Au poste d’emballage, le temps de cycle est de quarante secondes par brochure. Le stock avant emballage est de dix brochures. Le temps d’attente avant emballage est de trois minutes. La planification envoie l’ordre de fabrication au poste d’impression.

1. Dans **Nouvelle analyse**, importer l’audio, choisir le moteur et lancer le traitement. La première transcription peut prendre plus de temps pour télécharger les modèles. **Rapide** est adapté à un premier essai sur CPU.
2. Ouvrir le brouillon. Le parcours attendu est **Impression → Pliage → Emballage**, avec des cycles de **30, 20 et 40 s**, et un takt de **60 s/brochure**. Le stock avant pliage est de **8** et le stock avant emballage de **10**. Vérifier les attentes de **4** et **3 min** aux mêmes postes, les **15 s** à valeur ajoutée au pliage et le flux d’information **Planification → Impression**.
3. Consulter les citations et réécouter un passage pour vérifier une mesure. Corriger les écarts avant de publier la carte.

## Dépannage

| Situation | Action |
| --- | --- |
| Le navigateur ne répond pas | Garder le terminal du serveur ouvert et ouvrir `http://127.0.0.1:8000`. Si un ancien serveur occupe le port, l’arrêter avec **Ctrl+C** dans son terminal avant de relancer. |
| Groq est indisponible dans le sélecteur | Lancer `lancer-vsm-groq.cmd`, vérifier la connexion et saisir une clé valide. Si le quota de l’API est atteint, attendre son renouvellement ou choisir Qwen si les modèles locaux sont prêts. |
| La transcription échoue au premier lancement | Vérifier le message du travail, les dépendances audio et le jeton Hugging Face. Vérifier aussi que le téléchargement de Pyannote est autorisé pour ce compte. |
| Une valeur est absente ou erronée | Comparer le brouillon à la transcription et au passage audio. Corriger la mesure quand elle est vérifiable ou la laisser non renseignée. |

## Code et tests

- Le portail et sa base SQLite sont pilotés par [serveur.py](serveur.py). La chaîne audio est décrite dans [audio/README.md](audio/README.md).
- [extraction_vsm.py](extraction_vsm.py) choisit le moteur. [extraction_structuree.py](extraction_structuree.py) utilise Qwen sur des blocs. [extraction_globale.py](extraction_globale.py) utilise Groq sur la réunion entière. La construction du brouillon et le contrôle des preuves sont communs aux deux moteurs.
- [verification_vsm.py](verification_vsm.py) prépare la relecture. [LISEZMOI.md](LISEZMOI.md) décrit le format des données VSM et [tests/EVALUATION.md](tests/EVALUATION.md) présente les résultats et les limites de l’évaluation.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Avec Groq, seule la transcription est envoyée à l’API pour l’extraction. Avec Qwen, le texte reste sur le poste. Les comptes, enregistrements et brouillons sont stockés localement dans `instance/`. Chaque personne utilise ses propres clés API, saisies dans une invite masquée ou stockées dans les variables d’environnement `GROQ_API_KEY`, `HF_TOKEN` ou `VSM_API_KEY`. Ne jamais les écrire dans le code, les scripts de lancement ou les fichiers suivis par Git.
