# Vérification humaine des VSM

Le résultat est un brouillon assisté. Les valeurs étayées restent proposées jusqu'à la validation globale ; les conflits détectés demandent une décision explicite. L'utilisateur peut retenir une proposition, saisir une autre valeur vérifiée ou laisser la donnée non renseignée.

## Validation réalisée

- Tests Python : extraction, citations, périmètres, zéros observés, conflits, décisions et historique, contrôles de publication côté serveur, droits sur l'audio, lecture partielle HTTP, traitement partiel du LLM.
- Tests audio existants conservés, sans nouvelle modification du moteur audio.
- Rejeu des vraies réponses LLM et de la transcription S28 : cycle du perçage à 72 s, emballage à 30 s et VA 24 s, zéros en entrée, sortie 20 pièces / 35 min, transferts poussés et FIFO placés sur leurs destinations. Le nom propre reste « Meka Atlas », tel que transcrit. Ce rejeu vérifie le traitement des mêmes réponses enregistrées ; il ne constitue pas un nouveau benchmark audio.
- Nouvelle réunion textuelle R73, réellement exécutée avec `qwen3:4b-instruct` : cycle de lavage contradictoire à 35 ou 42 s, stock et attente nuls au lavage, cycle de séchage 60 s et VA 45 s, FIFO vers séchage, sortie 7 pièces / 12 min. Le cycle contradictoire reste vide et la vérification humaine est proposée. Cette réunion n'a pas été synthétisée en audio.
- Test navigateur dans une base de test isolée : blocage de la validation avec conflit ouvert ; conservation des champs absents ; choix humain de 42 s ; sauvegarde, rechargement et conservation de la décision ; validation explicite d'une carte incomplète.

## Convention des annotations de transfert

Les anciennes annotations associaient les modes au poste de départ, alors que le dessin lit le mode sur le poste d'arrivée. Les jeux concernés portent désormais `transfer_convention: incoming`. Seul ce rattachement a changé ; les modes et les autres valeurs attendues sont conservés. Une correction de convention ne doit pas être présentée comme une amélioration du LLM.

## Limites

Les conflits non détectés restent possibles. Une citation prouve que les mots figurent dans la transcription, pas que la transcription reflète parfaitement l'audio. Les noms propres, les réunions très bruitées, les références ambiguës et les parcours avec branches demandent toujours une relecture. Le passage au brouillon vérifiable n'établit ni 90 % de transcription ni 80 % d'extraction sur toutes les réunions.

Les décisions constituent un historique de vérification ; elles ne réentraînent pas les poids du modèle. Pour mesurer la généralisation, garder un corpus audio annoté indépendant des scénarios qui servent aux corrections.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
.\.venv\Scripts\python.exe -m unittest discover -s audio/tests -q
```
