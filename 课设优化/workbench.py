"""Local-only AutoLens 0.2 workbench. Python 3.10+."""
import argparse
import base64
import ctypes
import json
import io
import zipfile
import re
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from library import catalog, rebuild, representatives, resolve_file
from optimize import ROOT, read, require
from search import Search, new_task
from zemax import DATA, atomic, capture, check, originals, stamp

TOKEN = secrets.token_hex(24)
HOST = '127.0.0.1'


def free_gib():
    # MEMORYSTATUSEX is two DWORDs followed by seven DWORD64s.
    info = (ctypes.c_uint64*8)()
    info[0] = ctypes.sizeof(info)
    return info[2]/2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)) else 0


def default_slots():
    files = sorted(DATA.glob('benchmark/*/summary.json'))
    if files:
        test = read(files[-1])
        if len(test)==2 and test[1]['count']>test[0]['count'] and not test[1]['errors']:
            return 2
    return 1


def course_seeds(library):
    # Repeat the same selection inside the original set, excluding snapshots.
    return representatives([r for r in library if r.get('kind')=='课设' and r.get('valid')])


class Desk:
    def __init__(self):
        DATA.mkdir(exist_ok=True)
        self.guard = threading.RLock()
        self.running = {}
        self.licence = '检查中'
        self.message = ''
        self.importing = False
        self.limit = default_slots()
        if (DATA/'settings.json').exists():
            self.limit = read(DATA/'settings.json')['limit']
        self.library = catalog()
        self.tasks = {}
        for path in sorted(DATA.glob('tasks/*/task.json'), reverse=True):
            t = read(path)
            if t['state'] in ('启动中','运行中','暂停中','停止中'):
                t.update(state='中断暂停',active='')
                atomic(path,t)
            self.tasks[t['id']] = t
        self.probe()

    def probe(self):
        def run():
            try:
                self.licence = check()
            except Exception as exc:
                self.licence = str(exc)
        threading.Thread(target=run,daemon=True).start()

    def rows(self):
        return {r['id']:r for r in self.library+[r for t in self.tasks.values() for r in t['records']]}

    def snapshot(self):
        with self.guard:
            tasks = []
            for t in self.tasks.values():
                active = self.running.get(t['id'])
                row = read(DATA/'tasks'/t['id']/'task.json') if active else t
                if active and active.deadline:
                    row['remaining'] = max(0,active.deadline-time.monotonic())
                tasks.append({k:v for k,v in row.items() if k not in ('config','stages','bestRank')})
            return dict(library=self.library,courseSeeds=course_seeds(self.library),tasks=tasks,license=self.licence,
                        message=self.message,importing=self.importing,limit=self.limit,
                        free=round(free_gib(),1),running=list(self.running))

    def launch(self,t):
        key = t['id']
        require(key not in self.running, '任务已在运行')
        require(not self.importing and len(self.running)<self.limit, '计算位置已占用，请稍后再试')
        require(not self.running or free_gib()>3, '可用内存不足 3 GiB，暂用单任务')
        require(t['remaining']>0,'预算已用完，可从有效存档新建任务')
        engine = Search(t,lambda:12 if len(self.running)>1 else 24)
        self.running[key] = engine
        def run():
            try:
                engine.run()
            finally:
                with self.guard:
                    self.running.pop(key,None)
                    if t['state']=='异常暂停' and self.running:
                        self.limit = 1
                        self.message = '有实例异常，后续采用单任务。请检查许可或工作进程日志。'
        threading.Thread(target=run,daemon=False).start()

    def load(self,files):
        require(not self.importing and not self.running,'请等运行中的任务保存后再导入')
        if files:
            require(len(files)<=64,'每批最多 64 份')
            folder = DATA/'uploads'/stamp()
            folder.mkdir(parents=True)
            inputs = []
            for i,f in enumerate(files):
                name = f['name']
                require(re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]{1,150}\.(?:zos|zmx)',name,re.I)
                        and not Path(name).is_reserved(), '文件名无效')
                path = folder/str(i)/name
                path.parent.mkdir()
                path.write_bytes(base64.b64decode(f['data'],validate=True))
                inputs.append((path,'导入'))
        else:
            known = {x['sourceHash'] for x in self.library if not x.get('error')}
            from optimize import digest
            inputs = [(p,k) for p,k in originals() if digest(p) not in known]
        if not inputs:
            self.message = '内置镜头已全部导入'
            return
        self.importing = True
        self.message = f'正在复核 {len(inputs)} 份副本'
        def run():
            try:
                capture(inputs,lambda msg:setattr(self,'message',msg))
                self.library = rebuild()
                self.message = f'镜头库共 {len(self.library)} 份，读取失败 {sum("error" in r for r in self.library)} 份'
            except Exception as e:
                self.message = str(e)
            finally:
                self.importing = False
        threading.Thread(target=run,daemon=False).start()

    def act(self, data):
        with self.guard:
            cmd = data['cmd']
            key = data.get('id')
            if cmd=='import':
                self.load(data.get('files'))
            elif cmd=='settings':
                require(data['limit'] in (1,2),'并发设置错误')
                self.limit = int(data['limit'])
                atomic(DATA/'settings.json',dict(limit=self.limit))
                self.probe()
            elif cmd in ('start','diagnose'):
                require(not self.importing and len(self.running)<self.limit, '计算位置已占用')
                require(not self.running or free_gib()>3,'内存紧张，暂用单任务')
                rows = self.rows()
                if cmd=='diagnose':
                    require(key in rows,'未知镜头')
                    data=dict(ids=[key],analysisOnly=True,fitGlass=False,lengthTest=data.get('lengthTest',False),
                              name='像差诊断 · '+rows[key]['name'])
                t = new_task([rows[i] for i in data['ids']],data)
                key = t['id']
                self.tasks = {key:t,**self.tasks}
                self.launch(t)
            elif cmd=='恢复':
                self.launch(self.tasks[key])
            elif cmd in ('暂停','停止'):
                if key in self.running:
                    self.running[key].control(cmd)
                else:
                    require(cmd=='停止','任务已暂停')
                    t = self.tasks[key]
                    t['state'] = cmd
                    atomic(DATA/'tasks'/key/'task.json',t)
            else:
                raise ValueError('未知操作')
            return {'id':key}


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send_bytes(self, body, mime, download=None, status=200):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        if download:
            self.send_header('Content-Disposition','attachment; filename="'+download+'"')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def reply(self,obj,status=200,download=None):
        self.send_bytes(json.dumps(obj,ensure_ascii=False,allow_nan=False).encode(),
                        'application/json; charset=utf-8',download,status)

    def valid_host(self):
        return self.headers.get('Host')==self.server.address

    def do_GET(self):
        if not self.valid_host():
            return self.send_error(403)
        path = urlsplit(self.path).path
        try:
            if path=='/':
                html = (ROOT/'desk.html').read_text(encoding='utf8').replace('__TOKEN__',TOKEN)
                self.send_bytes(html.encode(),'text/html; charset=utf-8')
            elif path in ('/desk.js','/desk.css'):
                self.send_bytes((ROOT/path[1:]).read_bytes(),
                                'text/javascript; charset=utf-8' if path.endswith('.js') else 'text/css')
            elif path=='/state':
                self.reply(self.server.desk.snapshot())
            elif path.startswith('/diagnosis/'):
                _,_,key,index=path.split('/')
                task=self.server.desk.tasks[key]
                require(index.isdecimal() and int(index)<len(task['diagnostics']),'诊断记录无效')
                report=task['diagnostics'][int(index)]
                directory=(DATA/'tasks'/key/report['folder']).resolve()
                require(directory.parent==(DATA/'tasks'/key).resolve(),'诊断路径无效')
                out=io.BytesIO()
                with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
                    for file in directory.iterdir():
                        if not file.is_symlink() and file.suffix in ('.txt','.json'):
                            z.write(file,file.name)
                self.send_bytes(out.getvalue(),'application/zip',key+'-diagnosis-'+index+'.zip')
            elif path.startswith('/export/'):
                key,ext = path[8:].rsplit('.',1)
                row = self.server.desk.rows()[key]
                lens = resolve_file(row)
                if ext=='zmx':
                    self.send_bytes(lens.read_bytes(),'application/octet-stream',key+'.zmx')
                elif ext=='json':
                    self.reply(row,download=key+'.json')
                else:
                    self.send_error(404)
            else:
                self.send_error(404)
        except (KeyError,ValueError,OSError) as exc:
            self.reply({'error':str(exc)},400)

    def do_POST(self):
        if self.path!='/action' or not self.valid_host() or self.headers.get('X-Desk')!=TOKEN:
            return self.send_error(403)
        try:
            size = int(self.headers['Content-Length'])
            require(0<size<=32*1024*1024, '每批上传编码后不超过 32 MiB')
            self.reply(self.server.desk.act(json.loads(self.rfile.read(size))))
        except Exception as e:
            self.reply({'error':str(e)},400)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--open',action='store_true')
    args = parser.parse_args()
    address = HOST+':8765'
    url = 'http://'+address+'/'
    try:
        server = ThreadingHTTPServer((HOST,8765),Handler)
    except OSError:
        import urllib.request
        with urllib.request.urlopen(url,timeout=3) as page:
            require(b'AutoLens' in page.read(1024),'8765 端口已被其他程序占用')
        webbrowser.open(url)
    else:
        server.address = address
        server.desk = Desk()
        print('AutoLens 0.2  '+url,flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            for engine in list(server.desk.running.values()):
                engine.control('暂停')
        finally:
            server.server_close()
