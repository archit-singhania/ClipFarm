import io
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from framefold.media import probe

folder = Path('data/cartoon-sources')
for slug in sys.argv[1:]:
    path = folder / (slug + '.mp4')
    info = probe(path)
    step = 40
    times = list(range(20, int(info['duration_ms']/1000)-25, step))
    rows = (len(times)+3)//4
    sheet = Image.new('RGB', (1024, rows*165), '#15151a')
    draw = ImageDraw.Draw(sheet)
    for i,t in enumerate(times):
        data = subprocess.check_output(['ffmpeg','-v','error','-ss',str(t),'-i',str(path),
            '-frames:v','1','-vf','scale=256:144','-f','image2pipe','-vcodec','mjpeg','-threads','1','-'])
        sheet.paste(Image.open(io.BytesIO(data)), ((i%4)*256, (i//4)*165))
        draw.text(((i%4)*256+8,(i//4)*165+146),str(t),fill='white')
    sheet.save(folder / (slug + '-sheet.jpg'))
    print(slug, info['duration_ms']/1000, flush=True)
