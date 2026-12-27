"""Budgeted search. Each task owns one process, each round a private directory."""
import copy
import shutil
import threading
import time
from adaptive import blocked, candidates, diagnose, history, materials

from audit import audit, changes, rank
from library import resolve_file
from optimize import CATALOG, ROOT, digest, read, require, text
from zemax import DATA, Worker, RoundTimeout, atomic, defaults, stamp
from strategy import PHASES, metrics, phase_for, recovered, search_rank, select_route

SWITCHES = dict(curvature=True, glassThickness=True, airGap=True, moveStop=True,
                fitGlass=True, flip=True, probe=True)
RULES = ('direction','materials','sign')


def options(values):
    opts = {k:values.get(k,v) for k,v in SWITCHES.items()}
    require(all(type(v)==bool for v in opts.values()),'开关值无效')
    require(any(opts[k] for k in ('curvature','glassThickness','airGap','moveStop')),
            '至少开启一种连续优化变量')
    for k, default, low, high in [('seconds',300,1,86400),('stale',2,1,10),('cycles',5,1,10)]:
        x = values.get(k, default)
        require(type(x)==int and low<=x<=high, k+' 设置越界')
        opts[k] = x
    require(opts['cycles'] in (1,5,10),'循环数须为 1、5 或 10')
    opts['roughCycles'] = values.get('roughCycles',1 if opts['cycles']==1 else 50)
    require(type(opts['roughCycles'])==int and opts['roughCycles'] in (1,5,10,50),'粗调循环数无效')
    locks = values.get('locks',{})
    require(isinstance(locks,dict) and all(isinstance(v,list) and set(v)<=set(RULES)
            for v in locks.values()), '局部锁定无效')
    opts['locks'] = locks
    return opts


def forbidden(seed, row, opts):
    if seed['layout']!=row['layout'] or seed['catalogs']!=row['catalogs']:
        return '片组或玻璃库发生变化'
    if len(seed['surfaces'])!=len(row['surfaces']):
        return '面数发生变化'
    for i,(a,b) in enumerate(zip(seed['surfaces'],row['surfaces'])):
        if a['role']!=b['role']:
            return '光阑或胶合关系发生变化'
        if not opts['curvature'] and abs(a['curvature']-b['curvature'])>1e-10:
            return '曲率锁定'
        stop = a['stop'] or (i+1<len(seed['surfaces']) and seed['surfaces'][i+1]['stop'])
        var = 'glassThickness' if a['glass'] else 'moveStop' if stop else 'airGap'
        if not opts[var] and abs(a['thick']-b['thick'])>1e-7:
            return '轴向间隔锁定'
    for key, a in seed['units'].items():
        b = row['units'][key]
        locks = opts['locks'].get(key,[])
        if not opts['flip'] or 'direction' in locks:
            if a['direction']!=b['direction']:
                return key+' 方向锁定'
        if ('materials' in locks or not opts['fitGlass']) and a['materials']!=b['materials']:
            return key+' 材料锁定'
        if 'sign' in locks and a['sign']!=b['sign']:
            return key+' 光焦度正负锁定'
    return ''


def next_glass(parent,route,settings):
    if not settings['fitGlass'] or not route.get('pendingGlass'):
        return None
    for plan in candidates(parent,settings,route.get('profile')):
        combo = [plan['replace'].get(str(s['id']),s['glass']) for s in parent['surfaces'] if s['glass']]
        if combo not in route.get('tried',[]) and combo not in route.get('unresolved',[]):
            return dict(plan,combo=combo)


