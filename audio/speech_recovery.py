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
        tokens = re.findall(r"\w+", " ".join(w["text"] for w in row.get("words", [])).casefold())
        if any(tokens[i:i+n] * 4 == tokens[i:i+4*n]
               for n in range(1, 7) for i in range(len(tokens) - 4*n + 1)):
            continue
        # Padding supplies acoustic context only. Each midpoint belongs
        # to one half-open decoding window, even within a long gap.
        for left, right in gaps:
            start, end = row.get("window", (left, right))
            start, end = max(start, left), min(end, right)
            if start >= end:
                continue
            context = [w for w in row.get("words", [])
                       if left <= (w["start"] + w["end"]) / 2 < right]
            # Assess the phrase before splitting a quantity across windows.
            text = "".join(w["text"] for w in context).strip()
            letters = re.findall(r"[^\W\d_]+", text)
            quantity = re.search(
                r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:%|(?:s|sec|secondes?|min|minutes?|h|heures?|kg|pièces?|unités?|cycles?|jours?)\b)",
                text, re.IGNORECASE)
            if len(letters) < 2 and not quantity:
                continue
            words = [dict(w, start=max(start, w["start"]), end=min(end, w["end"]))
                     for w in context if start <= (w["start"] + w["end"]) / 2 < end]
            text = "".join(w["text"] for w in words).strip()
            if not text:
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
