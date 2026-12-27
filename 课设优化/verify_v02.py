"""Reopen the two selected course copies, then check the short OD fallback separately."""
from audit import audit
from library import resolve_file
from search import make_job, options, route_for
from zemax import DATA, ROOT, Worker, defaults, read, save, stamp


def verify():
    folder = DATA/'verification'/stamp()
    folder.mkdir(parents=True)
    cfg = defaults()
    results = []
    with Worker(folder) as worker:
        for name, task, turn in [
            ('minimum','20261224-152123-621686','r00005'),
            ('coverage','20261224-153119-248693-1329c0','r00002')
        ]:
            saved = read(DATA/'tasks'/task/'task.json')
            row = next(x for x in saved['records'] if x['id']==task+'-'+turn)
            source = resolve_file(row)
            raw = worker.run(name,source,cfg)
            check = audit(raw,cfg,folder/name/'lens.zmx')
            assert check['sha256']==row['sha256']
            assert check['valid'] and check['issues']==['MTF'] and not check['process']
            delta = max(abs(a[k]-b[k]) for a,b in zip(row['fields'],check['fields'],strict=True)
                        for k in ('t','s','height','distortion'))
            assert delta<1e-8
            for a,b in zip(check['surfaces'],row['surfaces'],strict=True):
                assert abs(a['minimum']-b['minimum'])<1e-8
            item = dict(file=row['file'],sha256=row['sha256'],maxDelta=delta,
                        gap=check['surfaces'][10]['minimum'],passedFields=31-len(check['failed']),
                        worst=check['worst'],failed=check['failed'],issues=check['issues'])
            print(item,flush=True)
            results.append(item)
        save(folder/'summary.json',results)
        route = dict(route_for(row,4),orthogonal=True)
        job = make_job(row,route,options({}),24,read(ROOT/'course.json')['stages'],cfg)
        try:
            raw = worker.run('od',source,job)
            print('OD',audit(raw,job,folder/'od/lens-s1.zmx')['worst'])
        except RuntimeError as exc:
            if '超时' not in str(exc):
                raise
            print(exc,flush=True)
            raw = worker.run('recovery',source,cfg)
            assert abs(raw['efl']-row['efl'])<1e-8
            print('Same worker recovered after timeout')
    print(folder)


if __name__=='__main__':
    verify()
