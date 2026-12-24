import json, os, sys
from cliponce import dislikes as D, judge, page_judge
from cliponce.common import load, log, run
import dislike_review as R
from live import transcribe
q={x['id']:x for x in load('queue.json',[])}
def get(cid):
    f=f'/tmp/{cid}.mp4'; run(['curl','-sSL','--fail','-o',f,q[cid]['url']]); return f
which=os.environ['PART']
T='2026-12-22_tw_hillty1er_o2953915125_685_3e0e2f'; C='2026-12-24_tw_TeaWithMandy_TacitTemperedAntelop'; P='2026-12-23_tw_Peter_FragileVivaciousFung'
if which=='review':
    for cid,rs,n in ((T,['nothing'],''),(T,[],''),(C,['not_funny'],'they just stand there')):
        data={}; D.mark(list(q.values()),data,cid,rs,n); log('REVIEW',cid,rs,json.dumps(R.review(get(cid),{**data[cid],'id':cid}),ensure_ascii=False))
else:
    data={}; D.mark(list(q.values()),data,C,['nothing'],'they just stand there'); D.mark(list(q.values()),data,P,['not_funny'],'just a normal crash')
    rem=D.bad_picks('default',data=data); log(rem)
    for cid in os.environ['IDS'].split():
        f=get(cid); L=R_len=float(run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',f]).stdout.strip().rstrip(',')); cues=transcribe(f)
        for name,r in (('plain',''),('taught',rem)):
            v=page_judge.watch(f,L,cues,None,r); log('VERDICT',name,cid,v['ok'],v['score'],v['why_not'],'| same:',(v.get('second_look') or {}).get('same_problem_as_removed'))
judge.stop()
