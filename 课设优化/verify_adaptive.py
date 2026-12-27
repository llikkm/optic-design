"""Independent verification of the archived adaptive run and its 30° colour response."""
from adaptive import diagnose
from audit import audit
from library import resolve_file
from zemax import DATA, Worker, defaults, digest, read, save, stamp


def verify():
    run=DATA/'tasks/20261224-160017-863333-7f919b'
    task=read(run/'task.json')
    best=next(r for r in task['records'] if r['id']==task['best'])
    source=resolve_file(best)
    assert digest(source)==digest(run/'first-pass.zmx')
    folder=DATA/'verification'/stamp()
    folder.mkdir(parents=True)
    print(folder,flush=True)
    summary=[]
    with Worker(folder) as worker:
        for sample in (4,5):
            name='sample'+str(sample)
            cfg=dict(defaults(),auditSample=sample)
            raw=worker.run(name,source,cfg)
            row=audit(raw,cfg,folder/name/'lens.zmx')
            assert row['sha256']==best['sha256']
            delta=max(abs(a[k]-b[k]) for a,b in zip(row['fields'],best['fields'],strict=True) for k in ('s','t'))
            if sample==4:
                assert delta<1e-8
            item={k:row[k] for k in ['sha256','sample','efl','total','back','worst','angle','axis','distortion',
                                     'issues','process','review','passed','failed','errors']}
            item.update(maxMTFDifference=delta,edge11=row['surfaces'][10]['minimum'])
            summary.append(item)
            save(folder/name/'audit.json',row)
            save(folder/'summary.json',summary)
            print(item,flush=True)
        raw=worker.run('color30',source,dict(defaults(),diagnose=True,targetField=30))
        ref=dict(best,angle=30,axis='T',worst=best['fields'][-1]['t'])
        info=diagnose(ref,raw,folder/'color30')
        save(folder/'color30/summary.json',info)
        print(info['facts'],flush=True)


if __name__=='__main__':
    verify()
