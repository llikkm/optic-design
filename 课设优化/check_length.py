"""Repeat only the length comparison, reusing verified field data for the old round 11."""
import shutil
from search import Search, new_task
from library import resolve_file
from adaptive import diagnose
from zemax import DATA, digest, read, atomic


def run():
    source=DATA/'tasks/20261224-154601-773742-6014c6/task.json'
    row=read(source)['records'][-1]
    base=DATA/'diagnostics/20261224-155545-568842-8505fe/baseline'
    assert digest(resolve_file(row))==digest(base/'lens.zmx')
    info=diagnose(row,read(base/'diagnosis.json'),base)
    t=new_task([row],dict(name='总长对照 · 保留边缘间距',analysisOnly=True,fitGlass=False,lengthTest=True))
    engine=Search(t)
    print(t['id'],flush=True)
    shutil.copytree(base,engine.root/'baseline')
    route=t['routes'][0]
    info.update(folder='baseline',parent=route['parent'],reasons=['复用同一处方的独立扫描，固定光阑间隔复测'])
    atomic(engine.root/'baseline/summary.json',info)
    t['diagnostics']=[info]
    route.pop('diagnose')
    route['probe']=dict(parent=route['parent'],folder='baseline')
    route['profile']={k:info[k] for k in ('mode','angle','axis','weak','seidel','lateral','splitFC')}
    engine.run()
    print(t['state'],t.get('probes'),t['events'])
    assert t['best']==t['seeds'][0] and len(t['records'])==1


if __name__=='__main__':
    run()
