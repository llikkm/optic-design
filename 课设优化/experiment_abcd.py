"""Replicate the four starting-point experiments without consulting library.json."""
import argparse
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import psutil

from audit import audit, rank
from library import representatives, resolve_file
from optimize import ROOT, digest, inspect_lens, read, require
from search import Search, new_task
from zemax import BASE, DATA, Worker, atomic, defaults, stamp

LABELS = dict(A='V0.1 第六轮复现', B='原始第二版2', C='七份原稿独立选型', D='新作8 脱困')
ENGINE = ('search.py','strategy.py','adaptive.py','audit.py','library.py','optimize.py','zemax.py',
          'Worker.cs','run.ps1','course.json')
COURSE = ROOT.parent/'光设原初始结构'


def sources(case):
    if case=='A':
        return [BASE]
    if case=='B':
        return [COURSE/'初始第二版2.zmx']
    if case=='C':
        files=sorted(COURSE.glob('*.zmx'))
        require(len(files)==7,'预期七份原稿')
        return files
    files=list((ROOT.parent/'光设失败结构').glob('*更新新作8.zos'))
    require(len(files)==1,'预期一份新作8')
    return files


def code_hashes():
    return {name:digest(ROOT/name) for name in ENGINE}


def prepare(folder,case):
    folder.mkdir()
    rows=[]
    cfg=defaults()
    with Worker(folder,'import') as worker:
        for n,source in enumerate(sources(case),1):
            key=f'in{n:02d}'
            original=digest(source)
            if source.suffix.lower()=='.zmx':
                inspect_lens(source,audit=True,archive=True)
            raw=worker.run(key,source,cfg)
            path=folder/key/'lens.zmx'
            require(original==digest(folder/key/('lens'+source.suffix.lower())),'副本不一致')
            row=audit(raw,cfg,path)
            row.update(id=folder.parent.name+'-'+case+'-'+key,name=source.name,
                       kind={'A':'V0.1','D':'诊断'}.get(case,'课设'),sourceHash=original,
                       original=str(source),file=path.relative_to(DATA).as_posix(),
                       catalogHashes={k:cfg['availableCatalogs'][k] for k in row['catalogs']})
            rows.append(row)
            print(case,source.name,row['valid'],row['worst'],row['review'],flush=True)
    ids=representatives(rows) if case=='C' else [rows[0]['id']]
    for row in rows:
        row['selected']=row['id'] in ids
        row['rank']=list(rank(row))
    atomic(folder/'inputs.json',rows)
    return [r for r in rows if r['selected']]


def run_case(root,case,cores):
    folder=root/case
    try:
        config=read(root/'plan.json')
        require(config['engine']==code_hashes(),'优化代码已变更')
        seeds=prepare(folder,case)
        require(all(config['sources'][case][r['name']]==r['sourceHash'] for r in read(folder/'inputs.json')),
                '实验来源已变更')
        task=new_task(seeds,dict(config['settings'],name='实验 '+case+' · '+LABELS[case]))
        meta=dict(task=task['id'],cores=cores,case=case)
        atomic(folder/'run.json',meta)
        print(case,meta,flush=True)
        start=time.monotonic()
        Search(task,lambda:cores).run()
        meta.update(elapsedIncludingStartup=time.monotonic()-start,state=task['state'],best=task['best'],
                    unchanged=code_hashes()==config['engine'])
        atomic(folder/'run.json',meta)
        print(case,meta,task['events'][-2:],flush=True)
    except Exception:
        print(case,traceback.format_exc(),flush=True)
        atomic(root/(case+'-error.json'),dict(error=traceback.format_exc()))


def verify(root,case):
    folder=root/case
    task=read(DATA/'tasks'/read(folder/'run.json')['task']/'task.json')
    best=next(x for x in task['records'] if x['id']==task['best'])
    source=resolve_file(best)
    checks=[]
    with Worker(folder,'check') as worker:
        for sample in ([4,5] if best['passed'] else [4]):
            cfg=dict(defaults(),auditSample=sample)
            name='verify'+str(sample)+'-'+stamp()
            raw=worker.run(name,source,cfg)
            result=audit(raw,cfg,folder/name/'lens.zmx')
            atomic(folder/name/'audit.json',result)
            require(result['sha256']==best['sha256'],'复核处方不同')
            delta=max(abs(p[k]-q[k]) for p,q in zip(result['fields'],best['fields'],strict=True) for k in ('t','s'))
            checks.append(dict(sample=sample,maxDelta=delta,folder=name,passed=result['passed'],
                               worst=result['worst'],angle=result['angle'],axis=result['axis'],
                               failed=result['failed'],issues=result['issues'],process=result['process'],
                               valid=result['valid'],sha256=result['sha256']))
            atomic(folder/'checks.json',checks)
            print(case,'reopen',sample,delta,result['worst'],result['passed'],flush=True)
            if sample==4:
                require(delta<1e-7 and result['valid']==best['valid'] and result['passed']==best['passed'],
                        '独立复核差异超限')


def batch():
    root=DATA/'experiments'/stamp()
    root.mkdir(parents=True)
    plan=dict(engine=code_hashes(),settings=dict(seconds=300,cycles=10,stale=2,fitGlass=True,probe=True),
              sources={k:{p.name:digest(p) for p in sources(k)} for k in LABELS},
              schedule=['A 24','B+D 12 each if available memory >= 4 GiB','C 24'])
    atomic(root/'plan.json',plan)
    print(root,flush=True)
    run_case(root,'A',24)
    if psutil.virtual_memory().available>=4*2**30:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda c:run_case(root,c,12),'BD'))
    else:
        for case in 'BD':
            run_case(root,case,24)
    run_case(root,'C',24)
    def check(case):
        try:
            verify(root,case)
        except Exception:
            atomic(root/(case+'-check-error.json'),dict(error=traceback.format_exc()))
            print(case,traceback.format_exc(),flush=True)
    with ThreadPoolExecutor(2 if psutil.virtual_memory().available>=4*2**30 else 1) as pool:
        list(pool.map(check,'ABDC'))
    print('Finished',root,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify',type=Path,help='已完成实验的 A、B、C 或 D 子目录')
    args=parser.parse_args()
    if args.verify:
        folder=args.verify.resolve()
        verify(folder.parent,folder.name)
    else:
        batch()
