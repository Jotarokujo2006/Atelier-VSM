# Convertir une transcription en VSM

Utiliser le JSON produit par `audio/transcribe.py`, de préférence avec `speaker_segments`. Depuis la racine de `feature/vsm` avec Python 3.10 ou plus récent :

```powershell
python convertir_transcription.py recording.json -o projet-vsm.json
```

Dans Atelier VSM, ouvrir **Importer**, sélectionner `projet-vsm.json`, vérifier les données et cliquer sur **Valider la carte**. Le script fonctionne hors ligne et préserve les fichiers de sortie existants.

Le convertisseur reconnaît des formulations explicites en français. Pour une démonstration orale, utiliser des phrases courtes. Si la transcription ne restitue pas les deux-points, ajouter la ponctuation dans les segments avant la conversion. Les phrases non reconnues et les ambiguïtés sont signalées dans le terminal. Les durées d’enregistrement servent uniquement à repérer les segments incertains.

| Information | Formulation reconnue |
| --- | --- |
| Titre | Projet : Pompes d’irrigation |
| Ordre des opérations | Étapes : Préparation du kit puis Assemblage |
| Acteurs externes | Fournisseur : Magasin composants. Pilotage : Atelier. Client : Service irrigation. |
| Cycle | L’assemblage prend quatre minutes par pompe. |
| Cycle explicite | Préparation du kit : cycle 120 secondes. |
| Valeur ajoutée | Assemblage : valeur ajoutée 210 secondes. |
| Acteur du poste | Assemblage : responsable Monteur. |
| Attente et stock | Attente avant Assemblage : 45 minutes. Stock avant Assemblage : 18 kits. |
| Sortie | Attente avant livraison : 0 minute. Stock avant livraison : 0 unité. |
| Mode de transfert | Assemblage : flux poussé. |
| Infos de planification | Demande client : 80 pompes par jour. Temps net disponible : 420 minutes par jour. |
| Flux d’information | Flux : client -> pilotage : Commande hebdomadaire. |

Les mesures inconnues restent à `null`. Le convertisseur accepte les nombres écrits en chiffres, ainsi que les nombres simples de zéro à seize en toutes lettres. Les segments marqués `overlap` ou `uncertain` sont signalés pour relecture. Pour un entretien libre, relire le brouillon et compléter les données dans l’application.
