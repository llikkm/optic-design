"""Render a read-only task snapshot. Does not reopen, pause or start live tasks."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

from playwright.sync_api import sync_playwright
import workbench as web
from review_abcd import DATA, groups, read


def check(root):
    tasks=[]
    for key,folder,c in groups(root):
        run=read(folder/c/'run.json')
        tasks.append(read(DATA/'tasks'/run['task']/'task.json'))
    snapshot=dict(license='离线复核',free=0,limit=1,message='',running=[],tasks=tasks,library=web.catalog())
    snapshot['courseSeeds']=web.course_seeds(snapshot['library'])
    with web.ThreadingHTTPServer((web.HOST,0),web.Handler) as http:
        http.address=web.HOST+':'+str(http.server_port)
        http.desk=SimpleNamespace(snapshot=lambda:snapshot)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='msedge',headless=True)
                page=browser.new_page(viewport={'width':1440,'height':1040})
                page.set_default_timeout(8000)
                errors=[]
                page.on('pageerror',lambda exc:errors.append(str(exc)))
                page.goto('http://'+http.address)
                page.locator('#create').click()
                assert page.locator('#roughCycles').input_value()=='50'
                assert page.locator('#cycles').input_value()=='10'
                checked=page.locator('input[name=seed]:checked')
                initial=checked.evaluate_all('nodes=>nodes.map(n=>n.value)')
                page.locator('#courseOnly').click()
                picked=checked.evaluate_all('nodes=>nodes.map(n=>n.value)')
                assert {r['name'] for r in snapshot['library'] if r['id'] in picked}=={'初始第二版2.zmx','初始第二版.zmx'}
                page.locator('#allSeeds').click()
                assert checked.evaluate_all('nodes=>nodes.map(n=>n.value)')==initial
                page.locator('#cancel').click()
                for t in tasks:
                    page.locator('[data-task="'+t['id']+'"]').click()
                    page.get_by_text('搜索阶段',exact=True).wait_for()
                    assert page.locator('tr[data-id]').count()==len(t['records'])
                    page.locator('summary',has_text='派发和重试').click()
                    assert '已复核' in page.locator('#work').inner_text()
                    if t.get('firstPass'):
                        page.get_by_text('首次达标',exact=True).click()
                        assert page.locator('tr.chosen').get_attribute('data-id')==t['firstPass']
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    print(t['id'],len(t['records']),'存档已显示')
                browser.close()
                assert not errors,errors
        finally:
            http.shutdown()


if __name__=='__main__':
    check(Path(sys.argv[1]).resolve())
