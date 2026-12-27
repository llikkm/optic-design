"""Reopen historical extended-field rejects without changing any task or ranking."""
import argparse
from pathlib import Path
from audit import audit
from optimize import digest, inspect_lens, read, require
from review_abcd import differences
from zemax import DATA, Worker, atomic, defaults, stamp


def recheck(folder):
    run=DATA/'tasks'/read(folder/'run.json')['task']
    task=read(run/'task.json')
    rejected=[e.split()[0] for e in task['events'] if '课设半视场必须为 30°' in e]
    require(rejected,'没有需要复核的扩展视场记录')
    out=folder/('fields-'+stamp())
    out.mkdir()
    print(out,flush=True)
    summary=[]
    with Worker(out,'check') as worker:
        for name in rejected:
            require(name[0]=='r' and name[1:].isdigit(),'轮次标识无效')
            source=run/name/'lens-s1.zmx'
            inspect_lens(source,True,True)
            previous=read(source.with_suffix('.json'))
            cfg=defaults()
            row=audit(worker.run(name,source,cfg),cfg,out/name/'lens.zmx')
            diff=differences(row,previous)
            require(row['sha256']==digest(source) and diff<1e-7,'复核差异超限')
            atomic(out/name/'audit.json',row)
            summary.append(dict(name=name,maxDelta=diff,**{k:row[k] for k in
                        ('sha256','worst','passed','valid','issues','errors','process','review')}))
            atomic(out/'summary.json',summary)
            print(name,row['worst'],row['passed'],row['valid'],diff,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('case',type=Path)
    recheck(parser.parse_args().case.resolve())
