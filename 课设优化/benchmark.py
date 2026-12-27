"""Measure complete save/reopen/audit rounds in the same wall-clock window."""
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import psutil

from audit import audit, rank
from zemax import BASE, DATA, ROOT, Worker, read, save, defaults, stamp


def trial(root, n, seconds):
    sources = [BASE, ROOT.parent/'光设原初始结构/初始第二版2.zmx']
    stage = dict(read(ROOT/'course.json')['stages'][-1], cycles=1, sample=2)
    cfg = dict(defaults(), stages=[stage], cores=24//n, curvature=True, glassThickness=True,
               airGap=True, moveStop=True)
    rows, errors, peak = [], [], 0
    with ExitStack() as stack, ThreadPoolExecutor(n) as pool:
        workers = [stack.enter_context(Worker(root,str(i))) for i in range(n)]
        start = time.monotonic()
        def run(i):
            k = i
            while time.monotonic()-start < seconds:
                name = 'r%04d'%k
                try:
                    source = sources[k%2]
                    job = dict(cfg,edgeExtra=[.16 if j==11 and source==BASE else 0 for j in range(1,16)])
                    raw = workers[i].run(name,source,job)
                    r = audit(raw,job,root/name/'lens-s1.zmx')
                    elapsed = time.monotonic()-start
                    rows.append(dict(id=name,time=elapsed,inBudget=elapsed<=seconds,valid=r['valid'],
                                     rank=rank(r),worst=r['worst'],gap=r['surfaces'][10]['minimum']))
                    print(n,name,round(elapsed,2),r['worst'],r['process'],r['errors'],flush=True)
                except Exception as exc:
                    errors.append(str(exc))
                    break
                k += n
        futures = [pool.submit(run,i) for i in range(n)]
        while not all(f.done() for f in futures):
            rss = 0
            for w in workers:
                try:
                    proc = psutil.Process(w.proc.pid)
                    rss += sum(p.memory_info().rss for p in [proc]+proc.children(recursive=True))
                except psutil.Error:
                    pass
            peak = max(peak,rss)
            time.sleep(.25)
        for f in futures:
            f.result()
    valid = [r for r in rows if r['valid'] and r['inBudget']]
    result = dict(workers=n, seconds=seconds, peakRSSMiB=round(peak/2**20), count=len(valid),
                  best=min(valid,key=lambda r:r['rank'],default=None), rounds=rows,errors=errors)
    save(root/'result.json',result)
    print(n, 'count', len(valid), 'RSS',peak//2**20,errors,flush=True)
    return result


if __name__=='__main__':
    root = DATA/'benchmark'/stamp()
    results = []
    for n in (1,2):
        folder = root/str(n)
        folder.mkdir(parents=True)
        results.append(trial(folder,n,60))
        if results[-1]['errors']:
            break
    save(root/'summary.json',results)
