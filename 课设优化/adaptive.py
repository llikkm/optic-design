"""Rules for course-lens diagnostics. No changes to the independent audit limits."""
import itertools
import math
from optimize import CATALOG, require, text

WAVES = ('多色','F 蓝','d 黄','C 红')


def native_data(folder, angle):
    """Read numeric data only when the native text tables have recognizable headers."""
    def lines(name):
        path = folder/(name+'.txt')
        return text(path).splitlines() if path.exists() else []
    def numbers(line):
        try:
            values = [float(v) for v in line.replace('%','').split()]
            return values if all(map(math.isfinite,values)) else []
        except ValueError:
            return []
    seidel = {}
    started = False
    for line in lines('SeidelCoefficients'):
        if 'SPHA' in line and 'CLA' in line and 'CTR' in line:
            started = True
            continue
        if started:
            if not line.strip() or '---' in line:
                break
            v = numbers(line)
            if len(v)==8 and v[0].is_integer():
                seidel[str(int(v[0]))] = dict(zip(('SPHA','COMA','ASTI','FCUR','DIST','CLA','CTR'),v[1:]))
    fc = []
    active = False
    for line in lines('FieldCurvatureAndDistortion'):
        if 'μm' in line or 'µm' in line:
            active = '0.58756' in line
        v = numbers(line)
        if active and len(v)==6:
            fc.append(v)
    result = dict(seidel=seidel)
    if fc:
        v = min(fc,key=lambda x:abs(x[0]-angle))
        result.update(fcAngle=v[0],fcT=v[1]*1000,fcS=v[2]*1000,nativeDistortion=v[5])
    for line in lines('LongitudinalAberration'):
        v = numbers(line)
        if len(v)==4 and v[0]==0:
            result['paraxialFC'] = (v[3]-v[1])*1000
            break
    return result


