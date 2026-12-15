import argparse
import hashlib
import json
import os
from pathlib import Path

from evaluate_extraction import checks_for
from extraction_vsm import extract


ROOT = Path(__file__).parent


def score(checks):
    present = [c for c in checks if c.get('expected') not in (None, '', [], 'Transfert')
               and not c['field'].endswith('_non_mentionne')]
    missing = [c for c in present if not c['passed'] and c.get('actual') in (None, '', [])]
    wrong = [c for c in present if not c['passed'] and c not in missing]
    invented = [c for c in checks if not c['passed'] and (
        c['field'].endswith('_non_mentionne') or
        (c.get('expected') is None and c.get('actual') is not None))]
    total = len(present) + len(invented)
    return {'accuracy': sum(c['passed'] for c in present) / total if total else 0,
            'correct': sum(c['passed'] for c in present), 'total': total, 'expected_total': len(present),
            'missing': len(missing), 'wrong': len(wrong), 'invented_fields': len(invented),
            'strict_correct': sum(c['passed'] for c in checks), 'strict_total': len(checks)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', choices=['development', 'validation'], required=True)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--cases', type=Path, default=ROOT / 'tests/benchmark_reunions_v1.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'instance/benchmark-reunions-v1')
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding='utf8'))
    output = args.output / args.split
    output.mkdir(parents=True, exist_ok=True)
    results = []
    fingerprint = hashlib.sha256(b''.join((ROOT / name).read_bytes() for name in (
        'extraction_structuree.py', 'nombres_fr.py', 'evaluate_extraction.py',
        'benchmark_reunions.py')) + args.cases.read_bytes()).hexdigest()
    for case in cases:
        if case['split'] != args.split:
            continue
        for attempt in range(1, args.repeat + 1):
            if attempt > 1:
                os.environ['VSM_STRUCTURED_CACHE'] = str(output / f'fresh-cache-{attempt}')
            else:
                os.environ.pop('VSM_STRUCTURED_CACHE', None)
            path = output / (case['name'] + f'-{attempt}.json')
            if path.exists():
                previous = json.loads(path.read_text(encoding='utf8'))
                if previous.get('code_sha256') == fingerprint and 'checks' in previous:
                    results.append(previous)
                    continue
            transcript = case.get('transcript') or {'segments': [{'text': t, 'start': i * 15, 'end': i * 15 + 14}
                                                               for i, t in enumerate(case['segments'])]}
            print('START', case['name'], 'attempt', attempt, flush=True)
            try:
                project, notes = extract(transcript, diagnostics=output / (case['name'] + f'-trace-{attempt}.json'))
                checks = checks_for(case, project, notes)
                trace = json.loads((output / (case['name'] + f'-trace-{attempt}.json')).read_text(encoding='utf8'))
                result = dict(name=case['name'], attempt=attempt, checks=checks, project=project,
                              scores=score(checks), code_sha256=fingerprint,
                              model=trace.get('model'), seconds=trace.get('seconds'),
                              cached_chunks=sum(bool(c.get('cached')) for c in trace['chunks']),
                              chunks=len(trace['chunks']), splits=len(trace.get('splits', [])))
                print(case['name'], result['scores'], flush=True)
            except (RuntimeError, OSError, ValueError) as exc:
                result = dict(name=case['name'], attempt=attempt, error=str(exc), code_sha256=fingerprint,
                              scores={'accuracy': 0})
                print(case['name'], 'FAILED', str(exc), flush=True)
            path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
            results.append(result)
            (output / 'summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf8')
    passed = bool(results) and all(r['scores']['accuracy'] >= .8 and not r.get('error') for r in results)
    print('EVERY_MEETING_AT_LEAST_80_PERCENT', passed, flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