def make_job(parent, route, settings, cores, stages, cfg):
    plan = next_glass(parent,route,settings)
    profile = route.get('profile') or {}
    phase = route.get('phase')
    coarse = phase in ('balance','rough','recover','tighten')
    s = copy.deepcopy(stages[5 if plan else route['stage']])
    s['cycles'] = 1 if route['orthogonal'] else settings['cycles']
    if route['orthogonal'] and s['method']=='MTF':
        s['sample'] = 2
    s['fitGlass'] = bool(plan or (s.get('fitGlass') and settings['fitGlass'] and not route.get('adaptive')))
    if coarse:
        s['cycles']=settings['roughCycles']
        s['fitGlass']=bool(route['stage']==0 and settings['fitGlass'])
        if phase=='balance':
            s['cycles']=min(5,s['cycles'])
    if not coarse and s['method']=='MTF' and 'afterTrial' not in route:
        # Include newly exposed off-grid dips in the next optimization, never in place of the audit.
        fields=parent['fields']
        dips=[]
        for axis in ('s','t'):
            for a,b,c in zip(fields,fields[1:],fields[2:]):
                if b[axis]<cfg['threshold'] and a[axis]>b[axis]<=c[axis]:
                    dips.append((b[axis],b['angle']))
        s['fields'] = sorted(set(s.get('fields',cfg['fields'])+[parent['angle'],29]+
                                 [angle for _,angle in sorted(dips)[:4]]))
    job = dict(cfg, **{k:settings[k] for k in SWITCHES if k!='probe'}, cores=cores, stages=[s],
               orthogonal=route['orthogonal'], fixedGlass=[],
               edgeExtra=[min(.8,x['extra']) for x in parent['surfaces']])
    job['fixedGlass'] = sorted(blocked(parent,settings))
    if coarse:
        # Use the native course operands before applying per-surface safety margins.
        # Every saved lens is still checked at a common semi-diameter.
        job['edgeExtra']=[0]*len(parent['surfaces'])
    if phase=='clearance':
        s['geomWeight']=max(12,s['geomWeight'])
        for i,surface in enumerate(parent['surfaces']):
            limit=cfg['minGlass'] if surface['glass'] else cfg['minAir']
            if surface['minimum']<limit:
                job['edgeExtra'][i]+=.035
    if profile and not coarse and s['method']=='MTF':
        a=profile['angle']
        s['fields']=sorted(set(s['fields']+[a,max(0,a-1),min(30,a+1)]))
        job.update(strategy=profile['mode'],targetField=a,targetAxis=profile['axis'],weakWave=profile['weak'])
        if profile['mode']=='focus':
            job['quickFocus']=settings['airGap']
        # Monochromatic operands are expensive. Recheck between short bursts.
        if profile['mode']=='color' and s['sample']>=3:
            s['cycles']=min(5,s['cycles'])
    if plan:
        job.update(replacements=plan['replace'],choice=plan,quickFocus=settings['airGap'],
                   orthogonal=False,refit=dict(stages[1],cycles=5,fitGlass=False))
        s['cycles']=min(5,settings['cycles'])
    if route.get('retry'):
        s['cycles']=1
        if route['retry'].get('refit') and job.get('refit'):
            job['refit']['cycles']=1
    if phase:
        job['phase']=phase
    cat = CATALOG.with_name(parent['catalogs'][-1]+'.AGF')
    for name in parent['catalogs']:
        actual = digest(CATALOG.with_name(name+'.AGF'))
        expected = parent.get('catalogHashes',cfg.get('availableCatalogs',{})).get(name)
        require(not expected or expected==actual,name+' 库已变化，请重新导入')
    job['catalogSHA256'] = digest(cat)
    if s['fitGlass']:
        data = [l.split() for l in text(cat).splitlines() if l.startswith(('NM H-', 'NM ZF3 '))]
        require(data, '缺少可选玻璃')
        job['glassNames'] = [d[1] for d in data]
        job['glassData'] = [[float(d[4]),float(d[5])] for d in data]
    return job


def route_for(row, stage, seed=None):
    return dict(seed=seed or row['id'], parent=row['id'],best=row['id'],stage=stage,
                stale=0,orthogonal=False,rounds=0)


