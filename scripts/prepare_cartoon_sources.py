"""Download official, openly licensed animation for the requested local batch."""
import concurrent.futures
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request
import shutil
import threading
import yt_dlp

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'data/cartoon-sources'
DEST.mkdir(exist_ok=True)
FILMS = ['sintel', 'spring', 'elephants-dream', 'cosmos-laundromat',
         'sprite-fright', 'wing-it', 'charge', 'agent-327', 'hero',
         'glass-half', 'coffee-run', 'caminandes-3', 'caminandes-2', 'the-daily-dweebs']
MAX_FILE = 350 * 1024**2
MAX_TOTAL = 6 * 1024**3
FREE_RESERVE = 8 * 1024**3
CHECK_LOCK = threading.Lock()

def guard(progress=None):
    with CHECK_LOCK:
        used = sum(p.stat().st_size for p in DEST.iterdir() if p.is_file())
        if used > MAX_TOTAL or shutil.disk_usage(DEST).free < FREE_RESERVE:
            raise RuntimeError('Download stopped to preserve disk reserve / total budget')
        if progress and progress.get('downloaded_bytes', 0) > MAX_FILE:
            raise RuntimeError('Download stopped at 350 MiB per-file limit')

def download(slug):
    page = f'https://studio.blender.org/films/{slug}/'
    saved = DEST / f'{slug}.html'
    try:
        guard()
        content = subprocess.check_output(['curl', '-fsSL', '--max-time', '40', page], timeout=45).decode()
        saved.write_text(content)
        videos = re.findall(r'data-video="([^"]+)"', content)
        if not videos:
            raise ValueError('No official film video found')
        url = html.unescape(videos[0])
        with yt_dlp.YoutubeDL({'noplaylist': True, 'noprogress': True,
                'retries': 2, 'socket_timeout': 30, 'max_filesize': MAX_FILE,
                'format': 'bv[width<=1920][ext=mp4][filesize<350M]+ba[ext=m4a]/bv[width<=1920][ext=mp4][filesize_approx<350M]+ba[ext=m4a]/b[width<=1920][filesize<350M]',
                'merge_output_format': 'mp4', 'progress_hooks': [guard],
                'outtmpl': str(DEST / (slug + '.%(ext)s'))}) as ydl:
            ydl.download([url])
        result = dict(slug=slug, page=page, url=url, state='downloaded')
    except Exception as exc:
        result = dict(slug=slug, page=page, state='failed', error=str(exc))
    (DEST / f'{slug}.download.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)
    return result

if __name__ == '__main__':
    print('Limits: 350 MiB/file, 6 GiB collection, 8 GiB free-space reserve', flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(download, FILMS))
