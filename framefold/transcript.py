"""Rank complete spoken passages from the full transcript using local sentence embeddings."""
from functools import lru_cache
from pathlib import Path
import re

from .config import setting
from .durations import bounds

VERSION = "minilm-transcript-1"
ENDING = re.compile(r"""[.!?。！？]["'”’)]*$""")
DEPENDENT = re.compile(r"^(?:(?:so|well|okay)[, ]+)?(?:and|but|which|because|it|this|that|these|those|they|as I said)\b", re.I)
TRANSITION = re.compile(r"\b(?:in a moment|next time|on the board|in that case|over here|down here|let's (?:think about why|see if|consider)|now let's)\b", re.I)
EXPLANATION = re.compile(r"\b(?:problem|algorithm|definition|defined|define|example|suppose|imagine|means|goal|method|idea|called|question|why|how)\b", re.I)


@lru_cache(maxsize=1)
def encoder(directory):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(directory / "model.onnx"), options, providers=["CPUExecutionProvider"])
    return tokenizer, session


def embeddings(texts, directory):
    import numpy as np

    tokenizer, session = encoder(directory)
    batches = []
    for start in range(0, len(texts), 32):
        tokens = tokenizer.encode_batch(texts[start:start+32])
        ids = np.asarray([t.ids for t in tokens], dtype="int64")
        mask = np.asarray([t.attention_mask for t in tokens], dtype="int64")
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = session.run(None, {k.name: inputs[k.name] for k in session.get_inputs()})[0]
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
        batches.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9))
    return np.concatenate(batches)


def sentences(cues, duration):
    rows = []
    words = []
    for i, cue in enumerate(cues):
        if i and cue["start"] - cues[i-1]["end"] > 3500:
            words = []
        if not words:
            start = cue["start"]
            before = cues[i-1]["end"] if i else 0
        words.append(cue["text"].strip())
        if ENDING.search(words[-1]):
            after = cues[i+1]["start"] if i+1 < len(cues) else duration
            rows.append((start, cue["end"], " ".join(words), before, after))
            words = []
    return rows


def select(cues, duration, count, preference, root, editorial=None):
    """None denotes unavailable transcript/model. An empty list denotes no suitable passage."""
    directory = Path(setting("SENTENCE_MODEL", root / "models" / "all-MiniLM-L6-v2"))
    if not cues or not all((directory / f).is_file() for f in ("model.onnx", "tokenizer.json")):
        return None
    rows = sentences(cues, duration)
    if not rows:
        return None
    import numpy as np

    vectors = embeddings([row[2] for row in rows], directory)
    topic = vectors.mean(axis=0)
    topic /= max(np.linalg.norm(topic), 1e-9)
    low, high = bounds(preference) if preference else (4500, 45000)
    target = (preference or {}).get("target_ms", min(high, max(low, 24000)))
    candidates = []
    for i, (start, _, opening, before, _) in enumerate(rows):
        vector = np.zeros_like(topic)
        words = 0
        variants = []
        for j in range(i, len(rows)):
            a, end, closing, _, after = rows[j]
            if end-start > high or (j > i and (a-rows[j-1][1] > 3500 or rows[j-1][4] < a)):
                break
            vector += vectors[j]
            words += len(closing.split())
            # Grow a short passage only into the unspoken space adjoining it.
            left = max(0, min(750, start-before))
            right = max(0, min(750, after-end))
            needed = max(0, low-(end-start))
            if needed > left+right or words < 6 or closing.endswith(("?", "？")) or TRANSITION.search(closing):
                continue
            lead = min(left, max(needed-right, needed//2))
            length = end-start+needed
            direction = vector / max(np.linalg.norm(vector), 1e-9)
            cohesion = np.linalg.norm(vector)/(j-i+1)
            # Prefer passages whose opening introduces their topic and whose
            # neighboring sentences are less closely related to that topic.
            neighbors = []
            if i:
                neighbors.append(vectors[i-1] @ direction)
            if j+1 < len(rows):
                neighbors.append(vectors[j+1] @ direction)
            separation = cohesion - sum(neighbors)/len(neighbors) if neighbors else 0
            score = (float(direction @ topic) + .35*cohesion + .3*separation
                     + .2*float(vectors[i] @ direction) + .25*min(words/35, 1)
                     + .4*bool(EXPLANATION.search(opening)) - .6*bool(TRANSITION.search(opening))
                     - .25*abs(length-target)/max(target, 1) - .25*bool(DEPENDENT.match(opening)))
            variants.append((score, start-lead, end+needed-lead, direction.copy(), i, j))
        candidates.extend(sorted(variants,key=lambda row:-row[0])[:2 if editorial else 1])
    picks, chosen = [], []
    ordered = sorted(candidates, key=lambda row: -row[0])
    def passage(i, j):
        text = " ".join(row[2] for row in rows[i:j+1])
        return text if len(text) <= 360 else text[:170] + " … " + text[-170:]

    shortlist = []
    for index, (_, start, end, _, i, j) in enumerate(ordered):
        if sum(left < end and right > start for _, left, right in shortlist) >= 2:
            continue
        shortlist.append((index,start,end))
        if len(shortlist) == 12:
            break
    prompt = []
    for n, (index, start, end) in enumerate(shortlist):
        i, j = ordered[index][4:6]
        prompt.append({"id": n, "passage": passage(i, j), "start_ms": start, "end_ms": end,
                       "before": rows[i-1][2][-75:] if i else "",
                       "after": rows[j+1][2][:75] if j+1 < len(rows) else ""})
    raw = editorial(prompt) if editorial and shortlist else {}
    ratings = {shortlist[n][0]: rating for n, rating in raw.items() if 0 <= n < len(shortlist)}
    ranked = sorted(enumerate(ordered), key=lambda pair: -(pair[1][0] + .28*ratings.get(pair[0], 2)))
    for index, (_, start, end, vector, _, _) in ranked:
        if ratings.get(index) == 0:
            continue
        if any((start < b and end > a) or float(vector @ other) > .91 for a,b,other in chosen):
            continue
        chosen.append((start,end,vector))
        reason = ("Local editorial model ranked this complete passage for standalone meaning."
                  if index in ratings else "Complete spoken passage selected for topic relevance and sentence continuity.")
        picks.append({"start_ms": start, "end_ms": end, "reason": reason})
        if len(picks) == count:
            break
    return picks