def retain(task, root, row):
    if not row['valid']:
        return
    task['last'] = row['id']
    if row['passed'] and not task.get('firstPass'):
        shutil.copyfile(resolve_file(row),root/'first-pass.zmx')
        task['firstPass'] = row['id']
    score=list(search_rank(row) if task.get('policy') else rank(row))
    if not task.get('best') or score<task['bestRank']:
        task['best'] = row['id']
        task['bestRank'] = score
        if row['passed']:
            shutil.copyfile(resolve_file(row),root/('pass-'+row['id']+'.zmx'))


def arm(route,row,settings,initial=False):
    route['adaptive']=True
    route.setdefault('tried',[list(materials(row))])
    route['pendingGlass']=settings['fitGlass'] and not row['passed'] and bool(
        next_glass(row,dict(route,pendingGlass=True),settings))
    if initial and route['pendingGlass'] and (route.get('phase')=='polish' or row['penalty']<1) and settings['seconds']>=60:
        route['diagnose']=['起点接近目标，按弱视场选择换玻璃位置']


def enter(route, phase, parent, settings):
    route.update(phase=phase, adaptive=True, parent=parent['id'], stale=0, trend=[],
                 stage={'rough':0,'balance':0,'recover':1,'tighten':2,'clearance':2}.get(phase,5),
                 pendingGlass=False, orthogonal=False)
    route.setdefault('tried',[list(materials(parent))])
    if phase=='polish':
        arm(route,parent,settings,initial=True)
    elif phase=='balance' and settings['seconds']>=60:
        route['diagnose']=['整体像质严重偏低，先检查离焦与分色表现']


def new_task(rows, values):
    settings = options(values)
    require(rows,'请选择有效起点')
    unique = {}
    for row in rows:
        require(row['valid'],row['name']+' 需先复核模型')
        require(settings['locks'].keys()<=row['units'].keys(),'锁定对象不在所选镜头中')
        resolve_file(row)
        unique.setdefault(row['fingerprint'],row)
    root = DATA/'tasks'/stamp()
    root.mkdir(parents=True)
    task = dict(id=root.name,name=str(values.get('name') or '课设优化')[:50],policy=1,
                state='暂停',remaining=settings['seconds'],settings=settings,
                config=defaults(), stages=read(ROOT/'course.json')['stages'],
                routes=[],records=[],events=[],seeds=[],counter=0,active='')
    if len(unique)>1:
        task['events'].append('各起点先按状态试算，保留恢复机会，再按全视场像质和尺寸分配轮次')
    for row in sorted(unique.values(),key=rank):
        # A complete rerun from an archive is independent of the source library.
        seed = dict(row, id=root.name+'-s'+str(len(task['seeds'])+1), sourceId=row['id'])
        path = root/(seed['id']+'.zmx')
        shutil.copyfile(resolve_file(row),path)
        seed['file'] = path.relative_to(DATA).as_posix()
        seed['search']=metrics(seed,task['config'])
        seed['phase']='seed'
        task['seeds'].append(seed['id'])
        task['records'].append(seed)
        retain(task,root,seed)
        route = route_for(seed,5)
        if values.get('analysisOnly'):
            task['analysisOnly']=True
            task['lengthTest']=bool(values.get('lengthTest'))
            route.update(adaptive=True,diagnose=['手动诊断'])
        else:
            phase=phase_for(seed,task['config'])
            enter(route,phase,seed,settings)
            task['events'].append(seed['name']+' · '+PHASES[phase])
        task['routes'].append(route)
    atomic(root/'task.json',task)
    return task


