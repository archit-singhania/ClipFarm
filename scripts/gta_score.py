"""Generate original short instrumental arrangements. No external samples."""
import wave
from pathlib import Path
import numpy as np

RATE=32000
SCORES=[
    ("Ocean glass",98,38,[0,-2,-5,-2]),("Sunroof",108,33,[0,3,5,-2]),
    ("Pineapple soda",106,35,[0,-2,3,5]),("Marina lights",112,36,[0,-4,-2,-5]),
    ("After hours",92,37,[0,-5,-2,-4]),("Last exit",124,33,[0,0,3,-2]),
    ("Lowrider",96,34,[0,5,3,-2]),("Slipstream",132,38,[0,-2,0,3]),
    ("City grid",128,35,[0,0,5,3]),("Westbound",100,36,[0,-5,3,5]),
    ("Blue horizon",86,38,[0,3,-2,-5]),("Skyline",118,37,[0,-4,-5,-2]),
]
def render(index,path):
    rng=np.random.default_rng(140+index)
    name,bpm,key,prog=SCORES[index]
    beat=60/bpm
    # Render extra bars for varying the in-point of each edit.
    total=int(80*RATE)
    mix=np.zeros((total,2))
    def add(t,sound,pan=0):
        start=round(t*RATE)
        if start>=total:return
        a=sound[:total-start]
        mix[start:start+len(a)]+=a[:,None]*np.array([1-pan,1+pan])
    def axis(d):return np.arange(round(RATE*d))/RATE
    def freq(m):return 440*2**((m-69)/12)
    def tone(note,d,kind):
        t=axis(d)
        p=2*np.pi*freq(note)*t
        if kind=='bass':
            return .34*np.tanh(1.5*np.sin(p)+.4*np.sin(2*p)+.12*np.sin(3*p))*np.minimum(t*100,1)*np.minimum((d-t)*16,1)
        if kind=='pad':
            return .043*(np.sin(p)+np.sin(p*.997)+.27*np.sin(p*2))*np.minimum(t*4,1)*np.minimum((d-t)*2.5,1)*(.72-.28*np.cos(t*2*np.pi/beat))
        return .16*np.sin(p+.7*np.sin(p*2)*np.exp(-12*t))*np.exp(-6*t)*np.minimum(t*300,1)*np.minimum((d-t)*34,1)
    t=axis(.38)
    kick=.74*np.sin(2*np.pi*(49*t+3.5*(1-np.exp(-47*t))))*np.exp(-11*t)
    t=axis(.20)
    clap=(rng.normal(size=len(t))*.135+.17*np.sin(2*np.pi*184*t))*np.exp(-21*t)
    t=axis(.14)
    hat=np.diff(rng.normal(size=len(t)+1))*.058*np.exp(-44*t)
    top=[0,3,7,10,12,15,19]
    motif=rng.choice([1,2,3,4,5],8)
    fast=bpm>=116
    for bar in range(int(80/(4*beat))+1):
        start=bar*4*beat
        root=key+prog[bar%4]
        fill=bar%8==7
        brk=bar%16==11
        if not brk:
            for k in ([0,1,2,3] if fast else [[0,1.5,2.75],[0,.75,2,3.5],[0,1.75,2.5,3.25]][index%3]):
                add(start+k*beat,kick)
            for k in [1,3]:
                add(start+k*beat,clap)
                add(start+k*beat+.018,clap*.37,-.21)
            for k in range(8):
                add(start+k*.5*beat+.012*(k%2),hat*(1 if k%2 else .42),(-1)**k*.25)
            if fill:
                for k in range(4):add(start+(3.5+k*.125)*beat,hat*.8,k*.13)
            for k,d,j in [(0,1.3,0),(1.5,.44,12),(2,.84,0),(3.25,.61,7 if fill else 0)]:
                add(start+beat*k,tone(root+j,d*beat,'bass'))
        for i,interval in enumerate([12,15 if prog[bar%4] in (0,5) else 16,19,26]):
            add(start,tone(root+interval,4.3*beat,'pad'),(-1)**i*.34)
        seq=[[0,.75,1.5,2.5,3.25],[.5,1.25,1.75,2,3.5],[0,1,1.5,2.75,3]][(index+bar//4)%3]
        if bar%8 in (3,7):seq=seq[:3]
        for i,k in enumerate(seq):
            j=motif[(i+bar%4)%8]
            note=key+24+top[j]-(12 if bar%16>11 else 0)
            pluck=tone(note,.65,'pluck')*(.75 if i%2 else 1.0)
            add(start+k*beat,pluck,.12)
            add(start+(k+.75)*beat,pluck*.26,-.42)
            add(start+(k+1.5)*beat,pluck*.12,.46)
    a=np.tanh(mix*1.18)
    with wave.open(str(path),'wb') as out:
        out.setnchannels(2);out.setsampwidth(2);out.setframerate(RATE)
        out.writeframes((a*31000).astype('<i2').tobytes())
if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]/'data/gta-work/scores'
    root.mkdir(exist_ok=True,parents=True)
    for i,(name,*_) in enumerate(SCORES):
        render(i,root/(name+'.wav'))
        print(name,flush=True)
