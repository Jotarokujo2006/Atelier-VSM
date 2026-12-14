# Atelier VSM

Une application locale pour passer de l’enregistrement d’une réunion à une cartographie Lean validée. L’interface est en français. Le serveur Django assure la connexion, les droits d’accès, la file de transcription, la sauvegarde SQLite et une administration intégrée (`/admin/`). L’éditeur reprend les diagrammes, indicateurs, exports JSON/SVG et l’impression PDF de `feature/vsm`.

## Démarrer sous Windows

Depuis le dossier du dépôt sur `main`, avec Python 3.12 installé :

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r audio/requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
```

Choisir l’identifiant et le mot de passe (12 caractères minimum) au clavier. Ce compte a le rôle Administrateur. Avant la première transcription, accepter les conditions du [modèle de séparation des intervenants](https://huggingface.co/pyannote/speaker-diarization-community-1) avec un compte Hugging Face et utiliser un jeton de lecture de ce compte. Dans PowerShell 7 :

```powershell
$env:HF_TOKEN = Read-Host "Jeton Hugging Face" -MaskInput
.\.venv\Scripts\python.exe manage.py demarrer
```

Ouvrir [Atelier VSM](http://127.0.0.1:8010). Le serveur lie son port à l’interface locale ; `--port` en choisit un autre. La première transcription télécharge les poids des modèles. Le traitement s’effectue ensuite sur la machine. Si un environnement audio fonctionne déjà, définir `VSM_AUDIO_PYTHON` avec le chemin absolu de son exécutable Python avant de lancer le serveur. Le portail et ses tests n’ont besoin que de Django et peuvent démarrer avant l’installation des modèles.

Depuis l’ancien serveur (`serveur.py`), `manage.py importer_comptes` reprend les comptes de `instance/atelier.sqlite3` avec leurs mots de passe.

## Comptes

| Rôle | Accès |
| --- | --- |
| Administrateur | Crée les comptes depuis **Paramètres**, gère rôles et comptes dans **Administration**, consulte et modifie tous les projets et relance les traitements en échec. |
| Analyste | Charge les réunions, relance ses traitements, corrige et valide ses projets. Consulte aussi les cartes validées de l’équipe. |
| Lecteur | Consulte et exporte les cartes validées. |

Les cartes validées sont partagées avec les comptes du même atelier. Les transcriptions sont réservées au propriétaire analyste et aux administrateurs. Les mots de passe sont salés et dérivés avec PBKDF2. Les formulaires sont protégés contre le CSRF, la connexion est limitée à 15 essais par 5 minutes et la session expire après douze heures ou à la déconnexion.

## De l’audio à la carte

1. Sélectionner un enregistrement, puis la qualité **Rapide** (small), **Équilibrée** (medium) ou **Haute précision** (large-v3). Les largeurs de faisceau sont respectivement 1, 3 et 5. Utiliser Rapide pour un premier essai sur CPU. Whisper reçoit une courte liste de termes VSM et de noms d’étapes courants pour mieux les orthographier. Pour ajouter les mots propres à l’atelier, définir avant le lancement `$env:VSM_VOCABULAIRE = "presse plieuse, grenaillage"`. La valeur `aucun` désactive toute la liste.
2. Lancer le traitement. Le serveur exécute `audio/transcribe.py` en arrière-plan puis appelle le convertisseur sur le JSON horodaté. On peut quitter le portail et retrouver le travail après reconnexion. Les tâches en cours reprennent après redémarrage du serveur.
3. Ouvrir la cartographie et le volet **Transcription et points à vérifier**. Le convertisseur reconnaît les formulations françaises documentées dans [CONVERSION.md](CONVERSION.md). Un entretien sans étape reconnue ouvre un brouillon vide avec sa transcription pour la saisie manuelle.
4. Corriger les valeurs, enregistrer le brouillon ou **Valider la carte**. La validation la rend visible aux lecteurs. Réenregistrer en brouillon retire cette visibilité. Les modifications simultanées sont détectées par un numéro de révision.
5. Exporter en SVG, en JSON ou imprimer en PDF depuis le même éditeur. Les mesures inconnues restent indiquées « n.r. ».

Les données privées sont stockées dans `instance/` ou le chemin défini par `VSM_DATA`. L’audio est supprimé après conversion réussie et conservé en cas d’échec pour permettre une nouvelle tentative. Utiliser un seul processus serveur par dossier de données. Les réglages GPU et les dépendances audio figurent dans [audio/README.md](audio/README.md).

## Vérifier l’intégration

### Analyse contextuelle avec Ollama

L’extraction locale rapproche les fragments voisins et affiche leurs passages horodatés dans **Transcription et points à vérifier**. Par exemple, après « Montage : cycle 4 minutes », « Non, je corrige : 3 minutes » donne un cycle de 180 secondes. Deux valeurs incompatibles sans correction explicite laissent le champ vide. Une question, un objectif ou une mesure par lot reconnus restent dans les points à vérifier. Ces règles fonctionnent sans Ollama.

Pour interpréter des formulations plus libres, installer Ollama et démarrer un modèle local, par exemple :

```powershell
ollama pull qwen2.5:7b
$env:VSM_OLLAMA_MODEL = "qwen2.5:7b"
.\.venv\Scripts\python.exe manage.py demarrer
```

La transcription est envoyée à Ollama sur cette machine, via le port 11434. Les propositions accompagnées de leurs sources restent à vérifier. En cas d’erreur d’Ollama ou de transcription dépassant 12 000 caractères, l’application revient aux règles locales et le signale dans le brouillon.

```powershell
.\.venv\Scripts\python.exe manage.py test cartographie
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe eval\evaluer.py
```

Les tests du portail utilisent une base temporaire. Ils contrôlent les permissions et la publication et utilisent un résultat de reconnaissance déjà calculé pour tester le passage du script audio au convertisseur sans télécharger les modèles.
