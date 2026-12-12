"""Build verified 720p editing copies. Originals and historical cuts stay intact."""
import argparse
import os
from fractions import Fraction
import av
import numpy as np
from PIL import Image
from tps_project import PROJECT, current, digest, save

def convert(src, dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    tmp = dst.with_suffix('.working.mp4')
    with av.open(str(src)) as c:
        if c.streams.video[0].average_rate!=24:
            raise ValueError('source must be 24 fps')
        images=c.decode(video=0)
        with av.open(str(tmp),'w') as output:
            video=output.add_stream('libx264',rate=24)
            video.width,video.height,video.pix_fmt=1280,720,'yuv420p'
            video.options={'crf':'16','preset':'veryfast'}
            audio=output.add_stream('aac',rate=48000)
            audio.layout='stereo'
            audio.bit_rate=192000
            count=0
            for f in images:
                img=f.to_image()
                h=round(img.width*9/16)
                if h>img.height: raise ValueError('unexpected aspect ratio')
                y=(img.height-h)//2
                im=img.crop((0,y,img.width,y+h)).resize((1280,720),Image.Resampling.LANCZOS)
                frame=av.VideoFrame.from_image(im)
                frame.pts=count
                frame.time_base=Fraction(1,24)
                for packet in video.encode(frame):output.mux(packet)
                count+=1
            for packet in video.encode(None):output.mux(packet)
            with av.open(str(src)) as a:
                res=av.AudioResampler(format='fltp',layout='stereo',rate=48000)
                samples=[r.to_ndarray() for f in a.decode(audio=0) for r in res.resample(f)]
                samples.extend(r.to_ndarray() for r in res.resample(None))
                data=np.concatenate(samples,axis=1)
            target=count*2000
            if abs(target-data.shape[1])>4800: raise ValueError('A/V drift >100ms')
            data=np.pad(data[:,:target],((0,0),(0,max(0,target-data.shape[1]))))
            for i in range(0,target,1024):
                af=av.AudioFrame.from_ndarray(np.ascontiguousarray(data[:,i:i+1024]),format='fltp',layout='stereo')
                af.sample_rate=48000
                af.pts=i
                af.time_base=Fraction(1,48000)
                for packet in audio.encode(af):output.mux(packet)
            for packet in audio.encode(None):output.mux(packet)
    with av.open(str(tmp)) as check:
        v,a=check.streams.video[0],check.streams.audio[0]
        if (v.width,v.height,v.average_rate,a.rate,a.channels)!=(1280,720,24,48000,2) or sum(1 for _ in check.decode(video=0))!=count:
            raise ValueError('editing copy failed verification')
        if abs(float(a.time_base*a.duration)-count/24)>.022: raise ValueError('audio duration mismatch')
    os.replace(tmp,dst)

def build(rows):
    folder=PROJECT/'剪映素材/EP001'
    manifest=[]
    for r in rows:
        src=PROJECT/'videos'/r['file']
        if digest(src)!=r['sha256']: raise ValueError('source changed '+str(src))
        dst=folder/('V%02d-%s.mp4'%(r['segment'],r['sha256'][:10]))
        if not dst.exists():convert(src,dst)
        manifest.append(dict(source=r['file'],source_sha256=r['sha256'],file=dst.name,sha256=digest(dst)))
        print(dst.name,flush=True)
    save(folder/'剪辑顺序.json',manifest)

if __name__=='__main__':
    build(current()['segments'])
