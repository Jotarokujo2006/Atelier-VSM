import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

NUMBERS = dict(zip(
    "zero un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split(),
    range(17),
))
NUMBERS["une"] = 1
for number in range(17, 100):
    if number < 20:
        word = "dix-" + next(k for k, v in NUMBERS.items() if v == number - 10)
    elif number < 70:
        tens = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}[number // 10]
        rest = number % 10
        word = tens if not rest else tens + ("-et-" if rest == 1 else "-") + next(k for k, v in NUMBERS.items() if v == rest)
    elif number < 80:
        word = "soixante-" + ("et-" if number == 71 else "") + next(k for k, v in NUMBERS.items() if v == number - 60)
    else:
        rest = number - 80
        word = "quatre-vingts" if not rest else "quatre-vingt-" + next(k for k, v in NUMBERS.items() if v == rest)
    NUMBERS[word] = number
    NUMBERS[word.replace("-", " ")] = number
NUMBERS.update({"quatre-vingt": 80, "quatre vingt": 80, "cent": 100, "mille": 1000})
COUNT = r"(?:\d+(?:[.,]\d+)?|" + "|".join(re.escape(word) for word in sorted(NUMBERS, key=len, reverse=True)) + r")"
DURATION = rf"(?P<number>{COUNT})\s*(?P<unit>secondes?|minutes?|heures?|s|min|h)\b"
CORRECTION = re.compile(
    r"^(?:(?:non[, ]+)?(?:je corrige|je rectifie|rectification|correction)|non(?=\s*[, :]))"
    r"\b[\s,:-]*(?:plutot\s+)?"
)
FLAGS = re.IGNORECASE
ACTORS = {"fournisseur", "pilotage", "client"}


def normalized(text):
    return "".join(
        char for char in unicodedata.normalize("NFD", text.casefold())
        if unicodedata.category(char) != "Mn"
    ).replace("’", "'")


def quantity(text):
    return NUMBERS[text] if text in NUMBERS else float(text.replace(",", "."))


def seconds(match):
    unit = match["unit"]
    multiplier = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
    return quantity(match["number"]) * multiplier


def review_only(sentence):
    """Reasons a spoken measurement cannot describe a confirmed current value."""
    text = normalized(sentence)
    if "?" in text or re.search(r"\b(?:est-ce que|est-ce qu')", text):
        return "Question"
    if re.search(r"\b(?:objectif|cible|on vise|on voudrait|a terme|auparavant|autrefois|avant on|anciennement|hier|prenait|durait|etait)\b|^avant,", text):
        return "Objectif ou valeur historique"
    if re.search(r"\b(?:par|pour (?:un|le|chaque))\s+lots?\b|\blot de\b", text):
        return "Mesure par lot"
    if re.search(r"\b(?:peut-etre|environ|a peu pres|pas|jamais)\b", text) or re.search(rf"\bentre\s+{COUNT}\b", text):
        return "Mesure à vérifier"


def convert(transcript, *, allow_empty=False):
    if not isinstance(transcript, dict):
        raise ValueError("Le JSON doit contenir un objet de transcription.")
    segments = transcript.get("speaker_segments") or transcript.get("segments")
    if not isinstance(segments, list) or (not segments and not allow_empty):
        raise ValueError("La transcription doit contenir des segments avec du texte.")

    project = {
        "version": 1, "nom": Path(str(transcript.get("source_file") or "Transcription")).stem,
        "fournisseur": "", "pilotage": "", "client": "", "demande_par_jour": None,
        "minutes_disponibles_par_jour": None, "etapes": [],
        "sortie": {"attente_min": None, "stock": None, "transfert": "Transfert"},
        "flux_information": [],
    }
    warnings, steps, order, pending, conflicts = [], {}, [], [], set()

    def assign(target, field, value, label):
        key = (id(target), field)
        if key in conflicts:
            return
        previous = target[field]
        if previous not in (None, "") and previous != value:
            target[field] = None if isinstance(value, (int, float)) else ""
            conflicts.add(key)
            warnings.append(f"{label} : valeurs contradictoires ({previous} et {value}). À vérifier.")
        else:
            target[field] = value

    def step(name):
        name = re.sub(r"^(?:l['’]|la\s+|le\s+|les\s+)", "", name.strip(), flags=FLAGS)
        key = normalized(name)
        if not key:
            raise ValueError("Une étape a un nom vide.")
        if key not in steps:
            steps[key] = {
                "id": f"etape-{len(steps) + 1}", "nom": name[0].upper() + name[1:],
                "acteur": "", "cycle_s": None, "va_s": None,
                "attente_avant_min": None, "stock_avant": None, "transfert": "Transfert",
            }
        return key, steps[key]

    def correct(target, field, value, label):
        previous = target[field]
        warnings.append(f"Correction · {label} : {previous} → {value}")
        conflicts.discard((id(target), field))
        target[field] = value

    last_metric = None
    qualifier = None
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
            raise ValueError("Chaque segment doit contenir un champ text.")
        if segment.get("overlap") or segment.get("uncertain"):
            last_metric = None
            qualifier = None
            warnings.append(f"Segment incertain ignoré à {segment.get('start', '?')} s : {segment['text']}")
            continue
        for sentence in re.split(r"[;\n]+|(?<=[.!?])\s+", segment["text"]):
            sentence = sentence.strip().rstrip(".!")
            text = normalized(sentence)
            if not text:
                continue
            antecedent, last_metric = last_metric, None
            reason = review_only(sentence)
            if qualifier:
                prefix, source = qualifier
                if segment is source or 0 <= segment.get("start", 0) - source.get("end", source.get("start", 0)) <= 3:
                    reason = reason or prefix
                qualifier = None
            if text.strip(" :") in {"objectif", "cible", "auparavant", "autrefois", "hier"}:
                qualifier = reason, segment
                continue
            if reason and re.search(rf"(?<!\w){COUNT}(?!\w)", text):
                warnings.append(f"{reason} · {sentence}")
                continue
            marker = CORRECTION.match(text)
            if marker:
                sentence = sentence[marker.end():]
                text = normalized(sentence)
                short = re.fullmatch(DURATION, text)
                if short and antecedent:
                    target, field, label, previous_segment = antecedent
                    gap = 0 if segment is previous_segment else segment.get("start", 0) - previous_segment.get("end", previous_segment.get("start", 0))
                    if field in {"cycle_s", "va_s", "attente_avant_min", "attente_min"} and -0.2 <= gap <= 5:
                        value = seconds(short) / (60 if field in {"attente_avant_min", "attente_min"} else 1)
                        correct(target, field, value, label)
                        last_metric = target, field, label, segment
                        continue

            sequence = re.fullmatch(r"(?:etapes|ordre des etapes|le processus se deroule ainsi)\s*:\s*(.+)", text)
            if sequence:
                names = re.split(r"\s*(?:→|->|,|\bpuis\b)\s*", sentence.split(":", 1)[1].strip(), flags=FLAGS)
                proposed = list(dict.fromkeys(step(name)[0] for name in names if name))
                if order and proposed != order:
                    warnings.append("Deux ordres différents ont été indiqués. Vérifier l’ordre des étapes.")
                else:
                    order = proposed
                continue

            header = re.fullmatch(r"(fournisseur|pilotage|client|projet)\s*:\s*(.+)", text)
            if header:
                field = "nom" if header[1] == "projet" else header[1]
                if field == "nom" and project["nom"] == Path(str(transcript.get("source_file") or "Transcription")).stem:
                    project["nom"] = ""
                assign(project, field, sentence.split(":", 1)[1].strip(), field)
                continue

            match = re.fullmatch(rf"(?:demande(?: client)?\s*:\s*|le client demande\s+)(?P<number>{COUNT})\s+\S+\s+(?:par jour|/jour)", text)
            if match:
                assign(project, "demande_par_jour", quantity(match["number"]), "Demande client")
                continue

            match = re.fullmatch(rf"temps (?:net )?disponible\s*:\s*{DURATION}\s+(?:par jour|/jour)", text)
            if match:
                assign(project, "minutes_disponibles_par_jour", seconds(match) / 60, "Temps disponible")
                continue

            match = re.fullmatch(r"flux(?: d'information)?\s*:\s*(.+?)\s*(?:→|->)\s*(.+?)\s*:\s*(.+)", sentence, flags=FLAGS)
            if match:
                pending.append(match.groups())
                continue

            match = re.fullmatch(r"(.+?)\s*:\s*(?:acteur|responsable)\s*[:=]?\s+(.+)", sentence, flags=FLAGS)
            if match:
                _, target = step(match[1])
                assign(target, "acteur", match[2], match[1] + " · acteur")
                continue

            match = re.fullmatch(r"(.+?)\s*:\s*(?:flux|transfert)\s+(pousse|tire|fifo)", text)
            if match:
                _, target = step(sentence.split(":", 1)[0])
                value = {"pousse": "Poussé", "tire": "Tiré", "fifo": "FIFO"}[match[2]]
                if target["transfert"] == "Transfert":
                    target["transfert"] = ""
                assign(target, "transfert", value, match[1] + " · transfert")
                continue

            metrics = [
                (rf"(.+?)\s*:\s*(?:temps de )?cycle\s*[:=]?\s*{DURATION}(?:\s+par\s+\S+)?", "cycle_s", seconds),
                (rf"(.+?) prend\s+{DURATION}\s+par\s+\S+", "cycle_s", seconds),
                (rf"(.+?)\s*:\s*(?:temps a )?valeur ajoutee\s*[:=]?\s*{DURATION}", "va_s", seconds),
                (rf"attente avant (.+?)\s*[:=]\s*{DURATION}", "attente_avant_min", lambda m: seconds(m) / 60),
                (rf"stock avant (.+?)\s*[:=]\s*(?P<number>{COUNT})(?:\s+\S+)?", "stock_avant", lambda m: quantity(m["number"])),
            ]
            for pattern, field, transform in metrics:
                match = re.fullmatch(pattern, text)
                if not match:
                    continue
                name = sentence[match.start(1):match.end(1)]
                if normalized(name) in {"livraison", "la livraison", "sortie", "la sortie"} and field in {"attente_avant_min", "stock_avant"}:
                    output_field = {"attente_avant_min": "attente_min", "stock_avant": "stock"}[field]
                    target, field = project["sortie"], output_field
                else:
                    _, target = step(name)
                label = f"{name} · {field}"
                value = transform(match)
                if marker:
                    correct(target, field, value, label)
                else:
                    assign(target, field, value, label)
                last_metric = target, field, label, segment
                break
            else:
                warnings.append(f"Phrase non extraite : {sentence}")

    project["etapes"] = [steps[k] for k in dict.fromkeys(order + list(steps))]
    if not project["etapes"]:
        message = "Aucune étape reconnue. Utiliser « Étapes : Préparation puis Assemblage » ou les formulations du guide."
        if not allow_empty:
            raise ValueError(message)
        warnings.append(message)
    if len(steps) > 1 and set(order) != set(steps):
        warnings.append("L’ordre complet des étapes n’est pas explicite. Vérifier l’ordre proposé.")

    def endpoint(name):
        key = normalized(name.strip())
        if key in ACTORS and project[key]:
            return key
        if key in steps:
            return steps[key]["id"]
        matches = [k for k in ACTORS if project[k] and normalized(project[k]) == key]
        return matches[0] if len(matches) == 1 else None

    for sender, receiver, message in pending:
        source, destination = endpoint(sender), endpoint(receiver)
        if not source or not destination or source == destination:
            warnings.append(f"Flux à compléter : {sender} → {receiver} ({message}).")
            continue
        flow = {"de": source, "vers": destination, "libelle": message.strip()}
        if flow not in project["flux_information"]:
            project["flux_information"].append(flow)

    for item in project["etapes"]:
        cycle, value = item["cycle_s"], item["va_s"]
        if cycle is not None and value is not None and value > cycle:
            item["va_s"] = None
            warnings.append(f"{item['nom']} : la valeur ajoutée dépasse le cycle. À vérifier.")

    return project, warnings


def main():
    parser = argparse.ArgumentParser(description="Convertir une transcription JSON en brouillon Atelier VSM.")
    parser.add_argument("transcription", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="Fichier JSON VSM. Par défaut, écrire sur la sortie standard.")
    args = parser.parse_args()
    try:
        transcript = json.loads(args.transcription.read_text(encoding="utf-8-sig"))
        project, warnings = convert(transcript)
        content = json.dumps(project, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(content)
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stdout.write(content)
    except (OSError, ValueError) as error:
        print(f"Conversion impossible : {error}", file=sys.stderr)
        return 1

    for warning in warnings:
        print(warning, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
