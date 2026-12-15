"""Locate spoken French measurements for playback. Never replace ASR text."""
import re
from bisect import bisect_right

_NUMBER = (r"(?:zéro|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|"
           r"treize|quatorze|quinze|seize|vingts?|trente|quarante|cinquante|"
           r"soixante|cents?|mille|millions?)")
_VALUE = rf"(?:\d+(?:[.,]\d+)?|{_NUMBER}(?:(?:[ -](?:(?:et|virgule)[ -])?){_NUMBER}){{0,9}})"
_UNIT = (r"(?:%|°\s*C\b|(?:pour cent|secondes?|sec|s|minutes?|min|heures?|h|jours?|"
         r"pièces?|unités?|opérateurs?|cycles?|lots?|cartons?|mètres?|kg|degrés?)\b)")
_MEASURE = re.compile(
    rf"(?<![\w.,])(?:\d+\s*h\s*[0-5]\d\b|{_VALUE}\s*{_UNIT}"
    rf"(?:\s+(?:et\s+)?{_VALUE}\s*(?:minutes?|secondes?|min|s)\b"
    rf"|(?<=minutes)\s+[0-5]?\d\b|(?<=minute)\s+[0-5]?\d\b)?)", re.I)
_CORRECTION = re.compile(r"\b(?:je (?:corrige|rectifie)|rectification|correction)\b", re.I)


def review_measurements(words):
    """Input pairs are (word, speaker group index). Return literal candidates."""
    candidates = []
    offsets, parts, references = [], [], []
    length = 0

    def flush():
        text = "".join(parts)
        matches = list(_MEASURE.finditer(text))
        for idx, match in enumerate(matches):
            first = bisect_right(offsets, match.start()) - 1
            last = bisect_right(offsets, match.end() - 1) - 1
            span = references[first:last + 1]
            scores = [w["probability"] for w, _ in span if w.get("probability") is not None]
            # A correction can concern the value on either side of it.
            # Stop at adjacent measurements to avoid flagging later facts.
            left = matches[idx-1].end() if idx else 0
            right = matches[idx+1].start() if idx+1 < len(matches) else len(text)
            context = text[max(left, match.start()-44):min(right, match.end()+44)]
            candidates.append(dict(text=match.group(), start=span[0][0]["start"],
                                   end=span[-1][0]["end"], group_indices=sorted({i for _, i in span}),
                                   min_probability=min(scores, default=None),
                                   correction_nearby=bool(_CORRECTION.search(context))))
        offsets.clear()
        parts.clear()
        references.clear()

    for word, index in words:
        if not word["text"].strip():
            continue
        if references and word["start"] - references[-1][0]["end"] > 1.2:
            flush()
            length = 0
        part = (" " if parts else "") + word["text"].strip()
        offsets.append(length)
        length += len(part)
        parts.append(part)
        references.append((word, index))
    flush()
    return candidates
