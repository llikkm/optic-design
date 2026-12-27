"""Offline verification for experiment_abcd.py. Does not open Zemax or update the live library."""
import argparse
import csv
from pathlib import Path

from adaptive import materials
from audit import audit, changes, rank
from experiment_abcd import DATA, LABELS, atomic, code_hashes, digest, read, require, resolve_file, sources
from library import representatives
from strategy import PHASES, metrics, search_rank


def verify_selection(folder, case, task, plan):
    source_rows=read(folder/'inputs.json')
    hashes={p.name:digest(p) for p in sources(case)}
    require(plan['sources'][case]==hashes=={r['name']:r['sourceHash'] for r in source_rows},'输入来源不一致')
    intended=representatives(source_rows) if case=='C' else [source_rows[0]['id']]
    starts={r['sourceId']:r['sha256'] for r in task['records'] if r['id'] in task['seeds']}
    require(starts=={r['id']:r['sha256'] for r in source_rows if r['id'] in intended},'实际起点不一致')
    for row in source_rows:
        path=resolve_file(row)
        require(path.parent.parent==folder and row['selected']==(row['id'] in intended),'来自其他实验或选型不符')
        require(digest(path.with_suffix(Path(row['name']).suffix.lower()))==row['sourceHash'],'源副本不符')
    return source_rows


def differences(a,b):
    return max(abs(p[k]-q[k]) for p,q in zip(a['fields'],b['fields'],strict=True) for k in ('s','t'))


def groups(root):
    if (root/'series.json').exists():
        for key, name in read(root/'series.json').items():
            case=key[0]
            require(case in LABELS and Path(name).name==name and name.startswith('staged-'),'分组来源无效')
            yield key, root.parent/name, case
        return
    if root.name.startswith('staged-'):
        for case in read(root/'plan.json')['schedule']:
            yield case, root, case
        return
    for case in LABELS:
        yield case, root, case
    for case in 'BD':
        if (root/'serial24'/case/'checks.json').is_file():
            yield case+'24', root/'serial24', case
    if (root/'short24/D/checks.json').is_file():
        yield 'D1', root/'short24', 'D'


def dispatches(run, task, cores):
    """Keep interrupted trials visible without counting them as measured lenses."""
    results={row['id']:row for row in task['records']}
    rows=[]
    for i in range(1,task['counter']+1):
        key=f'r{i:05d}'
        job=read(run/key/'job.json')
        parent=job['sha256']
        require(parent==digest(run/key/'lens.zmx') and any(x['sha256']==parent for x in results.values()),
                '派发起点异常')
        require(job['cores']==cores and job['inputs']==['lens.zmx'],'派发配置不符')
        result=results.get(task['id']+'-'+key)
        reason=next((s for s in task['events'] if s.startswith(key+' ')), '')
        require(bool(result) != bool(reason),'派发状态不明')
        stage=job['stages'][0]
        rows.append({'轮次':key,'核数':cores,'优化器':'OD' if job['orthogonal'] else 'DLS',
                     '方法':stage['method'],'循环':stage['cycles'],'优化采样':stage['sample'],
                     '拟换玻璃':(' / '.join(f'{k} {v}' for k,v in job.get('replacements',{}).items())
                             or ('全镜模型匹配（排除锁定位置）' if stage.get('fitGlass') else '')),
                     '结果':reason[len(key)+1:] if reason else ('已复核' if result['valid'] else '复核淘汰'),
                     '起点SHA256':parent,'输出SHA256':result['sha256'] if result else ''})
    return rows