def after_transition(task,route,parent,row,rows):
    """Keep a material trial alive while tracking its pre-change reference separately."""
    phase=route['phase']
    settings=task['settings']
    events=task['events']
    if row['passed']:
        if phase!='continue':
            events.append('全部验收通过，保留达标处方并继续精修')
            route.pop('recovery',None)
            route.update(phase='continue',parent=row['id'],stage=3,stale=0,trend=[])
            return True
        return False
    if phase=='continue':
        return False
    if row.get('replacement') or phase in ('rough','balance'):
        row['branch']=True
        route.update(trend=[],stale=0)
        if phase in ('rough','balance') or not recovered(row,parent):
            enter(route,'recover',row,settings)
            route['recovery']=dict(baseline=parent['id'],left=2)
            events.append('保留原处方，给新方向两轮恢复机会，先固定玻璃重校')
        else:
            # Follow the measured, high-target MTF pass after Quick Focus and refit.
            route.update(phase='polish',stage=2,parent=row['id'])
            events.append('换玻璃后继续固定牌号精修')
        return True
    if route.get('recovery'):
        state=route['recovery']
        state['left']-=1
        reference=rows[state['baseline']]
        if recovered(row,reference):
            route.pop('recovery')
            events.append('全视场像质已恢复，重新判断阶段')
        elif state['left']>0:
            enter(route,'tighten',row,settings)
            events.append('仍在恢复期，保留当前处方再做一次多视场优化')
            return True
        else:
            route.pop('recovery')
            # A direction fork has its own best. Its original remains a live route.
            if route.get('fork') and state['baseline']==route['fork']:
                route['retired']=True
            else:
                route['best']=reference['id']
            route.update(parent=route['best'],phase='polish',stage=2,stale=0)
            if not route.get('retired'):
                route['diagnose']=['连续两轮后全视场表现仍未恢复']
            events.append('恢复期结束，回到原方向，保留试验存档')
            return True
    target=phase_for(row,task['config'])
    if target=='clearance' and phase!='clearance':
        enter(route,'clearance',row,settings)
        events.append('双向 MTF 均已达标，单独加强尺寸与同高间距约束')
        return True
    if phase in ('recover','tighten'):
        if phase=='recover' and target not in ('polish','clearance'):
            enter(route,'tighten',row,settings)
            events.append('固定玻璃，采用多视场 MTF 目标收紧尺寸')
        else:
            enter(route,'polish',row,settings)
            if target in ('balance','rough','tighten'):
                route['diagnose']=['粗调完成后仍有明显缺口，检查弱视场']
            events.append('根据复核结果切入自适应精修')
        return True
    return False


