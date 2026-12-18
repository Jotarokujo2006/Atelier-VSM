import copy
import hashlib
import json
import re
import time

from nombres_fr import clean


LABELS = {'cycle_s': 'Temps de cycle (s)', 'va_s': 'Valeur ajoutée (s)',
          'stock_avant': 'Stock avant (pièces)', 'attente_avant_min': 'Attente avant (min)',
          'acteur': 'Responsable', 'transfert': 'Transfert en amont', 'stock': 'Stock en sortie (pièces)',
          'attente_min': 'Attente en sortie (min)', 'fournisseur': 'Fournisseur', 'client': 'Client',
          'pilotage': 'Pilotage', 'demande_par_jour': 'Demande quotidienne',
          'minutes_disponibles_par_jour': 'Temps net disponible (min/jour)'}


def target_value(project, target):
    scope = target.get('scope')
    if scope == 'structure':
        return [{'id': s.get('id'), 'nom': s.get('nom')} for s in project.get('etapes', [])]
    if scope == 'projet':
        entity = project
    elif scope == 'sortie':
        entity = project.get('sortie', {})
    elif scope == 'etape':
        entity = next((s for s in project.get('etapes', []) if s['id'] == target.get('id')), {})
    else:
        return None
    return entity.get(target.get('champ'))


def build_review(project, grounded, rows, notes=()):
    rows = [r if isinstance(r.get('text'), str) else
            dict(r, text=' '.join(str(w.get('text') or w.get('word') or '') for w in r.get('words') or []))
            for r in rows]
    evidence = {}
    for fact in grounded:
        target = fact.get('cible')
        if not target:
            continue
        if target.get('id') is None:
            target = {k:v for k,v in target.items() if k != 'id'}
        key = json.dumps(target, sort_keys=True)
        entry = evidence.setdefault(key, {'target': target, 'sources': []})
        sources = [rows[i-1] for i in fact.get('sources', []) if type(i) is int and 1 <= i <= len(rows)]
        original_text = ' '.join(r['text'] for r in sources)
        quote = fact.get('preuve', '')
        if quote not in original_text:
            quote = original_text
        source = {'value': fact.get('value'), 'status': fact.get('status'), 'quote': quote,
                  'start': min((r.get('start', 0) or 0 for r in sources), default=0),
                  'end': max((r.get('end', r.get('start', 0)) or 0 for r in sources), default=0),
                  'source_ids': fact.get('sources', [])}
        existing = next((s for s in entry['sources'] if all(s[k] == source[k] for k in ('value', 'quote', 'start', 'end'))), None)
        if existing and source['status'] in {'incertain', 'conflit'}:
            existing['status'] = source['status']
        elif not existing:
            entry['sources'].append(source)

    issues = []
    def issue(target, label, reason, sources):
        identifier = hashlib.sha256(json.dumps([target, reason], sort_keys=True).encode()).hexdigest()[:20]
        issues.append({'id': identifier, 'target': target, 'label': label, 'kind': reason,
                       'sources': sources, 'status': 'pending'})

    targets = [({'scope': 'projet', 'champ': field}, LABELS[field]) for field in
               ('fournisseur', 'client', 'pilotage', 'demande_par_jour', 'minutes_disponibles_par_jour')]
    for step in project.get('etapes', []):
        targets.extend(({'scope': 'etape', 'id': step['id'], 'champ': field}, step['nom'] + ' — ' + LABELS[field])
                       for field in ('acteur', 'cycle_s', 'va_s', 'stock_avant', 'attente_avant_min', 'transfert')
                       if step.get('type') != 'stockage' or field not in ('cycle_s', 'va_s'))
    targets.extend(({'scope': 'sortie', 'champ': field}, LABELS[field]) for field in ('stock', 'attente_min'))
    for target, label in targets:
        sources = evidence.get(json.dumps(target, sort_keys=True), {}).get('sources', [])
        value = target_value(project, target)
        relevant = [s for s in sources if s['status'] in {'actuel', 'incertain', 'conflit'}]
        if value is None or value == '' or target['champ'] == 'transfert' and value == 'Transfert':
            if target['champ'] == 'transfert' and not relevant:
                continue
            distinct = {json.dumps(s['value'], ensure_ascii=False) for s in relevant}
            conflict = len(distinct) > 1 or any(s['status'] in {'incertain', 'conflit'} for s in relevant)
            issue(target, label, 'conflict' if conflict else 'missing', relevant)

    if not project.get('etapes') or any('Ordre non confirmé' in n or 'Position de l’étape' in n or "Position de l'étape" in n or 'Ordre avec répétition' in n for n in notes):
        issue({'scope': 'structure'}, 'Ordre et périmètre des étapes', 'structure', [])
    if any('Branche de retouche' in n for n in notes):
        issue({'scope': 'structure', 'champ': 'retouche'}, 'Branche de retouche non représentée sur la carte linéaire', 'structure', [])
    if any(n.startswith("Parcours secondaire ou futur") for n in notes):
        issue({'scope': 'structure', 'champ': 'branche'}, 'Parcours secondaire ou futur à vérifier séparément', 'structure', [])
    seen_quotes = set()
    full_text = None
    for note in notes:
        if not note.startswith(('Contrôle global · ', 'Communication à vérifier · ')):
            continue
        label, quote = note.split(' · ', 1)
        if full_text is None:
            full_text = clean(" ".join(row["text"] for row in rows))
        key = clean(quote).strip()
        start = full_text.find(key)
        if not key or start < 0 or key in seen_quotes:
            continue
        if label == "Communication à vérifier" and not re.search(
                r"\b(?:commande|programme|planning|instruction|courriel|ordre|message|bon|prévision|prevision|demande|kanban|appel|besoin|alerte|information|mail)s?\b|\b(?:transmet|communique|informe|recoit|envoie)\b", key):
            continue
        seen_quotes.add(key)
        offset = 0
        for row in rows:
            offset += len(clean(row["text"])) + 1
            if offset > start:
                break
        issue({'scope':'structure','champ':hashlib.sha256(key.encode()).hexdigest()[:16]},label,'audit',
              [{'quote':quote,'start':row.get('start'),'status':'incertain','value':None}])
    return {'version': 1, 'issues': issues, 'evidence': list(evidence.values()), 'history': []}


