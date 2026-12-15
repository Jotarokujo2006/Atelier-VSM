import re
import unicodedata


SMALL = dict(zip("zero un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split(), range(17)))
TENS = {"vingt": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60, "septante": 70, "huitante": 80, "octante": 80, "nonante": 90}
WORDS = set(SMALL) | set(TENS) | {"cent", "mille", "million", "et", "virgule"}
TOKEN = re.compile(r"\d+(?:[.,]\d+)?|[a-z]+")


def clean(text):
    text = "".join(c for c in unicodedata.normalize("NFD", str(text).lower()) if unicodedata.category(c) != "Mn")
    return text.replace("’", "'").replace("-", " ")


def word(token):
    return {"une": "un", "cents": "cent", "vingts": "vingt", "millions": "million"}.get(token, token)


def number(text):
    tokens = [word(m[0]) for m in TOKEN.finditer(clean(text))]
    if not tokens or any(t not in WORDS and not re.fullmatch(r"\d+(?:[.,]\d+)?", t) for t in tokens):
        raise ValueError(f"Nombre français invalide : {text}")
    if "virgule" in tokens:
        i = tokens.index("virgule")
        decimal = tokens[i+1:]
        tail = "".join(str(SMALL[t]) for t in decimal) if decimal and all(t in SMALL and SMALL[t] < 10 for t in decimal) else str(int(number(" ".join(decimal)))) if decimal else ""
        if not tail:
            raise ValueError("Décimale incomplète.")
        return number(" ".join(tokens[:i])) + float("0." + tail)
    total, current, i = 0, 0, 0
    while i < len(tokens):
        t = tokens[i]
        if t == "et":
            i += 1
            continue
        if t == "quatre" and i + 1 < len(tokens) and tokens[i+1] == "vingt":
            current += 80
            i += 2
            continue
        if t == "cent":
            current = (current or 1) * 100
        elif t in {"mille", "million"}:
            total += (current or 1) * (1000 if t == "mille" else 1000000)
            current = 0
        elif t in SMALL:
            current += SMALL[t]
        elif t in TENS:
            current += TENS[t]
        else:
            current += float(t.replace(",", "."))
        i += 1
    return total + current


def spans(text):
    text = clean(text)
    tokens = list(TOKEN.finditer(text))
    result, i = [], 0
    while i < len(tokens):
        token = tokens[i]
        if word(token[0]) not in WORDS or word(token[0]) in {"et", "virgule"}:
            if re.fullmatch(r"\d+(?:[.,]\d+)?", token[0]) and (token.start() == 0 or not text[token.start()-1].isalnum()):
                result.append((token.start(), token.end(), number(token[0])))
            i += 1
            continue
        j = i + 1
        while j < len(tokens) and word(tokens[j][0]) in WORDS and not text[tokens[j-1].end():tokens[j].start()].strip():
            j += 1
        while j > i + 1 and word(tokens[j-1][0]) in {"et", "virgule"}:
            j -= 1
        end = tokens[j-1].end()
        result.append((token.start(), end, number(text[token.start():end])))
        i = j
    return result


def proof(text):
    text = clean(text)
    for a, b, value in reversed(spans(text)):
        text = text[:a] + format(value, "g") + text[b:]
    return " ".join(TOKEN.findall(text.replace(",", ".")))


def numerical_text(text):
    source = unicodedata.normalize("NFC", text).replace("’", "'")
    for a, b, value in reversed(spans(source)):
        source = source[:a] + format(value, "g") + source[b:]
    return source


def durations(text):
    text = clean(text)
    result = []
    for a, b, value in spans(text):
        tail = text[b:]
        m = re.match(r"\s*(secondes?|minutes?|heures?|jours?|s\b|min\b|h\b)", tail)
        if not m:
            half_unit = re.match(r"\s*demi\s+(secondes?|minutes?|heures?)\b", tail)
            if half_unit:
                factor = 3600 if half_unit[1].startswith("h") else 60 if half_unit[1].startswith("m") else 1
                result.append((a, b + half_unit.end(), value * factor / 2))
                continue
            fraction = re.match(r"\s*(quarts?|demi)\s*d[' ](?:heure|journee)", tail)
            if fraction and "heure" in fraction[0]:
                result.append((a, b + fraction.end(), value * (900 if fraction[1].startswith("quart") else 1800)))
            continue
        unit = m[1]
        if unit.startswith("j"):
            continue
        factor = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
        end = b + m.end()
        seconds = value * factor
        if factor == 60:
            remainder = text[end:]
            following = spans(remainder)
            if following:
                start_more, end_more, more = following[0]
                if (not remainder[:start_more].strip() and 0 <= more < 60
                        and re.match(r"\s*(?:$|[.,;!?]|par\b|dont\b|pour\b)", remainder[end_more:])):
                    seconds += more
                    end += end_more
        half = re.match(r"\s+et\s+demi(?:e)?\b", text[end:])
        if half:
            seconds += factor / 2
            end += half.end()
        result.append((a, end, seconds))
    combined = list(result)
    for i, (a, b, seconds) in enumerate(result):
        for c, d, more in result[i+1:]:
            if c < b or re.sub(r"\bet\b|[\s,]+", "", text[b:c]):
                break
            previous_unit = re.search(r"(heures?|minutes?|secondes?|h|min|s)\b", text[a:b])
            next_unit = re.search(r"(heures?|minutes?|secondes?|h|min|s)\b", text[c:d])
            rank = lambda match: 3 if match and match[1].startswith("h") else 2 if match and match[1].startswith("m") else 1
            if rank(next_unit) >= rank(previous_unit):
                break
            seconds += more
            b = d
            combined.append((a, b, seconds))
    return combined


def clauses(text):
    result, start = [], 0
    for match in re.finditer(r"(?<!\d)[.!?;]+(?:\s+|$)|(?<=\d)[!?;]+(?:\s+|$)|(?<=\d)\.(?=\s+[A-ZÀ-Ÿ])", text):
        part = text[start:match.end()].strip()
        if part:
            result.append(part)
        start = match.end()
    if text[start:].strip():
        result.append(text[start:].strip())
    return result