def advance(task,root,route,parent,row):
    rows = {r['id']:r for r in task['records']}
    opt = task['settings']
    row['changes'] = changes(parent,row)
    reason = forbidden(rows[route['seed']],row,opt)
    if reason:
        row['errors'].append(reason)
        row['valid'] = row['passed'] = False
    if row.get('replacement') and any(row['surfaces'][int(i)-1]['glass']!=g
                                      for i,g in row['replacement'].items()):
        row['errors'].append('重开后玻璃牌号与计划不符')
        row['valid'] = row['passed'] = False
    if task.get('policy'):
        row['search']=metrics(row,task['config'])
    task['records'].append(row)
    retain(task,root,row)
    ordering=search_rank if task.get('policy') else rank
    improved = row['valid'] and ordering(row)<ordering(rows[route['best']])
    route['rounds'] += 1
    stage = route['stage']
    initial='afterTrial' in route
    if task.get('policy'):
        route.pop('firstTrial',None)
        if not row['valid']:
            route.pop('recovery',None)
            route.update(parent=route['best'],phase='polish',pendingGlass=False,stage=2)
            route['stale']+=1
            route['orthogonal']=not route['orthogonal']
            task['events'].append('模型或锁定检查未过，退回有效处方并切换优化器')
            return
        combo=list(materials(row))
        if combo not in route['tried']:
            route['tried'].append(combo)
        # Fork before processing a glass result. A material change can also flip a lens.
        if row['changes']:
            if any(r['fingerprint']==row['fingerprint'] for r in task['records'][:-1]):
                route.update(parent=route['best'],stage=2,phase='polish',orthogonal=True)
                route.pop('recovery',None)
                return
            branch=copy.deepcopy(route)
            branch.update(parent=row['id'],best=row['id'],fork=parent['id'],firstTrial=True,
                          trend=[],stale=0,orthogonal=False)
            # During a second change the old recovery anchor belongs to a
            # different direction. Compare only with this fork's actual parent.
            if branch.get('recovery'):
                branch['recovery']=dict(baseline=parent['id'],left=2)
            branch.pop('probe',None)
            route.pop('recovery',None)
            route.update(parent=parent['id'],stage=2,phase='polish',firstTrial=True,
                         orthogonal=False,pendingGlass=False)
            task['routes'].append(branch)
            task['events'].append('保留原方向并新增路线 · '+'，'.join(row['changes']))
            row['branch']=True
            route=branch
            improved=True
            if not row.get('replacement') and route['phase'] not in ('rough','balance') and not route.get('recovery'):
                if not recovered(row,parent):
                    enter(route,'recover',row,opt)
                    route['recovery']=dict(baseline=parent['id'],left=2)
                    return
        if improved:
            route['best']=row['id']
        if after_transition(task,route,parent,row,rows):
            return
        # The fork has already been recorded above.
        route.update(parent=row['id'],stage=stage+1 if stage<5 else 4)
    elif row.get('replacement') and not row['changes']:
        # A substitution is an independent trial. Never drag a good route through a worse glass.
        if improved:
            # The shorter, high-target MTF stage worked well after a fixed-glass refit.
            route.update(best=row['id'],parent=row['id'],stale=0,stage=2)
        else:
            route['parent']=route['best']
        row['branch']=True
        route['trend']=[]
        task['events'].append('玻璃试验'+('改善，继续新组合' if improved else '未改善，保留原路线'))
        return
    if not task.get('policy'):
        route['stage'] = route.pop('afterTrial',stage+1 if stage<5 else 4)
    if not task.get('policy') and row['valid'] and row['changes']:
        # Preserve both continuations with equal round priority.
        if not any(r['family']==row['family'] and r['fingerprint']==row['fingerprint']
                   for r in task['records'][:-1]):
            branch = route_for(row,route['stage'],route['seed'])
            branch['rounds'] = route['rounds']
            arm(branch,row,opt)
            task['routes'].append(branch)
            row['branch'] = True
        improved = False
    elif not task.get('policy') and row['valid']:
        if improved:
            route['best'] = row['id']
        route['parent'] = row['id']
    # Always give a successful material change one fixed-glass refocus round.
    if stage==0 and row['valid']:
        route['stale'] = 0
    else:
        route['stale'] = 0 if improved else route['stale']+1
    if initial:
        arm(route,row if improved else rows[route['best']],opt,initial=True)
        return
    if route.get('adaptive') and row['valid']:
        best = row if improved else rows[route['best']]
        reasons=history(route,row,best,row.get('elapsed',0),task['config']['threshold'],opt['stale'])
        if reasons and not best['passed']:
            route.update(diagnose=reasons,stale=0,orthogonal=False,parent=route['best'],trend=[])
            task['events'].append('触发诊断 · '+'，'.join(reasons))
            return
    if route['stale']>=opt['stale']:
        route.update(stale=0,parent=route['best'],orthogonal=not route['orthogonal'] and not route.get('odTimeout'))
        if route.get('odTimeout'):
            # A fixed restart after an OD timeout can reproduce the same two
            # lenses indefinitely. Rotate the target and keep the best intact.
            sequence=(5,2,4,3)
            index=route.get('restart',0)
            route['stage']=sequence[index%len(sequence)]
            route['restart']=index+1
        task['events'].append('连续未改善，回到路线最佳，切换为'+('正交下降' if route['orthogonal'] else '阻尼最小二乘并调整视场'))


