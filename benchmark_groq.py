"""Compare the frozen synthetic meeting with the saved Qwen result."""
from datetime import datetime
from getpass import getpass
import json
import os
from pathlib import Path
import sys
import unicodedata
from extraction_globale import GROQ_MODEL as MODEL, GROQ_URL as URL, clean_groq_key, extract


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "tests" / "essai_groq"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def norm(value):
    if not isinstance(value, str):
        return value
    text = unicodedata.normalize("NFD", value.casefold())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).replace("’", "'").split())


def score(project):
    steps = project["etapes"]
    names = [s["nom"] for s in steps]
    def step(name):
        return next((s for s in steps if norm(s["nom"]) == norm(name)), {})
    checks = []
    def check(category, label, expected, actual):
        checks.append(dict(category=category, label=label, expected=expected,
                           actual=actual, ok=norm(actual) == norm(expected)))
    targets = {"découpe": ["Karim", 38, 31, 25, 10], "soudage": ["Youssef", 74, 56, 30, 18],
               "contrôle qualité": ["Salma", 46, 34, 0, 0], "emballage": ["Amine", 32, 23, 12, 7]}
    for name, values in targets.items():
        operation = step(name)
        check("Étapes", name, name, operation.get("nom"))
        fields = ["acteur", "cycle_s", "va_s", "stock_avant", "attente_avant_min"]
        groups = ["Responsables", "Temps des postes", "Temps des postes", "Stock et attente", "Stock et attente"]
        for field, group, value in zip(fields, groups, values):
            check(group, name+" / "+field, value, operation.get(field))
    check("Ordre", "Étapes dans l’ordre", " > ".join(targets), " > ".join(names))
    check("Transfert", "Avant soudage", "FIFO", step("soudage").get("transfert"))
    for key, value in [("stock", 40), ("attente_min", 25)]:
        check("Stock et attente", "sortie / "+key, value, project["sortie"].get(key))
    for key, value in dict(fournisseur="Métal Industrie", client="Atlas Équipements", pilotage="ordonnancement",
                           demande_par_jour=420, minutes_disponibles_par_jour=420).items():
        check("Projet", key, value, project.get(key))
    for origin, dest in [("client", "pilotage"), ("pilotage", step("découpe").get("id", "découpe")),
                         ("pilotage", "fournisseur")]:
        key = origin + " > " + dest
        found = any(f["de"] == origin and f["vers"] == dest for f in project.get("flux_information", []))
        check("Flux (sens et extrémités)", key, key, key if found else None)
    return checks


def summary(label, checks, seconds):
    good = sum(t["ok"] for t in checks)
    return f"{label}  {good}/{len(checks)}  ({100 * good / len(checks):.1f} %)  {seconds:.1f} s"


def benchmark(key, destination):
    transcript = read(DATA / "transcription_simulee.json")
    baseline = score(read(DATA / "qwen.json"))
    if len(baseline) != 36 or sum(t["ok"] for t in baseline) != 20:
        raise RuntimeError("Référence Qwen incohérente.")
    key = clean_groq_key(key)
    destination.mkdir(parents=True, exist_ok=False)
    diagnostic = destination / "diagnostic.json"
    try:
        project, _ = extract(transcript, MODEL, "api", diagnostics=diagnostic, groq_key=key)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        reason = reason.replace(key.strip(), "[masqué]")
        (destination / "erreur.txt").write_text(reason, encoding="utf8")
        raise RuntimeError(reason) from None
    report = read(diagnostic)
    if report["engine"] != "api" or report["model"] != MODEL:
        raise RuntimeError("Modèle inattendu, résultat écarté.")
    checks = score(project)
    lines = [summary("Qwen local (résultat enregistré)", baseline, 1345.511),
             summary("Groq GPT-OSS 120B", checks, report["seconds"]),
             "", "Écarts du brouillon Groq avec le script"]
    for test in checks:
        if not test["ok"]:
            lines.append(f"{test['label']}   attendu {test['expected']}   obtenu {test['actual']}")
    for name, data in [("VSM_groq", project), ("controles_groq", checks), ("controles_qwen", baseline)]:
        (destination / (name+".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    result = "\n".join(lines)
    (destination / "resultats.txt").write_text(result, encoding="utf8")
    return result


def main():
    print("Essai Groq GPT-OSS 120B | Réunion simulée des supports métalliques")
    print("Seul le texte de la simulation sera envoyé à Groq. Aucun audio ni projet utilisateur.")
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        if not sys.stdin.isatty():
            raise RuntimeError("Ouvrir tester-groq.cmd pour saisir la clé dans une console privée.")
        key = getpass("Clé API Groq (saisie masquée, puis Entrée) : ")
    path = ROOT / "instance" / "essais-groq" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    print("Analyse de la transcription complète en cours…", flush=True)
    print(benchmark(key, path))
    print("Résultats dans", path)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Essai annulé.")
    except (RuntimeError, OSError, ValueError) as exc:
        sys.exit(str(exc) if isinstance(exc, RuntimeError) else "Échec de l’essai. Vérifier les fichiers et la connexion.")
