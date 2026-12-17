import re
from nombres_fr import clean


def reconcile(project, rows, facts, notes, guesses, declared):
    steps = project["etapes"]
    texts = []
    for row in rows:
        line = clean(row["text"])
        line = re.sub(r"(?<=\d)\s+(?=\d{3}\b)", "", line)
        if re.search(r"\betat futur\b", line):
            break
        texts.append(line)
    if len(steps) < 2 or re.search(r"\b(?:je corrige|rectification|finalement|anciennement|auparavant)\b", " ".join(texts)):
        return
    anchors = {}
    for step in steps:
        name = re.escape(clean(step["nom"]))
        for i, line in enumerate(texts):
            if re.match(r"^(?:(?:(?:il|elle) contient \d+ pieces )?(?:a la |a l'|au |en )" + name + r"(?=,|\.|$)|(?:le |la |l')" + name +
                        r" est (?:notre |le |la )?(?:goulot|goule)\b|" + name + r"\.$)", line):
                anchors.setdefault(step["id"], i)
    if len(anchors) < 2 or len(set(anchors.values())) != len(anchors):
        return
    flows = project["flux_information"]
    if not declared:
        kept = [s for s in steps if s["id"] in anchors or not re.fullmatch(
            r"lot de \d+|reglage|changement de (?:couleur|serie)", clean(s["nom"]))]
        if len(kept) == len(anchors) and not any(re.search(r"\b(?:ordre|sequence|en premier|derniere etape)\b", t) for t in texts):
            steps[:] = sorted(kept, key=lambda s: anchors[s["id"]])
            ids = set(anchors) | {"client", "pilotage", "fournisseur"}
            flows[:] = [f for f in flows if f["de"] in ids and f["vers"] in ids]
            facts[:] = [f for f in facts if (f.get("cible") or {}).get("scope") != "etape"
                        or f["cible"]["id"] in anchors]
            notes.append("Ordre non confirmé, proposé selon la présentation des postes.")

    def assign(entity, field, value, indices, replace=False):
        scope = "projet" if entity is project else "sortie" if entity is project["sortie"] else "etape"
        target = dict(scope=scope, champ=field)
        if scope == "etape":
            target["id"] = entity["id"]
        if entity.get(field) not in (None, "", "Transfert", value) and not replace:
            return
        related = [f for f in facts if f.get("cible") == target]
        if any(f.get("status") in ("conflit", "incertain") for f in related):
            return
        if replace:
            for f in related:
                if f["value"] != value:
                    f.pop("cible")
                    f["status"] = "hors_perimetre"
        entity[field] = value
        facts.append(dict(champ=field, etape=entity.get("nom", "") if scope == "etape" else "",
                          value=value, status="actuel", cible=target, sources=[i+1 for i in indices],
                          preuve=" ".join(rows[i]["text"] for i in indices)))

    def flow(src, dst, i, estimated=False):
        if estimated and not guesses or any(f["de"] == src and f["vers"] == dst for f in flows):
            return
        quote = rows[i]["text"]
        label = ("Approximatif - à vérifier · " if estimated else "") + quote
        item = dict(de=src, vers=dst, libelle=label)
        flows.append(item)
        facts.append(dict(champ="information", value=label, preuve=quote, sources=[i+1],
                          status="incertain" if estimated else "actuel", cible=dict(scope="flux", flow=item)))

    positions = sorted(anchors.values())
    for step in steps:
        if step["id"] not in anchors:
            continue
        i = anchors[step["id"]]
        end = min([pos for pos in positions if pos > i] + [len(texts), i+2])
        cycles = []
        for j in range(i, end):
            if re.search(r"\b(?:objectif|vise|cible|avant|ancien|devrait|autrefois|pas|prevoit)\b", texts[j]):
                continue
            for m in re.finditer(r"\b(?:cycle (?:est de|dure|de|en)|(?:chaque|une) piece en) (\d+(?:[.,]\d+)?) (?:secondes?|s)\b", texts[j]):
                cycles.append((float(m[1].replace(",", ".")), j))
        if len(cycles) == 1:
            value, j = cycles[0]
            assign(step, "cycle_s", value, range(i, j+1))
        name = re.escape(clean(step["nom"]))
        stocks = []
        for j in range(max(0, i-4), min(i+2, len(texts))):
            line = texts[j]
            if re.search(r"\b(?:objectif|vise|cible|capacite|maximum|pas|ancien)\b", line):
                continue
            patterns = [
                r"(\d+) pieces? (?:en attente )?(?:avant|devant) (?:le |la |l')?" + name + r"\b",
                r"(?:stock|supermarche) entre .+? et (?:la |le |l')?" + name + r" (?:contient|atteint) (\d+) pieces",
                r"vers (?:la |le |l')?" + name + r" ou (\d+) pieces attendent",
            ]
            if j == i+1:
                patterns.append(r"^il en reste (\d+) en attente")
            if j < i and i == positions[0]:
                patterns.append(r"^le stock de (?!produits finis?).+? (?:represente|contient) (\d+) pieces")
            if j in (i-1, i) and j and "fifo" in texts[j-1] and re.match(r"^(?:il|elle) contient \d+ pieces", line):
                patterns.append(r"^(?:il|elle) contient (\d+) pieces")
                assign(step, "transfert", "FIFO", [j-1, j])
            if j == i-1 and i != positions[0]:
                prev = steps[steps.index(step)-1]
                if anchors.get(prev["id"]) == positions[positions.index(i)-1]:
                    patterns.append(r"^apres (?:le |la |l')?" + re.escape(clean(prev["nom"])) + r", on a (\d+) pieces en attente")
            for pattern in patterns:
                match = re.search(pattern, line)
                if match:
                    stocks.append((int(match[1]), j))
        if len(stocks) == 1:
            value, j = stocks[0]
            assign(step, "stock_avant", value, sorted({j, i}), replace=True)
            if "supermarche entre" in texts[j] and j+1 < i and re.search(r"\b(?:kanban|cambane)\b.*reapprovisionnement", texts[j+1]):
                assign(step, "transfert", "Tiré", [j, j+1])
            if "pousse les pieces vers" in texts[j]:
                assign(step, "transfert", "Poussé", [j])
                for other in steps:
                    if other is step or other["transfert"] != "Poussé":
                        continue
                    for f in facts:
                        if (f.get("cible") or {}).get("id") == other["id"] and f.get("champ") == "transfert" and f.get("sources") == [j+1]:
                            f.pop("cible")
                            other["transfert"] = "Transfert"
    for i, line in enumerate(texts):
        m = re.search(r"stock de produits finis? (?:atteint|est de|represente) (\d+) pieces", line)
        if m:
            assign(project["sortie"], "stock", int(m[1]), [i])
        m = re.match(r"^(.+?) commande (\d+) pieces par jour", line)
        if m and m[1] not in ("on", "le client", "elle", "il", "nous") and len(m[1].split()) <= 3:
            assign(project, "client", rows[i]["text"].split(" commande ")[0], [i])
            assign(project, "demande_par_jour", int(m[2]), [i])
        m = re.search(r"(\d+|deux|trois|quatre) equipes disposent chacune de (\d+) minutes de production par jour", line)
        if m:
            count = int(m[1]) if m[1].isdigit() else {"deux": 2, "trois": 3, "quatre": 4}[m[1]]
            assign(project, "minutes_disponibles_par_jour", count*int(m[2]), [i])
        if project["pilotage"] and clean(project["pilotage"]) in line:
            if re.search(r"le client envoie ses commandes .*a (?:la |l')?" + re.escape(clean(project["pilotage"])), line):
                flow("client", "pilotage", i)
            if "envoie les ordres de fabrication" in line and anchors.get(steps[0]["id"]) == positions[0]:
                flow("pilotage", steps[0]["id"], i, True)
        if "retourne au" in line and "retouch" in line and not any("Branche de retouche" in n for n in notes):
            notes.append("Branche de retouche à vérifier · " + rows[i]["text"])
