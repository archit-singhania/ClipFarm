import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from framefold import transcript


class TranscriptSelection(unittest.TestCase):
    def test_exact_uses_only_adjacent_silence_and_excludes_unfinished_thought(self):
        cues = [{"start": 100, "end": 1900, "text": "A tree connects each child"},
                {"start": 1900, "end": 5800, "text": "to one parent."},
                {"start": 6400, "end": 9000, "text": "The next example is unfinished"}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "models" / "all-MiniLM-L6-v2"
            model.mkdir(parents=True)
            for f in ("model.onnx", "tokenizer.json"):
                (model / f).touch()
            with patch.object(transcript, "embeddings", return_value=np.array([[1., 0.]])):
                exact = {"mode": "exact", "target_ms": 6000}
                picks = transcript.select(cues, 9000, 3, exact, root)
                self.assertEqual(len(picks), 1)
                a, b = picks[0]["start_ms"], picks[0]["end_ms"]
                self.assertEqual(b-a, 6000)
                self.assertLessEqual(a, 100)
                self.assertTrue(5800 <= b <= 6400)
                self.assertEqual(transcript.select(cues, 9000, 3, exact | {"target_ms": 7000}, root), [])

    def test_unpunctuated_fragment_before_long_gap_is_dropped(self):
        rows = transcript.sentences([{"start": 0, "end": 600, "text": "which means"},
                                     {"start": 6000, "end": 10000, "text": "A new topic begins here."}], 10000)
        self.assertEqual([(r[0], r[1], r[2]) for r in rows], [(6000, 10000, "A new topic begins here.")])
