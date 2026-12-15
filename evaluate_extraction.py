import argparse
import json
from pathlib import Path

from extraction_vsm import extract
from convertir_transcription import normalized


def checks_for(case, project, notes):
    steps = {normalized(s["nom"]): s for s in project["etapes"]}
    checks = []
    for name, fields in case["expected"].items():
        step = steps.get(normalized(name))
        for field, expected in fields.items():
            actual = step.get(field) if step else None
            checks.append({"step": name, "field": field, "expected": expected, "actual": actual,
                           "passed": step is not None and actual == expected})
    for name, expected in case.get("actors", {}).items():
        actual = steps.get(normalized(name), {}).get("acteur", "")
        checks.append({"step": name, "field": "acteur", "expected": expected, "actual": actual,
                       "passed": normalized(expected) in normalized(actual)})
    for field, expected in case.get("project", {}).items():
        actual = project.get(field)
        if isinstance(expected, str):
            allowed = {normalized(expected)}
            if field == "pilotage":
                allowed.update({"service " + normalized(expected), "le service " + normalized(expected)})
            passed = normalized(actual or "") in allowed
        else:
            passed = actual == expected
        checks.append({"step": "Projet", "field": field, "expected": expected, "actual": actual, "passed": passed})
    for field, expected in case.get("output", {}).items():
        actual = project.get("sortie", {}).get(field)
        checks.append({"step": "Sortie", "field": field, "expected": expected, "actual": actual, "passed": actual == expected})
    for name, expected in case.get("transfers", {}).items():
        actual = steps.get(normalized(name), {}).get("transfert", "")
        checks.append({"step": name, "field": "transfert", "expected": expected, "actual": actual,
                       "passed": normalized(expected) == normalized(actual)})
    if "actors" in case:
        expected = [normalized(name) for name in case["expected"]]
        actual = [normalized(s["nom"]) for s in project["etapes"]]
        checks.append({"step": "Projet", "field": "ordre_et_absence_de_doublons", "expected": expected,
                       "actual": actual, "passed": expected == actual})
    if case.get("strict"):
        for name, fields in case["expected"].items():
            step = steps.get(normalized(name), {})
            for field in ("cycle_s", "va_s", "stock_avant", "attente_avant_min"):
                if field not in fields:
                    actual = step.get(field)
                    checks.append({"step": name, "field": field + "_non_mentionne", "expected": None,
                                   "actual": actual, "passed": actual is None})
            if name not in case.get("actors", {}):
                actual = step.get("acteur", "")
                checks.append({"step": name, "field": "acteur_non_mentionne", "expected": "", "actual": actual, "passed": not actual})
            if name not in case.get("transfers", {}):
                actual = step.get("transfert", "Transfert")
                checks.append({"step": name, "field": "transfert_non_mentionne", "expected": "Transfert", "actual": actual, "passed": actual == "Transfert"})
        for field, default in {"fournisseur": "", "client": "", "pilotage": "", "demande_par_jour": None, "minutes_disponibles_par_jour": None}.items():
            if field not in case.get("project", {}):
                actual = project.get(field)
                checks.append({"step": "Projet", "field": field + "_non_mentionne", "expected": default, "actual": actual, "passed": actual == default})
        for field in ("stock", "attente_min"):
            if field not in case.get("output", {}):
                actual = project.get("sortie", {}).get(field)
                checks.append({"step": "Sortie", "field": field + "_non_mentionne", "expected": None, "actual": actual, "passed": actual is None})
        id_names = {s["id"]: normalized(s["nom"]) for s in project["etapes"]}
        flows = project.get("flux_information", [])
        expected_flows = case.get("flows", [])
        checks.append({"step": "Projet", "field": "nombre_flux_information", "expected": len(expected_flows), "actual": len(flows), "passed": len(flows) == len(expected_flows)})
        for expected in expected_flows:
            passed = any(id_names.get(f["de"], f["de"]) == normalized(expected["de"])
                         and id_names.get(f["vers"], f["vers"]) == normalized(expected["vers"])
                         and all(normalized(k) in normalized(f["libelle"]).replace("chaque jour", "quotidien").replace("chaque matin", "quotidien") for k in expected["keywords"]) for f in flows)
            checks.append({"step": "Projet", "field": "flux_information", "expected": expected, "actual": flows, "passed": passed})
        for token in case.get("review_expected", []):
            passed = any(normalized(token) in normalized(n) for n in notes if not n.startswith("Source"))
            checks.append({"step": "Projet", "field": "point_a_verifier", "expected": token, "actual": passed, "passed": passed})
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=Path(__file__).parent / "tests/extraction_cases.json")
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "instance/evaluation")
    parser.add_argument("--model")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for case in json.loads(args.cases.read_text(encoding="utf-8")):
        rows = [{"text": text, "start": i * 10, "end": i * 10 + 8} for i, text in enumerate(case["segments"])]
        try:
            if args.replay:
                from extraction_structuree import build_project
                diagnostic = json.loads((args.replay / (case["name"] + ".json")).read_text(encoding="utf-8"))
                facts = [f for chunk in diagnostic["chunks"] for f in chunk.get("facts", [])]
                project, notes, grounded = build_project({"segments": rows}, facts)
                diagnostic.update(project=project, notes=notes, grounded=grounded, replay=True)
                (args.output / (case["name"] + ".json")).write_text(json.dumps(diagnostic, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                project, notes = extract({"segments": rows}, model=args.model, diagnostics=args.output / (case["name"] + ".json"))
        except RuntimeError as exc:
            results.append({"name": case["name"], "llm_used": False, "checks": [{"field": "extraction_terminee", "passed": False, "actual": str(exc), "expected": True}]})
            (args.output / "summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
            print(case["name"], "ECHEC", str(exc), flush=True)
            continue
        checks = checks_for(case, project, notes)
        diagnostic = json.loads((args.output / (case["name"] + ".json")).read_text(encoding="utf-8"))
        results.append({"name": case["name"], "checks": checks, "llm_used": diagnostic.get("mode") == "llm",
                        "engine": diagnostic.get("engine", "legacy"), "seconds": diagnostic.get("seconds")})
        print(case["name"], sum(c["passed"] for c in checks), "/", len(checks), flush=True)
        (args.output / "summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.output / "summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if all(r["llm_used"] and all(c["passed"] for c in r["checks"]) for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
