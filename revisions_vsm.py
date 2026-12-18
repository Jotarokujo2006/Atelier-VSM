"""Replay decisions from a saved draft without overwriting the original."""
from collections import Counter
from nombres_fr import clean
from verification_vsm import LABELS

STEP_FIELDS = ("nom","type","acteur","cycle_s","va_s","attente_avant_min","stock_avant","transfert","capacite")
PROJECT_FIELDS = ("client","fournisseur","pilotage","relais","demande_par_jour","minutes_disponibles_par_jour","takt_declare_s")


def retain_edits(previous, current, review, notes):
    old = previous["project"]
    initial = previous.get("initial") or {}
    confirmed = previous["verification"].get("issues", [])
    protected = {(t["scope"],t.get("id"),t.get("champ")) for issue in confirmed
                 if issue["status"] == "resolved" for t in [issue["target"]]}
    keep_all = previous["approved"]
    changed = []
    def merge(before, saved, new, fields, scope):
        for field in fields:
            if field not in saved:
                continue
            key = (scope, saved.get("id"), field)
            if saved[field] in (None, "", "Transfert") and new.get(field) not in (None, "", "Transfert"):
                continue
            if keep_all or key in protected or (initial and before.get(field) != saved[field]):
                if new.get(field) != saved[field]:
                    if field in LABELS and new.get(field) not in (None, "", "Transfert"):
                        target = dict(scope=scope, champ=field)
                        if scope == "etape":
                            target["id"] = new["id"]
                        sources = next((e["sources"] for e in review.get("evidence", [])
                                        if e["target"] == target), [])
                        if not any(i["target"] == target for i in review["issues"]):
                            label = (saved["nom"]+" — " if scope == "etape" else "") + LABELS[field]
                            review["issues"].append(dict(id=f"retained-{len(review['issues'])}",
                                target=target, label=label, kind="retained", sources=sources, status="pending"))
                    changed.append(saved.get("nom",scope)+" · "+field)
                    new[field] = saved[field]
                    review.setdefault("retained",[]).append(dict(scope=scope,id=new.get("id"),champ=field,value=saved[field]))
    merge(initial,old,current,PROJECT_FIELDS,"projet")
    merge(initial.get("sortie",{}),old.get("sortie",{}),current["sortie"],("stock","attente_min","transfert"),"sortie")
    base = {s["id"]:s for s in initial.get("etapes",[])}
    name = lambda s: clean(s["nom"])
    counts = Counter(name(s) for s in current["etapes"])
    old_counts = Counter(name(base.get(s["id"],s)) for s in old["etapes"])
    match = {name(s):s for s in current["etapes"] if counts[name(s)]==1}
    mapping = {}
    unmatched = []
    for s in old["etapes"]:
        before = base.get(s["id"],{})
        label = name(before or s)
        if old_counts[label]!=1 or label not in match:
            unmatched.append(s["nom"])
            continue
        new = match[label]
        mapping[s["id"]] = new["id"]
        merge(before,s,new,STEP_FIELDS,"etape")
    if len(mapping)==len(current["etapes"])==len(old["etapes"]) and (
            keep_all or (base and [s["id"] for s in old["etapes"]]!=list(base))):
        by_id = {s["id"]:s for s in current["etapes"]}
        current["etapes"] = [by_id[mapping[s["id"]]] for s in old["etapes"]]
    for key in ("flux_information","liaisons"):
        if key not in old or (not keep_all and (not initial or initial.get(key,[])==old[key])):
            continue
        edges = old[key]
        allowed = {"client","relais","pilotage","fournisseur"} if key=="flux_information" else set()
        if all(f[k] in mapping or f[k] in allowed for f in edges for k in ("de","vers")):
            current[key]=[dict(f,de=mapping.get(f["de"],f["de"]),vers=mapping.get(f["vers"],f["vers"])) for f in edges]
        else:
            unmatched.append(key)
    if unmatched:
        notes.insert(0,"Rapprochement manuel requis · "+", ".join(unmatched))
        review["issues"].insert(0,dict(id="rapprochement",target={"scope":"structure"},kind="structure",
            label="Correspondance à vérifier · "+", ".join(unmatched),sources=[],status="pending"))
    if changed:
        notes.insert(0,"Corrections conservées · "+", ".join(changed))
    for issue in review["issues"]:
        t=issue["target"]
        for kept in review.get("retained", []):
            if all(t.get(k)==kept.get(k) for k in ("scope","id","champ")):
                issue["kind"]="retained"
    return current


def changes(old, new):
    result=[]
    def diff(a,b,fields,scope):
        for field in fields:
            if a.get(field)!=b.get(field) and not (field=="relais" and not a.get(field) and not b.get(field)):
                result.append(dict(scope=scope,field=field,before=a.get(field),after=b.get(field)))
    diff(old,new,PROJECT_FIELDS+("flux_information","liaisons"),"projet")
    diff(old.get("sortie",{}),new.get("sortie",{}),("stock","attente_min","transfert"),"sortie")
    steps={s["id"]:s for s in old.get("etapes",[])}
    for s in new["etapes"]:
        diff(steps.get(s["id"],{}),s,STEP_FIELDS,s["id"])
    if list(steps)!=[s["id"] for s in new["etapes"]]:
        result.append(dict(scope="structure",field="ordre",before=list(steps),after=[s["id"] for s in new["etapes"]]))
    return result

