"""Repeat D and B one at a time under the frozen ABCD plan."""
import argparse
from pathlib import Path
from adaptive import candidates, diagnose
from experiment_abcd import (DATA, Worker, atomic, code_hashes, digest, read, require,
                             resolve_file, run_case, verify)


def retrospective(root):
    """Extra scans after all searches, without feeding results back to any task."""
    out = root/'after'
    out.mkdir()
    rows = {}
    with Worker(out, 'scan') as worker:
        for case in 'BDA':
            task = read(DATA/'tasks'/read(root/case/'run.json')['task']/'task.json')
            key = task['best'] if case == 'A' else task['seeds'][0]
            row = next(x for x in task['records'] if x['id'] == key)
            if case == 'A':
                row = dict(row, angle=30, axis='T', worst=row['fields'][30]['t'])
            cfg = dict(task['config'], diagnose=True, stages=[], targetField=row['angle'])
            raw = worker.run(case, resolve_file(row), cfg)
            require(digest(out/case/'lens.zmx') == row['sha256'], '诊断处方不符')
            result = diagnose(row, raw, out/case)
            atomic(out/case/'summary.json', result)
            report = {k:result[k] for k in ('facts','mode','action','zero','lateral','splitFC','gain')}
            report.update(record=key, sha256=row['sha256'])
            if case in 'BD':
                report['before'] = candidates(row,task['settings'])[0]
                report['after'] = candidates(row,task['settings'],result)[0]
            rows[case] = report
            atomic(out/'results.json',rows)
            print(case, report, flush=True)


def repeat(root, short=False):
    plan = read(root/'plan.json')
    require(plan['engine'] == code_hashes(), '优化代码已变更')
    out = root/('short24' if short else 'serial24')
    out.mkdir()
    cases = 'D' if short else 'DB'
    if short:
        plan['settings']['cycles'] = 1
    atomic(out/'plan.json', dict(plan, schedule=[case+' 24' for case in cases]))
    for case in cases:
        run_case(out, case, 24)
    for case in cases:
        verify(out, case)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('--short', action='store_true', help='另开 D 组单循环对照')
    parser.add_argument('--scan', action='store_true', help='所有实验结束后追加独立扫描')
    args = parser.parse_args()
    repeat(args.root.resolve(), args.short)
    if args.scan:
        retrospective(args.root.resolve())
