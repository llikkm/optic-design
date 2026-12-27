"""Regression tests using audited inputs and adversarial phase transitions."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import search
from adaptive import materials
from library import catalog
from strategy import metrics, phase_for, recovered, search_rank, select_route
from zemax import DATA, defaults, read


class StageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows=catalog()
        cls.a=next(r for r in rows if r['kind']=='V0.1')
        cls.b=next(r for r in rows if r['name']=='初始第二版2.zmx')
        cls.d=next(r for r in rows if r['name'].endswith('新作8.zos'))
        cls.cfg=defaults()

    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        change=patch.object(search,'DATA',self.root)
        change.start()
        self.addCleanup(change.stop)

    def new(self, *seeds, **kw):
        return search.new_task(list(seeds),dict({'seconds':300,'cycles':10},**kw))

    def job(self,t,idx=0):
        route=t['routes'][idx]
        parent=next(x for x in t['records'] if x['id']==route['parent'])
        return search.make_job(parent,route,t['settings'],24,t['stages'],t['config'])

    def commit(self,t,idx=0,**kw):
        route=t['routes'][idx]
        before=next(x for x in t['records'] if x['id']==route['parent'])
        row=copy.deepcopy(before)
        t['counter']+=1
        key='round'+str(t['counter'])
        row.update(id=key,parent=before['id'],fingerprint=key,replacement=None)
        row.update(kw)
        route['pendingGlass']=False
        search.advance(t,self.root,route,before,row)
        return row

    @staticmethod
    def field_values(value):
        return [dict(angle=i,t=value,s=value) for i in range(31)]

    def test_fresh_start_uses_quality_not_name_or_penalty(self):
        for row,phase in [(self.a,'polish'),(self.b,'rough'),(self.d,'balance')]:
            t=self.new(dict(row,name='anonymous',penalty=100))
            self.assertEqual(t['routes'][0]['phase'],phase)
        t=self.new(self.b)
        cfg=self.job(t)
        self.assertEqual(cfg['stages'][0]['method'],'Contrast')
        self.assertEqual(cfg['stages'][0]['cycles'],50)
        self.assertTrue(cfg['stages'][0]['fitGlass'])
        self.assertEqual(cfg['audit'],list(range(31)))
        self.assertEqual(cfg['auditSample'],4)
        self.assertNotIn('replacements',cfg)
        self.assertFalse(self.job(self.new(self.b,fitGlass=False))['stages'][0]['fitGlass'])
        self.assertEqual(self.job(self.new(self.b,locks={'G3':['materials']}))['fixedGlass'],[5,6])
        self.assertEqual(self.job(self.new(self.b,cycles=1))['stages'][0]['cycles'],1)

    def test_fixed_pupil_and_all_fields(self):
        a=dict(self.d,efl=38.5,fno=38.5/15.2)
        m=metrics(a,self.cfg)
        self.assertEqual(m,metrics(dict(a,fno=2.5),self.cfg))
        self.assertLess(m['size'],1)
        bad=metrics(dict(self.b,fields=self.field_values(.21)),self.cfg)
        good=metrics(self.b,self.cfg)
        self.assertLess(good['loss'],bad['loss'])
        self.assertAlmostEqual(good['median'],.445648,5)
        self.assertEqual(good['failed'],7)

    def test_c_does_not_promote_the_dimensional_win_that_lost_24_fields(self):
        old=read(DATA/'tasks/20261224-164102-577103-e9745a/task.json')
        a,b=[next(r for r in old['records'] if r['id'].endswith(k)) for k in ('r00001','r00003')]
        for r in (a,b):
            r['search']=metrics(r,self.cfg)
        self.assertLess(b['penalty'],a['penalty'])
        self.assertLess(search_rank(a),search_rank(b))
        self.assertFalse(recovered(b,a))

    def test_real_b_replays_all_six_jobs_from_original(self):
        # Only the test reads recorded outputs. Decisions see one result at a time.
        root=DATA/'tasks/20261226-154934-680070-817b04'
        archive=read(root/'task.json')
        t=self.new(self.b)
        route=t['routes'][0]
        with patch.object(search,'resolve_file',return_value=root/'first-pass.zmx'):
            for i,row in enumerate(archive['records'][1:7],1):
                parent=t['records'][-1]
                self.assertEqual(route['parent'],parent['id'])
                if route.get('diagnose'):
                    info=archive['diagnostics'][0]
                    self.assertEqual(info['parent'],parent['id'])
                    route.update(profile=info,stage=5)
                    route.pop('diagnose')
                    search.arm(route,parent,t['settings'])
                cfg=self.job(t)
                prior=read(root/f'r{i:05d}'/'job.json')
                self.assertEqual(cfg,{k:v for k,v in prior.items() if k not in ('source','inputs','sha256')})
                self.assertEqual(prior['sha256'],parent['sha256'])
                route['pendingGlass']=False
                search.advance(t,self.root,route,parent,copy.deepcopy(row))
                if i==5:
                    self.assertNotIn('firstPass',t)
                    self.assertEqual(route['phase'],'clearance')
        self.assertEqual(t['firstPass'],archive['firstPass'])
        self.assertEqual(route['phase'],'continue')

    def test_historical_collapse_is_allowed_to_recover(self):
        t=self.new(self.b)
        route=t['routes'][0]
        old=read(search.ROOT/'runs/20261223-225820-747585/summary.json')['results']
        for i in (1,2):
            r=old[i]
            current=self.commit(t,**{k:r[k] for k in ('fields','worst','efl','fno','back','total')})
            if i==1:
                self.assertEqual(t['best'],t['seeds'][0])
                self.assertEqual(route['parent'],current['id'])
                self.assertEqual(route['phase'],'recover')
                self.assertFalse(self.job(t)['stages'][0]['fitGlass'])
                self.assertFalse(recovered(current,t['records'][0]))
        self.assertEqual(route['phase'],'tighten')
        self.assertEqual(self.job(t)['stages'][0]['method'],'MTF')
        self.assertNotIn('recovery',route)

    def test_lasting_collapse_rolls_back(self):
        t=self.new(self.b)
        for _ in range(3):
            self.commit(t,fields=self.field_values(.0001),worst=.0001)
        r=t['routes'][0]
        self.assertEqual(r['parent'],t['seeds'][0])
        self.assertIn('diagnose',r)
        self.assertNotIn('recovery',r)

    def test_invalid_or_locked_glass_never_gets_recovery(self):
        t=self.new(self.b,flip=False)
        units=copy.deepcopy(self.b['units'])
        units['L7']['direction']='--'
        r=self.commit(t,units=units)
        self.assertFalse(r['valid'])
        self.assertEqual(len(t['routes']),1)
        self.assertNotIn('recovery',t['routes'][0])
        self.assertEqual(t['last'],t['seeds'][0])

    def test_real_combined_glass_and_direction_change(self):
        archived=read(DATA/'tasks/20261224-222713-393542-c7f175/task.json')
        seed,trial=archived['records'][:2]
        t=self.new(seed)
        route=t['routes'][0]
        route.pop('diagnose',None)
        route.update(phase='polish',stage=5)
        search.advance(t,self.root,route,t['records'][0],copy.deepcopy(trial))
        self.assertEqual(len(t['routes']),2)
        self.assertEqual(route['parent'],t['seeds'][0])
        branch=t['routes'][1]
        self.assertEqual(branch['parent'],trial['id'])
        self.assertIn(list(materials(trial)),branch['tried'])
        self.assertIn('L8 弯曲方向改变',t['records'][-1]['changes'])
        self.assertTrue(route['firstTrial'] and branch['firstTrial'])

    def test_retry_survives_pause_and_does_not_consume_glass(self):
        t=self.new(self.a)
        route=t['routes'][0]
        route.pop('diagnose')
        engine=search.Search(t)
        worker=MagicMock()
        worker.__enter__.return_value=worker
        worker.proc.poll.return_value=None
        def timeout(*args):
            engine.control('暂停')
            raise search.RoundTimeout('超时')
        worker.run.side_effect=timeout
        with patch.object(search,'Worker',return_value=worker),patch.object(search,'resolve_file',return_value=Path('lens.zmx')):
            engine.run()
        saved=read(engine.root/'task.json')
        self.assertEqual(saved['state'],'暂停')
        self.assertEqual(len(saved['routes'][0]['tried']),1)
        self.assertEqual(saved['dispatch'][0]['state'],'超时')
        before=worker.run.call_args.args[-1]
        retry=self.job(saved)
        self.assertEqual(retry['replacements'],before['replacements'])
        self.assertEqual(retry['stages'][0]['cycles'],1)
        self.assertEqual(retry['auditSample'],before['auditSample'])
        self.assertEqual(retry['audit'],before['audit'])

    def test_second_fork_does_not_clone_the_seed_on_recovery_failure(self):
        old=read(DATA/'tasks/20261226-155624-383707-c33452/task.json')
        seed=old['records'][1]
        t=self.new(seed)
        route=t['routes'][0]
        rows={x['id'].split('-')[-1]:x for x in old['records']}
        # A real second direction change occurred at the final recovery round.
        search.advance(t,self.root,route,t['records'][0],copy.deepcopy(rows['r00002']))
        second=t['routes'][1]
        search.advance(t,self.root,second,rows['r00002'],copy.deepcopy(rows['r00004']))
        self.assertEqual(second['recovery']['left'],1)
        search.advance(t,self.root,second,rows['r00004'],copy.deepcopy(rows['r00006']))
        self.assertEqual(len(t['routes']),3)
        third=t['routes'][2]
        self.assertEqual(third['parent'],rows['r00006']['id'])
        self.assertTrue(recovered(rows['r00006'],rows['r00004']))
        self.assertNotIn('recovery',third)
        self.assertEqual(third['fork'],rows['r00004']['id'])
        self.assertEqual(third['best'],rows['r00006']['id'])
        self.assertEqual(len({r['parent'] for r in t['routes']}),3)

    def test_automatic_timeout_retry_is_the_only_confirmed_trial(self):
        t=self.new(self.a)
        archive=read(DATA/'tasks/20261224-162728-517859-044c76/task.json')
        route=t['routes'][0]
        route.pop('diagnose')
        route['profile']=archive['diagnostics'][0]
        engine=search.Search(t)
        worker=MagicMock()
        worker.__enter__.return_value=worker
        worker.proc.poll.return_value=None
        calls=[]
        def run(name,source,job):
            calls.append(job)
            self.assertEqual(len(route['tried']),1)
            if len(calls)==1:
                raise search.RoundTimeout('可重试的优化超时')
            engine.control('停止')
            return copy.deepcopy(archive['records'][1])
        worker.run.side_effect=run
        with patch.object(search,'Worker',return_value=worker),patch.object(search,'resolve_file',return_value=Path('lens.zmx')),patch.object(search,'audit',side_effect=lambda r,c,p:r):
            engine.run()
        self.assertEqual(t['state'],'停止')
        self.assertEqual([x['stages'][0]['cycles'] for x in calls],[5,1])
        self.assertEqual([d['state'] for d in t['dispatch']],['超时','已复核'])
        self.assertEqual(t['dispatch'][1]['retryOf'],'r00001')
        self.assertEqual(t['dispatch'][0]['parent'],t['dispatch'][1]['parent'])
        self.assertEqual(calls[0]['choice'],calls[1]['choice'])
        self.assertEqual(route['tried'][-1],calls[0]['choice']['combo'])
        self.assertEqual(len(t['records']),2)
        self.assertNotIn('retry',route)

    def test_recovered_promising_route_gets_time_between_forks(self):
        old=read(DATA/'tasks/20261226-155624-383707-c33452/task.json')
        rows={x['id']:x for x in old['records']}
        a,b=old['routes'][:2]
        best=next(x for x in rows if x.endswith('r00005'))
        a.update(best=best,phase='tighten',lastDispatch=5,stale=0)
        b.update(best=old['seeds'][1],firstTrial=True,lastDispatch=4)
        task=dict(policy=1,counter=5,routes=[a,b])
        self.assertIs(select_route(task,rows),a)
        task['counter']=8
        self.assertIs(select_route(task,rows),b)

    def test_pick_and_protect_feasible(self):
        t=self.new(self.b,self.a)
        seed,second=t['records']
        rows={r['id']:r for r in t['records']}
        a,b=t['routes']
        a.update(rounds=1,lastDispatch=1)
        t['counter']=1
        self.assertIs(select_route(t,rows),b)
        b.update(rounds=1,lastDispatch=2)
        t['counter']=2
        self.assertIs(select_route(t,rows),a)
        t['counter']=6
        a['lastDispatch']=6
        self.assertIs(select_route(t,rows),b)
        feasible=dict(seed,passed=True,worst=.41)
        self.assertLess(search_rank(feasible),search_rank(dict(second,worst=.9)))
        self.assertLess(search_rank(dict(feasible,worst=.43)),search_rank(feasible))
        self.assertEqual(phase_for(dict(seed,search=dict(seed['search'],failed=0)),self.cfg),'clearance')
