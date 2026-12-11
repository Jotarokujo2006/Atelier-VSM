import re


def merged(intervals, tolerance=0):
    result = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if result and start <= result[-1][1] + tolerance:
            result[-1][1] = max(end, result[-1][1])
        else:
            result.append([start, end])
    return result


def uncovered_speech(segments, turns, minimum=2.5):
    speech = merged(((float(t['start']), float(t['end'])) for t in turns if t.get('speaker') is not None), tolerance=.6)
    covered = merged((float(s['start']), float(s['end'])) for s in segments if s.get('text', '').strip())
    missing = []
    for start, end in speech:
        cursor = start
        for left, right in covered:
            if right <= cursor:
                continue
            if left >= end:
                break
            if left - cursor >= minimum:
                missing.append([cursor, min(left, end)])
            cursor = max(cursor, right)
            if cursor >= end:
                break
        if end - cursor >= minimum:
            missing.append([cursor, end])
    return merged(missing, tolerance=.5)


def repair_windows(gaps, maximum=25):
    result = []
    for start, end in gaps:
        while end - start > maximum:
            result.append([start, start + maximum])
            start += maximum
        result.append([start, end])
    return result


def accept_recovery(rows, gaps):
    result = []
    for row in rows:
        if row.get('no_speech_prob', 0) > .6 or row.get('avg_logprob', 0) < -1:
            continue
        for start, end in gaps:
            words = [dict(w, start=max(start, w['start']), end=min(end, w['end']))
                     for w in row.get('words', [])
                     if start <= (w['start'] + w['end']) / 2 < end]
            text = ''.join(w['text'] for w in words).strip()
            if len(re.findall(r'[^\W\d_]+', text, flags=re.UNICODE)) < 2:
                continue
            result.append({'start': words[0]['start'], 'end': words[-1]['end'],
                           'text': text, 'words': words, 'recovered': True})
    return result


def recover_missing_speech(result, samples, recognize, minimum=2.5):
    turns = result.get('exclusive_turns') or result.get('speaker_turns', [])
    gaps = uncovered_speech(result['segments'], turns, minimum)
    report = {'version': 1, 'detected_gaps': gaps, 'recovered_segments': 0, 'unresolved_gaps': []}
    if gaps:
        recovered = accept_recovery(recognize(samples, repair_windows(gaps)), gaps)
        result['segments'] = sorted([*result['segments'], *recovered], key=lambda row: (row['start'], row['end']))
        report['recovered_segments'] = len(recovered)
        report['unresolved_gaps'] = uncovered_speech(result['segments'], turns, minimum)
    result['text'] = ' '.join(row['text'] for row in result['segments'])
    result['speech_recovery'] = report
    result.setdefault('quality_warnings', [])
    for start, end in report['unresolved_gaps']:
        result['quality_warnings'].append(f'Parole détectée sans transcription entre {start:.1f} et {end:.1f} s ; passage à vérifier.')
    return result
