"""Independent, read-only audit of final media, subtitles and the delivery ZIP.

Decode every frame and audio sample, rather than trusting renderer flags. The
report distinguishes automated checks from sampled visual inspection.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import html
import io
import json
import math
from pathlib import Path
import re
import subprocess
import time
import zipfile

from PIL import Image, ImageDraw, ImageStat

REPO = Path(__file__).resolve().parents[1]
PALETTE = ["#ffd65a", "#6eeaff", "#ff83d7"]


def command(args, timeout=180):
    result = subprocess.run([str(a) for a in args], capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-2500:])
    return result


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atoms(data):
    at = 0
    while at+8 <= len(data):
        size, kind = int.from_bytes(data[at:at+4], "big"), data[at+4:at+8]
        header = 8
        if size == 1:
            if at+16 > len(data):
                raise ValueError("Truncated MP4 atom")
            size, header = int.from_bytes(data[at+8:at+16], "big"), 16
        if size == 0:
            size = len(data)-at
        if size < header or at+size > len(data):
            raise ValueError("Invalid MP4 atom length")
        yield at, kind, data[at+header:at+size]
        at += size


def mp4_layout(path):
    top = []
    edits = []
    def nested(data, parents=()):
        for _, kind, payload in atoms(data):
            if kind == b"elst":
                count = int.from_bytes(payload[4:8], "big")
                if count:
                    edits.append(count)
            if kind in (b"trak", b"edts"):
                nested(payload, parents+(kind,))
    with path.open("rb") as stream:
        length = path.stat().st_size
        at = 0
        while at+8 <= length:
            stream.seek(at)
            header = stream.read(8)
            size, kind = int.from_bytes(header[:4], "big"), header[4:]
            width = 8
            if size == 1:
                size, width = int.from_bytes(stream.read(8), "big"), 16
            elif size == 0:
                size = length-at
            if size < width or at+size > length:
                raise ValueError("Invalid top-level MP4 atom")
            top.append((kind.decode(errors="replace"), at))
            if kind == b"moov":
                nested(stream.read(size-width))
            at += size
    positions = dict(top)
    return {"faststart": positions["moov"] < positions["mdat"], "edit_lists": edits}


def subtitle_cues(path):
    result = []
    pattern = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")
    def millis(value):
        match = pattern.fullmatch(value)
        if not match:
            raise ValueError("Malformed subtitle timestamp")
        h,m,s,ms = map(int, match.groups())
        return h*3600000+m*60000+s*1000+ms
    for block in re.split(r"\n\s*\n", path.read_text().strip()):
        lines = block.splitlines()
        at = next((i for i,line in enumerate(lines) if " --> " in line), None)
        if at is None:
            continue
        a,b = map(millis, lines[at].split(" --> "))
        text = " ".join(lines[at+1:]).strip()
        if not 0 <= a < b <= 60000 or not text:
            raise ValueError("Subtitle cue outside its edit or empty")
        if result and a < result[-1]["end"]:
            raise ValueError("Overlapping subtitle cues")
        result.append({"start": a, "end": b, "text": text})
    if not result:
        raise ValueError("No subtitle cues")
    return result


def audio_measurements(log):
    overall = log.rsplit("Overall", 1)[-1]
    def number(name):
        match = re.search(re.escape(name)+r":\s*([-+\d.einfan]+)", overall)
        if not match:
            raise ValueError("Missing decoded-audio statistic "+name)
        return float(match.group(1))
    return {"peak_dbfs": number("Peak level dB"), "rms_dbfs": number("RMS level dB"),
            "samples": int(number("Number of samples")), "nan_samples": int(number("Number of NaNs")),
            "infinite_samples": int(number("Number of Infs"))}


def verify_caption_sources(manifest, batch):
    """Compare final text against independent published tracks or authored voice text."""
    source_directory = batch/"license-evidence/subtitle-sources"
    source_names = {"sintel": "eRsGyueVLvQ.en.vtt", "cosmos-laundromat": "Y-rmzh0PI3c.en.vtt",
                    "agent-327": "mN0zPOpADL4.en.vtt", "elephants-dream": "elephants-creator.srt",
                    "morevna-english": "morevna-creator.srt"}
    source_words = {}
    for slug,name in source_names.items():
        words = []
        for block in re.split(r"\n\s*\n", (source_directory/name).read_text().strip()):
            lines = block.splitlines()
            at = next((i for i,line in enumerate(lines) if " --> " in line), None)
            if at is None:
                continue
            def millis(text):
                h,m,s,ms = map(int,re.split(r"[:,.]",text))
                return h*3600000+m*60000+s*1000+ms
            a,b = map(millis,lines[at].split(" --> "))
            text = html.unescape(re.sub(r"<[^>]+>",""," ".join(lines[at+1:]))).strip().replace("â\u0080Ś","…")
            if slug == "morevna-english" and (a < 25000 or 72000 <= a < 80000 or text.startswith(("Caption on","Subtitles by"))):
                continue
            tokens = text.split()
            words.extend({"text":word,"start":round(a+i*(b-a)/len(tokens)),"end":round(a+(i+1)*(b-a)/len(tokens))}
                         for i,word in enumerate(tokens))
        source_words[slug] = words
    scripts = {str(i):line.split("\t")[3] for i,line in enumerate((REPO/"scripts/cartoon_editorial.tsv").read_text().splitlines(),1)}
    result = {"character_text_matches_published_source": [], "narration_text_matches_authored_script": [],
              "speech_free_windows_match_reference": [], "errors": []}
    for number,record in sorted(manifest["clips"].items(),key=lambda pair:int(pair[0])):
        transcript = json.loads(Path(record["path"]).with_suffix(".transcript.json").read_text())
        actual = " ".join(c["text"] for c in transcript["cues"])
        start,end = round(record["start"]*1000),round((record["start"]+60)*1000)
        expected = " ".join(w["text"] for w in source_words.get(record["film"],[]) if w["start"] < end and w["end"] > start)
        if transcript["dialogue"]:
            if actual != expected:
                result["errors"].append({"number":int(number),"kind":"source_dialogue_text","actual":actual,"expected":expected})
            else:
                result["character_text_matches_published_source"].append(int(number))
        else:
            if actual != scripts[number]:
                result["errors"].append({"number":int(number),"kind":"authored_narration_text"})
            else:
                result["narration_text_matches_authored_script"].append(int(number))
            if expected:
                result["errors"].append({"number":int(number),"kind":"narrated_window_has_published_dialogue","expected":expected})
            else:
                result["speech_free_windows_match_reference"].append(int(number))
    return result


def inspect(number, record, directory):
    started = time.monotonic()
    path = Path(record["path"])
    digest = sha(path)
    assert digest == record["artifact"]["sha256"], "Manifest hash mismatch"
    raw = json.loads(command(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]).stdout)
    video, = [s for s in raw["streams"] if s["codec_type"] == "video"]
    audio, = [s for s in raw["streams"] if s["codec_type"] == "audio"]
    duration = float(raw["format"]["duration"])
    assert (video["width"], video["height"], video["codec_name"], video["pix_fmt"]) == (1080,1920,"h264","yuv420p")
    assert abs(duration-60) <= .1, "Unexpected duration"
    numerator, denominator = map(int, video["avg_frame_rate"].split("/"))
    fps = numerator/denominator
    assert 23 <= fps <= 60
    assert audio["codec_name"] == "aac" and int(audio["sample_rate"]) <= 48000 and audio["channels"] in (1,2)
    assert int(audio["bit_rate"]) <= 128000, "Instagram AAC bitrate preflight"
    layout = mp4_layout(path)
    assert layout["faststart"] and not layout["edit_lists"], "MP4 layout preflight"
    transcript = json.loads(path.with_suffix(".transcript.json").read_text())
    cues = subtitle_cues(path.with_suffix(".srt"))
    assert cues == subtitle_cues(path.with_suffix(".vtt")) == transcript["cues"], "Subtitle sidecar mismatch"
    assert transcript["caption_style"]["highlight_colors"] == PALETTE == record["artifact"]["caption_palette"]
    assert bool(transcript["dialogue"]) != bool(transcript["narration"])
    expected_origin = "character_dialogue" if transcript["dialogue"] else "ai_narration"
    assert all(s["origin"] == expected_origin for s in transcript["segments"]), "Provenance mismatch"
    description = path.with_suffix(".txt").read_text()
    assert description == record["description"]
    assert record["music"]["title"] in description and record["music"]["license_url"] in description
    assert "Source:" in description and "Credit:" in description and "License:" in description
    decoded = command(["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", "-xerror", "-threads", "2",
        "-filter_threads", "2", "-i", path,
        "-map", "0:v:0", "-map", "0:a:0", "-af", "astats=metadata=0:reset=0", "-f", "null", "/dev/null",
        "-map", "0:v:0", "-vf", "fps=1/10,scale=108:192,format=rgb24", "-an", "-threads", "1", "-f", "rawvideo", "-"], 300)
    measurements = audio_measurements(decoded.stderr.decode(errors="replace"))
    assert math.isfinite(measurements["peak_dbfs"]) and measurements["peak_dbfs"] <= -.25, "Decoded audio peaks clip"
    assert measurements["rms_dbfs"] > -50 and measurements["nan_samples"] == measurements["infinite_samples"] == 0
    edges = []
    sample_size = 108*192*3
    for offset in range(0, len(decoded.stdout)-sample_size+1, sample_size):
        im = Image.frombytes("RGB", (108,192), decoded.stdout[offset:offset+sample_size])
        if sum(ImageStat.Stat(im).mean) < 12:
            continue
        edges.append({"top": sum(ImageStat.Stat(im.crop((0,0,108,3))).mean)/3,
                      "bottom": sum(ImageStat.Stat(im.crop((0,189,108,192))).mean)/3})
    assert edges and not all(e["top"] < 1.5 and e["bottom"] < 1.5 for e in edges), "Persistent black-edge samples"
    first = cues[0]
    sample_time = (first["start"]+min(first["end"], first["start"]+500))/2000
    frame = command(["ffmpeg", "-v", "error", "-ss", str(sample_time), "-i", path,
                     "-frames:v", "1", "-vf", "scale=270:480", "-f", "image2pipe", "-vcodec", "mjpeg", "-"], 45).stdout
    Image.open(io.BytesIO(frame)).save(directory/f"frame-{number:03d}.jpg", quality=90)
    return {"number": number, "file": path.name, "sha256": digest, "bytes": path.stat().st_size,
            "duration_seconds": duration, "width": video["width"], "height": video["height"], "fps": fps,
            "codec": video["codec_name"], "audio_codec": audio["codec_name"], "audio_bitrate": int(audio["bit_rate"]),
            "audio_sample_rate": int(audio["sample_rate"]), "audio_channels": audio["channels"],
            "mp4": layout, "full_decode_passed": True, "decoded_audio": measurements,
            "subtitle_cues": len(cues), "subtitle_origin": expected_origin, "sidecars_match": True,
            "highlight_palette": PALETTE, "caption_position": transcript["caption_style"]["position"],
            "external_attribution_present": True, "music": record["music"]["title"],
            "sampled_edge_luma": edges, "sampled_black_edges_passed": True,
            "visual_sample_seconds": sample_time, "seconds_to_audit": round(time.monotonic()-started,2)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--output", type=Path, default=REPO/"docs/verification-media-2026-12-03.json")
    args = parser.parse_args()
    batch = REPO/"data/exports/cartoon-100"
    archive_path = batch.parent/"ClipFarm-100-HD-Animation-Shorts.zip"
    manifest = json.loads((batch/"batch-state.json").read_text())
    assert manifest["final_edition"]["complete"] is True
    records = sorted(manifest["clips"].items(), key=lambda row: int(row[0]))
    assert len(records) == 100 and len({r["path"] for _,r in records}) == 100
    visual = args.output.parent/"verification-assets/2026-12-03"
    visual.mkdir(parents=True, exist_ok=True)
    report = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "edition": manifest["final_edition"]["version"],
              "method": "Independent actual-file ffprobe, full ffmpeg -xerror video/audio decode with decoded astats, subtitle parsers, MP4 atom layout, SHA-256 and ZIP CRC.",
              "limitations": ["Automated full decoding is not human review of every spoken word or every scene.",
                  "Black-edge checks sample six decoded frames per clip; the 100 caption-time visual samples support a footer inspection.",
                  "This audit verifies media deliverables; live social publication and account authorization require separate connected-account tests.",
                  "Embedded music is the licensed 21-track selection, not a complete set of commercial trending recordings from 2020 through 2026."],
              "clips": [], "errors": []}
    def save():
        temp = args.output.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2))
        temp.replace(args.output)
    with ThreadPoolExecutor(max_workers=min(3,max(1,args.workers))) as pool:
        tasks = {pool.submit(inspect,int(k),r,visual): int(k) for k,r in records}
        for task in as_completed(tasks):
            try:
                item = task.result();report["clips"].append(item)
                print(f"VERIFIED {item['number']:03d}/100", flush=True)
            except Exception as exc:
                report["errors"].append({"number": tasks[task], "error": str(exc)})
                print(f"FAILED {tasks[task]}: {exc}", flush=True)
            save()
    report["clips"].sort(key=lambda c:c["number"])
    with zipfile.ZipFile(archive_path) as archive:
        assert archive.testzip() is None, "ZIP CRC failure"
        movies = [name for name in archive.namelist() if name.endswith(".mp4")]
        assert len(movies) == 100 and len(set(movies)) == 100
        for _,record in records:
            path = Path(record["path"])
            for suffix in (".mp4", ".srt", ".vtt", ".transcript.json", ".jpg", ".txt"):
                local = path.with_suffix(suffix)
                member = "ClipFarm-100-HD-Animation-Shorts/"+local.name
                with archive.open(member) as stream:
                    assert hashlib.file_digest(stream,"sha256").hexdigest() == sha(local), "ZIP differs from final file: "+member
    report["archive"] = {"path": str(archive_path), "bytes": archive_path.stat().st_size,
                          "sha256": sha(archive_path), "video_entries": 100, "crc_passed": True,
                          "all_600_media_sidecar_hashes_match": True}
    for start in range(1,101,25):
        sheet = Image.new("RGB",(1350,2500),(18,19,24));draw = ImageDraw.Draw(sheet)
        for index,number in enumerate(range(start,start+25)):
            path = visual/f"frame-{number:03d}.jpg"
            if path.exists():
                sheet.paste(Image.open(path),((index%5)*270,(index//5)*500))
                draw.text(((index%5)*270+10,(index//5)*500+481),f"Clip {number:03d}",fill="white")
        sheet.save(visual/f"media-sheet-{(start-1)//25+1}.jpg",quality=85)
    report["summary"] = {"count": len(report["clips"]), "distinct_sha256": len({c["sha256"] for c in report["clips"]}),
        "character_dialogue_clips": sum(c["subtitle_origin"]=="character_dialogue" for c in report["clips"]),
        "ai_narration_clips": sum(c["subtitle_origin"]=="ai_narration" for c in report["clips"]),
        "music_tracks": len({c["music"] for c in report["clips"]}), "passed": len(report["clips"])==100 and not report["errors"]}
    report["source_caption_crosscheck"] = verify_caption_sources(manifest,batch)
    if report["source_caption_crosscheck"]["errors"]:
        report["summary"]["passed"] = False
    save()
    print(json.dumps(report["summary"]), flush=True)
    return not report["summary"]["passed"]


if __name__ == "__main__":
    raise SystemExit(main())
