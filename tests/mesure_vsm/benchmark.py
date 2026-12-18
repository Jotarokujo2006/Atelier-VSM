"""Run local extraction, or independently score a folder of saved diagnostics."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MODULES = ("extraction_vsm", "extraction_structuree", "parcours_vsm",
           "audit_vsm", "contexte_atelier", "nombres_fr")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def norm(value):
    if not isinstance(value, str):
        return value
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold())
                   if not unicodedata.combining(c)).strip()


def version():
    return hashlib.sha256(b"".join((ROOT / (p + ".py")).read_bytes() for p in MODULES)).hexdigest()


def run(cases, out):
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(VSM_STRUCTURED_CACHE=str(out / "cache"),
                      VSM_EXTRACTION_ENGINE="structured", VSM_AUDIT="1")
    sys.path.insert(0, str(ROOT))
    from extraction_vsm import extract
    initial = version()
    (out / "version.txt").write_text(initial, encoding="utf8")
    for number, (title, script, _, _) in enumerate(cases, 1):
        if version() != initial:
            raise RuntimeError("Extraction code changed during benchmark")
        rows = []
        for j, line in enumerate(script.split("|")):
            tagged = line[:3] in ("A: ", "B: ")
            rows.append(dict(text=line[3:] if tagged else line, speaker=line[0] if tagged else "A",
                             start=j * 10, end=(j + 1) * 10))
        print(number, title, flush=True)
        extract(dict(segments=rows, speaker_segments=rows, source_file=title),
                model="qwen3:4b-instruct", diagnostics=out / f"{number}.json", allow_guesses=False)


def score(cases, out):
    totals, runtimes = Counter(), []
    errors = []
    for i, (title, _, names, fields) in enumerate(cases, 1):
        report = read(out / f"{i}.json")
        if report.get("mode") != "llm":
            raise ValueError(f"{title} missing complete model result")
        runtimes.append(report["seconds"])
        p = report["project"]
        steps = p.get("etapes", [])
        keys = [norm(s["nom"]) for s in steps]
        wanted = list(map(norm, names))
        matches = sum((Counter(wanted) & Counter(keys)).values())
        order = int(keys == wanted)
        misses = {}
        if not order:
            misses["order"] = [s["nom"] for s in steps]
        for k, expected in fields.items():
            if "." in k:
                pos, field = k.split(".")
                name = wanted[int(pos)]
                actual = steps[keys.index(name)].get(field) if name in keys else "missing operation"
            elif k.startswith("flux"):
                flows = [f["de"] + ">" + f["vers"] for f in p.get("flux_information", [])]
                actual = expected if expected in flows else None
            elif k == "branche":
                actual = any("secondaire" in n for n in report.get("notes", []))
            elif k == "stock":
                actual = p.get("sortie", {}).get("stock")
            else:
                actual = p.get(k)
            ok = norm(actual) == norm(expected)
            group = "flows" if k.startswith("flux") else "other"
            totals[group] += int(ok)
            totals[group + "_checks"] += 1
            if not ok:
                misses[k] = {"expected": expected, "actual": actual}
        hit = len(fields) - len(misses) + (1 - order)
        good = matches + order + hit
        count = len(names) + 1 + len(fields)
        totals.update(steps=matches, expected=len(names), predicted=len(keys), order=order,
                      fields=hit, checks=len(fields), good=good, count=count, perfect=int(good == count),
                      audited=int("a_verifier" in (report.get("audit") or {})))
        print(i, title, f"{good}/{count}", json.dumps(misses, ensure_ascii=False))
        if misses:
            errors.append(title)
    print(dict(totals))
    print(f"{100 * totals['good'] / totals['count']:.1f}% | median {statistics.median(runtimes):.1f} s",
          "| all checks passed", len(cases) - len(errors), "/", len(cases))
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["regression", "validation"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--run", action="store_true", help="Extract into a new directory first")
    args = parser.parse_args()
    cases = read(HERE / (args.suite + ".json"))
    if args.run:
        run(cases, args.folder.resolve())
    score(cases, args.folder)
