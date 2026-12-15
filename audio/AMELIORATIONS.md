# Audio VSM · Essais du 15 décembre 2026

## Installation

Fusionner le dossier audio/ de cette archive avec celui de la livraison Atelier-VSM. Conserver les autres fichiers, notamment diarization.py, word_alignment.py et les modèles. Si un collègue a modifié les mêmes fichiers, comparer les versions avant de les remplacer. Aucune nouvelle dépendance. Commandes depuis la racine du projet, environnement audio activé.

## Transcription française

```bash
python audio/transcribe.py reunion.wav --model medium --whisper-device cpu --verbatim-fr --output-dir sortie
python audio/review_audio.py reunion.wav sortie/reunion.json sortie/mesures.html
```

Ouvrir mesures.html localement. Chaque lecteur contient la mesure et jusqu’à deux secondes de contexte de chaque côté. Les extraits audio sont intégrés au fichier, qui reste confidentiel. Pour éviter d’écraser une vérification précédente, choisir un nouveau nom à chaque export. La vérification exige la même empreinte SHA-256 que l’audio original.

Sans accès aux modèles de diarisation, ajouter `--whisper-only` à la première commande. Les intervenants resteront inconnus. Le mode standard reste actif sans `--verbatim-fr`. La nouvelle option utilise un exemple de conversation sans nombres pour encourager Whisper à conserver les hésitations et les répétitions. Elle peut aussi introduire des mots absents de l’enregistrement. Elle concerne la première passe en français. Le portail conserve son réglage habituel.

## Résultats et limites

Quatre extraits réels de 30 secondes issus du jeu de développement LINAGORA SUMM-RE, avec un ou deux intervenants annotés. Whisper medium, CPU int8, quatre threads, faisceau de cinq hypothèses, filtrage vocal actif, horodatage des mots. Comparaison du texte brut avant récupération et alignement CTC. Le taux d’erreur est la somme des substitutions, suppressions et insertions divisée par le nombre de mots de référence.

| Extrait | Mots | Erreurs standard | Erreurs verbatim |
|---|---:|---:|---:|
| 018a, 20–50 s | 98 | 18 | 12 |
| 021b, 5–35 s | 88 | 26 | 17 |
| 027a, 25–55 s | 109 | 23 | 19 |
| 033c, 0–30 s | 120 | 11 | 9 |
| Ensemble | 415 | 78 (18,80 %) | 57 (13,73 %) |

Sans les mots « euh » et « heu », les erreurs passent de 56 à 49 sur 392 mots. Sur 027a, elles augmentent de 16 à 18 selon cette seconde mesure. Les essais portent sur deux minutes de conversations générales. Ils ne valident ni les réunions industrielles avec de nombreux intervenants, ni les nombres, ni le modèle large-v3.

Avec les tours de parole prédits précédemment et conservés à l’identique, le cpWER passe de 85/415 à 60/415. Cet indicateur tient compte du texte et de son attribution. La détection des intervenants reste inchangée.

Sur six exemples industriels synthétiques, une amorce de vocabulaire industriel a produit des erreurs numériques. Elle a été écartée. Les 16 mesures repérées dans les transcriptions large-v3 déjà enregistrées incluent « 4,25 % » pour « 85 % ». Chaque mesure reste une hypothèse. Les corrections orales conservent les deux valeurs. Le champ JSON measurement_candidates inclut les secondes de début et de fin, le texte, les indices des groupes à partir de zéro, l’intervenant estimé et les indicateurs de vérification. La détection repose sur des motifs français et peut manquer des formulations ou signaler des valeurs hors sujet.

Les reprises de passages manquants limitent le décodage, écartent les répétitions prolongées et séparent les fenêtres de 25 secondes. Sur un seul passage de 3,02 s, l’inférence de reprise est passée de 91 à 42 s dans des conditions de charge différentes. Le passage reste signalé sans texte. Cette observation ne mesure pas le gain sur une réunion entière.

## Reproduction

```bash
python -m unittest discover -s audio/tests
python -m unittest discover -s tests
python audio/benchmark/prepare_short_validation.py chemin_summre extraits
python audio/benchmark/compare_styles.py extraits --model medium > comparaison.csv
```

Le dossier chemin_summre doit contenir les dossiers de réunions annotées (audio.wav et reference.json) décrits dans audio/benchmark. Le fichier CSV fourni donne les résultats de la comparaison du texte. La démonstration HTML utilise une voix synthétique et une transcription large-v3 préexistante.
