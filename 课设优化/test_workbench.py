"""Offline regression tests, including the archived 24-lens acceptance set."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import library
import search
from audit import audit, changes, geometry, rank, sign
from optimize import ROOT, read
from zemax import defaults


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = library.catalog()
        cls.base = next(r for r in cls.rows if r['kind']=='V0.1')
        cls.cfg = defaults()

    def find(self, suffix):
        return next(x for x in self.rows if x['name'].lower().endswith(suffix))

    def test_archives(self):
        self.assertGreaterEqual(len(self.rows),24)
        originals = self.rows[:24]
        self.assertEqual([sum(r['kind']==k for r in originals) for k in ('课设','诊断','V0.1')],[7,16,1])
        for r in originals:
            path = library.resolve_file(r)
            result = audit(read(path.with_suffix('.json')),self.cfg,path)
            self.assertEqual(result['valid'],r['valid'])
            self.assertEqual(len(result['fields']),31)
        self.assertEqual(self.find('调整初始结构1.zos')['duplicate'],self.find('新作1.zos')['id'])
        self.assertFalse(any(r['selected'] for r in originals if r['kind']=='诊断'))

    def test_power_flip_before_lens(self):
        a,b = self.find('新作2.zos'),self.find('新作3.zos')
        self.assertAlmostEqual(a['units']['tail']['power'],7.66,places=1)
        self.assertAlmostEqual(b['units']['tail']['power'],-7.25,places=1)
        self.assertGreater(b['units']['L7']['power'],15)
        self.assertIn('tail 光焦度反转',changes(a,b))
        self.assertIn('L8 弯曲方向改变',changes(self.find('第二版4.zmx'),self.find('新作8.zos')))
        self.assertEqual(sign(-.01,.1),'0')

    def test_virtual_and_split(self):
        self.assertEqual(self.find('第二版5.zmx')['virtual'],[13])
        self.assertEqual(self.find('第二版5.zmx')['count'],8)
        self.assertEqual(self.find('第二版6.zmx')['count'],9)
        self.assertEqual(self.find('反摄远物镜.zos')['virtual'],[1])
        self.assertEqual(self.find('反摄远物镜.zos')['units']['L1']['first'],2)

    def test_same_height(self):
        raw=read(ROOT/'runs/20261223-225820-747585/seed01-s6.json')
        rows=raw['surfaces']
        _,_,messages,_=geometry(rows,self.base['image'],self.cfg)
        self.assertAlmostEqual(rows[10]['minimum'],.36515,places=5)
        self.assertGreater(rows[10]['edge'],.5)
        self.assertEqual(len(messages),1)
        self.assertIn('11–12',messages[0])

    def test_unknown_and_collision(self):
        rows=copy.deepcopy(self.base['surfaces'])
        rows[0]['curvature']=2
        rows[1]['thick']=-.1
        errors,review,_,_=geometry(rows,self.base['image'],self.cfg)
        self.assertTrue(errors and review)
        self.assertIsNone(rows[0]['minimum'])
        self.assertFalse(self.find('调整初始结构.zos')['valid'])

    def test_locks(self):
        x=copy.deepcopy(self.base)
        x['units']['L7']['direction']='--'
        self.assertTrue(search.forbidden(self.base,x,search.options({'flip':False})))
        self.assertFalse(search.forbidden(self.base,x,search.options({})))
        x['units']['tail']['sign']='-'
        self.assertTrue(search.forbidden(self.base,x,search.options({'locks':{'tail':['sign']}})))
        opts=search.options({'locks':{'G3':['materials']}})
        route=search.route_for(self.base,0)
        job=search.make_job(self.base,route,opts,12,read(ROOT/'course.json')['stages'],self.cfg)
        self.assertEqual(job['fixedGlass'],[5,6])
        self.assertGreater(job['edgeExtra'][10],.15)

    def test_protected_pass_and_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.object(search,'resolve_file',return_value=library.resolve_file(self.base)):
                t=dict(records=[self.base],settings=search.options({}),events=[],
                       routes=[search.route_for(self.base,5)])
                route=t['routes'][0]
                for i in range(3):
                    r=copy.deepcopy(self.base)
                    r.update(id='candidate'+str(i),fingerprint=str(i))
                    if i==0:
                        r.update(passed=True,process=[],issues=[],worst=.41,penalty=0)
                    if i==1:
                        r['units']['tail']['sign']='-'
                    if i==2:
                        r.update(valid=False,errors=['相交'])
                    search.advance(t,root,route,self.base,r)
                self.assertEqual(t['firstPass'],t['best'])
                self.assertTrue((root/'first-pass.zmx').exists())
                self.assertEqual(len(t['routes']),2)
                self.assertTrue(route['orthogonal'])
                self.assertEqual(t['last'],'candidate1')
                self.assertLess(rank(t['records'][1]),rank(t['records'][2]))

    def test_isolation_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(search,'DATA',Path(tmp)):
            with patch.object(search,'resolve_file',return_value=library.resolve_file(self.base)):
                tasks=[search.new_task([self.base,self.base],{'seconds':60}) for _ in range(2)]
                self.assertNotEqual(tasks[0]['id'],tasks[1]['id'])
                self.assertEqual(len(tasks[0]['routes']),1)
                with patch.object(search,'Worker',side_effect=RuntimeError('模拟许可故障')):
                    search.Search(tasks[0]).run()
                self.assertEqual(tasks[0]['state'],'异常暂停')
                self.assertEqual(tasks[1]['state'],'暂停')
                self.assertEqual(tasks[0]['last'],tasks[0]['best'])
                self.assertEqual(tasks[0],read(Path(tmp)/'tasks'/tasks[0]['id']/'task.json'))

    def test_non_finite_is_rejected(self):
        raw=copy.deepcopy(self.base)
        raw['fields'][1]['height']=float('nan')
        with self.assertRaises(ValueError):
            audit(raw,self.cfg,library.resolve_file(self.base))


if __name__=='__main__':
    unittest.main()
