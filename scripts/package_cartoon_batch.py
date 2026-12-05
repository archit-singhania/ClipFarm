"""Verify the completed local batch and make a portable viewing/download bundle."""
import concurrent.futures
import argparse
import hashlib
import html
import io
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from PIL import Image, ImageDraw, ImageStat

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from framefold.media import probe
from render_cartoon_batch import OUT, SOURCES, TITLES

FINAL_VERSION='cartoon-dialogue-narration-4'
LEGACY_VERSION='cartoon-editorial-3-piper'
PALETTE=['#ffd65a','#6eeaff','#ff83d7']

def caption_sidecar_hashes(path):
    return {suffix:hashlib.sha256(path.with_suffix(suffix).read_bytes()).hexdigest()
            for suffix in ('.srt','.vtt','.transcript.json') if path.with_suffix(suffix).is_file()}

def verify_caption_text(record):
    """Match exported cues to the final transcript, including exact millisecond times."""
    path=Path(record['path']);version=record['artifact'].get('version')
    blocks=re.split(r'\n\s*\n',path.with_suffix('.srt').read_text().strip())
    def millis(text):
        h,m,s,ms=map(int,re.split('[:,]',text))
        return h*3600000+m*60000+s*1000+ms
    cues=[];previous=-1
    for block in blocks:
        lines=block.splitlines()
        if len(lines)<3:raise RuntimeError('Malformed subtitle cue: '+path.name)
        a,b=map(millis,lines[1].split(' --> '))
        text=' '.join(lines[2:]).strip()
        if not text or not 0<=a<b<=60000 or a<previous:
            raise RuntimeError('Caption timing invalid: '+path.name)
        previous=b
        cues.append({'start':a,'end':b,'text':text})
    if not cues:raise RuntimeError('Missing subtitles: '+path.name)
    if version==FINAL_VERSION:
        transcript=json.loads(path.with_suffix('.transcript.json').read_text())
        expected=transcript.get('cues',[])
        if transcript.get('version')!=FINAL_VERSION or cues!=expected:
            raise RuntimeError('Caption text/timing does not match final transcript: '+path.name)
        expected_vtt='WEBVTT\n\n'+'\n\n'.join(
            f"{block.splitlines()[1].replace(',','.')}\n{' '.join(block.splitlines()[2:])}" for block in blocks)+'\n'
        if path.with_suffix('.vtt').read_text()!=expected_vtt:
            raise RuntimeError('WebVTT cues do not match the final subtitles: '+path.name)
        if not transcript.get('dialogue') and not transcript.get('narration'):
            raise RuntimeError('Missing dialogue or AI narration classification: '+path.name)
        palette=[c.lower() for c in transcript.get('caption_style',{}).get('highlight_colors',[])]
        if palette!=PALETTE or [c.lower() for c in record['artifact'].get('caption_palette',[])]!=PALETTE:
            raise RuntimeError('Missing multicolor word highlights: '+path.name)
        if bool(transcript.get('dialogue'))!=bool(record['artifact'].get('character_dialogue')) or bool(transcript.get('narration'))!=bool(record['artifact'].get('original_narration')):
            raise RuntimeError('Subtitle provenance does not match media manifest: '+path.name)
        return transcript
    reference=(REPO/'scripts/cartoon_editorial.tsv').read_text().splitlines()[record['number']-1].split('\t')[3]
    if re.sub(r'\s+',' ',' '.join(c['text'] for c in cues)).strip()!=reference.strip():
        raise RuntimeError('Caption text mismatch: '+path.name)
    return {'cues':cues,'narration':True,'dialogue':False,'version':version}

