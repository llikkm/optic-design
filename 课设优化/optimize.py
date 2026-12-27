"""Command line driver for the 38 mm course objective. Python 3.10+, stdlib only."""
import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
from uuid import uuid4
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG = Path.home() / 'Documents/Zemax/Glasscat/CDGM.AGF'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(path):
    data = path.read_bytes()
    return data.decode('utf16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'latin1')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def half_field(lines):
    """OpticStudio stores fields after the first twelve in FEFD records."""
    expected=None
    values=[]
    extra=[]
    for cols in lines:
        if not cols:
            continue
        if cols[0]=='FTYP':
            require(len(cols)>3 and expected is None,'视场定义无效')
            expected=int(cols[3])
        elif cols[0]=='YFLN':
            require(not values,'重复的 Y 视场定义')
            values=list(map(float,cols[1:]))
        elif cols[0]=='FEFD':
            require(len(cols)==9,'扩展视场数据不完整')
            x,y,weight,*vignette=map(float,cols[1:])
            require(x==0 and not any(vignette),'扩展视场不允许预设渐晕或非零 X 视场')
            require(math.isfinite(weight),'扩展视场权重无效')
            extra.append(y)
    require(values and len(values)+len(extra)==expected,'处方视场数与数据不符')
    require(all(math.isfinite(v) for v in values+extra),'视场角无效')
    return max(values+extra)


def inspect_lens(path, audit=False, archive=False):
    """Reject files outside the supported all-spherical, infinity-focus course family."""
    lines = [line.split() for line in text(path).splitlines() if line.strip()]
    def records(name):
        return [r[1:] for r in lines if r[0] == name]
    for key in ('MODE','UNIT','ENPD','FTYP','PWAV','YFLN','MNUM','GCAT','DISZ'):
        require(records(key) and records(key)[0], f'{path.name} 缺少必要字段 {key}')
    require(path.suffix.lower() == '.zmx' and records('MODE') == [['SEQ']], '只支持顺序模式 ZMX')
    require(records('UNIT')[0][0]=='MM' and records('DISZ')[0][0]=='INFINITY', '要求毫米、无限远物距')
    require(len(records('STOP'))==1 and len(records('GLAS')) in ((8,9) if audit else (8,)),
            '本版优化器限课设的 8 片单光阑结构，9 片版本可用 --audit 复核')
    require(len(records('TYPE'))==len(records('SURF')) and
            all(r==['STANDARD'] for r in records('TYPE')) and
            all(float(r[0])==0 and (len(r)<2 or float(r[1])==0) for r in records('CONI')),
            '禁止非球面及可变圆锥系数')
    require(not any(r[0] in ('ZPLM','USERSURF','DLL','USYM') for r in lines), '不支持用户宏或自定义面')
    catalogs = [['SCHOTT','CDGM'], ['CDGM']]
    if archive:
        catalogs.append(['CDGM-ZEMAX202509'])
    require(records('GCAT')[0] in catalogs, '玻璃库顺序超出支持范围')
    require(records('MNUM')[0][0]=='1', '仅支持单组态')
    require(all(r[0] not in ('___BLANK','MIRROR') for r in records('GLAS')), '不支持虚拟材料')
    require(records('FTYP')[0][0]=='0' and records('FTYP')[0][3]=='3' and
            int(records('PWAV')[0][0])==2, '要求角度视场和三波长，d 光为主波长')
    for wave, expected in zip(records('WAVM')[:3], [.4861327,.5875618,.6562725], strict=True):
        require(abs(float(wave[1])-expected)<1e-6 and float(wave[2])==1, '仅支持课设 F/d/C 三色等权')
    require(all(float(x)==0 for k in ['VDXN','VDYN','VCXN','VCYN','VANN','XFLN'] for r in records(k) for x in r),
            '不允许预设渐晕或非零 X 视场')
    half = half_field(lines)
    require(half==30 or (archive and audit and half==27), '课设半视场必须为 30°')
    pupil = float(records('ENPD')[0][0])
    require(abs(pupil-15.2)<1e-8, '课设入瞳直径须为 15.2 mm')
    return pupil


def prepare(config, sources, fixed=False, audit=False, start=1):
    cfg = read(config)
    if start!=1:
        require(not audit and sources and 1<start<=len(cfg['stages']),
                '--start 续算时需要指定上一轮 ZMX，且起始轮次须在配置内')
        cfg['stages'] = cfg['stages'][start-1:]
    cfg['start'] = start
    if audit:
        cfg['stages'] = []
    if fixed:
        for stage in cfg['stages']:
            stage['fitGlass'] = False
    for key in ('frequency','focal','focalTolerance','fTolerance','lengthMax','backMin','threshold'):
        require(cfg[key]>0, f'{key} 必须大于零')
    for s in cfg['stages']:
        require(s.get('method') in ('Wavefront','Contrast','Spot','MTF'), '未知的优化方法')
        require(all(s.get(k,0)>0 for k in ('length','back','focusWeight','geomWeight','mtfWeight')),
                '请为每轮指定正数总长、后截距和优化权重')
        require(s.get('edge',0)>=0 and s.get('dispersion',0)>=0, '余量及色散权重不能为负')
        require(s['cycles'] in (1,5,10,50) and 1<=s['sample']<=5, '不支持的循环数或采样档位')
        require(s['method']!='MTF' or 0<s['mtf']<1, 'MTF 目标超出范围')
    for fields in [cfg['fields']]+[s['fields'] for s in cfg['stages'] if 'fields' in s]:
        require(fields==sorted(set(fields)) and fields[0]==0 and fields[-1]==30, '优化视场必须由 0° 递增到 30°')
    step = cfg['auditStep']
    require(.5<=step<=5 and 3<=cfg['auditSample']<=6 and 1<=cfg['cores']<=24, '复核或线程设置越界')
    cfg['audit'] = sorted(set([0,21,30]+[round(i*step,8) for i in range(math.ceil(30/step))]))
    if any(s.get('fitGlass') for s in cfg['stages']):
        rows = [r.split() for r in text(CATALOG).splitlines() if r.startswith(('NM H-', 'NM ZF3 '))]
        require(rows, '未找到 CDGM 玻璃')
        cfg['glassNames'] = [r[1] for r in rows]
        cfg['glassData'] = [[float(r[4]),float(r[5])] for r in rows]
    inputs = sources or [config.parent / p for p in cfg['sources']]
    require(inputs, '至少需要一个初始镜头')
    for p in inputs:
        inspect_lens(p,audit)
    folder = ROOT/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        folder = folder.with_name(folder.name+'-'+uuid4().hex[:8])
        folder.mkdir()
    cfg['inputs'] = []
    cfg['originals'] = {}
    cfg['catalogSHA256'] = digest(CATALOG)
    for i,p in enumerate(inputs,1):
        name = 'seed%02d.zmx'%i
        cfg['inputs'].append(name)
        cfg['originals'][name] = {'file':p.name, 'sha256':digest(p)}
        shutil.copyfile(p, folder/name)
    save(folder/'job.json', cfg)
    return folder


def evaluate(result, cfg, pupil):
    fields = result['fields']
    require([r['angle'] for r in fields]==cfg['audit'], '复核视场不完整')
    worst, angle, axis = min((r[k], r['angle'], k.upper()) for r in fields for k in ('s','t'))
    require(all(0<=r[k]<=1.000001 for r in fields for k in ('s','t')), 'MTF 数据无效')
    surfaces = result['surfaces']
    require(len(surfaces)>=15 and abs(sum(r['thick'] for r in surfaces)-result['total'])<1e-5
            and abs(surfaces[-1]['thick']-result['back'])<1e-5, '长度复核不一致')
    f, length, back = result['efl'], result['total'], result['back']
    limits = [
        ('焦距', abs(f-cfg['focal']) - cfg['focalTolerance'], cfg['focalTolerance']),
        ('F 数', abs(f/pupil-cfg['fNumber']) - cfg['fTolerance'], cfg['fTolerance']),
        ('总长', length-cfg['lengthMax'], 1), ('后截距',cfg['backMin']-back,1),
        ('MTF',cfg['threshold']-worst,cfg['threshold'])]
    process = []
    for row in surfaces:
        kind = 'Glass' if row['glass'] else 'Air'
        for name,delta in [('中心下限',cfg['min'+kind]-row['thick']),('中心上限',row['thick']-cfg['max'+kind]),
                           ('边缘下限',cfg['min'+kind]-row['edge'])]:
            if delta>1e-8:
                process.append(f"面{row['id']} {name}差 {delta:.4f} mm")
    issues = [name for name,delta,_ in limits if delta>1e-10]
    if result['status']:
        issues.append(result['status'])
    failed = [r['angle'] for r in fields if min(r['s'],r['t'])<cfg['threshold']]
    result.update(worst=worst, angle=angle, axis=axis, fno=f/pupil, issues=issues, process=process, failed=failed,
                  distortion=max(abs(r['distortion']) for r in fields),
                  penalty=sum(max(delta,0)/scale for _,delta,scale in limits))
    return result


def rank(r):
    # Within feasible designs, prefer the strongest worst-field MTF.
    return (bool(r['status']), bool(r['issues'] or r['process']), bool(r['issues']),
            r['penalty'], len(r['process']), -r['worst'], r['distortion'])


def summarize(folder,quiet=False):
    from report import render
    cfg = read(folder/'job.json')
    last = folder/'summary.json'
    previous = {row['tag']:row.get('fileSHA256') for row in read(last)['results']} if last.exists() else {}
    results = []
    for source in cfg['inputs']:
        stem = Path(source).stem
        for idx in range(len(cfg['stages'])+1):
            tag = stem if not idx else f'{stem}-s{idx}'
            if not (folder/(tag+'.json')).exists():
                continue
            pupil = inspect_lens(folder/(tag+'.zmx'),not cfg['stages'])
            row = evaluate(read(folder/(tag+'.json')), cfg, pupil)
            require(row['tag']==tag, '复核文件名与内部记录不符')
            row['method'] = ('初始' if cfg['stages'] else '复核') if idx==0 else cfg['stages'][idx-1]['method']
            row['stage'] = cfg.get('start',1)+idx-1 if idx else 0
            row['fileSHA256'] = digest(folder/(tag+'.zmx'))
            require(previous.get(tag) in (None,row['fileSHA256']), f'{tag} 镜头已变化，请重新复核')
            if idx==0:
                require(row['fileSHA256']==cfg['originals'][source]['sha256'], '副本已修改，请重新验收')
            results.append(row)
    require(results, '没有完成任何一轮复核，请检查 run.log')
    best = min(results,key=rank)
    save(folder/'summary.json', {'best':best['tag'],'results':results})
    render(folder, cfg, results, best)
    if quiet:
        return
    print('推荐存档',best['tag'], '最低 MTF %.5f'%best['worst'],
          '未通过项',best['issues']+best['process'] or '无')
    print('报告',folder/'index.html')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources',type=Path,nargs='*')
    parser.add_argument('--config', type=Path, default=ROOT/'course.json')
    parser.add_argument('--start',type=int,default=1,help='从配置中的第几轮开始，需指定存档路径')
    parser.add_argument('--fixed',action='store_true',help='锁定所有玻璃')
    parser.add_argument('--audit',action='store_true',help='只复核，不优化')
    parser.add_argument('--report',type=Path,help='从已有实验目录重新生成报告')
    parser.add_argument('--open', action='store_true',help='完成后在浏览器打开本地报告')
    args = parser.parse_args()
    if args.report:
        summarize(args.report)
        return
    folder=prepare(args.config,args.sources,args.fixed,args.audit,args.start)
    print('实验目录',folder,flush=True)
    cmd=['powershell.exe','-NoProfile','-File',str(ROOT/'run.ps1'),'-Job',str(folder/'job.json')]
    with (folder/'run.log').open('wb') as log, subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            log.write(line)
            log.flush()
            sys.stdout.buffer.write(line)
            sys.stdout.flush()
            if b'minMTF=' in line:
                try:
                    summarize(folder,quiet=True)
                except (ValueError,OSError) as error:
                    print('本轮中间报告未生成',error,flush=True)
    if any(folder.glob('seed*.json')):
        summarize(folder)
        if args.open:
            import os
            os.startfile(folder/'index.html')
    if proc.returncode:
        raise SystemExit(f'实验未完整结束，请查看 {folder / "run.log"}')


if __name__=='__main__':
    main()
