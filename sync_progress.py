"""Export a redacted local snapshot. Never uploads or stages anything."""
from pathlib import Path
import argparse
import datetime
import json
import os
import re
from tps_project import ROOT, HERE, INDEX, PROJECT, current, digest, save

def export(dest):
    data=current()
    if not data['segments']:raise ValueError('missing episode index')
    clean={k:data[k] for k in ('project','episode','as_of','timezone','generated','total','next_segment','video_frames')}
    clean['segments']=[]
    for row in data['segments']:
        src=PROJECT/'videos'/row['file']
        if src.parent.resolve()!=(PROJECT/'videos').resolve() or digest(src)!=row['sha256']:
            raise ValueError(f"missing or changed source V{row['segment']}")
        allowed=('segment','file','sha256','size','fps','actual_frames','video_seconds','container_seconds',
                 'audio','status','review','log','notes','date')
        entry={k:row[k] for k in allowed if k in row}
        if 'supersedes' in row:
            entry['supersedes']=[{k:s[k] for k in ('file','sha256')} for s in row['supersedes']]
        if 'log' in entry and not re.fullmatch(r'(watch|gen)-[\d_]+\.log',entry['log']):
            raise ValueError('unexpected log name')
        clean['segments'].append(entry)
    if re.search(r'(?i)[a-z]:[\\/]|github_pat_|ghp_|Bearer |/Users/|/home/', json.dumps(clean,ensure_ascii=False)):
        raise ValueError('private metadata detected')
    for item in clean['segments']:
        if 'log' in item and not (dest/'tps/logs/EP001'/item['log']).is_file():
            item.pop('log')
    save(dest/'tps/logs/EP001/EP001.json',clean)
    nxt=clean['next_segment']
    text=['# EP001 制作进度','',f"已生成 {clean['generated']}/{clean['total']} 段。"+
          (f'下一段 V{nxt:02d}。' if nxt else '已全部生成，等待整集验收。'),
          '','生成、剪辑和终审分别记录。下表按视频流计算，原片尚未扣除剪辑入点。','',
          '| 段 | 工作版本 | 帧 | 秒 | 复核 |','|---|---|---:|---:|---|']
    for s in clean['segments']:
        text.append(f"| V{s['segment']:02d} | {s['file']} | {s['actual_frames']} | {s['video_seconds']:.3f} | {s.get('notes',s['review'])} |")
    path=dest/'tps/logs/EP001/进度.md'
    path.write_text('\n'.join(text)+'\n',encoding='utf-8')
    print(path)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=ROOT.parent/'novel-drama-project')
    args=parser.parse_args()
    if not (args.repo/'.git').exists() or args.repo.resolve()==ROOT.resolve():
        parser.error('choose a separate Git checkout')
    export(args.repo)