def inspect(record,cached_video=None):
    path=Path(record['path'])
    version=record['artifact'].get('version')
    if version not in (FINAL_VERSION,LEGACY_VERSION):
        raise RuntimeError('Outdated clip edition must be replaced: '+path.name)
    transcript=verify_caption_text(record)
    if version==FINAL_VERSION:
        if not record['artifact'].get('footer_removed') or record['artifact'].get('music_mix_version')!='music-mix-2' or not record['artifact'].get('publishing_safe_master'):
            raise RuntimeError('Incomplete final visual/audio edition: '+path.name)
    try:info=probe(path)
    except ValueError as exc:raise RuntimeError(f'{path.name}: {exc}') from exc
    if (info['width'],info['height'],info['codec']) != (1080,1920,'h264') or abs(info['duration_ms']-60000)>100 or not info['audio']:
        raise RuntimeError('Invalid media preset: '+path.name)
    digest=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
    if digest!=record['artifact']['sha256']:raise RuntimeError('Hash mismatch: '+path.name)
    if not record['artifact']['full_decode_verified']:raise RuntimeError('Missing full decode: '+path.name)
    audio=record['artifact'].get('audio_after')
    if record.get('music') and (not audio or audio['silent_one_second_blocks'] or audio['peak_dbfs']>-.25):
        raise RuntimeError('Music/audio verification failed: '+path.name)
    if (record['artifact'].get('video_stream_copy_verified') and cached_video
            and cached_video.get('black_bar_check')=='passed'):
        return cached_video|{'sha256':digest,'bytes':path.stat().st_size,
            'music':record.get('music'),'audio':audio,'video_stream_copy_verified':True,
            'edition':version,'caption_sidecars_sha256':caption_sidecar_hashes(path),
            'caption_text_verified':True,'caption_timing_verified':True}
    # Masters are fully decoded before commit; use keyframes for border samples.
    raw=subprocess.check_output(['ffmpeg','-v','error','-xerror','-nostdin','-skip_frame','nokey','-ss','4','-i',str(path),'-t','52',
        '-vf','fps=1/10,scale=108:192,format=rgb24','-an','-f','rawvideo','-'],timeout=90)
    size=108*192*3
    edges=[]
    for at in range(0,len(raw)-size+1,size):
        im=Image.frombytes('RGB',(108,192),raw[at:at+size])
        if sum(ImageStat.Stat(im).mean)<12:continue # A narrative fade is not padding.
        edges.append([round(sum(ImageStat.Stat(im.crop((0,0,108,3))).mean)/3,2),
                      round(sum(ImageStat.Stat(im.crop((0,189,108,192))).mean)/3,2)])
    if not edges or all(a<1.5 and b<1.5 for a,b in edges):
        raise RuntimeError('Persistent black top/bottom edges need review: '+path.name)
    return {'file':path.name,'duration_ms':info['duration_ms'],'width':1080,'height':1920,
        'codec':'h264','audio':True,'bytes':path.stat().st_size,'sha256':digest,
        'full_decode_verified':True,'sampled_edge_luma':edges,'black_bar_check':'passed',
        'edge_sample_method':'keyframes at approximately ten-second intervals',
        'caption_text_verified':True,'caption_timing_verified':True,'music':record.get('music'),'audio':audio,
        'edition':version,'caption_sidecars_sha256':caption_sidecar_hashes(path),
        'character_dialogue':bool(transcript.get('dialogue')),'ai_narration':bool(transcript.get('narration')),
        'caption_palette':record['artifact'].get('caption_palette'),
        'subtitle_provenance':record['artifact'].get('subtitle_provenance','ai_narration'),
        'footer_removed':record['artifact'].get('footer_removed',False),
        'audio_stream_copy_verified':record['artifact'].get('audio_stream_copy_verified',False)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--check-ready',action='store_true')
    parser.add_argument('--skip-zip',action='store_true',help='Verify and refresh the folder/gallery without creating an archive.')
    args=parser.parse_args()
    state=json.loads((OUT/'batch-state.json').read_text())
    ready=[v|{'number':int(k)} for k,v in state['clips'].items() if v['state']=='ready']
    ready.sort(key=lambda v:v['number'])
    if len(ready)!=100 and not args.check_ready:raise RuntimeError(f'Expected 100 finished clips, found {len(ready)}')
    final_mode=state.get('final_edition',{}).get('version')==FINAL_VERSION or any(r['artifact'].get('version')==FINAL_VERSION for r in ready)
    final_count=sum(r['artifact'].get('version')==FINAL_VERSION for r in ready)
    if final_mode and final_count!=100 and not args.check_ready:
        raise RuntimeError(f'Expected 100 updated final clips, found {final_count}; the previous edition will not be repackaged as final.')
    music_count=sum(r.get('artifact',{}).get('music_mix_version')==('music-mix-2' if final_mode else 'music-mix-1') for r in ready)
    if state.get('music_mix') and not args.check_ready and music_count!=100:
        raise RuntimeError(f'Expected music on all 100 clips, found {music_count}')
    footer_count=sum(r.get('artifact',{}).get('footer_removed',False) for r in ready)
    if state.get('footer_edit') and not args.check_ready and footer_count!=100:
        raise RuntimeError(f'Expected footer removed from all 100 clips, found {footer_count}')
    cache_file=OUT/('verification-progress-final.json' if final_mode else 'verification-progress-piper.json')
    cache=json.loads(cache_file.read_text()) if cache_file.exists() else {}
    pending=[r for r in ready if cache.get(Path(r['path']).name,{}).get('sha256')!=r['artifact']['sha256']
             or not cache.get(Path(r['path']).name,{}).get('caption_text_verified')
             or cache.get(Path(r['path']).name,{}).get('caption_sidecars_sha256')!=caption_sidecar_hashes(Path(r['path']))]
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        tasks={pool.submit(inspect,r,cache.get(Path(r['path']).name)):r for r in pending}
        for task in concurrent.futures.as_completed(tasks):
            try:
                result=task.result();cache[result['file']]=result
                checkpoint=cache_file.with_suffix('.tmp')
                checkpoint.write_text(json.dumps(cache,indent=2))
                checkpoint.replace(cache_file)
            except Exception as exc:
                if not args.check_ready:raise
                errors.append({'number':tasks[task]['number'],'error':str(exc)})
    checks=[cache[Path(r['path']).name] for r in ready
            if cache.get(Path(r['path']).name,{}).get('sha256')==r['artifact']['sha256']
            and cache.get(Path(r['path']).name,{}).get('caption_sidecars_sha256')==caption_sidecar_hashes(Path(r['path']))]
    cache_file.write_text(json.dumps(cache,indent=2))
    if args.check_ready:
        print(json.dumps({'ready':len(ready),'updated_final':final_count,'with_music':music_count,'border_and_hash_checks_passed':len(checks),'needs_repair':errors}))
        return
    if len({x['sha256'] for x in checks})!=100:raise RuntimeError('Duplicate MP4 exports')
    dialogue_count=sum(bool(r['artifact'].get('character_dialogue')) for r in ready)
    narration_count=sum(bool(r['artifact'].get('original_narration',not final_mode)) for r in ready)
    (OUT/'verification.json').write_text(json.dumps({'count':100,'edition':FINAL_VERSION if final_mode else LEGACY_VERSION,
        'character_dialogue_clips':dialogue_count,'ai_narration_clips':narration_count,
        'total_duration_ms':sum(x['duration_ms'] for x in checks),'clips':checks},indent=2))
    catalog=[]
    for r,check in zip(ready,checks):
        slug=r['film']; license=state['films'][slug]['licensing']
        transcript=verify_caption_text(r)
        catalog.append({'number':r['number'],'file':check['file'],'title':r['title'],
            'film':TITLES[slug],'film_slug':slug,'source_start_seconds':r['start'],'duration_seconds':60,
            'caption_position':r['caption_position'],'script':' '.join(c['text'] for c in transcript['cues']),
            'character_dialogue':bool(transcript.get('dialogue')),'ai_narration':bool(transcript.get('narration')),
            'subtitle_provenance':r['artifact'].get('subtitle_provenance','ai_narration'),
            'dialogue_engine':r['artifact'].get('dialogue_engine'),
            'caption_palette':r['artifact'].get('caption_palette'),
            'credit':license,'posting_description':r['description'],'verified':True,
            'music':r.get('music'),'footer_removed':r['artifact'].get('footer_removed',False)})
    (OUT/'catalog.json').write_text(json.dumps(catalog,indent=2,ensure_ascii=False))
    posts='\n\n'.join(f"{'='*60}\n{r['number']:03d} | {r['title']}\n{r['file']}\n\n{r['posting_description']}" for r in catalog)
    (OUT/'POSTING-CAPTIONS.txt').write_text(posts)
    (OUT/'READ-ME.txt').write_text(f'''100 VERTICAL ANIMATION SHORTS — FINAL DIALOGUE / AI NARRATION EDITION

100 MP4s, 60 seconds each, 1080 x 1920, 30 fps, H.264 + AAC.
Full-frame vertical subject crop. No added top/bottom letterbox bars.
The video footer is plain: source/music credits appear in the separate posting
descriptions. Retain those descriptions and license links when posting.

{dialogue_count} clips use the characters' original dialogue and English subtitles.
{narration_count} clips use original English AI narration where the chosen scene
has no intelligible character dialogue. Narration describes or comments on the
scene; it is not presented as a translation of nonverbal or invented speech.
White subtitles have timed yellow, cyan and pink word highlights, alternating
between top and bottom positions. Speech is kept audible above the music.

Dialogue text comes from published English source subtitles where available;
other sources can use speech recognition, as recorded in each transcript.
Published phrase times are preserved; word highlights within those phrases
are interpolated. AI narration uses the local Piper voice with phoneme timing.
Review the actual video and its subtitles before posting.

Open index.html to browse and play the clips. Each MP4 has SRT, VTT, thumbnail,
transcript JSON and posting-description TXT sidecars. POSTING-CAPTIONS.txt
collects all descriptions. catalog.json identifies dialogue and AI narration.

This collection draws on 14 reusable animation films and is not a kids-only
pack. Some stories have mature themes. Choose the intended audience per video.
Several source windows overlap. These vertical exports crop/upscale landscape
sources, so their portrait resolution does not imply native portrait footage.

The 21 credited Kevin MacLeod tracks include familiar social-video/meme sounds
and other mood-matched music. They are not a list of chart hits from every year
2020–2026. The downloadable videos use the composer's CC BY 4.0 terms, rather
than a music license limited to one social platform's in-app library.

Commercial reuse rights do not guarantee monetization, reach or earnings.
Platforms assess the final videos and channel for their originality policies.
YouTube policy: https://support.google.com/youtube/answer/1311392
Morevna adaptations are released under CC BY-SA 4.0; see individual descriptions.

verification.json records media hashes, full decode flags, exact subtitle-cue
matches and sampled border luminance. These checks do not replace watching the
story or judging its suitability for a particular audience.
''')
    if state.get('music_mix') or final_mode:
        (OUT/'MUSIC-CREDITS.json').write_text(json.dumps([{'number':r['number'],'file':r['file'],
            **(r.get('music') or {})} for r in catalog],indent=2))
        (OUT/'MUSIC-NOTES.txt').write_text('''MUSIC / FINAL AUDIO EDITION
21 mood-matched Kevin MacLeod tracks, including familiar viral/meme sounds such
as Monkeys Spinning Monkeys, Sneaky Snitch, Fluffing a Duck and Investigations.
This selection does not claim that every track trended in every year 2020–2026.
Tracks are offered by the composer under CC BY 4.0, permitting commercial
adaptations with attribution. Keep the complete posting descriptions when
sharing. No TikTok/Instagram-only music license is relied on for these MP4s.

Original character dialogue or AI narration stays in the foreground. Music is
looped/excerpted, normalized, faded and ducked under foreground sound. The final
exports have full video/audio decode checks and checks for clipping and silence.
The clean picture is rebuilt from original footage, with no visible credit
footer; music/source credits remain in the posting descriptions and catalog.
''')
    evidence=OUT/'license-evidence';evidence.mkdir(exist_ok=True)
    for p in SOURCES.glob('*.html'):
        shutil.copy2(p,evidence/p.name)
    for name in ('bunny-license','morevna','spring-about','remixing'):
        p=Path('/tmp')/('clipfarm-'+name+'.html')
        if p.exists():shutil.copy2(p,evidence/p.name)
    for name in ('MODEL_CARD','README.md'):
        p=REPO/'data/models/piper-ljspeech-high'/name
        shutil.copy2(p,evidence/('piper-voice-'+name))
    (evidence/'source-licenses.json').write_text(json.dumps({k:v['licensing'] for k,v in state['films'].items()},indent=2))
    if state.get('music_mix'):
        music_evidence=evidence/'music';music_evidence.mkdir(exist_ok=True)
        tracks=json.loads((REPO/'data/music-library/selected-tracks.json').read_text())
        keys=('title','artist','isrc','filename','license','license_url','source_url','download_url')
        (music_evidence/'selected-tracks.json').write_text(json.dumps([{k:t[k] for k in keys} for t in tracks],indent=2))
        shutil.copy2(REPO/'data/music-library/clip-music-assignment.json',music_evidence/'clip-music-assignment.json')
        (music_evidence/'licensing.json').write_text(json.dumps({'licensor':'Kevin MacLeod / Incompetech',
            'primary_license_page':'https://incompetech.com/music/royalty-free/licenses/',
            'track_page_license':'CC BY 4.0','attribution_required':True,
            'license_url':'https://creativecommons.org/licenses/by/4.0/'},indent=2))
    # A printable contact sheet for each twenty clips.
    for page in range(5):
        sheet=Image.new('RGB',(1000,1300),'#121318');draw=ImageDraw.Draw(sheet)
        for i,r in enumerate(ready[page*20:(page+1)*20]):
            im=Image.open(Path(r['path']).with_suffix('.jpg')).convert('RGB');im.thumbnail((185,284))
            x=(i%5)*200+7;y=(i//5)*325+10
            sheet.paste(im,(x,y));draw.text((x,y+289),f"{r['number']:03d}  {r['film'][:20]}",fill='#f5d58d')
        sheet.save(OUT/f'contact-sheet-{page+1}.jpg',quality=90)
    options=''.join(f'<option value="{html.escape(slug,quote=True)}">{html.escape(title)}</option>'
                    for slug,title in TITLES.items())
    cards=[]
    for r in catalog:
        stem=Path(r['file']).stem
        music_label=f"<p>♫ {html.escape(r['music']['title'])}</p>" if r.get('music') else ''
        subtitle_label='Character dialogue' if r.get('character_dialogue') else 'AI scene narration'
        cards.append(f'''<article data-film="{html.escape(r['film_slug'],quote=True)}"><a class="poster" href="{html.escape(r['file'],quote=True)}" data-play><img loading="lazy" src="{stem}.jpg" alt="{html.escape(r['title'],quote=True)}"><span>▶ Play · 1:00</span></a><div class="info"><small>{r['number']:03d} / {html.escape(r['film'])}</small><h2>{html.escape(r['title'])}</h2><p>1080 × 1920 · {r['caption_position']} captions</p><p>{subtitle_label} · multicolor highlights</p>{music_label}<nav><a download href="{r['file']}">MP4 ↓</a><a download href="{stem}.srt">SRT ↓</a><a download href="{stem}.vtt">VTT ↓</a><a href="{stem}.txt">Posting credit ↗</a></nav></div></article>''')
    document='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>100 Animation Shorts</title><style>
*{box-sizing:border-box}body{margin:0;background:#121318;color:#eee9e1;font:16px system-ui,sans-serif}header,main{max-width:1350px;margin:auto;padding:36px 26px}header{border-bottom:1px solid #343238}h1{font-size:clamp(32px,5vw,64px);letter-spacing:-.05em;margin:12px 0}header p{color:#c3bdb4;max-width:750px;line-height:1.6}.eyebrow{color:#e2bd6c;font-size:12px;letter-spacing:.18em}select,input,button{background:#25252d;color:inherit;border:1px solid #55515a;padding:12px;border-radius:8px;font:inherit}section{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:22px}article{overflow:hidden;border:1px solid #36343b;border-radius:12px;background:#1b1b22}.poster{display:block;position:relative;aspect-ratio:9/16;background:#25252d}.poster img{width:100%;height:100%;object-fit:cover}.poster span{position:absolute;bottom:18px;left:18px;background:#16161bdb;padding:8px 12px;border-radius:20px;color:#fff}.info{padding:18px}small{color:#dfc187;font-size:11px;text-transform:uppercase;letter-spacing:.05em}h2{font-size:18px;line-height:1.35;margin:10px 0}article p{font-size:12px;color:#aaa3ad}nav{display:flex;flex-wrap:wrap;gap:16px;font-size:12px}a{color:#f0d094;text-decoration:none}a:hover{text-decoration:underline}.filters{display:flex;flex-wrap:wrap;gap:14px;margin-bottom:25px}dialog{background:#1b1b22;color:#fff;border:1px solid #55515a;max-width:95vw;max-height:95vh;border-radius:14px;padding:12px}dialog::backdrop{background:#000c}video{display:block;height:80vh;max-width:85vw;aspect-ratio:9/16}dialog button{position:absolute;right:16px;top:16px;z-index:1}.fine{font-size:12px!important}footer{padding:30px;color:#b1aab3;text-align:center;font-size:12px}</style>
<header><div class="eyebrow">CLIPFARM / FINISHED LOCAL EXPORTS</div><h1>100 animation shorts.</h1><p>One minute each. Full-frame vertical HD. English character subtitles or AI scene narration, multicolor highlights, and a clear video footer.</p><p class="fine">14 licensed films · 1080 × 1920 · 30 fps · H.264 + AAC · all 100 fully decode-checked</p><a href="POSTING-CAPTIONS.txt">All posting descriptions ↗</a> &nbsp; <a href="READ-ME.txt">Read before posting ↗</a></header>
<main><div class="filters"><select id="film"><option value="">All 14 films</option>OPTIONS</select><input id="search" type="search" placeholder="Search titles" aria-label="Search titles"><span id="count">100 clips</span></div><section>CARDS</section></main><dialog id="player"><button aria-label="Close player">×</button><video controls playsinline></video></dialog><footer>License credits are included with each edit. Monetization and reach are not guaranteed.</footer><script>
const film=document.querySelector('#film'),search=document.querySelector('#search'),cards=[...document.querySelectorAll('article')],player=document.querySelector('#player'),video=player.querySelector('video');
function filter(){let n=0;cards.forEach(c=>{c.hidden=!!((film.value&&c.dataset.film!==film.value)||!c.textContent.toLowerCase().includes(search.value.toLowerCase()));if(!c.hidden)n++});document.querySelector('#count').textContent=n+' clips'}film.onchange=filter;search.oninput=filter;document.querySelectorAll('[data-play]').forEach(a=>a.onclick=e=>{e.preventDefault();video.src=a.href;player.showModal();video.play()});player.querySelector('button').onclick=()=>player.close();player.onclose=()=>{video.pause();video.removeAttribute('src')};</script></html>'''
    if state.get('music_mix'):
        document=document.replace('100 animation shorts.','100 animation shorts. With music.')
        document=document.replace('all 100 fully decode-checked',f'100 verified exports · {dialogue_count} character dialogue / {narration_count} AI narration · 21 credited music tracks')
    document=document.replace('OPTIONS',options).replace('CARDS','\n'.join(cards))
    if footer_count==100:
        edition_tag='dialogue-narration-4' if final_mode else 'footerless-1'
        document=document.replace('.mp4"',f'.mp4?v={edition_tag}"').replace('.jpg"',f'.jpg?v={edition_tag}"')
    (OUT/'index.html').write_text(document)
    if args.skip_zip:
        print(json.dumps({'clips':100,'folder':str(OUT),'character_dialogue_clips':dialogue_count,'ai_narration_clips':narration_count,'archive_created':False,'free_gib':round(shutil.disk_usage(OUT).free/2**30,2)}))
        return
    bundle=OUT.parent/'ClipFarm-100-HD-Animation-Shorts.zip'
    def deliverable(p):
        relative=p.relative_to(OUT)
        return p.is_file() and not any(part.startswith('.') for part in relative.parts) and not p.name.startswith(('batch-state','verification-progress')) and '.tmp.' not in p.name
    size=sum(p.stat().st_size for p in OUT.rglob('*') if deliverable(p))
    if shutil.disk_usage(OUT).free<size+3*1024**3:raise RuntimeError('Not enough space for ZIP plus 3 GiB reserve')
    staged_bundle=bundle.with_suffix('.building.zip')
    with zipfile.ZipFile(staged_bundle,'w',compression=zipfile.ZIP_STORED,allowZip64=True) as z:
        for p in sorted(OUT.rglob('*')):
            if deliverable(p):
                z.write(p,Path('ClipFarm-100-HD-Animation-Shorts')/p.relative_to(OUT))
    # Verify archive directory, file sizes and checksums after writing.
    with zipfile.ZipFile(staged_bundle) as z:
        movies=[n for n in z.namelist() if n.endswith('.mp4')]
        assert len(movies)==100
        for c in checks:
            name='ClipFarm-100-HD-Animation-Shorts/'+c['file']
            with z.open(name) as f:
                digest=hashlib.file_digest(f,'sha256').hexdigest()
            assert digest==c['sha256'],name
    staged_bundle.replace(bundle)
    print(json.dumps({'clips':100,'bundle':str(bundle),'zip_bytes':bundle.stat().st_size,'folder':str(OUT),'free_gib':round(shutil.disk_usage(OUT).free/2**30,2)}))

if __name__=='__main__':main()
