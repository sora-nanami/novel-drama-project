"""Wait for one ComfyUI prompt. --once is a read-only query."""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from tps_project import BASE, OUTPUT, PYTHON, ROOT, HERE, save

OUT_DIR = str(OUTPUT)
SEG_EXPORT = str(OUTPUT/'minimax_seg_export')
PROBE = HERE/'probe.py'

def api_get(path):
    with urllib.request.urlopen(BASE+path, timeout=30) as r:
        return json.load(r)

def queue_ids(q):
    return [i[1] for key in ('queue_running','queue_pending')
            for i in q.get(key,[]) if isinstance(i,list) and len(i)>1]

def snapshot(pid):
    item = api_get('/history/'+pid).get(pid)
    if item is None:
        q = api_get('/queue')
        for name in ('running','pending'):
            if pid in queue_ids({'queue_'+name:q.get('queue_'+name,[])}):
                return name, {}
        return 'unknown', {}
    st = item.get('status',{})
    if st.get('status_str') in ('error','failed','interrupted') or any(
            msg[0] in ('execution_error','execution_interrupted') for msg in st.get('messages',[]) if msg):
        return 'error', {'reason':str(st)[:550]}
    if st.get('completed') is False:
        return 'running', {}
    outputs, segments = [], []
    for o in item.get('outputs',{}).values():
        for k in ('videos','gifs','images'):
            for v in o.get(k,[]):
                p = (OUTPUT/v.get('subfolder','')/v.get('filename','')).resolve()
                if (v.get('type','output')=='output' and p.is_relative_to(OUTPUT.resolve())
                    and p.suffix.lower() in ('.mp4','.mov','.mkv','.webm')):
                    outputs.append(str(p))
        for s in o.get('text',[]):
            for line in str(s).splitlines():
                m = re.fullmatch(r'Segment \d+/\d+: mp4 saved → (.+\.mp4)',line.strip())
                if m:
                    p = Path(m[1]).resolve()
                    if p.is_relative_to(Path(SEG_EXPORT).resolve()):
                        segments.append(str(p))
    return 'done',dict(outputs=list(dict.fromkeys(outputs)),segments=list(dict.fromkeys(segments)))

def probe_video(src, dest):
    exe = PYTHON if Path(PYTHON).is_file() else sys.executable
    r = subprocess.run([exe,'-X','utf8','-B',str(PROBE),str(src),str(dest)],
                       capture_output=True,encoding='utf-8',timeout=300)
    if r.returncode or not (dest/'tail.png').is_file() or not list(dest.glob('f_*.png')):
        raise RuntimeError((r.stderr or r.stdout or 'missing frames')[-550:])
    return ' | '.join(r.stdout.splitlines())

def wait(pid, project='tps', timeout=14400, interval=30, retries=6, prefix=None):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',pid):
        raise ValueError('invalid prompt id')
    home = ROOT/project
    logs = home/'logs'
    logs.mkdir(parents=True,exist_ok=True)
    start = time.monotonic()
    tag = time.strftime('%Y%m%d_%H%M%S')+'_'+pid[:12]
    log = logs/f'watch-{tag}.log'
    def beat(status, **fields):
        now = time.time()
        record = dict(prompt_id=pid,status=status,log=str(log),updated=now,
                      elapsed=round(time.monotonic()-start),**fields)
        line = f"[{time.strftime('%H:%M:%S')}] {status} elapsed={record['elapsed']}s "+json.dumps(fields,ensure_ascii=False)
        with log.open('a',encoding='utf-8') as f:
            f.write(line+'\n')
        save(logs/'tasks'/(pid+'.json'),record)
        save(logs/'state.json',record)
        print(line,flush=True)
        return record
    beat('START')
    failures = 0
    while time.monotonic()-start < timeout:
        try:
            status,info = snapshot(pid)
        except (OSError,ValueError,TimeoutError) as e:
            status,info='poll_fail',dict(reason=str(e)[:350])
        if status=='error':
            return beat('ERROR',**info)
        if status=='done':
            sources=info.get('segments') or [p for p in info.get('outputs',[]) if not prefix or Path(p).name.startswith(prefix)]
            if not sources or not all(Path(p).is_file() and Path(p).stat().st_size for p in sources):
                status='missing_output'
            else:
                checks=[]
                for i,src in enumerate(sources,1):
                    dest=home/'check'/f'{tag}_seg{i}'
                    try:
                        summary=probe_video(src,dest)
                    except Exception as ex:
                        return beat('PROBE_FAILED',reason=str(ex)[:650],files=sources)
                    checks.append(dict(directory=str(dest),probe=summary))
                return beat('DONE',files=sources,checks=checks)
        failures = failures+1 if status in ('unknown','poll_fail','missing_output') else 0
        if failures>=retries:
            return beat('FAILED',reason=status,detail=info)
        beat(status.upper(),**info)
        time.sleep(max(0,min(interval,timeout-(time.monotonic()-start))))
    return beat('TIMEOUT')

def main():
    pa=argparse.ArgumentParser(description=__doc__)
    pa.add_argument('pid',nargs='?')
    pa.add_argument('--proj',choices=['tps','df','dlc'],default='tps')
    pa.add_argument('--once',action='store_true')
    pa.add_argument('--timeout',type=int,default=14400)
    a=pa.parse_args()
    try:
        ids=[a.pid] if a.pid else queue_ids(api_get('/queue'))
        if len(ids)!=1:
            print('队列空闲' if not ids else '有多项任务，请指定 prompt_id')
            return 0 if not ids and a.once else 2
        if a.once:
            status,info=snapshot(ids[0])
            print(ids[0],status,info)
            if status=='done':
                files=info['segments'] or info['outputs']
                return 0 if files and all(Path(p).is_file() for p in files) else 1
            return int(status not in ('running','pending'))
        return int(wait(ids[0],a.proj,a.timeout)['status']!='DONE')
    except Exception as ex:
        print('ERROR',ex,file=sys.stderr)
        return 1

if __name__=='__main__':
    sys.exit(main())
