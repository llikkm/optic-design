"""Independent workbench runs with immutable input and engine manifests."""
import argparse
import shutil
from experiment_abcd import (DATA, LABELS, atomic, code_hashes, digest, read, require,
                             run_case, sources, stamp, verify)


def run(cases, seconds):
    root=DATA/'experiments'/('staged-'+stamp())
    root.mkdir(parents=True)
    plan=dict(engine=code_hashes(),settings=dict(seconds=seconds,cycles=10,roughCycles=50,
              stale=2,fitGlass=True,probe=True),schedule=list(cases),
              sources={c:{p.name:digest(p) for p in sources(c)} for c in cases})
    atomic(root/'plan.json',plan)
    (root/'engine').mkdir()
    for file in plan['engine']:
        shutil.copyfile(DATA.parent/file,root/'engine'/file)
    print(root,flush=True)
    for case in cases:
        run_case(root,case,24)
        require(not (root/(case+'-error.json')).exists(),'任务启动失败')
        verify(root,case)
        require(read(root/case/'run.json')['unchanged'],'实验期间引擎变化')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('cases',nargs='+',choices=list(LABELS))
    parser.add_argument('--seconds',type=int,default=300)
    args=parser.parse_args()
    require(len(set(args.cases))==len(args.cases),'同一批次的任务名不能重复')
    run(args.cases,args.seconds)