def apply_decisions(review, decisions, project, user_id, approved=False):
    if not isinstance(decisions, list):
        raise ValueError('Liste de vérifications invalide.')
    result = copy.deepcopy(review)
    issues = {item['id']: item for item in result.get('issues', [])}
    seen = set()
    for decision in decisions:
        if not isinstance(decision, dict) or decision.get('id') not in issues or decision['id'] in seen:
            raise ValueError('Point de vérification inconnu ou répété.')
        seen.add(decision['id'])
        item = issues[decision['id']]
        status = decision.get('status')
        if status not in {'pending', 'resolved', 'unknown'}:
            raise ValueError('Décision de vérification invalide.')
        value = target_value(project, item['target'])
        if item['target']['scope'] != 'structure':
            if status == 'resolved' and value in (None, '', 'Transfert'):
                raise ValueError('Renseigner une valeur ou choisir « non renseigné ».')
            if status == 'unknown' and value not in (None, '', 'Transfert'):
                raise ValueError('Effacer la valeur avant de la laisser non renseignée.')
        if status != item.get('status') or value != item.get('confirmed_value'):
            result.setdefault('history', []).append({'id': item['id'], 'status': status, 'value': value,
                                                     'user_id': user_id, 'at': int(time.time())})
        item.update(status=status, confirmed_value=value)
    for item in issues.values():
        if item.get('status') in {'resolved', 'unknown'} and target_value(project, item['target']) != item.get('confirmed_value'):
            item['status'] = 'pending'
    if approved and any(item.get('status') == 'pending' for item in issues.values()):
        raise ValueError('Répondre aux points à vérifier avant de valider la carte. Tu peux aussi les laisser non renseignés.')
    return result
