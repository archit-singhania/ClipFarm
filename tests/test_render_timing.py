"""Media-level checks for nonzero source seeks, burned cue alignment and quiet footage."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from framefold import media


class RenderTiming(unittest.TestCase):
    def test_auto_frame_preserves_multiple_shots_and_timing(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "shots.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=30:d=3",
                            "-vf", "drawbox=color=white:t=fill:enable='gte(t,1.5)'", "-c:v", "libx264",
                            str(source)], check=True)
            settings = {"framing":"auto","ratio":"9:16","quality":"HD","captions":False}
            clip = {"start_ms":100, "end_ms":2800, "id":"shots-export", "options":json.dumps(settings)}
            artifact = media.render(source, media.probe(source), clip, directory, [])
            self.assertAlmostEqual(artifact["duration_ms"], 2700, delta=40)
            self.assertEqual(artifact["framing_applied"], "fit")
            self.assertEqual((artifact["width"],artifact["height"]), (1080,1920))
            for position, threshold in ((.5, False),(2.1, True)):
                pixels = media.ffmpeg(directory/"shots-export.mp4", "-an", "-frames:v", "1",
                                      "-vf", "scale=54:96,format=gray", "-f", "rawvideo", "-", seek=position)
                self.assertEqual(pixels[len(pixels)//2+27] > 125, threshold)

    def test_styled_caption_and_portrait_split(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "left-right.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            "color=red:s=320x180:r=15:d=3,drawbox=x=160:y=0:w=160:h=180:c=blue:t=fill",
                            "-c:v", "libx264", str(source)], check=True)
            options = {"quality":"HD", "ratio":"9:16", "framing":"split", "split":"equal", "captions":True,
                       "caption_style":{"position":"top", "color":"#00ff00", "emphasis":"word"}}
            cues = [{"start":500,"end":2000,"text":"Word highlight",
                     "words":[{"start":500,"end":1500,"text":"Word"}]}]
            clip = {"start_ms":0, "end_ms":3000, "id":"styled", "options":json.dumps(options)}
            artifact = media.render(source, media.probe(source), clip, directory, cues)
            self.assertEqual(artifact["framing_applied"], "split")
            self.assertEqual((artifact["width"], artifact["height"]), (1080,1920))
            pixels = media.ffmpeg(directory/"styled.mp4", "-an", "-frames:v", "1",
                                  "-vf", "scale=270:480,format=rgb24", "-f", "rawvideo", "-", seek=1)
            def rgb(x,y):
                i = (270*y+x)*3
                return pixels[i:i+3]
            self.assertGreater(rgb(135,120)[0], 150)
            self.assertGreater(rgb(135,360)[2], 150)
            self.assertTrue(any(g>120 and g>r*1.3 and g>b*1.3
                                for x in range(270) for y in range(65,120) for r,g,b in [rgb(x,y)]))
            self.assertTrue(any(r>165 and 95<g<215 and b<110
                                for x in range(270) for y in range(65,120) for r,g,b in [rgb(x,y)]))
            self.assertIn("Word highlight", (directory/"styled.vtt").read_text())

    def test_late_trim_with_silent_source_soundtrack_and_timed_cue(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run = root / "run"
            run.mkdir()
            source = root / "quiet.mp4"
            track = "e" * 32
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:r=15:d=8",
                            "-c:v", "libx264", str(source)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=1300:d=1",
                            "-f", "wav", str(root / (track + ".music"))], check=True)
            clip = {"start_ms": 4000, "end_ms": 7000, "id": "late",
                    "options": json.dumps({"quality": "HD", "ratio": "9:16", "framing": "track",
                                           "captions": True, "music_id": track})}
            cues = [{"start": 1000, "end": 2000, "text": "Early cue"},
                    {"start": 5500, "end": 6500, "text": "Timed cue"}]
            artifact = media.render(source, media.probe(source), clip, run, cues)
            self.assertEqual(artifact["duration_ms"], 3000)
            self.assertEqual(artifact["caption_bounds_ms"], [1500, 2500])
            self.assertEqual(artifact["framing_applied"], "crop")
            self.assertTrue(artifact["soundtrack"] and artifact["audio"])
            self.assertIn("00:00:01,500 --> 00:00:02,500", (run / "late.srt").read_text())
            self.assertNotIn("Early", (run / "late.vtt").read_text())
            for seek, expected in ((.5, False), (1.8, True), (2.8, False)):
                pixels = media.ffmpeg(run / "late.mp4", "-an", "-frames:v", "1",
                                      "-vf", "scale=270:480,format=gray", "-f", "rawvideo", "-", seek=seek)
                self.assertEqual(any(pixel > 100 for pixel in pixels), expected, seek)
