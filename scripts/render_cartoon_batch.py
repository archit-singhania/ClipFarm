"""Resumable, disk-bounded local editorial export using ClipFarm caption tools.

The editorial TSV is authored for this batch; this is not a highlight model.
Exports are also registered as source-specific runs in the local application.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import difflib
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from collections import Counter

from PIL import Image, ImageDraw, ImageFont, ImageStat

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from framefold import captions, media, tracking
from framefold.storage import ROOT, db, encode, init, query

SOURCES = ROOT / 'cartoon-sources'
OUT = ROOT / 'exports/cartoon-100'
OUT.mkdir(parents=True, exist_ok=True)
STATE = OUT / 'batch-state.json'
LOCK = threading.RLock()
FREE_RESERVE = 3 * 1024**3
VERSION = 'cartoon-editorial-3-piper'
VOICE_LOCAL = threading.local()
FONT = REPO / 'web/fonts/barlow-condensed-semibold.ttf'
TITLES = {'big-buck-bunny': 'Big Buck Bunny', 'sintel': 'Sintel',
          'morevna-english': 'Morevna Episode 3', 'spring': 'Spring',
          'elephants-dream': 'Elephants Dream', 'cosmos-laundromat': 'Cosmos Laundromat',
          'wing-it': 'Wing It!', 'charge': 'Charge', 'agent-327': 'Agent 327',
          'hero': 'Hero', 'glass-half': 'Glass Half', 'coffee-run': 'Coffee Run',
          'caminandes-3': 'Caminandes 3: Llamigos', 'caminandes-2': 'Caminandes 2: Gran Dillama'}

def run(args, timeout=900):
    p = subprocess.run([str(x) for x in args], capture_output=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors='replace')[-2000:])
    return p.stdout

def check_space():
    if shutil.disk_usage(OUT).free < FREE_RESERVE:
        raise RuntimeError('Stopped to preserve 3 GiB disk reserve')

def source_file(slug):
    return SOURCES / ('big_buck_bunny_1080p_h264.mov' if slug == 'big-buck-bunny' else slug + '.mp4')

def licensing(slug):
    if slug == 'morevna-english':
        return {'credit': 'Morevna Project', 'license': 'CC BY-SA 4.0',
                'license_url': 'https://creativecommons.org/licenses/by-sa/4.0/',
                'source_url': 'https://morevnaproject.org/anime/episode-3-new/'}
    version = {'big-buck-bunny': '3.0', 'sintel': '3.0', 'elephants-dream': '2.5', 'caminandes-2': '3.0'}.get(slug, '4.0')
    credit = '© 2008 Blender Foundation / www.bigbuckbunny.org' if slug == 'big-buck-bunny' else 'Blender Foundation / Blender Studio'
    return {'credit': credit, 'license': 'CC BY ' + version,
            'license_url': f'https://creativecommons.org/licenses/by/{version}/',
            'source_url': 'https://peach.blender.org/about/' if slug == 'big-buck-bunny' else f'https://studio.blender.org/films/{slug}/'}

def save_state(state):
    with LOCK:
        temp = STATE.with_suffix('.tmp')
        temp.write_text(json.dumps(state, indent=2))
        temp.replace(STATE)

def content_crop(path, info):
    """Remove persistent baked-in letterboxing, not just output padding."""
    samples = []
    duration = info['duration_ms']/1000
    for fraction in (.15, .3, .45, .6):
        raw = run(['ffmpeg','-v','error','-ss',str(duration*fraction),'-i',path,
                   '-frames:v','1','-vf','scale=320:-2,format=rgb24','-f','image2pipe',
                   '-vcodec','png','-threads','1','-'])
        im = Image.open(io.BytesIO(raw)).convert('RGB')
        w,h = im.size
        # A row must be almost entirely black to count as a baked-in bar.
        def bar(y):
            row = list(im.crop((0,y,w,y+1)).getdata())
            return sum(max(v) <= 10 for v in row) >= len(row)*.985
        top,bottom = 0,0
        while top < h*.22 and bar(top): top += 1
        while bottom < h*.22 and bar(h-1-bottom): bottom += 1
        if top < h*.2 and bottom < h*.2:
            samples.append((round(top*info['height']/h),round(bottom*info['height']/h)))
    if not samples:
        return [info['width'],info['height'],0,0]
    # The modal pair rejects individual dark shots and fades.
    top,bottom = Counter((2*(a//2),2*(b//2)) for a,b in samples).most_common(1)[0][0]
    return [info['width'],2*((info['height']-top-bottom)//2),0,top]

def normalize(word):
    return re.sub(r'[^a-z0-9]', '', word.lower())

def narrate(text, temporary):
    from piper import PiperVoice, SynthesisConfig
    if not hasattr(VOICE_LOCAL,'voice'):
        VOICE_LOCAL.voice=PiperVoice.load(ROOT/'models/piper-ljspeech-high/en_US-ljspeech-high.onnx',include_alignments=True)
    sentences = re.split(r'(?<=[.!?])\s+', text)
    groups = ['','','']
    for i,s in enumerate(sentences):
        index = min(2, int(i*3/len(sentences)))
        groups[index] += (' ' if groups[index] else '') + s
    sections = []
    observed = []
    for i,section in enumerate(groups):
        txt = temporary / f'section-{i}.txt'
        raw_voice = temporary / f'piper-section-{i}.wav'
        wav = txt.with_suffix('.wav')
        txt.write_text(section)
        with wave.open(str(raw_voice),'wb') as stream:
            phoneme_times=VOICE_LOCAL.voice.synthesize_wav(section,stream,SynthesisConfig(length_scale=1.04),include_alignments=True)
        run(['ffmpeg','-v','error','-y','-i',raw_voice,'-ac','1','-ar','16000',wav])
        seconds = float(run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',wav]))
        if not .5 < seconds < 18:
            raise RuntimeError(f'Unexpected narration duration: {seconds}')
        start = i*20+.6
        sections.append((start,seconds,section,wav))
        # Map the known words to native phoneme sample durations. This avoids
        # recognition errors and expensive/stalled per-section ASR processes.
        ignored=set(' ^$.,!?;:ˈˌː\"()')
        actual=[]; cursor=0
        for phone in phoneme_times or []:
            end=cursor+int(phone.num_samples)
            if phone.phoneme not in ignored:
                actual.append((phone.phoneme,cursor/22050,end/22050))
            cursor=end
        reference=[]; owners=[]
        words=section.split()
        for j,word in enumerate(words):
            for sentence in VOICE_LOCAL.voice.phonemize(word):
                for phone in sentence:
                    if phone not in ignored:
                        reference.append(phone);owners.append(j)
        matched={}
        matcher=difflib.SequenceMatcher(a=reference,b=[p[0] for p in actual],autojunk=False)
        for a,b,n in matcher.get_matching_blocks():
            for k in range(n):matched.setdefault(owners[a+k],[]).append(actual[b+k])
        for j,word in enumerate(words):
            positions=matched.get(j,[])
            if positions:
                a,b=positions[0][1],positions[-1][2]
            else:
                a,b=seconds*j/len(words),seconds*(j+1)/len(words)
            observed.append({'text':word,'start':round((start+a)*1000),
                             'end':round((start+b)*1000)})
    voice = temporary / 'narration.wav'
    command = ['ffmpeg','-v','error','-y']
    for *_,wav in sections: command += ['-i',wav]
    graph = [f'[{i}:a]adelay={round(start*1000)}:all=1[a{i}]' for i,(start,*_) in enumerate(sections)]
    graph += ['[a0][a1][a2]amix=inputs=3:normalize=0,apad,atrim=0:60[out]']
    run(command + ['-filter_complex',';'.join(graph),'-map','[out]','-ar','16000',voice])
    all_words = []
    matches,total = 0,0
    for start,span,section,_ in sections:
        words = section.split()
        heard = [w for w in observed if (start-.25)*1000 <= w['start'] < (start+span+.25)*1000]
        matcher = difflib.SequenceMatcher(a=[normalize(w) for w in words],b=[normalize(w['text']) for w in heard],autojunk=False)
        anchors = {}
        for a,b,n in matcher.get_matching_blocks():
            for k in range(n): anchors[a+k] = heard[b+k]
            matches += n
        total += len(words)
        for i,word in enumerate(words):
            if i in anchors:
                a = max(round(start*1000), anchors[i]['start'])
                b = min(round((start+span)*1000), anchors[i]['end'])
            else:
                before = max((j for j in anchors if j<i),default=-1)
                after = min((j for j in anchors if j>i),default=len(words))
                left = anchors[before]['end'] if before >= 0 else round(start*1000)
                right = anchors[after]['start'] if after < len(words) else round((start+span)*1000)
                width = max(100,right-left)/(after-before-1)
                a = round(left+(i-before-1)*width)
                b = round(left+(i-before)*width)
            all_words.append({'start':a,'end':max(a+30,b),'text':word})
    # Coarticulation can leave an unmatched short word with an interpolated
    # boundary just before the preceding word. Keep cue order monotonic.
    cursor=0
    for word in all_words:
        word['start']=max(cursor,word['start'])
        word['end']=max(word['start']+40,word['end'])
        cursor=word['end']
    cues,overlays = [],[]
    for i in range(0,len(all_words),4):
        group = all_words[i:i+4]
        # Never bridge the intentional breaks between commentary sections.
        if any(b['start']-a['end']>1500 for a,b in zip(group,group[1:])):
            small = [[w] for w in group]
        else:
            small = [group]
        for group in small:
            text = ' '.join(w['text'] for w in group)
            cues.append((group[0]['start'],group[-1]['end'],text))
            cursor = group[0]['start']
            for w in group:
                a = max(cursor,w['start']); b = max(a+30,w['end'])
                if a>cursor: overlays.append((cursor,a,text))
                overlays.append((a,b,text,w['text']))
                cursor = b
    return voice,cues,overlays,round(matches/max(1,total),3)

def text_image(path, text, font_size, width=1080, height=180, accent=False):
    import textwrap
    im = Image.new('RGBA',(width,height))
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(str(FONT),font_size)
    wrapped = '\n'.join(textwrap.wrap(text,width=42 if font_size>40 else 75))
    box = draw.multiline_textbbox((0,0),wrapped,font=font,align='center',spacing=8,stroke_width=2)
    draw.multiline_text(((width-(box[2]-box[0]))/2,12),wrapped,font=font,
        fill='#ffd478' if accent else '#ffffff',align='center',spacing=8,
        stroke_width=2,stroke_fill='#101016')
    im.save(path)

def export_one(item,state):
    key = str(item['number'])
    check_space()
    if state['clips'].get(key,{}).get('state') == 'ready':
        old = state['clips'][key]
        if Path(old['path']).is_file() and old.get('artifact',{}).get('version')==VERSION: return old
    slug = item['film']
    film = state['films'][slug]
    clip_id = uuid.uuid5(uuid.NAMESPACE_URL,f'clipfarm-cartoon-20261201-{key}').hex
    slug_title = re.sub('[^a-z0-9]+','-',item['title'].lower()).strip('-')
    final = OUT / f"{item['number']:03d}-{slug_title}.mp4"
    work = OUT / f'.work-{key}'
    work.mkdir(exist_ok=True)
    style = captions.caption_style({'preset':'bold','size':6.1,'outline':3.5,
        'shadow':2,'highlight':'#ffd16b','position':'top' if item['number']%2 else 'bottom',
        'emphasis':'word'})
    status = {'state':'rendering','title':item['title'],'film':slug,'path':str(final)}
    state['clips'][key] = status
    save_state(state)
    try:
        voice,cues,overlays,alignment = narrate(item['script'],work)
        overlay_args = captions.overlay_inputs(overlays,work,1080,1920,60,style)
        w,h,x,y = film['active_crop']
        crop = f'crop={w}:{h}:{x}:{y}'
        samples = run(['ffmpeg','-v','error','-ss',str(item['start']),'-i',source_file(slug),
            '-t','60','-an','-vf',crop+f',fps={tracking.SAMPLE_FPS},scale={tracking.GRID_W}:{tracking.GRID_H},format=gray',
            '-f','rawvideo','-'],120)
        camera = tracking.tracking_filter(samples,w,h,1080,1920,work)
        # Tracking scripts are relative to the output directory, FFmpeg's cwd.
        if camera:
            camera = camera.replace(work.name+'/',str(work)+'/')
        else:
            cw = 2*int(min(w,h*9/16)/2)
            camera = f'crop={cw}:{h}:(iw-ow)/2:0,scale=1080:1920,fps=30'
        title_png = work/'title.png'
        credit_png = work/'credit.png'
        text_image(title_png,item['title'],54, height=180,accent=True)
        license = film['licensing']
        text_image(credit_png,f"{TITLES[slug]} | {license['credit']}\n{license['license']} | Edited + original commentary",25,height=115)
        ycaption = 350 if style['position']=='top' else 1420
        graph = [f'[0:v]{crop},{camera},setsar=1,format=yuv420p[base]',
            f'[base][1:v]overlay=x=0:y={ycaption}-h/2:eof_action=pass[cap]',
            "[cap][3:v]overlay=x=0:y=155:enable='lt(t,3.5)'[hook]",
            '[hook][4:v]overlay=x=0:y=1740[out]',
            '[0:a:0]volume=0.09[bed]',
            '[2:a]volume=1.35[voice]',
            '[bed][voice]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[audio]']
        staging = final.with_suffix(f'.{uuid.uuid4().hex}.tmp.mp4')
        command = ['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y',
            '-threads','2','-ss',str(item['start']),'-i',source_file(slug),
            *overlay_args,'-i',voice,'-loop','1','-i',title_png,'-loop','1','-i',credit_png,
            '-filter_complex_threads','2','-filter_complex',';'.join(graph),'-map','[out]','-map','[audio]',
            '-t','60','-c:v','h264_videotoolbox','-b:v','3500k','-maxrate','5000k','-bufsize','7000k',
            '-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-ar','48000','-movflags','+faststart',
            '-metadata',f'title={item["title"]}',
            '-metadata',f'comment={license["credit"]}; {license["license"]}; {license["source_url"]}; crop, commentary, captions added',staging]
        started = time.monotonic()
        run(command,900)
        info = media.probe(staging)
        if (info['width'],info['height'],info['codec']) != (1080,1920,'h264') or abs(info['duration_ms']-60000)>100 or not info['audio']:
            raise RuntimeError('Export failed HD / duration / audio verification')
        # Decode every frame and the entire audio stream, not just a thumbnail.
        run(['ffmpeg','-v','error','-i',staging,'-map','0:v:0','-map','0:a:0','-f','null','-'],300)
        staging.replace(final)
        for suffix,separator in [('srt',','),('vtt','.')]:
            body = '\n'.join(f'{i}\n{media.timestamp(a,separator)} --> {media.timestamp(b,separator)}\n{text}\n'
                for i,(a,b,text) in enumerate(cues,1))
            final.with_suffix('.'+suffix).write_text(('WEBVTT\n\n' if suffix=='vtt' else '')+body)
        run(['ffmpeg','-v','error','-y','-ss','26','-i',final,'-frames:v','1','-vf','scale=270:480',final.with_suffix('.jpg')])
        digest = hashlib.file_digest(final.open('rb'),'sha256').hexdigest()
        artifact = info | {'bytes':final.stat().st_size,'sha256':digest,'captions':len(cues),
            'caption_bounds_ms':[cues[0][0],cues[-1][1]],'verified':True,'poster':True,
            'framing_applied':'track' if camera.startswith('fps') else 'crop',
            'soundtrack':False,'upscale':True,'version':VERSION,
            'original_narration':True,'narration_voice':'Piper LJ Speech high (MIT / public-domain corpus)',
            'narration_alignment':alignment,'full_decode_verified':True}
        folder = ROOT / film['job_id']
        folder.mkdir(exist_ok=True)
        for suffix in ('.mp4','.srt','.vtt','.jpg'):
            target=folder/(clip_id+suffix)
            if target.exists(): target.unlink()
            os.link(final.with_suffix(suffix),target)
        settings = film['settings'] | {'caption_style':style}
        with db() as c:
            c.execute('INSERT OR REPLACE INTO clips (id,job,rank,start_ms,end_ms,reason,options,state,artifact) VALUES (?,?,?,?,?,?,?,?,?)',
                (clip_id,film['job_id'],item['number'],round(item['start']*1000),round((item['start']+60)*1000),item['title']+' — original narrated animation commentary.',encode(settings),'ready',encode(artifact)))
        description = (f"{item['title']}\n\nOriginal animation commentary and edit using {TITLES[slug]}.\n"
            f"Source: {license['source_url']}\nCredit: {license['credit']}\n"
            f"License: {license['license']} — {license['license_url']}\n"
            "Changes: excerpt, vertical subject crop, original synthetic narration, captions, audio mix.\n"
            + ('This adapted video is released under CC BY-SA 4.0.\n' if slug=='morevna-english' else '')
            + '\n#Animation #AnimatedShorts #Cartoon #Shorts #Reels\n')
        final.with_suffix('.txt').write_text(description)
        status.update(state='ready',clip_id=clip_id,artifact=artifact,seconds=round(time.monotonic()-started,1),
            caption_position=style['position'],start=item['start'],description=description)
        with LOCK:
            state['clips'][key] = status
            save_state(state)
        print(f"READY {item['number']:03d}/100 | {TITLES[slug]} | {status['seconds']}s | {alignment:.0%} alignment",flush=True)
        return status
    finally:
        shutil.rmtree(work,ignore_errors=True)

def prepare(plan):
    init()
    state = json.loads(STATE.read_text()) if STATE.exists() else {'films':{},'clips':{}}
    owners = query('SELECT owner FROM sources ORDER BY rowid LIMIT 1')
    owner = state.get('owner',owners[0]['owner'] if owners else uuid.uuid4().hex)
    state['owner'] = owner
    for item in plan:
        state['clips'].setdefault(str(item['number']),{'state':'queued','film':item['film'],'title':item['title']})
    counts = Counter(x['film'] for x in plan)
    for slug,count in counts.items():
        if slug in state['films']: continue
        path = source_file(slug)
        info = media.probe(path)
        sid = uuid.uuid5(uuid.NAMESPACE_URL,'cartoon-source-'+slug).hex
        jid = uuid.uuid5(uuid.NAMESPACE_URL,'cartoon-run-20261201-'+slug).hex
        target = ROOT/(sid+'.source')
        if not target.exists(): os.link(path,target)
        settings = {'ratio':'9:16','quality':'HD','count':count,'framing':'track',
            'captions':True,'duration':{'mode':'exact','target_ms':60000}}
        with db() as c:
            c.execute('INSERT OR IGNORE INTO sources (id,owner,name,digest,metadata,origin) VALUES (?,?,?,?,?,?)',
                (sid,owner,TITLES[slug],hashlib.file_digest(path.open('rb'),'sha256').hexdigest(),encode(info),'open-film-editorial-batch'))
            c.execute('INSERT OR IGNORE INTO jobs (id,owner,source,request_key,settings,state,stage,selector) VALUES (?,?,?,?,?,?,?,?)',
                (jid,owner,sid,'cartoon-100-'+slug,encode(settings),'editorial_rendering',4,'authored-commentary-1'))
        folder=ROOT/jid;folder.mkdir(exist_ok=True)
        run(['ffmpeg','-v','error','-y','-ss','60','-i',path,'-frames:v','1','-vf','scale=720:-2',folder/'preview.jpg'])
        (folder/'analysis.json').write_text(encode({'speech':[], 'notice':'Authored narrated commentary batch; not automatic highlight ranking.'}))
        state['films'][slug] = {'job_id':jid,'source_id':sid,'metadata':info,
            'active_crop':content_crop(path,info),'licensing':licensing(slug),'settings':settings}
    save_state(state)
    return state

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit',type=int,default=100)
    parser.add_argument('--workers',type=int,default=2)
    args=parser.parse_args()
    plan=[]
    for i,line in enumerate((REPO/'scripts/cartoon_editorial.tsv').read_text().splitlines(),1):
        slug,start,title,script=line.split('\t')
        plan.append(dict(number=i,film=slug,start=float(start),title=title,script=script))
    assert len(plan)==100
    state=prepare(plan)
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures={pool.submit(export_one,item,state):item for item in plan[:args.limit]}
        for future in concurrent.futures.as_completed(futures):
            item=futures[future]
            try: future.result()
            except Exception as exc:
                errors.append({'number':item['number'],'error':str(exc)})
                state['clips'][str(item['number'])]={'state':'failed','error':str(exc),'title':item['title']}
                save_state(state)
                print(f'FAILED {item["number"]}: {exc}',flush=True)
    for slug,film in state['films'].items():
        expected=sum(x['film']==slug for x in plan)
        ready=sum(x.get('state')=='ready' and x.get('film')==slug for x in state['clips'].values())
        with db() as c:
            c.execute('UPDATE jobs SET state=? WHERE id=?',('ready' if ready==expected else 'editorial_rendering',film['job_id']))
    print(json.dumps({'ready':sum(x.get('state')=='ready' for x in state['clips'].values()),'errors':errors}),flush=True)
    if errors: sys.exit(1)

if __name__=='__main__': main()
