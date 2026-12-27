"""Independent spherical geometry, d-line paraxial diagnostics and acceptance rules."""
import hashlib
import json
import math

from optimize import evaluate, half_field, require, text


def sign(x, tol):
    return '+' if x > tol else '-' if x < -tol else '0'


def sag(c, h):
    # Stable even for nearly planar surfaces.
    return c*h*h / (1 + math.sqrt(1-(c*h)**2))


def geometry(rows, image, cfg):
    errors, review, violations = [], [], []
    deficit = 0
    for i, (a,b) in enumerate(zip(rows, rows[1:]+[image])):
        lo, hi = (cfg['minGlass'], cfg['maxGlass']) if a['glass'] else (cfg['minAir'], cfg['maxAir'])
        label = f"面 {a['id']}–{b.get('id','像面')}"
        d = a['thick']
        for value, limit, title in [(lo-d, lo, '中心不足'), (d-hi, hi, '中心超限')]:
            if value > 1e-8:
                violations.append(f'{label} {title} {value:.4f} mm')
                deficit += value/limit
        a.update(common=None, atEdge=None, minimum=None, extra=0)
        if d <= 0:
            errors.append(label+' 中心相交或重合')
        if any(not math.isfinite(x.get('semi', math.nan)) or x['semi']<=0 or
               abs(x['curvature']*x['semi'])>1 for x in (a,b)):
            review.append(label+' 净口径缺失或超出球面定义域')
            continue
        h = min(a['semi'], b['semi'])
        edge = d+sag(b['curvature'],h)-sag(a['curvature'],h)
        # At positive height the sag slope c*h/sqrt(1-(c*h)^2) increases
        # strictly with c. The minimum of the difference is at an endpoint.
        a.update(common=h, atEdge=edge, minimum=min(d,edge),
                 extra=max(0, a['edge']-edge))
        if edge <= 0:
            errors.append(label+' 边缘相交或重合')
        if edge < lo-1e-8:
            violations.append(f'{label} 同高边缘 {edge:.4f} mm，差 {lo-edge:.4f} mm')
            deficit += (lo-edge)/lo
    return errors, review, violations, deficit


def power(rows, start, end):
    # Trace a unit-height collimated paraxial ray using reduced angle n*u.
    y, u, n = 1., 0., 1.
    for i in range(start, end+1):
        r = rows[i]
        m = r['nd'] if i<end else 1.
        u -= (m-n)*r['curvature']*y
        if i<end:
            y += r['thick']*u/m
        n = m
    return -1000*u


def structure(rows):
    pieces, groups, virtual = [], [], []
    stop = next(i for i,r in enumerate(rows) if r['stop'])
    for i, r in enumerate(rows):
        left = rows[i-1]['glass'] if i else ''
        g = r['glass']
        r['role'] = ('光阑' if r['stop'] else '虚拟' if left==g else
                     '胶合' if left and g else '折射')
        if r['role']=='虚拟':
            virtual.append(r['id'])
        if not g or left==g:
            continue
        j = i+1
        while j<len(rows) and rows[j]['glass']==g:
            j += 1
        require(j<len(rows), '镜片缺少后表面')
        pieces.append((i,j))
        if left:
            groups[-1].append(len(pieces))
        else:
            groups.append([len(pieces)])
    require(len(pieces)>=2, '缺少完整镜片')
    units = {}
    def unit(name, numbers):
        first, last = pieces[numbers[0]-1][0], pieces[numbers[-1]-1][1]
        p = power(rows,first,last)
        indices = [pieces[k-1][0] for k in numbers]
        bends = [''.join(sign(rows[i]['curvature'],1e-5) for i in pieces[k-1]) for k in numbers]
        units[name] = dict(first=rows[first]['id'], last=rows[last]['id'], power=p,
                           sign=sign(p,.1), direction='/'.join(bends),
                           materials=[rows[i]['glass'] for i in indices],
                           members=numbers, cells=[rows[i]['id'] for i in indices])
    for k in range(1,len(pieces)+1):
        unit('L'+str(k), [k])
    for k, members in enumerate(groups,1):
        unit('G'+str(k),members)
    unit('tail',[len(pieces)-1,len(pieces)])
    before = sum(j<=stop for _,j in pieces)
    layout = [before,[len(g) for g in groups]]
    family = f"光阑前 {before} 片 · "+' '.join(
        str(len(g))+units['G'+str(i)]['sign'] for i,g in enumerate(groups,1))
    return dict(count=len(pieces), layout=layout, units=units, family=family, virtual=virtual)


def changes(old, new):
    if old['layout']!=new['layout']:
        return ['片组结构改变']
    diffs = []
    for key,a in old['units'].items():
        b = new['units'][key]
        if key.startswith('G') and len(a['members'])==1:
            continue
        if a['sign']+b['sign'] in ('+-','-+'):
            diffs.append(key+' 光焦度反转')
        if key.startswith('L') and any(x+y in ('+-','-+') for x,y in zip(a['direction'],b['direction'])):
            diffs.append(key+' 弯曲方向改变')
    return diffs


def prescription(path):
    # Ignore presentation, optimizer operands and variable flags, keep optical inputs.
    data = []
    for line in text(path).splitlines():
        cols = line.split()
        if not cols:
            continue
        key, vals = cols[0], cols[1:]
        if key in ('CURV','GLAS','DISZ','CONI','DIAM','MEMA'):
            vals = vals[:1]
        elif key not in ('MODE','UNIT','ENPD','GCAT','RAIM','ENVD','SURF','TYPE','STOP','PWAV','WAVM','POLS'):
            continue
        data.append([key,*vals])
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def audit(raw, cfg, path):
    rows = raw['surfaces']
    require(all(r['id']==i and math.isfinite(r['curvature']) and
                math.isfinite(r['thick']) and math.isfinite(r['edge']) and
                (1<r['nd']<3 if r['glass'] else r['nd']==1) for i,r in enumerate(rows,1)),
            '无效面数据或缺失折射率')
    require(all(math.isfinite(p['distortion']) and math.isfinite(p['height']) for p in raw['fields']),
            '主光线数据无效')
    evaluate(raw,cfg,15.2)
    errors, review, violations, penalty = geometry(rows,raw['image'],cfg)
    if raw['status']:
        errors.append(raw['status'])
    if any(max(f['s'],f['t'])<=0 for f in raw['fields']):
        review.append('视场双向 MTF 为零，需确认追迹')
    raw.update(structure(rows))
    if raw['virtual']:
        review.append('虚拟面 '+str(raw['virtual'])+'，须复核实际间距')
    lines = text(path).splitlines()
    catalogs = next(line.split()[1:] for line in lines if line.startswith('GCAT '))
    half = half_field(line.split() for line in lines)
    if half!=30:
        review.append(f'原半视场 {half:g}°，已按 30° 复核')
    raw.update(errors=errors, review=review, process=violations, valid=not(errors or review),
               assembly='机械外缘、平台和倒角待装配复核', penalty=raw['penalty']+penalty,
               passed=not(errors or review or violations or raw['issues']),
               fingerprint=prescription(path), catalogs=catalogs)
    return raw


def rank(r):
    return (not r['valid'],not r['passed'],r['penalty'],-r['worst'],r['distortion'])
