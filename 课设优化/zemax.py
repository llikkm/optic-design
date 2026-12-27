"""AutoLens 0.2: isolated, persistent ZOS-API workers. All writes stay under workspace/."""
import queue
import shutil
import subprocess
import threading
import time
from uuid import uuid4
from datetime import datetime
from pathlib import Path
import psutil

from optimize import ROOT, CATALOG, digest, inspect_lens, read, save, require

DATA = ROOT / 'workspace'
BASE = ROOT / 'runs/20261223-225820-747585/seed01-s6.zmx'
PS = ['powershell.exe', '-NoProfile', '-File', str(ROOT/'run.ps1'), '-Job']
FLAGS = subprocess.CREATE_NO_WINDOW


def stamp():
    return datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'-'+uuid4().hex[:6]


def atomic(path, data):
    tmp = path.with_suffix('.tmp')
    save(tmp, data)
    for _ in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(.05)
    tmp.replace(path)


def defaults():
    return dict(read(ROOT/'course.json'), audit=list(range(31)), stages=[], workbench=True,
                catalogSHA256=digest(CATALOG), availableCatalogs={
                    name:digest(CATALOG.with_name(name+'.AGF'))
                    for name in ('CDGM','SCHOTT','CDGM-ZEMAX202509')
                    if CATALOG.with_name(name+'.AGF').exists()})


def check():
    p = subprocess.run(PS + [str(ROOT), '-Check'], capture_output=True,
                       creationflags=FLAGS, timeout=45)
    return '许可服务正常 · API 编译通过' if p.returncode == 0 else '请在 License Manager 点击 Start，并检查 ZOS-API'


class RoundTimeout(RuntimeError):
    """The native optimizer cancelled cleanly. The API worker can be reused."""


class Worker:
    def __init__(self, root, label='worker'):
        self.root = root
        self.lines = queue.Queue()
        self.proc = subprocess.Popen(PS + [str(root), '-Server'], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=FLAGS)
        def drain():
            try:
                with (root/(label+'.log')).open('ab') as log:
                    for line in self.proc.stdout:
                        log.write(line)
                        log.flush()
                        if line.strip() in (b'@ready', b'@done', b'@failed', b'@timeout'):
                            self.lines.put(line.strip())
            finally:
                self.lines.put(b'@exit')
        self.reader = threading.Thread(target=drain, daemon=True)
        self.reader.start()
        try:
            self.wait(b'@ready', 160)
        except Exception:
            self.close()
            raise

    def wait(self, expected, seconds):
        try:
            msg = self.lines.get(timeout=seconds)
        except queue.Empty:
            raise TimeoutError('Zemax 超时，已保留前一有效存档')
        if msg == b'@timeout':
            raise RoundTimeout('单轮优化超时，已回退至有效存档')
        if msg != expected:
            raise RuntimeError('Zemax 执行失败，请检查许可和工作进程日志')

    def run(self, name, source, cfg):
        folder = self.root/name
        folder.mkdir()
        file = 'lens'+source.suffix.lower()
        shutil.copyfile(source, folder/file)
        save(folder/'job.json', dict(cfg, inputs=[file], source=source.name, sha256=digest(source)))
        self.proc.stdin.write((name+'\n').encode('ascii'))
        self.proc.stdin.flush()
        self.wait(b'@done', 180)
        if cfg.get('diagnose'):
            return read(folder/'diagnosis.json')
        stem = 'lens-s1' if cfg['stages'] else 'lens'
        path = folder/(stem+'.zmx')
        inspect_lens(path, audit=True, archive=True)
        result = read(folder/(stem+'.json'))
        require(result['tag']==stem and result['sample']==cfg['auditSample'], '复核记录不匹配')
        result['sha256'] = digest(path)
        return result

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=12)
            self.reader.join(timeout=3)
            if not self.reader.is_alive():
                self.proc.stdout.close()
        except subprocess.TimeoutExpired:
            # A blocked synchronous API call can outlive EOF. Only this pipe's own
            # API child is eligible for cleanup, never an interactive application.
            children = []
            try:
                for p in psutil.Process(self.proc.pid).children():
                    args = [arg.lower().replace('"','') for arg in p.cmdline()]
                    if (p.name().lower()=='opticstudio.exe' and '-server' in args
                            and '-pid='+str(self.proc.pid) in args):
                        children.append(p)
            except psutil.NoSuchProcess:
                pass
            self.proc.terminate()
            self.proc.wait(timeout=5)
            _, remaining = psutil.wait_procs(children,timeout=4)
            for p in remaining:
                try:
                    p.terminate()
                except psutil.NoSuchProcess:
                    pass
            self.reader.join(timeout=3)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def originals():
    for folder, ext, kind in [('光设原初始结构','*.zmx','课设'), ('光设失败结构','*.zos','诊断')]:
        for path in sorted((ROOT.parent/folder).glob(ext)):
            yield path, kind
    yield BASE, 'V0.1'


def capture(files, progress=print):
    root = DATA/'library'/stamp()
    root.mkdir(parents=True)
    cfg = defaults()
    records = []
    with Worker(root) as worker:
        for i, (source, kind) in enumerate(files, 1):
            name = 'i%03d'%i
            item = dict(id=root.name+'-'+name, name=source.name, kind=kind,
                        original=str(source), sourceHash=digest(source))
            try:
                if source.suffix.lower()=='.zmx':
                    inspect_lens(source, audit=True, archive=True)
                r = worker.run(name, source, cfg)
                item['sha256'] = r['sha256']
                progress(f"{i} {source.name}  {r['efl']:.4f} mm  {r['status'] or 'OK'}")
            except Exception as error:
                item['error'] = str(error)
                progress(f'{i} {source.name}  {error}')
            records.append(item)
            atomic(root/'index.json', records)
            if worker.proc.poll() is not None:
                break
    return root


if __name__ == '__main__':
    print(capture(originals()))
