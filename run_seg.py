"""One submission, one watcher. Use --dry-run to verify without submitting."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid

import gen_videos_tps as g
import watch
from tps_project import CONFIG, LOGS, PROJECT, HERE, PYTHON, current, progress, read, save, digest

JOBS=LOGS/'jobs'

def prepare(n, replay=False):
    prompts=g.parse_prompts()
    if replay:
        cfg=read(CONFIG/'history'/f'V{n:02d}.json').get('replay')
        if not cfg: raise ValueError('No complete historical request for this segment')
    else:
        cfg=g.validate(g.plan(prompts,n))
    tl=g.build_timeline(prompts,[n],cfg)
    prefix='tps_ep001_v%02d_'%n+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]
    wf=g.build_workflow(json.dumps(tl,ensure_ascii=False),prefix,cfg['frames'],cfg['seed'])
    if not any(v['class_type']=='MiniMaxH3Director' for v in wf.values()):
        raise ValueError('director missing')
    for v in wf.values():
        for link in v['inputs'].values():
            if isinstance(link,list) and len(link)==2 and isinstance(link[0],str) and link[0] not in wf:
                raise ValueError(f'dangling workflow link {link}')
    return cfg,prefix,wf

def archive(job,result):
    import av
    if len(result['files'])!=1: raise ValueError('expected one video')
    src=Path(result['files'][0])
    cfg=job['config']
    n=cfg['segment']
    with av.open(str(src)) as c:
        v=c.streams.video[0]
        a=c.streams.audio[0]
        frames=sum(1 for _ in c.decode(video=0))
        if [v.width,v.height]!=cfg['canvas'] or v.average_rate!=cfg['fps'] or abs(frames-cfg['frames'])>1:
            raise ValueError(f'output mismatch: {v.width}x{v.height}, {frames} frames')
        if a.duration and abs(float(a.time_base*a.duration)-frames/cfg['fps'])>.1:
            raise ValueError('audio/video length mismatch')
        meta=dict(size=cfg['canvas'],fps=cfg['fps'],actual_frames=frames,video_seconds=round(frames/cfg['fps'],6),
                  container_seconds=c.duration/1e6,audio=a.codec_context.name)
    dst=PROJECT/'videos'/f"EP001-V{n:02d}-{job['prefix'][-22:]}-原片.mp4"
    dst.parent.mkdir(parents=True,exist_ok=True)
    if not dst.exists():
        shutil.copy2(src,dst)
    h=digest(src)
    if digest(dst)!=h:raise ValueError('archive checksum mismatch')
    row=dict(segment=n,file=dst.name,sha256=h,status='rendered',review='pending',
             date=str(datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).date()),**meta)
    from speech_check import evidence
    job['speech_check']=evidence(dst,cfg)
    job.update(row=row,raw_file=str(src),workspace_artifact=str(dst),
               tail_frame=str(Path(result['checks'][0]['directory'])/'tail.png'),status='pending_review')
    existing=next((r for r in current()['segments'] if r['segment']==n),None)
    if not existing:
        progress(row)
    elif existing['sha256']!=h:
        save(LOGS/'candidates'/(job['prompt_id']+'.json'),row)
    save(CONFIG/'runs'/f"{job['prefix']}.json",cfg)

def monitor(job,path):
    result=watch.wait(job['prompt_id'],prefix=job['prefix'])
    job['watch']=result
    if result['status']!='DONE':
        job['status']=result['status']
        save(path,job)
        return 1
    try:
        archive(job,result)
    except Exception as e:
        job.update(status='ARCHIVE_FAILED',error=str(e))
        save(path,job)
        raise
    save(path,job)
    print('PENDING_REVIEW',job['workspace_artifact'])
    return 0

def accept(path,job,notes):
    row=job['row']
    if job['status']!='pending_review' or digest(Path(job['workspace_artifact']))!=row['sha256']:
        raise ValueError('not pending review or changed file')
    old=next((s for s in current()['segments'] if s['segment']==row['segment']),None)
    if old and old['sha256']!=row['sha256']:
        row['supersedes']=old.get('supersedes',[])+[dict(file=old['file'],sha256=old['sha256'])]
    row['review']='accepted'
    job.update(status='accepted',verification=notes)
    progress(row)
    save(path,job)
    from edit_ready import build
    build(current()['segments'])
    return 0

def run(args):
    n=args.segment
    if args.resume or args.accept:
        pid=args.resume or args.accept
        if not re.fullmatch(r'[\w-]+',pid):raise ValueError('invalid ID')
        path=JOBS/(pid+'.json')
        job=read(path)
        if job['config']['segment']!=n:raise ValueError('ID belongs to another segment')
        if args.accept:return accept(path,job,args.notes)
        if job['status'] in ('pending_review','accepted'):
            print(job['status'],job['workspace_artifact'])
            return 0
        return monitor(job,path)
    cfg,prefix,wf=prepare(n,args.replay)
    if args.dry_run:
        print('DRY RUN',n,cfg['frames'],cfg['speakers'],len(cfg['references']))
        return 0
    rows=current()['segments']
    if any(r['segment']==n for r in rows) and not args.retake:
        raise ValueError('segment already rendered, use --retake for a separate candidate')
    if not args.retake and any(r.get('review')=='pending' for r in rows):
        raise ValueError('review pending, use --accept after inspection or --retake for a new candidate')
    if g.api_get('/prompt')['exec_info']['queue_remaining']:
        raise RuntimeError('ComfyUI queue busy')
    job=dict(prefix=prefix,config=cfg,status='submitting')
    save(CONFIG/'runs'/(prefix+'.json'),cfg)
    res=g.api_post('/prompt',{'prompt':wf,'client_id':g.CLIENT_ID})
    pid=res.get('prompt_id')
    if not pid or res.get('node_errors'):raise RuntimeError(str(res)[:650])
    path=JOBS/(pid+'.json')
    job.update(status='queued',prompt_id=pid)
    save(path,job)
    print('SUBMITTED',pid,prefix,flush=True)
    return monitor(job,path)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('segment',type=int,choices=range(1,26))
    p.add_argument('--retake',action='store_true')
    p.add_argument('--replay',action='store_true')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--dry-run',action='store_true')
    group.add_argument('--resume',metavar='ID')
    group.add_argument('--accept',metavar='ID')
    p.add_argument('--notes',default='')
    args=p.parse_args()
    try:
        if args.dry_run:return run(args)
        import av, numpy, PIL
        if not watch.PROBE.is_file():raise RuntimeError('probe.py missing')
        LOGS.mkdir(parents=True,exist_ok=True)
        with (LOGS/'runner.lock').open('a+b') as lock:
            if os.name=='nt':
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return run(args)
    except Exception as ex:
        print('ERROR',ex,file=sys.stderr)
        return 1

if __name__=='__main__':
    sys.exit(main())
