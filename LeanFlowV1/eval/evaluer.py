"""Compare la carte produite par Atelier VSM à la carte attendue pour chaque réunion de eval/reunions.

Chaque réunion est un script `NN_nom.txt` (une phrase par ligne, préfixe facultatif « [Intervenant] »)
accompagné de la carte attendue `NN_nom.json`.

  python eval/evaluer.py                                         # texte → carte (règles d'extraction seules)
  .venv\\Scripts\\python.exe eval\\evaluer.py --audio equilibree   # voix de synthèse → Whisper → carte

Le mode audio utilise la même fonction de transcription que le serveur ; il demande HF_TOKEN.
Seules les valeurs attendues ou produites sont comptées : un champ vide des deux côtés n'entre pas dans le score.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent))

from convertir_transcription import normalized  # noqa: E402
from extraction_vsm import extract  # noqa: E402

CHAMPS_ETAPE = ("cycle_s", "va_s", "attente_avant_min", "stock_avant")


def phrases(script):
    resultat = []
    for ligne in script.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"\s*(?:\[([^\]]+)\]\s*)?(.*?)\s*", ligne)
        if match[2]:
            resultat.append((match[1] or "Intervenant", match[2]))
    return resultat


def transcription_texte(script):
    # shortcut: une phrase = un segment de 4 s, sans les nombres isolés de Whisper ; le mode audio couvre ce cas.
    return {"speaker_segments": [{"speaker": qui, "text": texte, "start": i * 5, "end": i * 5 + 4}
                                 for i, (qui, texte) in enumerate(phrases(script))]}


def synthese(texte, sortie):
    # shortcut: voix Windows fr-FR unique (System.Speech), donc un seul intervenant détecté ; enregistrer de vraies voix pour tester la diarisation.
    source = sortie.with_suffix(".txt")
    source.write_text(texte, encoding="utf-8")
    commande = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.SelectVoiceByHints('NotSet', 'NotSet', 0, [Globalization.CultureInfo]'fr-FR'); "
                f"$s.SetOutputToWaveFile('{sortie}'); $s.Speak([IO.File]::ReadAllText('{source}', [Text.Encoding]::UTF8)); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", commande], check=True)


def transcription_audio(script, qualite):
    import os
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "atelier.settings")
    django.setup()
    from cartographie.traitement import transcribe

    audio = ICI / "resultats" / "audio" / script.stem / "source.wav"  # le serveur lit la sortie sous le nom « source »
    if not audio.exists():
        audio.parent.mkdir(parents=True, exist_ok=True)
        synthese("\n".join(texte for _, texte in phrases(script)), audio)
    travail = ICI / "resultats" / qualite / script.stem
    if (travail / "source.json").exists():  # réévaluer les règles sans retranscrire ; supprimer le dossier pour refaire
        return json.loads((travail / "source.json").read_text(encoding="utf-8"))
    travail.mkdir(parents=True, exist_ok=True)
    return transcribe({"quality": qualite}, audio, travail)


def egal(obtenu, attendu):
    if isinstance(attendu, str) and isinstance(obtenu, str):
        return normalized(obtenu.strip()) == normalized(attendu.strip())
    if isinstance(attendu, (int, float)) and isinstance(obtenu, (int, float)):
        return abs(obtenu - attendu) < 1e-6
    return obtenu in (None, "") and attendu in (None, "")


def comparer(obtenu, attendu):
    """Liste de (champ, attendu, obtenu) ; les champs vides des deux côtés sont omis."""
    lignes = []
    for cle, valeur in attendu.items():
        if cle == "sortie":
            lignes += [(f"sortie.{k}", v, obtenu["sortie"].get(k)) for k, v in valeur.items()]
        elif cle != "etapes":
            lignes.append((cle, valeur, obtenu.get(cle)))
    restantes = {normalized(e["nom"]): e for e in obtenu["etapes"]}
    for etape in attendu["etapes"]:
        trouvee = restantes.pop(normalized(etape["nom"]), None)
        lignes.append((f"étape « {etape['nom']} »", "présente", "présente" if trouvee else "absente"))
        lignes += [(f"{etape['nom']} · {champ}", etape[champ], trouvee and trouvee[champ]) for champ in CHAMPS_ETAPE]
    lignes += [(f"étape « {e['nom']} »", "absente", "présente (en trop)") for e in restantes.values()]
    noms = {normalized(e["nom"]) for e in attendu["etapes"]}
    lignes.append(("ordre des étapes", " → ".join(e["nom"] for e in attendu["etapes"]),
                   " → ".join(e["nom"] for e in obtenu["etapes"] if normalized(e["nom"]) in noms)))
    return [ligne for ligne in lignes if not (ligne[1] in (None, "") and ligne[2] in (None, ""))]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--audio", choices=["rapide", "equilibree", "precision"],
                        help="Synthétiser chaque script puis le transcrire avec cette qualité")
    parser.add_argument("--detail", action="store_true", help="Afficher aussi les champs justes")
    parser.add_argument("cas", nargs="*", help="Préfixes des réunions à évaluer, par exemple 01 03")
    args = parser.parse_args()

    scripts = sorted(p for p in (ICI / "reunions").glob("*.txt") if not args.cas or p.name.startswith(tuple(args.cas)))
    if not scripts:
        parser.error("Aucune réunion trouvée.")
    total_justes = total = 0
    bilan = []
    for script in scripts:
        attendu = json.loads(script.with_suffix(".json").read_text(encoding="utf-8"))
        transcription = transcription_audio(script, args.audio) if args.audio else transcription_texte(script)
        try:
            obtenu, _ = extract(transcription)
        except ValueError as exc:
            print(f"{script.stem} : extraction impossible ({exc})")
            obtenu = {"etapes": [], "sortie": {}}
        lignes = comparer(obtenu, attendu)
        justes = sum(egal(o, a) for _, a, o in lignes)
        total_justes, total = total_justes + justes, total + len(lignes)
        bilan.append((script.stem, justes, len(lignes)))
        print(f"\n=== {script.stem} : {justes}/{len(lignes)}")
        for champ, a, o in lignes:
            if args.detail or not egal(o, a):
                print(f"  {'✓' if egal(o, a) else '✗'} {champ} : attendu {a}, obtenu {o}")

    print(f"\n{'Réunion':32} Score")
    for nom, justes, n in bilan:
        print(f"{nom:32} {justes}/{n} ({100 * justes // max(n, 1)} %)")
    print(f"{'TOTAL':32} {total_justes}/{total} ({100 * total_justes // max(total, 1)} %)")


if __name__ == "__main__":
    main()
