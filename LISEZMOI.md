# Atelier VSM

Atelier VSM produit une cartographie de l’état actuel à partir de données de processus déjà extraites. Il fonctionne hors ligne dans un navigateur de bureau moderne. Tous les fichiers restent sur l’ordinateur.

## Démarrage

1. Extraire toute l’archive dans un même dossier, puis ouvrir `index.html` dans Chrome, Edge ou Firefox.
2. La première carte représente un **exemple fictif** d’assemblage de pompes. Pour utiliser les données du groupe, cliquer sur **Importer** et choisir un fichier ou coller son contenu. **Nouveau** ouvre un projet vide.
3. Dans **Données**, vérifier les étapes dans leur ordre de passage, leurs acteurs et leurs mesures. Renseigner également les acteurs externes, le pilotage et les conditions de sortie du processus. Un clic sur une boîte de la carte ou sur un repère F ouvre son éditeur.
4. Cliquer sur **Valider la carte**. Si une mesure manque, on peut la compléter ou confirmer une carte partielle. Une modification remet la carte en attente de validation.
5. **Exporter** permet de télécharger un dessin vectoriel SVG ou d’imprimer la carte en PDF via le navigateur. Pour un processus long, le SVG permet d’agrandir la carte en gardant un texte net.
6. **Enregistrer le projet** télécharge un JSON modifiable. Utiliser **Importer** pour le rouvrir. La réouverture demande une nouvelle validation avant export. Enregistrer avant de fermer l’onglet pour conserver les modifications.

## Contrat avec le module d’extraction

Le format complet est illustré dans `exemple-pompes.json`. Le module amont peut transmettre directement ce JSON en UTF-8. L’ordre du tableau `etapes` définit l’ordre du flux physique. Cette version représente un parcours séquentiel d’une famille de produits. Les liens d’information peuvent relier librement deux acteurs ou étapes distincts.

| Champ du projet | Contenu |
| --- | --- |
| `version` | Entier `1` |
| `nom` | Nom de la cartographie |
| `fournisseur`, `pilotage`, `client` | Libellés des trois acteurs externes aux postes. Un acteur doit être nommé pour servir d’extrémité d’un flux d’information. |
| `demande_par_jour` | Quantité demandée par journée de référence |
| `minutes_disponibles_par_jour` | Temps net de production disponible sur la même journée |
| `etapes` | Tableau ordonné des étapes |
| `sortie` | Objet contenant `attente_min`, `stock` et `transfert` après la dernière étape |
| `flux_information` | Tableau d’objets avec `de` (émetteur), `vers` (destinataire) et `libelle` (information transmise) |

| Champ d’une étape | Contenu |
| --- | --- |
| `id` | Identifiant texte unique et stable. Un identifiant absent est généré. Les mots `fournisseur`, `pilotage` et `client` sont réservés. |
| `nom`, `acteur` | Nom de l’opération et personne ou service responsable |
| `cycle_s` | Temps de cycle en secondes pour une unité |
| `va_s` | Part du cycle réellement à valeur ajoutée, en secondes par unité |
| `attente_avant_min` | Attente d’une unité en minutes avant cette étape |
| `stock_avant` | Quantité en stock avant cette étape, en unités |
| `transfert` | Mode de transfert en entrée. Valeurs acceptées : `Transfert` (générique), `Poussé`, `Tiré`, `FIFO`. |

Pour relier le pilotage à une étape, le module amont peut par exemple produire ce flux dans le tableau `flux_information` du projet fourni.

```json
{"de": "pilotage", "vers": "montage", "libelle": "Ordre de fabrication"}
```

Utiliser `null` ou omettre le champ pour une mesure inconnue. Le nombre `0` représente une mesure connue et nulle. Les stocks sont des quantités physiques. Les attentes doivent être fournies en temps. L’application n’infère aucun délai de stockage à partir des quantités.

## Import depuis un tableur

Le fichier `exemple-etapes.csv` donne les en-têtes exacts et les unités. Conserver les colonnes utiles avec au minimum `nom`. L’outil accepte la virgule, le point-virgule et la tabulation, ainsi que les cellules entre guillemets. Pour une virgule décimale, utiliser un tableau tabulé, un CSV à point-virgule ou une cellule entre guillemets. Depuis Excel, sélectionner les cellules **avec les en-têtes** puis les coller dans **Importer**.

Un import de tableau ouvre un nouveau projet et charge uniquement ses étapes. Compléter le nom, les acteurs externes, les données de sortie et les flux d’information dans l’éditeur. Utiliser le JSON pour transmettre ces éléments ensemble.

## Lecture de la carte et calculs

Les flèches vertes représentent les transferts physiques. Chaque triangle repère un emplacement de stock, y compris celui avant la livraison. Les flèches orange en pointillé portent un repère F. Le détail de chaque échange se trouve sous la ligne de temps. Le palier haut représente l’attente et le palier bas le temps de cycle. Les largeurs sur la carte représentent l’ordre des opérations et ne sont pas proportionnelles aux durées.

| Indicateur | Calcul pour une unité parcourant les étapes en série |
| --- | --- |
| Temps d’attente | Somme des attentes avant chaque étape et de l’attente avant livraison |
| Temps de traversée | Somme des temps de cycle + temps d’attente, après conversion dans la même unité |
| Temps à valeur ajoutée | Somme des valeurs ajoutées déclarées à chaque étape |
| Takt time | 60 × minutes nettes disponibles par jour / unités demandées par jour |

Un indicateur affiche **n.r.** lorsqu’il manque une mesure nécessaire au calcul. Pour le scénario fictif, les cycles totalisent 450 s, les attentes 90 min, le temps de traversée 1 h 37 min 30 s et la valeur ajoutée 4 min 30 s. Une journée nette de 420 min pour 80 pompes donne un takt de 315 s par pompe.

## Fichiers source

- `modele.js` lit les données, vérifie leur cohérence et calcule les indicateurs.
- `carte.js` construit le diagramme SVG à partir du projet.
- `atelier.js` gère la saisie, la validation, l’import et l’export.
- `index.html` et `atelier.css` définissent l’interface.

Le point d’intégration JavaScript est `Modele.charger(objet)` pour normaliser le JSON, puis `Modele.problemes(projet)` pour obtenir les erreurs à corriger. Après validation humaine, `Carte.dessiner(projet, {exporter: true})` renvoie un élément SVG autonome sérialisable avec `XMLSerializer`.
