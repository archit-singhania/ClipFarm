import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from framefold import imports, media, music_assistant as assistant, providers


class MusicAssistantTests(unittest.TestCase):
    def test_single_youtube_only(self):
        for link in ("music.youtube.com/watch?v=abcdefghijk&list=PL123", "youtu.be/abcdefghijk",
                     "www.youtube.com/shorts/abcdefghijk"):
            self.assertEqual(assistant.canonical(link), "https://www.youtube.com/watch?v=abcdefghijk")
        for link in ("https://youtube.com.invalid/watch?v=abcdefghijk", "https://localhost",
                     "youtube.com/playlist?list=x", "http://youtu.be/abcdefghijk"):
            with self.assertRaises(ValueError):
                assistant.canonical(link)

    def test_import_and_mix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.enterContext(patch.object(assistant, "ROOT", root))
            self.enterContext(patch.object(imports, "RESERVE", 512*1024))
            video = root / "source.mp4"
            track = root / "song.wav"
            media.command([media.FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i",
                           "color=blue:size=160x240:duration=3", "-f", "lavfi", "-i",
                           "sine=frequency=410:duration=3", "-c:v", "libx264", "-c:a", "aac", str(video)])
            media.command([media.FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i",
                           "sine=frequency=880:duration=1", str(track)])
            h = Mock()
            result = root / "output.mp4"
            h.file.side_effect = lambda path, **kwargs: result.write_bytes(path.read_bytes())
            with patch.object(providers, "recording", return_value=(video,"sample")) as fetch:
                h.body.return_value = dict(url="youtu.be/abcdefghijk", mode="audio")
                with self.assertRaises(ValueError):
                    assistant.handle(h, "import")
                fetch.assert_not_called()
                for mode in ("audio","video"):
                    h.body.return_value.update(authorized=True, mode=mode)
                    assistant.handle(h, "import")
                    self.assertEqual(fetch.call_args.kwargs["audio_only"],mode=="audio")
                    self.assertAlmostEqual(media.probe_music(result),3000,delta=80)
                    if mode=="video":
                        self.assertEqual(media.probe(result)["width"],160)
            data = video.read_bytes()+track.read_bytes()
            h.headers = {"Content-Length":len(data),"X-Video-Bytes":video.stat().st_size,
                         "X-Offset":"0.2","X-Gain":"65"}
            for v in ("100","0"):
                h.headers["X-Original"]=v
                h.rfile=io.BytesIO(data)
                assistant.handle(h,"mix")
                self.assertEqual(media.probe(result)["duration_ms"],3000)
                tail=media.ffmpeg(result,"-vn","-ac","1","-f","s16le","-",seek=2.4)
                self.assertTrue(any(tail))
            with self.assertRaises(ValueError):
                assistant.render(video,result,track,offset=10)
            self.assertFalse(list(root.glob(".music-assistant-*")))
