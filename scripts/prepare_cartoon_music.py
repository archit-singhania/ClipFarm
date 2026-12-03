"""Bounded downloads from Kevin MacLeod's official CC BY music catalog."""
import concurrent.futures
import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import quote

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'data/music-library'
TITLES=['Monkeys Spinning Monkeys','Sneaky Snitch','Fluffing a Duck','Investigations',
        'Scheming Weasel (faster version)','Local Forecast - Elevator','Carefree',
        'Sneaky Adventure','The Builder','Marty Gots a Plan','Hidden Agenda','Cipher',
        'Pixelland','Life of Riley','Funkorama','Merry Go','Dream Culture','At Rest',
        'Chase Pulse','Volatile Reaction','Heartbreaking']

def download(track):
    if shutil.disk_usage(DEST).free<5*1024**3:raise RuntimeError('Keep 5 GiB free during downloads')
    file=DEST/track['filename']
    url='https://incompetech.com/music/royalty-free/mp3-royaltyfree/'+quote(track['filename'])
    if not file.exists():
        subprocess.run(['curl','-fL','--retry','1','--max-time','150','--max-filesize','20000000',
            url,'-o',str(file)],check=True,capture_output=True)
    track=track|{'path':str(file),'download_url':url,'artist':'Kevin MacLeod',
        'license':'CC BY 4.0','license_url':'https://creativecommons.org/licenses/by/4.0/',
        'source_url':'https://incompetech.com/music/royalty-free/index.html?isrc='+track['isrc']+'&Search=Search'}
    print('Downloaded '+track['title'],flush=True)
    return track

if __name__=='__main__':
    catalog=json.loads((DEST/'pieces.json').read_text())
    tracks=[next(r for r in catalog if r['title']==title) for title in TITLES]
    assert len(tracks)*20_000_000<512*1024**2
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        tracks=list(pool.map(download,tracks))
    (DEST/'selected-tracks.json').write_text(json.dumps(tracks,indent=2))
    print('Selected tracks: '+str(len(tracks)),flush=True)
