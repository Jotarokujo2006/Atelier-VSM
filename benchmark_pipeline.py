import argparse
import json
import os
from pathlib import Path
import shutil
import time

import serveur
from extraction_vsm import extract


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = args.output / ("source" + args.audio.suffix)
    shutil.copyfile(args.audio, source)
    serveur.DATA = args.output / "cache"
    os.environ["VSM_LLM_CACHE"] = str(args.output / "cache/llm")
    started = time.perf_counter()
    transcript = serveur.transcribe({"quality": "precision"}, source, args.output)
    audio_seconds = time.perf_counter() - started
    transcript["source_file"] = args.audio.name
    project, notes = extract(transcript, diagnostics=args.output / "extraction.json")
    total_seconds = time.perf_counter() - started
    report = {"duration_seconds": transcript.get("duration_seconds"),
              "audio_seconds": round(audio_seconds, 3), "extraction_seconds": round(total_seconds-audio_seconds, 3),
              "total_seconds": round(total_seconds, 3), "whisper_device": transcript.get("whisper_device"),
              "diarization_device": transcript.get("diarization_device"),
              "alignment": transcript.get("word_alignment"), "audio_stages": transcript.get("timings_seconds"),
              "steps": len(project["etapes"]), "notes": notes}
    (args.output / "timings.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    source.unlink()
    print(json.dumps({k:v for k,v in report.items() if k not in {"alignment", "notes"}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
