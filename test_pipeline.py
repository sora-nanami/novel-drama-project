"""Offline tests. No prompt submission."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
import watch
import run_seg
import gen_videos_tps as g
from tps_project import read,PROJECT,CONFIG,current

class MonitorTests(unittest.TestCase):
    def simulate(self,side,limit=2):
        with tempfile.TemporaryDirectory() as d,patch.object(watch,'ROOT',Path(d)),\
             patch.object(watch,'snapshot',side_effect=side),contextlib.redirect_stdout(io.StringIO()):
            result=watch.wait('test',interval=0,retries=limit)
            self.assertEqual(read(Path(d)/'tps/logs/state.json'),result)
            self.assertEqual(read(Path(d)/'tps/logs/tasks/test.json'),result)
            return result
    def test_errors(self):
        self.assertEqual(self.simulate([('error',{})])['status'],'ERROR')
        for s in [('done',dict(outputs=[],segments=[])),('unknown',{}),OSError('offline')]:
            self.assertEqual(self.simulate([s,s])['status'],'FAILED')
    def test_cli_error(self):
        with patch.object(watch,'wait',return_value={'status':'ERROR'}),patch.object(sys,'argv',['watch.py','pid']):
            self.assertEqual(watch.main(),1)
    def test_timeout(self):
        with tempfile.TemporaryDirectory() as d,patch.object(watch,'ROOT',Path(d)),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(watch.wait('test',timeout=0)['status'],'TIMEOUT')
    def test_read_only(self):
        with patch.object(watch,'snapshot',return_value=('running',{})),patch.object(sys,'argv',['watch.py','pid','--once']),patch.object(watch,'save') as save,contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(watch.main(),0)
            save.assert_not_called()
    def test_failure_in_probe(self):
        with patch.object(watch,'probe_video',side_effect=ValueError('oops')):
            r=self.simulate([('done',dict(segments=[__file__]))])
            self.assertEqual(r['status'],'PROBE_FAILED')
    def test_queue_fallback(self):
        with patch.object(watch,'api_get',return_value={'queue_pending':[[2,'test']]}):
            self.assertEqual(watch.snapshot('test')[0],'pending')
    def test_history(self):
        history={'test':dict(outputs={'o':dict(images=[{'filename':'seg.mp4'},{'filename':'../escape.mp4'}])})}
        with patch.object(watch,'api_get',return_value=history):
            self.assertEqual(len(watch.snapshot('test')[1]['outputs']),1)
    @unittest.skipUnless((PROJECT/'videos').exists(),'local assets required')
    def test_actual_probe_recovery(self):
        f=PROJECT/'videos'/current()['segments'][-1]['file']
        r=self.simulate([OSError('offline'),('running',{}),('done',dict(segments=[str(f)]))])
        self.assertEqual(r['status'],'DONE')
        self.assertIn('fps',r['checks'][0]['probe'])

@unittest.skipUnless(Path(g.MD).exists(),'TPS local workspace required')
class EpisodeTests(unittest.TestCase):
    def test_preflight(self):
        with patch.object(g,'api_post',side_effect=AssertionError()):
            for n in range(1,26):
                cfg,_,wf=run_seg.prepare(n)
                self.assertEqual(cfg['segment'],n)
                self.assertEqual(cfg['speakers'],{18:['S2'],22:['S3'],23:[],24:[]}.get(n,cfg['speakers']))
                self.assertEqual(len([v for v in wf.values() if v['class_type']=='MiniMaxH3Director']),1)
            self.assertEqual((g.FRAMES[7],g.CUT_FRAMES[7]),(192,243))
            self.assertEqual((g.FRAMES[24],g.CUT_FRAMES[24]),(226,141))
            self.assertEqual(sum(g.CUT_FRAMES.values()),5463)
    def test_replay(self):
        for n in range(11,17):
            cfg,_,_=run_seg.prepare(n,True)
            logged=read(CONFIG/'history'/f'V{n:02d}.json')['recorded']
            self.assertEqual(cfg['prompt'],logged['prompt'])
            self.assertEqual(cfg['voice_references'],logged['voice_references'])
    def test_broken_cfg(self):
        cfg=run_seg.prepare(18)[0]
        for bad in (dict(frames=210),dict(hashes={}),dict(prompt=cfg['prompt'].replace('<Audio 1>','<Audio 3>'))):
            with self.assertRaises(ValueError):g.validate({**cfg,**bad})

if __name__=='__main__':
    unittest.main()