def diagnose(row, raw, folder):
    angle, axis = row['angle'], row['axis'].lower()
    p = raw['points']
    require(not raw['status'] and raw['angle']==angle and raw['sample']==row['sample']
            and raw['frequency']==40 and abs(raw['back']-row['back'])<1e-7,'诊断条件不一致')
    require([x['um'] for x in p]==list(range(-100,101,10)), '离焦扫描不完整')
    for x in p:
        require(len(x['s'])==len(x['t'])==4 and all(0<=v<=1.000001 for v in x['s']+x['t']+[x['axis']]),
                '分波长 MTF 无效')
    zero = p[len(p)//2]
    require(abs(zero[axis][0]-row['worst'])<1e-5,'诊断零点未复现验收值')
    def peak(key):
        point = max(p,key=key)
        return dict(um=point['um'],mtf=key(point),clipped=abs(point['um'])==100)
    peaks = {a:[peak(lambda x:x[a][w]) for w in range(4)] for a in ('t','s')}
    center = peak(lambda x:x['axis'])
    best = peaks[axis]
    fc = None if best[1]['clipped'] or best[3]['clipped'] else best[3]['um']-best[1]['um']
    ts = peaks['t'][0]['um']-peaks['s'][0]['um']
    rays = {r['wave']:r for r in raw['rays'] if r['angle']==angle}
    lateral = 1000*(rays[3]['height']-rays[1]['height'])
    fan = rays[2]['fan']
    even = max(abs(fan[4+i]+fan[4-i])/2 for i in range(1,4))
    weak = min(range(1,4),key=lambda i:zero[axis][i])
    spread = max(zero[axis][1:])-zero[axis][weak]
    gain = best[0]['mtf']-zero[axis][0]
    native = native_data(folder,angle)
    facts = [f"{angle:g}° {axis.upper()} 最低单色为 {WAVES[weak]}，MTF {zero[axis][weak]:.4f}"]
    if fc is not None:
        facts.append(f"F、C 峰值相隔 {abs(fc)} μm")
    else:
        facts.append("单色峰值落在扫描边界，焦点差待核")
    facts.append(f"移动像面在该方向最多提高 {gain:.4f}")
    if (fc is not None and abs(fc)>=30) or abs(lateral)>=4:
        mode = 'color'
        action = '加强弱波长及 F、C 双端约束，优先检查胶合组'
    elif gain>=.02 and not best[0]['clipped'] and abs(best[0]['um']-center['um'])<=10:
        mode = 'focus'
        action = '先独立调焦，再复核各视场'
    elif abs(ts)>=20 or abs(best[0]['um']-center['um'])>=20:
        mode = 'field'
        action = '加权离轴双方向，同时保留中心视场'
    elif even>5:
        mode = 'fan'
        action = '光扇有不对称分量，尝试对比度优化后再优化 MTF'
    else:
        mode = 'edge'
        action = '加权最弱视场及其相邻视场'
    return dict(angle=angle,axis=axis.upper(),zero=zero,peaks=peaks,center=center,splitFC=fc,
                splitTS=ts,lateral=lateral,fanEven=even,weak=weak,spread=spread,gain=gain,
                mode=mode,action=action,facts=facts,files=raw['files'],warnings=raw['warnings'],
                sweep=p,**native)


def materials(row):
    return tuple(s['glass'] for s in row['surfaces'] if s['glass'])


def blocked(row, settings):
    return {i for name,rules in settings['locks'].items() if 'materials' in rules
            for i in row['units'][name]['cells']}


def candidates(row, settings, diag=None):
    if not settings['fitGlass']:
        return []
    diag = diag or {}
    frozen = blocked(row,settings)
    cat = CATALOG.with_name(row['catalogs'][-1]+'.AGF')
    table = {}
    for line in text(cat).splitlines():
        if line.startswith(('NM H-','NM ZF3 ')):
            r = line.split()
            nd, vd = float(r[4]),float(r[5])
            if 1<nd<3 and vd>0:
                table[r[1]] = (nd,(nd-1)/vd)
    units = row['units']
    coeff = diag.get('seidel',{})
    key = {'color':'CLA','field':'ASTI','fan':'COMA'}.get(diag.get('mode'),'CLA')
    if diag.get('mode')=='color' and abs(diag.get('lateral',0))>=4:
        key = 'CTR'
    def priority(g):
        return sum(abs(coeff.get(str(i),{}).get(key,0)) for i in range(g['first'],g['last']+1))
    groups = [(k,v) for k,v in units.items() if k.startswith('G') and set(v['cells'])-frozen]
    groups.sort(key=lambda kv:(len(kv[1]['members'])>1,priority(kv[1])),reverse=True)
    plans = []
    for name,g in groups:
        cells = [i for i in g['cells'] if i not in frozen and row['surfaces'][i-1]['glass'] in table]
        if not cells:
            continue
        choices = {}
        for i in cells:
            base = row['surfaces'][i-1]['glass']
            n,d = table[base]
            near = [(math.hypot(nd-n,7*(disp-d)),glass) for glass,(nd,disp) in table.items()
                    if abs(nd-n)<.045 and (abs(nd-n)>1e-5 or abs(disp-d)>1e-5)]
            choices[i] = sorted(near)[:6]
        variants = []
        pairs = list(itertools.combinations(cells,2))
        for ids in pairs+[(i,) for i in cells]:
            for comb in itertools.product(*(choices[i] for i in ids)):
                changes = {str(i):c[1] for i,c in zip(ids,comb)}
                names = [changes.get(str(i),old) for i,old in zip(g['cells'],g['materials'])]
                if len(names)!=len(set(names)):
                    continue
                # Thin-power deltas are for ordering real catalog trials only.
                dp,dc = 0.,0.
                for i,(_,glass) in zip(ids,comb):
                    a,b = row['surfaces'][i-1:i+1]
                    factor = a['curvature']-b['curvature']
                    n,d = table[a['glass']]
                    dp += (table[glass][0]-n)*factor
                    dc += (table[glass][1]-d)*factor
                score = sum(c[0] for c in comb)+50*abs(dp)
                if dc*(diag.get('splitFC') or 0)>0:
                    score += .02
                variants.append((len(ids),score,changes))
        variants.sort(key=lambda x:(-x[0],x[1]))
        for size in (2,1):
            for _,score,repl in [v for v in variants if v[0]==size][:3]:
                plans.append(dict(group=name,score=score,replace=repl,coefficient=key,
                                  contribution=priority(g)))
    # Try both cemented groups before testing a second pairing in the first group.
    plans.sort(key=lambda p:(-len(p['replace']),p['score'] if not coeff else -p['contribution']))
    first = {}
    for plan in plans:
        first.setdefault(plan['group'],plan)
    return list(first.values())+[p for p in plans if first[p['group']] is not p]


def history(route, row, best, elapsed, limit, stale):
    trace = route.setdefault('trend',[])
    trace.append(dict(id=row['id'],elapsed=elapsed,angle=row['angle'],axis=row['axis'],
                      worst=row['worst'],best=best['worst'],penalty=best.get('search',{}).get('loss',best['penalty']),
                      values=[v for s in row['surfaces'] for v in (s['thick'],100*s['curvature'])]))
    del trace[:-6]
    if best['passed']:
        return []
    reasons = []
    if route['stale']>=stale:
        reasons.append(f'连续 {stale} 轮没有排名改善')
    if len(trace)>=3:
        tail = trace[-3:]
        if len({(r['angle'],r['axis']) for r in tail})==1 and all(limit-r['worst']>.015 for r in tail):
            reasons.append(f"连续 3 轮弱点为 {row['angle']:g}° {row['axis']}")
        extent = max(max(v)-min(v) for v in zip(*(r['values'] for r in tail)))
        if extent<.01:
            reasons.append('厚度和曲率变化很小')
    if len(trace)>=4:
        first,last=trace[-4],trace[-1]
        seconds=last['elapsed']-first['elapsed']
        gain=last['best']-first['best']
        if first['penalty']-last['penalty']<.01 and gain<.003:
            reasons.append('近 4 轮历史最佳改善不足 0.003')
        if seconds>0:
            route['gainPerMinute']=60*gain/seconds
            if seconds>=30 and route['gainPerMinute']<.002 and first['penalty']-last['penalty']<.01:
                reasons.append('每分钟最低 MTF 改善不足 0.002')
    return reasons
