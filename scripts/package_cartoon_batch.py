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

def inspect(record,cached_video=None):
    path=Path(record['path'])
    if record['artifact'].get('version')!='cartoon-editorial-3-piper':
        raise RuntimeError('Outdated preview voice must be replaced: '+path.name)
    try:info=probe(path)
    except ValueError as exc:raise RuntimeError(f'{path.name}: {exc}') from exc
    if (info['width'],info['height'],info['codec']) != (1080,1920,'h264') or abs(info['duration_ms']-60000)>100 or not info['audio']:
        raise RuntimeError('Invalid media preset: '+path.name)
    digest=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
    if digest!=record['artifact']['sha256']:raise RuntimeError('Hash mismatch: '+path.name)
    blocks=path.with_suffix('.srt').read_text().strip().split('\n\n')
    spoken=' '.join(b.splitlines()[2] for b in blocks)
    reference=(REPO/'scripts/cartoon_editorial.tsv').read_text().splitlines()[record['number']-1].split('\t')[3]
    if re.sub(r'\s+',' ',spoken).strip()!=reference.strip():raise RuntimeError('Caption text mismatch: '+path.name)
    previous=-1
    for block in blocks:
        a,b=block.splitlines()[1].split(' --> ')
        def millis(t):
            h,m,s,ms=map(int,re.split('[:,]',t))
            return h*3600000+m*60000+s*1000+ms
        a,b=millis(a),millis(b)
        if not 0<=a<b<=60000 or a<previous:raise RuntimeError('Caption timing invalid: '+path.name)
        previous=a
    if not record['artifact']['full_decode_verified']:raise RuntimeError('Missing full decode: '+path.name)
    audio=record['artifact'].get('audio_after')
    if record.get('music') and (not audio or audio['silent_one_second_blocks'] or audio['peak_dbfs']>-.25):
        raise RuntimeError('Music/audio verification failed: '+path.name)
    if (record['artifact'].get('video_stream_copy_verified') and cached_video
            and cached_video.get('black_bar_check')=='passed'):
        return cached_video|{'sha256':digest,'bytes':path.stat().st_size,
            'music':record.get('music'),'audio':audio,'video_stream_copy_verified':True,
            'caption_text_verified':True,'caption_timing_verified':True}
    raw=subprocess.check_output(['ffmpeg','-v','error','-xerror','-nostdin','-ss','4','-i',str(path),'-t','52',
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
        'caption_text_verified':True,'caption_timing_verified':True,'music':record.get('music'),'audio':audio,
        'footer_removed':record['artifact'].get('footer_removed',False),
        'audio_stream_copy_verified':record['artifact'].get('audio_stream_copy_verified',False)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--check-ready',action='store_true')
    args=parser.parse_args()
    state=json.loads((OUT/'batch-state.json').read_text())
    ready=[v|{'number':int(k)} for k,v in state['clips'].items() if v['state']=='ready']
    ready.sort(key=lambda v:v['number'])
    if len(ready)!=100 and not args.check_ready:raise RuntimeError(f'Expected 100 finished clips, found {len(ready)}')
    music_count=sum(r.get('artifact',{}).get('music_mix_version')=='music-mix-1' for r in ready)
    if state.get('music_mix') and not args.check_ready and music_count!=100:
        raise RuntimeError(f'Expected music on all 100 clips, found {music_count}')
    footer_count=sum(r.get('artifact',{}).get('footer_removed',False) for r in ready)
    if state.get('footer_edit') and not args.check_ready and footer_count!=100:
        raise RuntimeError(f'Expected footer removed from all 100 clips, found {footer_count}')
    cache_file=OUT/'verification-progress-piper.json'
    cache=json.loads(cache_file.read_text()) if cache_file.exists() else {}
    pending=[r for r in ready if cache.get(Path(r['path']).name,{}).get('sha256')!=r['artifact']['sha256']
             or not cache.get(Path(r['path']).name,{}).get('caption_text_verified')]
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        tasks={pool.submit(inspect,r,cache.get(Path(r['path']).name)):r for r in pending}
        for task in concurrent.futures.as_completed(tasks):
            try:
                result=task.result();cache[result['file']]=result
            except Exception as exc:
                if not args.check_ready:raise
                errors.append({'number':tasks[task]['number'],'error':str(exc)})
    checks=[cache[Path(r['path']).name] for r in ready if Path(r['path']).name in cache]
    cache_file.write_text(json.dumps(cache,indent=2))
    if args.check_ready:
        print(json.dumps({'ready':len(ready),'with_music':music_count,'border_and_hash_checks_passed':len(checks),'needs_repair':errors}))
        return
    if len({x['sha256'] for x in checks})!=100:raise RuntimeError('Duplicate MP4 exports')
    (OUT/'verification.json').write_text(json.dumps({'count':100,'total_duration_ms':sum(x['duration_ms'] for x in checks),'clips':checks},indent=2))
    plan=[line.split('\t') for line in (REPO/'scripts/cartoon_editorial.tsv').read_text().splitlines()]
    catalog=[]
    for r,check in zip(ready,checks):
        slug=r['film']; license=state['films'][slug]['licensing']
        catalog.append({'number':r['number'],'file':check['file'],'title':r['title'],
            'film':TITLES[slug],'source_start_seconds':r['start'],'duration_seconds':60,
            'caption_position':r['caption_position'],'script':plan[r['number']-1][3],
            'credit':license,'posting_description':r['description'],'verified':True,
            'music':r.get('music'),'footer_removed':r['artifact'].get('footer_removed',False)})
    (OUT/'catalog.json').write_text(json.dumps(catalog,indent=2,ensure_ascii=False))
    posts='\n\n'.join(f"{'='*60}\n{r['number']:03d} | {r['title']}\n{r['file']}\n\n{r['posting_description']}" for r in catalog)
    (OUT/'POSTING-CAPTIONS.txt').write_text(posts)
    (OUT/'READ-ME.txt').write_text('''100 VERTICAL ANIMATION COMMENTARY CLIPS

100 MP4s, 60 seconds each, 1080 x 1920, 30 fps, H.264 + AAC.
Full-frame subject crop. No padding filter or added letterbox bars.
Alternating top/bottom captions with highlighted words. Source and music
credits are in the separate posting descriptions, not on the video footer.
Original English commentary uses a local synthetic voice. Subtitle files cover
that commentary. The music edition boosts original sound between narration
sections and adds credited music that ducks under foreground audio.

Open index.html to browse and play the clips. Each MP4 also has SRT, VTT,
thumbnail, and a posting-description TXT file. POSTING-CAPTIONS.txt collects
the descriptions. Keep the source attribution and license links when posting.

This is a general animation/film-commentary collection, not a kids-only channel
pack. Some source stories have mature themes. Review the clips for your audience.
Several source windows overlap; each edit has different authored commentary.
These are cropped/upscaled vertical exports from HD landscape sources.

Commercial reuse licenses and originality requirements are separate. No claim
of guaranteed platform monetization, reach, or earnings is made. Original
commentary adds editorial value, but the platforms assess the final channel.
YouTube policy: https://support.google.com/youtube/answer/1311392

Morevna adaptations in this collection are licensed CC BY-SA 4.0. See each
posting description and catalog.json for the remaining source licenses.
verification.json records hashes, media checks, and sampled border luminance.
Original video exports were decoded from beginning to end. Music editions
preserve those video streams byte-for-byte and have fully decoded audio checks.
''')
    if state.get('music_mix'):
        (OUT/'MUSIC-CREDITS.json').write_text(json.dumps([{'number':r['number'],'file':r['file'],
            **(r.get('music') or {})} for r in catalog],indent=2))
        (OUT/'MUSIC-NOTES.txt').write_text('''MUSIC EDITION
21 mood-matched Kevin MacLeod tracks. Includes familiar viral/meme sounds such
as Monkeys Spinning Monkeys, Sneaky Snitch, Fluffing a Duck and Investigations.
Not every track is claimed to be a current chart trend. All selected tracks
are offered by the composer under CC BY 4.0, allowing commercial adaptations
with attribution. Keep the complete updated posting descriptions when sharing.
No platform-only TikTok/Instagram music license is relied on for these MP4s.

Original sounds are boosted between commentary sections. Added music ducks
under foreground audio. Mixes are normalized and checked for clipping/silence.
The H.264 video streams were copied unchanged and matched by SHA-256.
''')
    if footer_count==100:
        (OUT/'MUSIC-NOTES.txt').write_text((OUT/'MUSIC-NOTES.txt').read_text().replace(
            'The H.264 video streams were copied unchanged and matched by SHA-256.',
            'The visible footer was removed using original source footage. The music\nand narration audio was copied unchanged and matched by SHA-256.'))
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
    options=''.join(f'<option>{html.escape(t)}</option>' for t in TITLES.values())
    cards=[]
    for r in catalog:
        stem=Path(r['file']).stem
        music_label=f"<p>♫ {html.escape(r['music']['title'])}</p>" if r.get('music') else ''
        cards.append(f'''<article data-film="{html.escape(r['film'],quote=True)}"><a class="poster" href="{html.escape(r['file'],quote=True)}" data-play><img loading="lazy" src="{stem}.jpg" alt="{html.escape(r['title'],quote=True)}"><span>▶ Play · 1:00</span></a><div class="info"><small>{r['number']:03d} / {html.escape(r['film'])}</small><h2>{html.escape(r['title'])}</h2><p>1080 × 1920 · {r['caption_position']} captions</p>{music_label}<nav><a download href="{r['file']}">MP4 ↓</a><a download href="{stem}.srt">SRT ↓</a><a href="{stem}.txt">Posting credit ↗</a></nav></div></article>''')
    document='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>100 Animation Shorts</title><style>
*{box-sizing:border-box}body{margin:0;background:#121318;color:#eee9e1;font:16px system-ui,sans-serif}header,main{max-width:1350px;margin:auto;padding:36px 26px}header{border-bottom:1px solid #343238}h1{font-size:clamp(32px,5vw,64px);letter-spacing:-.05em;margin:12px 0}header p{color:#c3bdb4;max-width:750px;line-height:1.6}.eyebrow{color:#e2bd6c;font-size:12px;letter-spacing:.18em}select,input,button{background:#25252d;color:inherit;border:1px solid #55515a;padding:12px;border-radius:8px;font:inherit}section{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:22px}article{overflow:hidden;border:1px solid #36343b;border-radius:12px;background:#1b1b22}.poster{display:block;position:relative;aspect-ratio:9/16;background:#25252d}.poster img{width:100%;height:100%;object-fit:cover}.poster span{position:absolute;bottom:18px;left:18px;background:#16161bdb;padding:8px 12px;border-radius:20px;color:#fff}.info{padding:18px}small{color:#dfc187;font-size:11px;text-transform:uppercase;letter-spacing:.05em}h2{font-size:18px;line-height:1.35;margin:10px 0}article p{font-size:12px;color:#aaa3ad}nav{display:flex;flex-wrap:wrap;gap:16px;font-size:12px}a{color:#f0d094;text-decoration:none}a:hover{text-decoration:underline}.filters{display:flex;flex-wrap:wrap;gap:14px;margin-bottom:25px}dialog{background:#1b1b22;color:#fff;border:1px solid #55515a;max-width:95vw;max-height:95vh;border-radius:14px;padding:12px}dialog::backdrop{background:#000c}video{display:block;height:80vh;max-width:85vw;aspect-ratio:9/16}dialog button{position:absolute;right:16px;top:16px;z-index:1}.fine{font-size:12px!important}footer{padding:30px;color:#b1aab3;text-align:center;font-size:12px}</style>
<header><div class="eyebrow">CLIPFARM / FINISHED LOCAL EXPORTS</div><h1>100 animation shorts.</h1><p>One minute each. Full-frame vertical HD. Original English animation commentary, highlighted captions, and posting credits.</p><p class="fine">14 licensed films · 1080 × 1920 · 30 fps · H.264 + AAC · all 100 fully decode-checked</p><a href="POSTING-CAPTIONS.txt">All posting descriptions ↗</a> &nbsp; <a href="READ-ME.txt">Read before posting ↗</a></header>
<main><div class="filters"><select id="film"><option value="">All 14 films</option>OPTIONS</select><input id="search" type="search" placeholder="Search titles" aria-label="Search titles"><span id="count">100 clips</span></div><section>CARDS</section></main><dialog id="player"><button aria-label="Close player">×</button><video controls playsinline></video></dialog><footer>License credits are included with each edit. Monetization and reach are not guaranteed.</footer><script>
const film=document.querySelector('#film'),search=document.querySelector('#search'),cards=[...document.querySelectorAll('article')],player=document.querySelector('#player'),video=player.querySelector('video');
function filter(){let n=0;cards.forEach(c=>{c.hidden=!!((film.value&&c.dataset.film!==film.value)||!c.textContent.toLowerCase().includes(search.value.toLowerCase()));if(!c.hidden)n++});document.querySelector('#count').textContent=n+' clips'}film.onchange=filter;search.oninput=filter;document.querySelectorAll('[data-play]').forEach(a=>a.onclick=e=>{e.preventDefault();video.src=a.href;player.showModal();video.play()});player.querySelector('button').onclick=()=>player.close();player.onclose=()=>{video.pause();video.removeAttribute('src')};</script></html>'''
    if state.get('music_mix'):
        document=document.replace('100 animation shorts.','100 animation shorts. With music.')
        document=document.replace('highlighted captions, and posting credits.','highlighted captions, audible original sound, and credited music.')
        document=document.replace('all 100 fully decode-checked','100 verified exports · 21 credited music tracks')
    document=document.replace('OPTIONS',options).replace('CARDS','\n'.join(cards))
    if footer_count==100:
        document=document.replace('.mp4"','.mp4?v=footerless-1"').replace('.jpg"','.jpg?v=footerless-1"')
    (OUT/'index.html').write_text(document)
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
