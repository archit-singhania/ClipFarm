import tempfile
import unittest
from pathlib import Path

from framefold.captions import caption_style
from framefold.dialogue import caption_events, clip_segments, read_creator_vtt, source_time, vad_time_map


class DialogueTiming(unittest.TestCase):
    def test_creator_caption_tags_are_removed_and_phrase_timing_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"creator.srt"
            path.write_text("1\n00:00:02,000 --> 00:00:04,000\n<i>Hello</i> &amp; goodbye.\n")
            cue, = read_creator_vtt(path, "https://example.org/creator")
        self.assertEqual((cue["start"],cue["end"],cue["text"]),(2000,4000,"Hello & goodbye."))
        self.assertEqual(cue["origin"], "character_dialogue")

    def test_words_outside_edit_are_not_subtitled(self):
        segments = [{"start": 1000,"end": 5000,"text": "before inside after", "words": [
            {"start":1000,"end":1900,"text":"before"},
            {"start":2200,"end":2900,"text":"inside"},
            {"start":4100,"end":4900,"text":"after"}]}]
        cue, = clip_segments(segments, 2000, 2000)
        self.assertEqual(cue["text"], "inside")
        self.assertEqual(cue["words"][0]["start"],200)

    def test_cues_are_bounded_even_for_overlapping_source_cards(self):
        cues, events = caption_events([{"start":59000,"end":62000,"text":"one two"},
                                      {"start":59500,"end":60000,"text":"overlap"}])
        self.assertTrue(all(0 <= a < b <= 60000 for a,b,*_ in cues+events))
        self.assertEqual(len(cues),1)

    def test_vad_token_mapping_does_not_use_compacted_times(self):
        mapping = vad_time_map("vad_segment_info: orig_start: 13.06, orig_end: 14.30, vad_start: 0.00, vad_end: 1.24\n"
                               "vad_segment_info: orig_start: 44.71, orig_end: 46.59, vad_start: 1.44, vad_end: 3.32")
        self.assertEqual(source_time(1800,mapping),45070)
        self.assertEqual(source_time(1300,mapping,end=True),14300)
        with self.assertRaises(ValueError):
            source_time(1,[])

    def test_invalid_palette_rejected(self):
        self.assertEqual(len(caption_style({"highlight_colors":["#ff0000","#00ffff"]})["highlight_colors"]),2)
        for palette in ("#123456",["bad"],["#123456"]*9):
            with self.assertRaises(ValueError):
                caption_style({"highlight_colors":palette})


if __name__ == "__main__":
    unittest.main()
