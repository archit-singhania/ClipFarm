"""Source-audio transcription and provenance-preserving subtitle timing.

No synthetic narration is ever passed through this recognizer. Silent and
invented-language films are explicitly classified by the batch editor.
"""
from __future__ import annotations

import json
import html
import re
import subprocess
from pathlib import Path

from .media import timed_words

VERSION = "source-dialogue-small-vad-1"


def read_creator_vtt(path, source_url):
    """Use a creator's phrase captions; word highlights interpolate within phrases."""
    result = []
    def millis(value):
        parts = value.replace(",", ".").split(":")
        return round(sum(float(p)*60**i for i,p in enumerate(reversed(parts)))*1000)
    for block in re.split(r"\n\s*\n", Path(path).read_text()):
        lines = block.strip().splitlines()
        time_index = next((i for i,line in enumerate(lines) if " --> " in line), None)
        if time_index is None:
            continue
        a, b = lines[time_index].split(" --> ")
        a, b = millis(a), millis(b.split()[0])
        text = html.unescape(re.sub(r"<[^>]+>", "", " ".join(lines[time_index+1:]))).strip()
        text = text.replace("â\u0080Ś", "…")
        if b <= a or not text:
            continue
        tokens = text.split()
        words = [{"text": word, "start": round(a+i*(b-a)/len(tokens)),
                  "end": round(a+(i+1)*(b-a)/len(tokens))} for i,word in enumerate(tokens)]
        result.append({"start": a, "end": b, "text": text, "words": words,
                       "origin": "character_dialogue", "source_url": source_url,
                       "timing": "creator phrase times; interpolated word highlights"})
    return result


def vad_time_map(log):
    """whisper.cpp maps segment times but leaves token times on its VAD timeline."""
    pattern = r"vad_segment_info: orig_start: ([\d.]+), orig_end: ([\d.]+), vad_start: ([\d.]+), vad_end: ([\d.]+)"
    return [tuple(round(float(x)*1000) for x in row) for row in re.findall(pattern, log)]


def source_time(value, mapping, *, end=False):
    if not mapping:
        raise ValueError("Missing VAD time mapping; refusing unsynchronized subtitles.")
    for i, (original_a, original_b, compact_a, compact_b) in enumerate(mapping):
        if compact_a <= value <= compact_b:
            return min(original_b, original_a+value-compact_a)
        if value < compact_a:
            return mapping[i-1][1] if end and i else original_a
    return mapping[-1][1]


def recognize(source, cache, model, vad_model, *, start=0, end=None, threads=4):
    """Return real source speech, in absolute source milliseconds, cached on disk."""
    cache = Path(cache)
    identity = {"version": VERSION, "source_bytes": source.stat().st_size,
                "source_mtime_ns": source.stat().st_mtime_ns, "start": start, "end": end}
    if cache.exists():
        old = json.loads(cache.read_text())
        if old.get("identity") == identity:
            return old
    cache.parent.mkdir(parents=True, exist_ok=True)
    wav = cache.with_suffix(".wav")
    prefix = cache.with_suffix(".recognition")
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", str(start), "-i", str(source)]
    if end is not None:
        command += ["-t", str(end-start)]
    command += ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", str(wav)]
    subprocess.run(command, check=True, capture_output=True, timeout=180)
    try:
        command = ["whisper-cli", "-m", str(model), "-f", str(wav), "-ojf", "-of", str(prefix),
                   "-l", "en", "-ng", "-t", str(threads), "-ml", "36", "-sow", "-sns",
                   "--vad", "-vm", str(vad_model), "-vt", "0.55", "-vp", "150", "-vsd", "400"]
        with cache.with_suffix(".log").open("wb") as log:
            subprocess.run(command, stdout=log, stderr=log, check=True, timeout=3600)
        raw = json.loads(prefix.with_suffix(".recognition.json").read_text())
        mapping = vad_time_map(cache.with_suffix(".log").read_text())
        segments = []
        for segment in raw.get("transcription", []):
            text = segment.get("text", "").strip()
            a, b = segment["offsets"]["from"], segment["offsets"]["to"]
            if not text or a >= b or re.fullmatch(r"[\[(].*[\])]", text):
                continue
            # Whisper can emit an end-of-transcript token in its text field.
            text = re.sub(r"\[[_A-Z0-9]+\]", "", text).strip()
            if not re.search(r"[A-Za-z]", text):
                continue
            words = timed_words(segment)
            if words:
                words = [w | {"start": source_time(w["start"], mapping),
                               "end": source_time(w["end"], mapping, end=True)} for w in words]
                words = [w for w in words if w["end"] > w["start"]]
                if not words:
                    continue
                a, b = words[0]["start"], words[-1]["end"]
            segments.append({"start": round(start*1000)+a, "end": round(start*1000)+b,
                             "text": text, "origin": "character_dialogue",
                             "words": [w | {"start": round(start*1000)+w["start"],
                                             "end": round(start*1000)+w["end"]} for w in words]})
        result = {"identity": identity, "status": "speech" if segments else "no_speech",
                  "language": "en", "engine": "whisper.cpp small + Silero VAD",
                  "segments": segments}
        temp = cache.with_suffix(".tmp")
        temp.write_text(json.dumps(result, indent=2))
        temp.replace(cache)
        return result
    finally:
        wav.unlink(missing_ok=True)
        prefix.with_suffix(".recognition.json").unlink(missing_ok=True)


