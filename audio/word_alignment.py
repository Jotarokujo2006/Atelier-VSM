"""Optional French CTC forced alignment using an existing TorchAudio bundle."""

import unicodedata


def tokenize_words(words, labels):
    dictionary = {label: i for i, label in enumerate(labels)}
    tokens, owners = [], []
    for index, word in enumerate(words):
        normalized = unicodedata.normalize("NFC", word["text"].lower())
        chars = [c for c in normalized if c in dictionary and c not in {"-", "|"}]
        if not chars:
            continue
        if tokens:
            tokens.append(dictionary["|"])
            owners.append(None)
        tokens.extend(dictionary[c] for c in chars)
        owners.extend([index] * len(chars))
    return tokens, owners


def force_align_words(audio, result, *, device="auto", samples=None):
    import torch
    import torchaudio
    from diarization import decode_audio
    from transcribe import lexical_words

    if result.get("language") != "fr":
        raise ValueError("This alignment implementation currently supports French only")
    if result.get("word_alignment", {}).get("method") == "french_ctc_v1":
        return result
    chosen = ("cuda" if torch.cuda.is_available() else "cpu") if device == "auto" else device
    if chosen == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable for word alignment")
    bundle = torchaudio.pipelines.VOXPOPULI_ASR_BASE_10K_FR
    model = bundle.get_model().to(chosen).eval()
    labels = bundle.get_labels()
    if samples is None:
        samples = decode_audio(audio)
    rate = 16000
    aligned_count = failed_count = unsupported_count = 0
    failures = []
    for segment in result["segments"]:
        segment.setdefault("words_before_alignment", segment["words"])
        words = lexical_words(segment["words"])
        for word in words:
            word.setdefault("asr_start", word["start"])
            word.setdefault("asr_end", word["end"])
        groups = []
        for index, word in enumerate(words):
            if not groups or word["end"] - words[groups[-1][0]]["start"] > 12:
                groups.append([])
            groups[-1].append(index)
        for indices in groups:
            group = [words[i] for i in indices]
            start = max(0, min(w["start"] for w in group) - 0.2)
            end = min(len(samples) / rate, max(w["end"] for w in group) + 0.2)
            a, b = round(start * rate), round(end * rate)
            tokens, owners = tokenize_words(group, labels)
            if not tokens or b - a < 800:
                for word in group:
                    word["alignment_status"] = "unsupported"
                unsupported_count += len(group)
                continue
            try:
                waveform = torch.from_numpy(samples[a:b]).unsqueeze(0).to(chosen)
                with torch.inference_mode():
                    if chosen == "cuda":
                        try:
                            with torch.autocast("cuda", dtype=torch.float16):
                                logits, _ = model(waveform)
                        except torch.cuda.OutOfMemoryError:
                            model = model.cpu()
                            waveform = waveform.cpu()
                            chosen = "cpu"
                            torch.cuda.empty_cache()
                            logits, _ = model(waveform)
                        logits = logits.float()
                    else:
                        logits, _ = model(waveform)
                    log_probs = torch.log_softmax(logits, dim=-1).cpu()
                target = torch.tensor([tokens], dtype=torch.int32)
                path, scores = torchaudio.functional.forced_align(log_probs, target, blank=0)
                spans = torchaudio.functional.merge_tokens(path[0], scores[0], blank=0)
                if len(spans) != len(tokens) or any(s.token != token for s, token in zip(spans, tokens)):
                    raise ValueError("CTC path does not match requested tokens")
                seconds_per_frame = (b - a) / rate / log_probs.shape[1]
                for local, word in enumerate(group):
                    relevant = [span for span, owner in zip(spans, owners) if owner == local]
                    if not relevant:
                        word["alignment_status"] = "unsupported"
                        unsupported_count += 1
                        continue
                    word["start"] = a / rate + relevant[0].start * seconds_per_frame
                    word["end"] = a / rate + relevant[-1].end * seconds_per_frame
                    word["alignment_score"] = sum(s.score for s in relevant) / len(relevant)
                    word["alignment_status"] = "aligned"
                    aligned_count += 1
            except (ValueError, RuntimeError) as exc:
                for word in group:
                    word["alignment_status"] = "failed"
                failed_count += len(group)
                failures.append({"start": start, "end": end, "reason": str(exc)})
        segment["words"] = words
    # Independent chunks have context padding. Reject conflicting chunk-edge
    # alignments instead of exporting words that run backward in time.
    previous_end = 0.0
    conflicts = 0
    for segment in result["segments"]:
        for word in segment["words"]:
            if word["start"] < previous_end - 0.03:
                word["alignment_status"] = "conflict"
                word["start"] = max(previous_end, word["asr_start"])
                word["end"] = max(word["start"], word["asr_end"])
                conflicts += 1
            previous_end = max(previous_end, word["end"])
    if chosen == "cuda":
        torch.cuda.synchronize()
    result["word_alignment"] = {"method": "french_ctc_v1", "device": chosen,
        "model": "VOXPOPULI_ASR_BASE_10K_FR", "aligned_words": aligned_count,
        "failed_words": failed_count, "unsupported_words": unsupported_count,
        "conflicting_words": conflicts,
        "failures": failures,
        "note": "Aligns supplied text; does not correct transcription or separate overlapping voices. Unsupported tokens retain estimated ASR times."}
    del model
    if chosen == "cuda":
        torch.cuda.empty_cache()
    return result
