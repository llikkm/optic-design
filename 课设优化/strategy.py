"""Course lens search policy. This module never changes the acceptance criteria."""
from statistics import median


PHASES = {'rough':'粗优化', 'balance':'失衡起点粗调', 'recover':'换玻璃后恢复',
          'tighten':'尺寸收紧', 'polish':'自适应精修', 'continue':'达标后精修',
          'clearance':'修正剩余尺寸'}


def metrics(row, cfg):
    """All 31 fields, both directions. A smaller loss guides search only."""
    values = [min(f['t'], f['s']) for f in row['fields']]
    target = cfg['threshold']
    deficits = [max(0, target-v)/target for v in values]
    failed = sum(d > 0 for d in deficits)
    mid = median(values)
    mean = sum(deficits)/len(values)
    optics = (.40*max(deficits) + .25*mean + .20*max(0,1-mid/target)
              + .15*failed/len(values))
    # Fixed entrance pupil. Convert both errors to mm and charge the larger once.
    pupil = cfg['focal']/cfg['fNumber']
    focus = max(0, abs(row['efl']-cfg['focal'])-cfg['focalTolerance'],
                (abs(row['fno']-cfg['fNumber'])-cfg['fTolerance'])*pupil)
    length = max(0, row['total']-cfg['lengthMax'])
    back = max(0, cfg['backMin']-row['back'])
    gaps = 0
    for s in row['surfaces']:
        kind = 'Glass' if s['glass'] else 'Air'
        lo, hi = cfg['min'+kind], cfg['max'+kind]
        edge = s.get('minimum')
        gaps += max(0, 1-(edge if edge is not None else s['thick'])/lo, s['thick']/hi-1)
    # Bound every term, so a poor starting point cannot drown out all field data.
    size = (.25*focus/(focus+.1) + .25*length/(length+1)
            + .25*back/(back+1) + .25*gaps/(gaps+.25))
    return dict(median=mid, meanDeficit=mean, failed=failed, optics=optics, size=size,
                loss=.5*(optics+size))


def search_rank(row):
    """Feasibility is absolute. Among accepted lenses use the original worst-field rule."""
    cost = 0 if row['passed'] else row['search']['loss']
    return (not row['valid'], not row['passed'], cost, -row['worst'], row['distortion'])


def phase_for(row, cfg):
    if row['passed']:
        return 'continue'
    m = row['search']
    if not m['failed'] and m['size'] < .15:
        return 'clearance'
    if m['median'] < .5*cfg['threshold'] and row['worst'] < .15*cfg['threshold']:
        return 'balance'
    if m['size'] > .20 or row['worst'] < .65*cfg['threshold'] or m['median'] < .8*cfg['threshold']:
        return 'rough'
    if m['size'] > .15 or row['worst'] < .8*cfg['threshold']:
        return 'tighten'
    return 'polish'


def recovered(row, baseline):
    """Do not mistake dimensional progress for recovery of the image."""
    a, b = row['search'], baseline['search']
    return (row['passed'] or
            (a['optics'] <= b['optics']+.035 and a['median'] >= .85*b['median']
             and row['worst'] >= .80*baseline['worst']))


def select_route(task, rows):
    routes = task['routes']
    if not task.get('policy'):
        from audit import rank
        return min(routes, key=lambda r:(r['rounds'],rank(rows[r['best']])))
    # Each seed gets a first run. Reserve the first refit, then let a recovered
    # design reach precision work before spending a second round in a deep dip.
    live=[r for r in routes if not r.get('retired')]
    def key(r):
        best=rows[r['best']]
        score=best['search']['loss']
        age = task['counter']-r.get('lastDispatch',0)
        if r.get('retry'):
            return (0, -age)
        if not r['rounds']:
            return (1, score)
        if r.get('phase')=='clearance' and not r['stale']:
            return (2, score)
        if age >= max(4, 2*len(live)):
            return (3, -age)
        if r.get('recovery',{}).get('left')==2:
            return (4, score)
        if (not best['passed'] and r.get('phase') in ('tighten','polish')
                and not r.get('recovery') and score < .20 and not r['stale']):
            return (5, score)
        if r.get('firstTrial') or r.get('recovery'):
            return (6, -age)
        return (7, score-.02*age)
    return min(live, key=key)