def clip_segments(segments, start_ms, duration_ms=60000):
    """Clip words to a source window; do not subtitle words outside that edit."""
    result = []
    end_ms = start_ms+duration_ms
    for segment in segments:
        a, b = max(start_ms, segment["start"]), min(end_ms, segment["end"])
        if a >= b:
            continue
        words = [w | {"start": max(start_ms, w["start"])-start_ms,
                       "end": min(end_ms, w["end"])-start_ms}
                 for w in segment.get("words", [])
                 if w["start"] < end_ms and w["end"] > start_ms]
        # Segment-only fallback must not invent partial speech across a cut.
        if words:
            text = " ".join(w["text"] for w in words)
        elif a == segment["start"] and b == segment["end"]:
            text = segment["text"]
        else:
            continue
        result.append(segment | {"start": a-start_ms, "end": b-start_ms,
                                  "text": text, "words": words})
    return result


def caption_events(segments, group_size=4):
    """Produce readable short cues and karaoke overlays, retaining word times."""
    cues, overlays = [], []
    cursor = 0
    for segment in sorted(segments, key=lambda s: s["start"]):
        words = segment.get("words") or []
        if not words:
            text_words = segment["text"].split()
            span = segment["end"]-segment["start"]
            words = [{"text": word, "start": round(segment["start"]+i*span/len(text_words)),
                      "end": round(segment["start"]+(i+1)*span/len(text_words))}
                     for i, word in enumerate(text_words)]
        for i in range(0, len(words), group_size):
            group = words[i:i+group_size]
            text = " ".join(w["text"] for w in group)
            a = max(cursor, group[0]["start"])
            b = min(60000, max(a+40, group[-1]["end"]))
            if a >= b:
                continue
            cues.append((a, b, text))
            for word in group:
                lo, hi = min(b, max(a, word["start"])), min(b, word["end"])
                if lo > a:
                    overlays.append((a, lo, text))
                if hi > lo:
                    overlays.append((lo, hi, text, word["text"]))
                a = max(a, hi)
            cursor = b
    return cues, overlays


def stamp(ms, separator=","):
    seconds, ms = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{ms:03d}"


def write_subtitles(path, cues):
    path.with_suffix(".srt").write_text("\n\n".join(
        f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}" for i, (a,b,text) in enumerate(cues, 1))+"\n")
    path.with_suffix(".vtt").write_text("WEBVTT\n\n"+"\n\n".join(
        f"{stamp(a,'.')} --> {stamp(b,'.')}\n{text}" for a,b,text in cues)+"\n")