def validate(root,case,reference_root=None):
    plan=read(root/'plan.json')
    folder=root/case
    meta=read(folder/'run.json')
    run=DATA/'tasks'/meta['task']
    task=read(run/'task.json')
    require(task['best']==meta['best'] and task['state']==meta['state'],'任务在实验后已变化')
    attempts=dispatches(run,task,meta['cores'])
    if root.name in ('serial24','short24'):
        base=root.parent if root.name=='serial24' else root.parent/'serial24'
        original=read(base/case/'run.json')
        def first_job(folder):
            cfg=read(folder/'r00001/job.json')
            cfg.pop('source')
            return cfg
        expected=first_job(DATA/'tasks'/original['task'])
        if root.name=='short24':
            expected['stages'][0]['cycles']=1
        else:
            expected['cores']=24
        require(first_job(run)==expected,'串行首轮配置不同')
    archive=(root.parent if root.name in ('serial24','short24') else root)/'engine'
    hashes=code_hashes()
    if archive.is_dir():
        require(all(k in hashes for k in plan['engine']),'程序清单异常')
        hashes={k:digest(archive/k) for k in plan['engine']}
    require(hashes==plan['engine'] and meta['unchanged'],'实验代码变化')
    require(all(task['settings'][k]==v for k,v in plan['settings'].items()),'参数不符')
    inputs=verify_selection(folder,case,task,plan)
    idx={r['id']:r for r in task['records']}
    origins={}
    for row in task['records']:
        key=row['id']
        file=resolve_file(row)
        require(file.is_relative_to(run) and len(row['fields'])==31,'处方路径或视场不符')
        if key in task['seeds']:
            origins[key]=row['name']
        else:
            origins[key]=origins[row['parent']]
            job=read(file.parent/'job.json')
            require(job['sha256']==idx[row['parent']]['sha256']==digest(file.parent/'lens.zmx'),'父处方不符')
            require(job['cores']==meta['cores'] and job['audit']==list(range(31)),'复核条件不一致')
            require(differences(row,read(file.with_suffix('.json')))==0,'原始 MTF 不符')
    best=idx[task['best']]
    ordering=search_rank if task.get('policy') else rank
    require(best['valid'] and ordering(best)==min(ordering(x) for x in idx.values()),'推荐顺序错误')
    if task.get('firstPass'):
        first=next(r for r in idx.values() if r['passed'])
        require(first['id']==task['firstPass'] and digest(run/'first-pass.zmx')==first['sha256'],'首个达标副本有误')
    checks=read(folder/'checks.json')
    require([c['sample'] for c in checks]==([4,5] if best['passed'] else [4]),'复核缺失')
    for check in checks:
        verify=folder/check['folder']
        raw=read(verify/'audit.json')
        job=read(verify/'job.json')
        measured=audit(read(verify/'lens.json'),job,verify/'lens.zmx')
        require(job['auditSample']==measured['sample']==check['sample'] and job['audit']==list(range(31))
                and not job['stages'] and job['sha256']==best['sha256'],'独立复核配置不同')
        require(measured['fields']==raw['fields'] and all(measured[k]==raw[k]==check[k]
                for k in ('passed','valid','worst','axis','angle','failed','process','issues')),'独立复核结果不同')
        require(digest(verify/'lens.zmx')==best['sha256']==check['sha256'],'复核副本哈希不符')
        require(differences(raw,best)==check['maxDelta'] and len(raw['fields'])==31,'复核数据有误')
        if check['sample']==4:
            require(check['maxDelta']<1e-7 and check['passed']==best['passed'],'独立复核未复现')
    # Reference only for retrospective comparison, never passed to the optimizer.
    ref=None
    ref_root=root if root.name.startswith('staged-') else (reference_root or root)
    if 'C' in plan['sources'] and (ref_root/'C/inputs.json').is_file():
        ref=next(r for r in read(ref_root/'C/inputs.json') if r['name']=='初始第二版4.zmx')
        require(digest(resolve_file(ref))==plan['sources']['C'][ref['name']],'事后参照文件不同')
    stream=[]
    for key,r in idx.items():
        seed=key in task['seeds']
        path=resolve_file(r)
        quality=metrics(r,task['config'])
        if task.get('policy'):
            require(r['search']==quality,'搜索指标不一致')
        entry={'实验':case,'原始来源':origins[key],'存档':key.split('-')[-1],
               '上一轮':'' if seed else r['parent'].split('-')[-1],
               '完成秒':0 if seed else round(r['elapsed'],2),
               '阶段':'起点' if seed else PHASES.get(r.get('phase'),str(r['stage']))+' '+r['method'],
               '中位MTF':quality['median'],'平均相对不足':quality['meanDeficit'],
               '像质缺口':quality['optics'],'尺寸缺口':quality['size'],
               '搜索缺口':quality['loss'] if task.get('policy') else r['penalty'],
               '达标':r['passed'],'有效':r['valid'],'推荐':key==task['best'],
               '最低MTF':r['worst'],'最弱视场':r['angle'],'方向':r['axis'],
               '双向通过数':31-len(r['failed']),'焦距mm':r['efl'],'F数':r['fno'],
               '总长mm':r['total'],'后截距mm':r['back'],'最大绝对畸变%':r['distortion'],
               '面11后最小间距mm':r['surfaces'][10]['minimum'],'缺口':r['penalty'],
               '未过项':' / '.join(r['issues']+r['errors']+r['review']+r['process']),
               '单片方向7':r['units']['L7']['direction'],'单片方向8':r['units']['L8']['direction'],
               '相对父处方':' / '.join(r.get('changes',[])),
               '相对第4版':' / '.join(changes(ref,r)) if ref else '本组未引入参照','玻璃':' / '.join(materials(r)),
               'SHA256':r['sha256'],'处方':r['file']}
        for name in ('G3','G4','L7','L8','tail'):
            entry[name+'光焦度D']=r['units'][name]['power']
        stream.append(entry)
    summary=dict(task=task['id'],case=case,cores=meta['cores'],state=task['state'],
                 policy=task.get('policy',0),seconds=task['settings']['seconds'],
                 inputs=len(inputs),selected=list(dict.fromkeys(origins.values())),
                 rounds=task['counter'],completed=len(idx)-len(task['seeds']),
                 valid=sum(r['valid'] for key,r in idx.items() if key not in task['seeds']),
                 glassCount=len({materials(r) for r in idx.values() if r['valid']}),
                 attempts=attempts,remaining=task['remaining'],cycles=task['settings']['cycles'],
                 routes=len(task['routes']),diagnostics=len(task.get('diagnostics',[])),events=task['events'],checks=checks,
                 best=next(r for r in stream if r['推荐']),first=task.get('firstPass'))
    return summary,stream


def review(root):
    all_rows=[]
    jobs=[]
    cases={}
    for key,folder,case in groups(root):
        summary,rows=validate(folder,case,root)
        for row in rows:
            row['实验']=key
        cases[key]=summary
        all_rows.extend(rows)
        jobs.extend({'实验':key,**j} for j in summary['attempts'])
        print(key,summary['state'],summary['selected'],summary['best']['最低MTF'],summary['best']['达标'])
    for name,records in [('逐轮数据',all_rows),('派发记录',jobs)]:
        with (root/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=records[0].keys())
            writer.writeheader()
            writer.writerows(records)
    atomic(root/'汇总.json',cases)
    return cases


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    review(parser.parse_args().root.resolve())
