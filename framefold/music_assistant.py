"""Transient downloads and soundtrack exports. Nothing is written to the run library."""
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qs

from . import imports, media
from .public_network import https_url
from .storage import ROOT


def canonical(link):
    if not isinstance(link, str):
        raise ValueError("Enter a YouTube link.")
    link = link.strip()
    url = https_url(link if "://" in link else "https://" + link)
    key = ""
    if url.hostname == "youtu.be":
        key = url.path[1:]
    elif url.hostname in {"youtube.com", "www.youtube.com", "music.youtube.com", "m.youtube.com"}:
        if url.path == "/watch":
            key = parse_qs(url.query).get("v", [""])[0]
        elif url.path.startswith(("/shorts/", "/live/", "/embed/")):
            key = url.path.split("/")[2]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", key):
        raise ValueError("Paste a link to one public YouTube video or song.")
    return "https://www.youtube.com/watch?v=" + key


def render(source, dest, track=None, offset=0, gain=24, original=100):
    video = media.probe(source)
    duration = video["duration_ms"] / 1000
    imports.require_space(dest.parent, source.stat().st_size + int(duration * 32000))
    args = []
    audio = "0:a:0?"
    if track:
        if not 0 <= offset < media.probe_music(track) / 1000:
            raise ValueError("Choose a start time within the soundtrack.")
        if not 1 <= gain <= 100 or not 0 <= original <= 100:
            raise ValueError("Check the volume controls.")
        graph = media.mix_filters(1, duration, video["audio"] and original > 0,
                                  gain=gain/100, original=original/100)
        args = ["-stream_loop", "-1", "-ss", str(offset), *media.INPUT,
                "-format_whitelist", media.MUSIC_FORMATS, "-i", str(track),
                "-filter_complex", ";".join(graph)]
        audio = "[mix]"
    codec = ["-c:v", "copy"] if video["codec"] == "h264" else [
        "-c:v", "libx264", "-preset", "veryfast", "-threads", "3", "-pix_fmt", "yuv420p",
        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    media.ffmpeg(source, *args, "-map", f"0:{video['video_index']}", "-map", audio,
                 *codec, "-c:a", "aac", "-b:a", "192k", "-t", str(duration),
                 *media.METADATA_SCRUB, "-movflags", "+faststart", str(dest), timeout=1800)
    actual = media.probe(dest)
    if abs(actual["duration_ms"] - video["duration_ms"]) > 300 or (track and not actual["audio"]):
        raise ValueError("The export did not pass the duration or audio check.")


def handle(handler, action):
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".music-assistant-") as folder:
        work = Path(folder)
        dest = work / "soundtrack.mp4"
        if action == "import":
            data = handler.body()
            url = canonical(data.get("url"))
            if data.get("authorized") is not True or data.get("mode") not in ("audio", "video"):
                raise ValueError("Confirm permission and choose audio or video.")
            from .providers import recording
            audio = data["mode"] == "audio"
            source, _ = recording(url, work, audio_only=audio)
            dest = work / (url[-11:] + (".m4a" if audio else ".mp4"))
            if audio:
                duration = media.probe_music(source)
                imports.require_space(work, duration * 28)
                media.ffmpeg(source, "-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", "192k",
                             *media.METADATA_SCRUB, str(dest), timeout=900)
                media.probe_music(dest)
            else:
                render(source, dest)
        else:
            h = handler.headers
            size = int(h.get("Content-Length", 0))
            split = int(h.get("X-Video-Bytes", 0))
            if not 0 < split < size:
                raise ValueError("Select a video and soundtrack.")
            source, track = work / "video", work / "music"
            imports.stream_file(handler.rfile, split, source)
            imports.stream_file(handler.rfile, size-split, track)
            render(source, dest, track, float(h.get("X-Offset", 0)),
                   int(h.get("X-Gain", 24)), int(h.get("X-Original", 100)))
        handler.file(dest, attachment=True)
