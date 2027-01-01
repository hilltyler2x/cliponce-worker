import json,sys,cv2,numpy as np,time
from pathlib import Path
from cliponce import render, faces, clean
from cliponce.common import log
T=json.load(open('face_test.json')); k,n=int(sys.argv[1]),int(sys.argv[2])
o=Path('ft'); o.mkdir(exist_ok=True)
for i,(b,slug,st,what) in enumerate(T):
    if i%n!=k: continue
    try:
        f=render.download_section(f"https://clips.twitch.tv/{slug}",0,60,o/f"s{i}",timeout=240)
        c=cv2.VideoCapture(str(f)); dur=min(20,c.get(7)/c.get(5)); fw,fh=c.get(3),c.get(4)
        ass=o/f"{i}.ass"; render.build_ass([],0,dur,"TEST TITLE HERE","",ass)
        res='ok'; out=o/f"o{i}.mp4"
        try: render.render(f,ass,out,dur,need_face=True,real_life=(b!='main'))
        except Exception as e: res=type(e).__name__+' '+str(e)[:80]
        log('RESULT',i,b,slug,st,res,f"{fw:.0f}x{fh:.0f}",what)
        row=[]
        for v,nn in ((f,2),(out,3)):
            if not Path(v).exists(): continue
            c=cv2.VideoCapture(str(v)); N=c.get(7)
            for j in range(nn):
                c.set(1,int(min(N, dur*c.get(5))*(j+.5)/nn)); ok,fr=c.read()
                if ok: row.append(cv2.resize(fr,(int(fr.shape[1]*400/fr.shape[0]),400)))
        im=np.hstack(row); cv2.putText(im,f"{i} {b} {st} {res[:40]}",(5,20),0,.6,(0,255,0),2); cv2.imwrite(str(o/f"sheet{i:02d}.jpg"),im)
    except Exception as e: log('RESULT',i,b,slug,'ERR',str(e)[-200:])
    for p in list(o.glob(f"s{i}.*"))+list(o.glob(f"o{i}.mp4")): p.unlink()
