import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import optimize as app


class CourseTests(unittest.TestCase):
    def setUp(self):
        self.cfg=app.read(app.ROOT/'course.json')
        self.cfg['audit']=[0,21,25,30]
        self.src=app.ROOT/self.cfg['sources'][0]

    def sample(self):
        surfaces=[dict(id=i,glass='X' if i%2 else '',thick=3.5,edge=2.0) for i in range(1,15)]
        surfaces.append(dict(id=15,glass='',thick=10.,edge=10.))
        fields=[dict(angle=a,s=.4,t=.41,distortion=.3) for a in self.cfg['audit']]
        return dict(fields=fields,surfaces=surfaces,efl=38,total=59,back=10,status='')

    def test_threshold_inclusive(self):
        r=app.evaluate(self.sample(),self.cfg,15.2)
        self.assertEqual(r['issues']+r['process'],[])

    def test_dip_between_original_fields(self):
        q=self.sample()
        q['fields'][2]['t']=.399
        r=app.evaluate(q,self.cfg,15.2)
        self.assertEqual((r['issues'],r['angle'],r['axis']),(['MTF'],25,'T'))

    def test_bad_geometry_and_rank(self):
        good=app.evaluate(self.sample(),self.cfg,15.2)
        bad=self.sample()
        bad['surfaces'][0]['edge']=.01
        bad['surfaces'][-1]['thick']=bad['back']=9.8
        bad['total']=58.8
        bad=app.evaluate(bad,self.cfg,15.2)
        self.assertIn('后截距',bad['issues'])
        self.assertTrue(bad['process'])
        self.assertLess(app.rank(good),app.rank(bad))

    def test_missing_fields_fail_closed(self):
        q=self.sample()
        q['fields'].pop()
        with self.assertRaises(ValueError):
            app.evaluate(q,self.cfg,15.2)

    def test_extended_field_13_is_checked_in_import_and_audit(self):
        from audit import audit
        from zemax import defaults
        root=app.ROOT/'workspace/tasks/20261226-161709-457692-48c36a'
        for name in ('r00005','r00007'):
            file=root/name/'lens-s1.zmx'
            self.assertEqual(app.inspect_lens(file,True,True),15.2)
            row=audit(app.read(file.with_suffix('.json')),defaults(),file)
            self.assertFalse(any('原半视场' in x for x in row['review']))
        with tempfile.TemporaryDirectory() as tmp:
            copy=Path(tmp)/'lens.zmx'
            source=app.text(file)
            record='FEFD 0 30 1 0 0 0 0 0'
            for edit in ('','FEFD 0 29 1 0 0 0 0 0','FEFD 1 30 1 0 0 0 0 0','FEFD 0 30 1 0 0 0 0 .1'):
                copy.write_text(source.replace(record,edit),encoding='utf16')
                with self.assertRaises(ValueError):
                    app.inspect_lens(copy,True,True)

    def test_forbid_aspheres(self):
        self.assertAlmostEqual(app.inspect_lens(self.src),15.2)
        with tempfile.TemporaryDirectory() as tmp:
            for replacement in ['TYPE EVENASPH','TYPE STANDARD\n  CONI -0.1','TYPE STANDARD\n  CONI 0 1']:
                p=Path(tmp)/'test.zmx'
                p.write_text(app.text(self.src).replace('TYPE STANDARD',replacement,1),encoding='utf16')
                with self.assertRaises(ValueError):
                    app.inspect_lens(p)

    def test_default_job_has_material_choices(self):
        cfgfile=app.ROOT/'course.json'
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'ROOT',Path(tmp)):
            cfg=app.read(app.prepare(cfgfile,[])/'job.json')
            self.assertEqual(len(cfg['stages']),6)
            self.assertIn('H-K9L',cfg['glassNames'])
            self.assertEqual(len(cfg['glassNames']),len(cfg['glassData']))

    def test_all_course_files_auditable(self):
        inputs=list(self.src.parent.glob('*.zmx'))
        self.assertGreaterEqual(len(inputs),7)
        for f in inputs:
            self.assertAlmostEqual(app.inspect_lens(f,audit=True),15.2)
        with self.assertRaises(ValueError):
            app.inspect_lens(self.src.parent/'初始第二版6.zmx')

    def test_invalid_mtf_does_not_pass(self):
        q=self.sample()
        q['fields'][1]['s']=float('nan')
        with self.assertRaises(ValueError):
            app.evaluate(q,self.cfg,15.2)

    def test_validation_keeps_earlier_candidate(self):
        a,b=self.sample(),self.sample()
        a['fields'][-1]['t']=.36
        b['fields'][-1]['t']=.32
        rows=[app.evaluate(r,self.cfg,15.2) for r in [a,b]]
        self.assertIs(min(rows,key=app.rank),a)

    def test_restart_only_runs_remaining_stages(self):
        cfgfile=app.ROOT/'course.json'
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'ROOT',Path(tmp)):
            with self.assertRaises(ValueError):
                app.prepare(cfgfile,[],start=6)
            cfg=app.read(app.prepare(cfgfile,[self.src],start=6)/'job.json')
            self.assertEqual(cfg['start'],6)
            self.assertEqual(cfg['stages'],self.cfg['stages'][-1:])
            self.assertNotIn('glassData',cfg)

    def test_batch_and_fixed(self):
        initial=app.digest(self.src)
        cfgfile=app.ROOT/'course.json'
        with tempfile.TemporaryDirectory() as tmp, patch.object(app,'ROOT',Path(tmp)):
            folder=app.prepare(cfgfile,[self.src,self.src],fixed=True)
            cfg=app.read(folder/'job.json')
            self.assertFalse(any(s.get('fitGlass') for s in cfg['stages']))
            self.assertEqual(len(cfg['inputs']),2)
            self.assertEqual(len(cfg['audit']),31)
            self.assertEqual(app.digest(folder/'seed01.zmx'),initial)
            self.assertNotEqual(app.prepare(cfgfile,[self.src],audit=True),folder)
        self.assertEqual(app.digest(self.src),initial)


if __name__=='__main__':
    unittest.main()
