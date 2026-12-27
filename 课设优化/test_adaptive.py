"""Regression checks for a near-goal task that used to skip material search."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import search
from optimize import read
from zemax import DATA
from library import resolve_file

OLD = DATA/'tasks/20261224-154601-773742-6014c6'


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.old = read(OLD/'task.json')
        self.row = self.old['records'][-1]

    def test_near_goal_schedules_actual_substitution(self):
        self.assertLess(self.row['penalty'],1)
        with tempfile.TemporaryDirectory() as tmp,patch.object(search,'DATA',Path(tmp)):
            t=search.new_task([self.row],self.old['settings'])
            route=t['routes'][0]
            cfg=search.make_job(self.row,route,t['settings'],24,t['stages'],t['config'])
            self.assertTrue(cfg['stages'][0]['fitGlass'])
            self.assertTrue(cfg['replacements'])
            for i,g in cfg['replacements'].items():
                self.assertNotEqual(self.row['surfaces'][int(i)-1]['glass'],g)

    def diagnostic(self):
        from adaptive import diagnose
        folder=DATA/'diagnostics/20261224-155545-568842-8505fe/baseline'
        return diagnose(self.row,read(folder/'diagnosis.json'),folder)

    def test_measured_chromatic_shift(self):
        d=self.diagnostic()
        self.assertEqual((d['mode'],d['weak'],d['splitFC']),('color',1,60))
        self.assertAlmostEqual(d['zero']['t'][1],.227656,5)
        self.assertEqual(d['gain'],0)
        self.assertAlmostEqual(d['lateral'],-2.052,3)
        self.assertAlmostEqual(d['fcT'],-3.9654,3)
        self.assertIn('10',d['seidel'])

    def test_weak_point_overrides_small_improvements(self):
        from adaptive import history
        route={'stale':0}
        for n,r in enumerate(self.old['records'][1:],1):
            reasons=history(route,r,r,n*25,.4,2)
        self.assertTrue(any('30° T' in m for m in reasons))
        self.assertIn('gainPerMinute',route)
        self.assertEqual(len(route['trend']),6)

    def test_repeat_and_lock(self):
        r=self.row
        diag=self.diagnostic()
        route=dict(search.route_for(r,5),profile=diag)
        opts=search.options({})
        search.arm(route,r,opts)
        a=search.next_glass(r,route,opts)
        self.assertEqual(set(a['replace']),{'9','10'})
        route['tried'].append(a['combo'])
        b=search.next_glass(r,route,opts)
        self.assertNotEqual(a['combo'],b['combo'])
        self.assertEqual(set(b['replace']),{'5','6'})
        opts['locks']={'G3':['materials'],'L5':['materials']}
        for c in search.candidates(r,opts,diag):
            self.assertTrue(set(c['replace']).isdisjoint({'5','6','9'}))
        opts['fitGlass']=False
        self.assertIsNone(search.next_glass(r,route,opts))

    def test_do_not_accept_bad_diagnostic(self):
        from adaptive import diagnose
        folder=DATA/'diagnostics/20261224-155545-568842-8505fe/baseline'
        raw=read(folder/'diagnosis.json')
        raw['points'][10]['t'][0]=.9
        with self.assertRaises(ValueError):
            diagnose(self.row,raw,folder)
        raw['points'].pop()
        with self.assertRaises(ValueError):
            diagnose(self.row,raw,folder)

    def test_relaxed_branch_never_becomes_best(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp,patch.object(search,'DATA',Path(tmp)):
            task=search.new_task([self.row],{'fitGlass':False})
            engine=search.Search(task)
            route=task['routes'][0]
            parent=task['records'][0]
            route['probe']=dict(parent=parent['id'],folder='pair')
            worker=Mock()
            def execute(name,src,cfg):
                (engine.root/name).mkdir()
                return dict(copy.deepcopy(parent),worst=.6 if cfg['diagnosticBranch']=='relaxed' else .35,
                            total=60.94 if cfg['diagnosticBranch']=='relaxed' else 59.94)
            worker.run.side_effect=execute
            with patch.object(search,'resolve_file',return_value=resolve_file(self.row)), \
                    patch.object(search,'audit',side_effect=lambda r,c,p:r):
                for _ in range(2):
                    engine.potential(worker,route,{parent['id']:parent})
            self.assertEqual(len(task['records']),1)
            self.assertEqual(task['best'],parent['id'])
            self.assertNotIn('firstPass',task)
            self.assertAlmostEqual(task['probes'][0]['gain'],.25)
            a,b=[c.args[2] for c in worker.run.call_args_list]
            self.assertEqual(a['lengthMax'],b['lengthMax'])
            self.assertEqual(a['lengthMax'],60)
            self.assertAlmostEqual(b['stages'][0]['length']-a['stages'][0]['length'],1)

    def test_current_policy_reproduces_both_successful_jobs_without_timeout(self):
        from adaptive import materials
        folder=DATA/'tasks/20261224-160017-863333-7f919b'
        task=read(folder/'task.json')
        start,glass,passed,later=task['records']
        self.assertNotEqual(materials(start),materials(glass))
        self.assertTrue(passed['passed'] and later['passed'])
        self.assertEqual(task['best'],task['firstPass'])
        self.assertEqual(task['last'],later['id'])
        self.assertEqual(search.digest(folder/'first-pass.zmx'),passed['sha256'])
        self.assertEqual(self.old['records'][0]['sha256'],start['sha256'])
        route=search.route_for(start,5)
        route['profile']=task['diagnostics'][0]
        search.arm(route,start,task['settings'])
        replay=dict(task,records=[start],best=start['id'],bestRank=list(search.rank(start)),
                    events=[],routes=[route])
        for index,source,result in [(1,start,glass),(3,glass,passed)]:
            new=search.make_job(source,route,task['settings'],24,task['stages'],task['config'])
            old=read(folder/('r%05d'%index)/'job.json')
            for k in ('stages','replacements','quickFocus','refit','strategy','weakWave','targetField',
                      'targetAxis','audit','auditSample','edgeExtra','fixedGlass','catalogSHA256'):
                self.assertEqual(new.get(k),old.get(k),k)
            route['pendingGlass']=False
            with patch.object(search,'retain'):
                search.advance(replay,folder,route,source,copy.deepcopy(result))
            self.assertEqual(route['parent'],result['id'])

    def test_near_goal_disabled_does_not_substitute(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(search,'DATA',Path(tmp)):
            task=search.new_task([self.row],{'fitGlass':False})
            route=task['routes'][0]
            cfg=search.make_job(self.row,route,task['settings'],24,task['stages'],task['config'])
            self.assertNotIn('replacements',cfg)
            self.assertFalse(cfg['stages'][0]['fitGlass'])

    def test_no_weak_point_alarm_after_pass(self):
        from adaptive import history
        route={'stale':4}
        r=dict(self.row,passed=True)
        for i in range(5):
            self.assertEqual(history(route,r,r,25*i,.4,2),[])
