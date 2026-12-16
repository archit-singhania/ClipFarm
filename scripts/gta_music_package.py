"""Assemble the verified audio edition and its offline listening gallery."""
import csv
import hashlib
import json
import shutil
from pathlib import Path

from gta_music import MASTER, DEST, ROOT, META, MUSIC, SERIES

# Optional searches are kept apart from audio actually mixed into each video.
SUGGESTIONS = {
    'Karan Aujla': ['Wavy','On Top','Softly','Winning Speech','For A Reason','Tauba Tauba','Admirin’ You'],
    'Shubh': ['Cheques','We Rollin','Baller','One Love','Still Rollin','Elevated','No Love','King Shit'],
    'Drake': ['Nonstop','One Dance','Passionfruit','God’s Plan','Headlines'],
    'Travis Scott': ['goosebumps','FE!N','SICKO MODE','HIGHEST IN THE ROOM','I KNOW ?'],
    'Eminem': ['Lose Yourself','Without Me','Till I Collapse','The Real Slim Shady','Not Afraid']
}
ARTISTS=list(SUGGESTIONS)
# Artist and song indices follow the gameplay in SERIES order.
ORDER="""30 14 00 20 05 02 11 34 16 12 01 31 40 10 42 33 21 13 22 06 15 04 03 44 32
41 00 40 13 10 32 16 22 11 03 12 24 01 14 20 31 45 42 41 13 23 15 05 21 44"""
ALT={}
for number,index in zip(SERIES,ORDER.split(),strict=True):
    artist=ARTISTS[int(index[0])]
    ALT[number]=artist+' — '+SUGGESTIONS[artist][int(index[1])%len(SUGGESTIONS[artist])]
PICKS=[1,5,6,19,20,31,42,50,63,64,76,81]

def main():
    records = []
    cards = []
    with (MASTER/'Posting.csv').open(encoding='utf-8-sig') as fp:
        posts=list(csv.DictReader(fp))
    assert len(posts)==len(META)==100
    assert len(list(DEST.glob('GTA-VI-*.mp4')))==100
    for i,(m,p) in enumerate(zip(META,posts),1):
        f=DEST/p['file']
        r=json.loads((ROOT/(f.stem+'.json')).read_text())
        assert f.name==r['file']==m['file'] and i==r['n']
        assert r['video_identical'] and r['new_audio'] and r['revision']==2
        assert r['sha256']==hashlib.sha256(f.read_bytes()).hexdigest()
        assert r['duration']==60 and r['dimensions']==[1080,1920] and r['frames']==1800
        assert r['audio']=='AAC stereo' and r['peak']<1
        assert (i in MUSIC)==(r['group']=='Label release')
        assert r['insert']+r['seconds']<=60
        for sub in [p['subtitles'],'Previews/'+f.stem+'.jpg']:
            (DEST/sub).parent.mkdir(exist_ok=True)
            shutil.copyfile(MASTER/sub,DEST/sub)
        credit=r['credit']
        desc=p['instagram_caption'].removesuffix(' #Reels')
        base,tags=desc.rsplit('\n\n',1)
        desc=base+'\n\n'+credit+'\n\n'+tags
        embedded=r['artist']+' — '+r['track']
        if r.get('original'):embedded+=' + '+r['original']
        p.update(instagram_caption=desc+' #Reels',youtube_description=desc+' #Shorts',
            background_score=embedded,edition=r['group'],music_source=r['link'],
            music_start_seconds=r['insert'],excerpt_seconds=r['seconds'],
            pick='Yes' if i in PICKS else '')
        cards.append(dict(n=i,id=f.stem,file=f.name,title=m['spec']['title'],topic=r['genre'],
            kind=p['category'],by=m['creator'],link=p['source'],song=r['track'],post=desc,
            pick=i in PICKS,artist=r['artist'],mix=r['group'],musicLink=r['link'],
            cue=r['insert'],seconds=r['seconds'],score=r.get('original',''),alternative=ALT.get(i,'')))
        records.append(dict(**r,footage=p['source'],caption_count=m['caption_count'],source_sha256=m['sha256']))
    assert len({x['sha256'] for x in records})==100
    with (DEST/'Posting.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=posts[0].keys())
        w.writeheader()
        w.writerows(posts)
    with (DEST/'Optional-in-app-songs.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.writer(fp)
        w.writerow(['File','Audio already in MP4','Optional replacement to search in Reels or Shorts (not included)','Use'])
        for i in SERIES:w.writerow([posts[i-1]['file'],posts[i-1]['background_score'],ALT[i],'Only where available and permitted. Mute the existing mix when replacing it.'])
    summary=dict(clips=len(records),unique_files=100,label_releases=sum(r['group']=='Label release' for r in records),
        short_form_mixes=sum(r['group']=='Short-form mix' for r in records),distinct_label_tracks=len(set(MUSIC.values())),
        distinct_added_tracks=len({r['link'] for r in records}),duration_seconds=sum(r['duration'] for r in records),
        bytes=sum(r['bytes'] for r in records),dialogue=sum(p['category']=='Dialogue' for p in posts),
        video_stream_hashes_matched=100,audio_streams_changed=100,
        max_decoded_mono_peak=max(r['peak'] for r in records),
        min_rms_db=min(r['rms_db'] for r in records),max_rms_db=max(r['rms_db'] for r in records),
        notes='The H.264 video and burned captions match the previous exports. Checked decoded audio and packet hashes. Alternative artist suggestions are not in the files. The checks do not establish commercial rights.')
    (DEST/'Verification.json').write_text(json.dumps(dict(summary=summary,clips=records),indent=2,ensure_ascii=False))
    html=Path(__file__).with_name('gta_gallery.html').read_text()
    html=html.replace('Vice City / ClipFarm','Vice City / Soundtrack edition').replace('Vice City • ClipFarm selects','Vice City • Soundtrack edition')
    html=html.replace('<p id="music"></p>','''<p id="music"></p>
    <p class="line"><a id="track" target="_blank" rel="noopener">Track source ↗</a><button id="cue">Hear cue</button></p>
    <p id="alt" class="note"></p>''')
    html=html.replace('<option>Dialogue</option>','<option>Label release</option><option>Short-form mix</option><option>Dialogue</option>')
    html=html.replace('||c.kind===filter','||c.mix===filter||c.kind===filter').replace('c.song,c.topic,c.id','c.song,c.topic,c.artist,c.score,c.id')
    html=html.replace("c.kind+' • '+c.song","c.mix+' • '+c.song")
    html=html.replace("$('#music').textContent='♫  '+c.song+'   •   '+c.by+'   •   1080 × 1920'", """$('#music').textContent='♫ '+c.artist+' — '+c.song+(c.score?' + '+c.score+' · '+c.seconds+'s cue':' · 60s excerpt')
  $('#track').href=c.musicLink
  $('#cue').textContent=c.score?'Hear cue at '+c.cue.toFixed(1)+'s':'Play from start'
  $('#cue').onclick=()=>{video.currentTime=Math.max(0,c.cue-.6);video.play().catch(()=>{})}
  $('#alt').textContent=c.alternative?'Optional in-app replacement (not included) · '+c.alternative+'. Mute the current mix before replacing it.':'Original score with a timed music break. Keep the music credit with the post.'""")
    html=html.replace('show(clips.find(c=>c.n===42)','show(clips.find(c=>c.n===6)')
    html=html.replace('/*CATALOG*/',json.dumps(cards,ensure_ascii=False).replace('<',r'\u003c'))
    (DEST/'index.html').write_text(html)
    print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