def assess_probe(control, relaxed):
    gain=relaxed['worst']-control['worst']
    delta=relaxed['total']-control['total']
    if not all(x['usable'] for x in (control,relaxed)) or delta<.3:
        verdict='两轮未形成有效长度对照，暂不判断结构潜力'
    elif gain>=.01:
        verdict='加长后有改善，总长可能限制像质，建议重新分配光焦度'
    else:
        verdict='本轮加长收益有限，优先尝试其他玻璃或起点'
    return dict(gain=gain,delta=delta,verdict=verdict)


class Search:
    def __init__(self, task, cores=lambda:24):
        self.task, self.cores = task, cores
        self.root = DATA/'tasks'/task['id']
        self.action = ''
        self.deadline = None
        self.lock = threading.RLock()

    def save(self):
        with self.lock:
            if self.deadline is not None:
                self.task['remaining'] = max(0,self.deadline-time.monotonic())
            atomic(self.root/'task.json',self.task)

    def control(self, action):
        with self.lock:
            require(action in ('暂停','停止'),'无效操作')
            self.action = action
            self.task['state'] = action+'中'
            self.save()

    def analysis(self,worker,route,parent):
        t=self.task
        reports=t.setdefault('diagnostics',[])
        name='diag-'+stamp()
        info=dict(folder=name,parent=parent['id'],reasons=route['diagnose'])
        t['active']='分析 '+str(parent['angle'])+'° · 分波长与离焦'
        self.save()
        try:
            raw=worker.run(name,resolve_file(parent),dict(t['config'],stages=[],diagnose=True,
                                                        targetField=parent['angle']))
            info.update(diagnose(parent,raw,self.root/name))
            route['profile']={k:info[k] for k in ('mode','angle','axis','weak','seidel','lateral','splitFC')}
            route['stage']=1 if info['mode']=='fan' else 5
            if route.get('phase')=='balance':
                route.update(stage=0,pendingGlass=False)
                info['action']+='。先短轮重建基本成像，再复核全视场'
            elif t.get('lengthTest'):
                route['probe']=dict(parent=parent['id'],folder=name)
            elif not t.get('analysisOnly'):
                arm(route,parent,t['settings'])
                info['alternatives']=candidates(parent,t['settings'],info)[:12]
                info['planned']=next_glass(parent,route,t['settings'])
                if not info['planned'] and t['settings']['fitGlass']:
                    info['action']+='。可选组合已试完或被锁定'
                if (not route.get('probeDone') and route['rounds']>=2 and t['settings'].get('probe',True)
                        and not parent['process'] and not (set(parent['issues'])-{'MTF'})):
                    route['probe']=dict(parent=parent['id'],folder=name)
            t['events'].append('。'.join(info['facts']+[info['action']]))
        except (ValueError,RuntimeError,KeyError,IndexError,OSError) as exc:
            if isinstance(exc,TimeoutError) or worker.proc.poll() is not None:
                raise
            info['error']=str(exc)
            t['events'].append('诊断未完成，保留原验收与玻璃试验 · '+str(exc))
            route.pop('profile',None)
            if not t.get('analysisOnly') and route.get('phase')!='balance':
                arm(route,parent,t['settings'])
        route.pop('diagnose',None)
        reports.append(info)
        if (self.root/name).exists():
            atomic(self.root/name/'summary.json',info)
        self.save()

    def potential(self,worker,route,rows):
        t=self.task
        pair=route['probe']
        parent=rows[pair['parent']]
        part='relaxed' if 'control' in pair else 'control'
        name=pair['folder']+'-'+part+'-'+stamp()
        t['active']='诊断分支 · '+('总长放宽 1 mm' if part=='relaxed' else '原总长对照')
        self.save()
        setup=dict(route,stage=5,orthogonal=False,pendingGlass=False)
        job=make_job(parent,setup,t['settings'],self.cores(),t['stages'],t['config'])
        # Stop-adjacent gaps can drift below the limit during a short length trial.
        # Hold both constant in both arms when they have less than 0.05 mm spare.
        tight=any(x['stop'] and min(x['thick'],parent['surfaces'][i-1]['thick'])<job['minAir']+.05
                  for i,x in enumerate(parent['surfaces']) if i)
        if tight and (job['curvature'] or job['glassThickness'] or job['airGap']):
            job['moveStop']=False
        pair['stopFixed']=not job['moveStop']
        s=job['stages'][0]
        s.update(cycles=min(5,s['cycles']),sample=2,geomWeight=max(s['geomWeight'],12))
        # The common radius can change as the lens length changes. Reserve
        # additional clearance at air edges where ETVA overestimates the gap.
        for i,surface in enumerate(parent['surfaces']):
            if (not surface['glass'] and surface['extra']>.05 and
                    surface['atEdge']<job['minAir']+.1):
                job['edgeExtra'][i]+=.06
        if part=='relaxed':
            s['length']+=1
        job['diagnosticBranch']=part
        try:
            raw=worker.run(name,resolve_file(parent),job)
            path=self.root/name/'lens-s1.zmx'
            row=audit(raw,t['config'],path)
            violation=forbidden(rows[route['seed']],row,t['settings'])
            allowed={'MTF','总长'} if part=='relaxed' else {'MTF'}
            usable=row['valid'] and not violation and not row['process'] and not (set(row['issues'])-allowed)
            pair[part]=dict(worst=row['worst'],total=row['total'],usable=usable,issues=row['issues'],
                            process=row['process'],lock=violation,file=path.relative_to(DATA).as_posix())
            atomic(path.parent/'audit.json',row)
            if part=='control':
                self.save()
                return
            pair.update(assess_probe(pair['control'],pair['relaxed']))
        except (ValueError,RuntimeError,OSError) as exc:
            if isinstance(exc,TimeoutError) or worker.proc.poll() is not None:
                raise
            pair['verdict']='长度试验中断 · '+str(exc)
        t.setdefault('probes',[]).append(route.pop('probe'))
        route['probeDone']=True
        t['events'].append(pair['verdict'])
        self.save()

    def run(self):
        t = self.task
        try:
            with self.lock:
                t['state'] = '启动中'
                self.save()
            with Worker(self.root) as worker:
                self.deadline = time.monotonic()+t['remaining']
                with self.lock:
                    t['state'] = '运行中'
                    self.save()
                failures = 0
                while True:
                    with self.lock:
                        if self.action or time.monotonic()>=self.deadline:
                            break
                        rows = {r['id']:r for r in t['records']}
                        route = select_route(t,rows)
                        parent = rows[route['parent']]
                        if not route.get('adaptive') and 'afterTrial' not in route:
                            arm(route,parent,t['settings'],initial=True)
                        if (route.get('diagnose') and route.get('pendingGlass') and len(route['tried'])==1
                                and self.deadline-time.monotonic()<55):
                            route.pop('diagnose')
                            t['events'].append('剩余时间较短，直接试换玻璃')
                        analysis=route.get('diagnose')
                        probe=(route.get('probe') and not route.get('pendingGlass')
                               and not route.get('recovery') and not route.get('retry'))
                    if analysis:
                        self.analysis(worker,route,parent)
                        if t.get('analysisOnly') and not route.get('probe'):
                            break
                        continue
                    if probe:
                        self.potential(worker,route,rows)
                        if t.get('analysisOnly') and not route.get('probe'):
                            break
                        continue
                    if t.get('analysisOnly'):
                        break
                    with self.lock:
                        if self.action or time.monotonic()>=self.deadline:
                            break
                        cfg = make_job(parent,route,t['settings'],self.cores(),t['stages'],t['config'])
                        source = resolve_file(parent)
                        choice=cfg.get('choice')
                        route['pendingGlass']=False
                        if choice:
                            t['events'].append('试换 '+choice['group']+' · '+' / '.join(choice['replace'].values()))
                        t['counter'] += 1
                        name = 'r%05d'%t['counter']
                        route['lastDispatch']=t['counter']
                        step=cfg['stages'][0]
                        entry=dict(name=name,parent=parent['id'],phase=route.get('phase'),cycles=step['cycles'],
                                   retryOf=route.get('retry',{}).get('name'),state='执行中',
                                   glass=cfg.get('replacements') or ('模型匹配' if step['fitGlass'] else None))
                        t.setdefault('dispatch',[]).append(entry)
                        t['active'] = name+' · '+PHASES.get(route.get('phase'),step['method'])+' · '+str(cfg['cores'])+' 核'
                        if choice:
                            t['active']+=' · 换玻璃 '+choice['group']
                        self.save()
                    try:
                        raw = worker.run(name,source,cfg)
                        path = self.root/name/'lens-s1.zmx'
                        row = audit(raw,cfg,path)
                        row.update(id=t['id']+'-'+name, name=name+' · '+parent['name'].split(' · ')[-1],
                                   parent=parent['id'],file=path.relative_to(DATA).as_posix(),
                                   stage=6 if choice else route['stage']+1, method=cfg['stages'][0]['method'],
                                   phase=route.get('phase'),cycles=step['cycles'],
                                   replacement=cfg.get('replacements'),strategy=cfg.get('strategy'),
                                   elapsed=t['settings']['seconds']-(self.deadline-time.monotonic()),
                                   optimizer='OD' if cfg['orthogonal'] else 'DLS', kind='优化')
                        with self.lock:
                            route.pop('retry',None)
                            if not t.get('policy') and choice:
                                route['tried'].append(choice['combo'])
                            advance(t,self.root,route,parent,row)
                            entry['state']='已复核' if row['valid'] else '淘汰'
                            self.save()
                        failures = 0
                    except (ValueError,RuntimeError,OSError) as exc:
                        with self.lock:
                            entry['state']='超时' if isinstance(exc,RoundTimeout) else '失败'
                            t['events'].append(name+' '+str(exc))
                            route['rounds'] += 1
                            if (isinstance(exc,RoundTimeout) and not route.get('retry')
                                    and (step['cycles']>1 or cfg.get('refit',{}).get('cycles',1)>1)):
                                route.update(retry=dict(name=name,refit=bool(cfg.get('refit'))),
                                             pendingGlass=bool(choice))
                                t['events'].append('从同一父处方缩短到 1 次循环重试，保留玻璃选择')
                                self.save()
                                continue
                            route.pop('retry',None)
                            route.pop('recovery',None)
                            if choice:
                                route.setdefault('unresolved',[]).append(choice['combo'])
                            if t.get('policy'):
                                phase='continue' if rows[route['best']]['passed'] else 'polish'
                                route.update(phase=phase,pendingGlass=False)
                                route.pop('firstTrial',None)
                            if route['orthogonal']:
                                route['odTimeout'] = True
                            route.pop('afterTrial',None)
                            route.update(parent=route['best'],stage=2,orthogonal=False)
                            self.save()
                        failures += 1
                        if failures>=max(2,len(t['routes'])) or isinstance(exc,TimeoutError) or worker.proc.poll() is not None:
                            raise
            t['state'] = self.action or '已到时'
            if t.get('analysisOnly') and not self.action:
                if t.get('diagnostics') and t['diagnostics'][-1].get('error'):
                    t['state']='诊断失败'
                elif not route.get('probe') and t.get('diagnostics'):
                    t['state']='诊断完成'
                self.deadline=None
                t['remaining']=0
        except Exception as exc:
            t['state'] = '异常暂停'
            if not t['events'] or not t['events'][-1].endswith(str(exc)):
                t['events'].append(str(exc))
        finally:
            with self.lock:
                t['active'] = ''
                self.save()
                self.deadline = None
