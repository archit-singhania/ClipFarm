"""Rebuild the 100 clean vertical edits with dialogue or conditional AI narration.

Resumable and in-place: preserve original footage, source time ranges and IDs;
replace each file atomically only after strict decoding. Never reuse mixed audio
or burned captions from the superseded edition.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from framefold import captions, dialogue, media
from framefold.storage import ROOT, db, encode
import render_cartoon_batch as editorial
from remix_cartoon_music import audio_stats

OUT = editorial.OUT
CACHE = ROOT / "dialogue-cache"
VERSION = "cartoon-dialogue-narration-4"
LOCK = threading.Lock()
CREATOR_CAPTIONS = {"sintel": "eRsGyueVLvQ", "cosmos-laundromat": "Y-rmzh0PI3c", "agent-327": "mN0zPOpADL4"}
NONVERBAL = {"big-buck-bunny", "spring", "wing-it", "charge", "hero", "coffee-run", "caminandes-2", "caminandes-3"}
INVENTED_LANGUAGE = {"glass-half"}


def save(state):
    with LOCK:
        temp = OUT / "batch-state.final.tmp"
        temp.write_text(json.dumps(state, indent=2))
        temp.replace(OUT / "batch-state.json")


def source_dialogue(state, slug):
    if slug in NONVERBAL | INVENTED_LANGUAGE:
        return {"status": "invented_language" if slug in INVENTED_LANGUAGE else "nonverbal", "segments": []}
    if slug in ("elephants-dream", "morevna-english"):
        name = "elephants" if slug == "elephants-dream" else "morevna"
        title = "Elephants_Dream.ogv.en.srt" if name == "elephants" else "Morevna_Episode_3.0.2_(English).webm.en.srt"
        segments = dialogue.read_creator_vtt(CACHE / f"{name}-creator.srt", f"https://commons.wikimedia.org/wiki/TimedText:{title}")
        if name == "morevna":
            # These four cards are written titles, not character speech.
            segments = [s for s in segments if s["start"] >= 25000 and not (72000 <= s["start"] < 80000)
                        and not s["text"].startswith(("Caption on", "Subtitles by"))]
        return {"status": "speech", "engine": "published English source subtitles", "segments": segments}
    if slug in CREATOR_CAPTIONS:
        video = CREATOR_CAPTIONS[slug]
        return {"status": "speech", "engine": "creator-supplied English captions",
                "segments": dialogue.read_creator_vtt(CACHE / f"{video}.en.vtt", f"https://www.youtube.com/watch?v={video}")}
    windows = [r for r in state["clips"].values() if r["film"] == slug]
    return dialogue.recognize(editorial.source_file(slug), CACHE / (slug+".json"),
        ROOT / "models/ggml-small.bin", ROOT / "models/ggml-silero-v6.2.0.bin",
        start=max(0, min(r["start"] for r in windows)-2), end=max(r["start"]+60 for r in windows)+2)


def load_voice():
    """Bound ONNX threads so concurrent FFmpeg/ASR work stays responsive."""
    if hasattr(editorial.VOICE_LOCAL, "voice"):
        return
    import onnx
    import onnxruntime as ort
    from piper import PiperVoice
    from piper.config import PiperConfig
    from piper.patch_voice_with_alignment import add_alignment_output
    model_path = ROOT / "models/piper-ljspeech-high/en_US-ljspeech-high.onnx"
    model = onnx.load(str(model_path))
    add_alignment_output(model)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    session = ort.InferenceSession(model.SerializeToString(), sess_options=options, providers=["CPUExecutionProvider"])
    editorial.VOICE_LOCAL.voice = PiperVoice(session=session,
        config=PiperConfig.from_dict(json.loads(Path(str(model_path)+".json").read_text())))


def narration_segments(cues, overlays):
    # Exact generated text plus native Piper phoneme alignment, not ASR guesses.
    result = []
    for a,b,text in cues:
        words = [{"start": lo, "end": hi, "text": emphasis[0]}
                 for lo,hi,_,*emphasis in overlays if emphasis and lo >= a and hi <= b]
        result.append({"start": a, "end": b, "text": text, "words": words,
                       "origin": "ai_narration", "timing": "Piper native phoneme alignment"})
    return result


def render(number, state, transcript, scripts, tracks):
    record = state["clips"][str(number)]
    path = Path(record["path"])
    if record.get("artifact", {}).get("version") == VERSION and record["artifact"].get("publishing_safe_master"):
        digest = hashlib.file_digest(path.open("rb"), "sha256").hexdigest()
        if digest == record["artifact"]["sha256"]:
            return
    editorial.check_space()
    started = time.monotonic()
    work = OUT / f".final-{number:03d}"
    work.mkdir(exist_ok=True)
    staging = work / "render.mp4"
    film = state["films"][record["film"]]
    speech = dialogue.clip_segments(transcript["segments"], round(record["start"]*1000))
    narration = not speech
    try:
        voice = None
        alignment = None
        if narration:
            load_voice()
            voice,cues,overlays,alignment = editorial.narrate(scripts[number], work)
            segments = narration_segments(cues, overlays)
        else:
            segments = speech
            cues,overlays = dialogue.caption_events(segments)
        style = captions.caption_style({"preset": "bold", "size": 6.1, "outline": 4,
            "shadow": 2, "position": record["caption_position"], "emphasis": "word",
            "highlight_colors": ["#ffd65a", "#6eeaff", "#ff83d7"]})
        overlay_args = captions.overlay_inputs(overlays, work, 1080, 1920, 60, style)
        w,h,x,y = film["active_crop"]
        cw = 2*int(min(w,h*9/16)/2)
        crop = f"crop={w}:{h}:{x}:{y},crop={cw}:{h}:(iw-ow)/2:0,scale=1080:1920:flags=lanczos,fps=30,setsar=1,format=yuv420p"
        ycaption = 350 if style["position"] == "top" else 1420
        track = tracks[record["music"]["title"]]
        graph = [f"[0:v]{crop}[base]", f"[base][1:v]overlay=x=0:y={ycaption}-h/2:eof_action=pass[out]"]
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-threads", "2",
            "-ss", str(record["start"]), "-i", editorial.source_file(record["film"]), *overlay_args,
            "-stream_loop", "-1", "-ss", str(record["music"]["offset_seconds"]), "-i", track["path"]]
        ranges = [(max(0,a/1000-.12), min(60,b/1000+.25)) for a,b,_ in cues]
        if voice:
            command += ["-i", voice]
            speaking = "+".join(f"between(t,{a:.3f},{b:.3f})" for a,b in ranges) or "0"
            graph += [f"[0:a]loudnorm=I=-19:TP=-2:LRA=9,aresample=48000,aformat=channel_layouts=stereo,volume='0.85-0.69*min(1,{speaking})':eval=frame[original]",
                "[3:a]loudnorm=I=-17:TP=-2:LRA=7,aresample=48000,aformat=channel_layouts=stereo[voice]",
                "[original][voice]amix=inputs=2:normalize=0[foreground]"]
        else:
            graph += ["[0:a]loudnorm=I=-17:TP=-2:LRA=9,aresample=48000,aformat=channel_layouts=stereo[foreground]"]
        graph += ["[foreground]asplit=2[main][key]",
            "[2:a]atrim=0:60,asetpts=PTS-STARTPTS,loudnorm=I=-23:TP=-3:LRA=7,aresample=48000,aformat=channel_layouts=stereo,volume=0.5,afade=t=in:st=0:d=0.4,afade=t=out:st=58.6:d=1.4[music]",
            "[music][key]sidechaincompress=threshold=0.045:ratio=6:attack=15:release=400[ducked]",
            "[main][ducked]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000,alimiter=limit=0.67:level=false:latency=true[audio]"]
        command += ["-filter_complex_threads", "2", "-filter_complex", ";".join(graph),
            "-map", "[out]", "-map", "[audio]", "-t", "60", "-c:v", "h264_videotoolbox",
            "-b:v", "3000k", "-maxrate", "4500k", "-bufsize", "6000k", "-pix_fmt", "yuv420p",
            "-bsf:v", "filter_units=remove_types=6", "-c:a", "aac_at", "-b:a", "96k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", "-use_editlist", "0", "-metadata", f"title={record['title']}", staging]
        editorial.run(command, 900)
        info = media.probe(staging)
        if (info["width"], info["height"], info["codec"]) != (1080,1920,"h264") or abs(info["duration_ms"]-60000)>100 or not info["audio"]:
            raise RuntimeError("Invalid HD master")
        editorial.run(["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", staging,
                       "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"], 300)
        stats = audio_stats(staging, ranges)
        if stats["silent_one_second_blocks"] or stats["peak_dbfs"] > -.25:
            raise RuntimeError(f"Invalid audio levels: {stats}")
        digest = hashlib.file_digest(staging.open("rb"), "sha256").hexdigest()
        trackdata = {key: record["music"][key] for key in record["music"]}
        trackdata["changes"] = "Excerpt/loop, fades, normalization, ducking beneath source dialogue or AI narration."
        artifact = info | {"version": VERSION, "sha256": digest, "bytes": staging.stat().st_size,
            "captions": len(cues), "caption_bounds_ms": [cues[0][0], cues[-1][1]], "caption_palette": style["highlight_colors"],
            "verified": True, "poster": True, "full_decode_verified": True, "audio_full_decode_verified": True,
            "strict_decode_verified": True, "footer_removed": True, "framing_applied": "crop", "upscale": True,
            "publishing_safe_master": True,
            "soundtrack": True, "music_mix_version": "music-mix-2", "music": trackdata, "audio_after": stats,
            "original_narration": narration, "character_dialogue": bool(speech), "narration_alignment": alignment,
            "narration_voice": "Piper LJ Speech high (MIT / public-domain corpus)" if narration else None,
            "dialogue_engine": transcript.get("engine"), "subtitle_provenance": "ai_narration" if narration else "character_dialogue"}
        license = film["licensing"]
        mode = "Original English AI film commentary" if narration else "Original character dialogue with English subtitles"
        description = (f"{record['title']}\n\n{mode} — {editorial.TITLES[record['film']]}.\n"
            f"Source: {license['source_url']}\nCredit: {license['credit']}\nLicense: {license['license']} — {license['license_url']}\n"
            "Changes: 60-second excerpt, vertical crop, English subtitles, audio mix"+(" and AI narration.\n" if narration else ".\n")
            +("This adapted video is released under CC BY-SA 4.0.\n" if record["film"]=="morevna-english" else "")
            +f"\nMusic: {trackdata['title']} — Kevin MacLeod (incompetech.com)\nLicense: {trackdata['license']} — {trackdata['license_url']}\n"
            f"Music source: {trackdata['source_url']}\nMusic changes: {trackdata['changes']}\n\n#Animation #AnimatedShorts #Cartoon #Shorts #Reels\n")
        # Commit picture + sidecars, then refresh app hardlinks and the manifest.
        staging.replace(path)
        dialogue.write_subtitles(path, cues)
        path.with_suffix(".transcript.json").write_text(json.dumps({"version": VERSION, "segments": segments,
            "cues": [{"start": a,"end": b,"text": text} for a,b,text in cues], "caption_style": style,
            "narration": narration, "dialogue": bool(speech), "source_classification": transcript["status"]}, indent=2))
        path.with_suffix(".txt").write_text(description)
        editorial.run(["ffmpeg", "-v", "error", "-y", "-ss", "5", "-i", path, "-frames:v", "1", "-vf", "scale=270:480", path.with_suffix(".jpg")])
        for suffix in (".mp4", ".srt", ".vtt", ".jpg"):
            target = ROOT / film["job_id"] / (record["clip_id"]+suffix)
            target.unlink(missing_ok=True)
            os.link(path.with_suffix(suffix), target)
        with db() as connection:
            connection.execute("UPDATE clips SET artifact=?,options=?,reason=? WHERE id=?",
                (encode(artifact), encode(film["settings"] | {"caption_style": style}), record["title"]+" — "+mode, record["clip_id"]))
        state["clips"][str(number)] = record | {"artifact": artifact, "description": description, "music": trackdata,
            "seconds": round(time.monotonic()-started,1), "state": "ready"}
        save(state)
        print(f"FINAL {number:03d}/100 | {'AI narration' if narration else 'character dialogue'} | {len(cues)} cues | {time.monotonic()-started:.1f}s", flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", type=int, nargs="+")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    state = json.loads((OUT / "batch-state.json").read_text())
    state["final_edition"] = {"version": VERSION, "complete": False}
    save(state)
    scripts = {i: line.split("\t")[3] for i,line in enumerate((REPO / "scripts/cartoon_editorial.tsv").read_text().splitlines(),1)}
    tracks = {track["title"]: track for track in json.loads((ROOT / "music-library/selected-tracks.json").read_text())}
    selected = args.only or list(range(1,101))
    slugs = {state["clips"][str(n)]["film"] for n in selected}
    transcripts = {slug: source_dialogue(state,slug) for slug in sorted(slugs)}
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(render,n,state,transcripts[state['clips'][str(n)]['film']],scripts,tracks): n for n in selected}
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as exc:
                failures.append({"number": futures[future], "error": str(exc)})
                print(f"FAILED {futures[future]}: {exc}", flush=True)
    completed = [r for r in state["clips"].values() if r.get("artifact",{}).get("version")==VERSION]
    state["final_edition"] = {"version": VERSION, "complete": len(completed)==100 and not failures,
        "finished": len(completed), "narrated": sum(r["artifact"]["original_narration"] for r in completed),
        "dialogue": sum(r["artifact"]["character_dialogue"] for r in completed), "errors": failures}
    save(state)
    print(json.dumps(state["final_edition"]), flush=True)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
