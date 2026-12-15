import argparse
import json
from pathlib import Path

from extraction_vsm import extract


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model")
    args = parser.parse_args()
    transcript = json.loads(args.transcript.read_text(encoding="utf-8"))
    project, notes = extract(transcript, model=args.model, diagnostics=args.output.with_suffix(".diagnostics.json"))
    args.output.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n".join(notes))


if __name__ == "__main__":
    main()
