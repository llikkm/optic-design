"""Optional local integration check. Uses a temporary task area and real OpticStudio."""
import shutil
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright
import library
import search
import workbench as web
from zemax import DATA, BASE, ROOT
from optimize import digest, read


def check_browser(page, url, temp):
    errors = []
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_default_timeout(15000)
    page.goto(url)
    page.locator('#compare').wait_for()
    assert page.locator('tr[data-id]').count()>=24
    assert '0.3652' in page.locator('#work').text_content()
    assert page.locator('polygon').count()==8
    page.locator('tr[data-id$="i012"]').first.click()
    assert '后两片 光焦度反转' in page.locator('#work').text_content()
    page.locator('#compare').select_option(index=1)
    page.locator('#settings').click()
    page.locator('#cancel').click()
    page.locator('#import').click()
    page.locator('#files').set_input_files(str(BASE))
    page.locator('#submit').click()
    page.get_by_text('镜头库共',exact=False).first.wait_for(timeout=120000)
    page.locator('tr[data-id$="i024"]').first.click()
    with page.expect_download() as info:
        page.get_by_text('导出 ZMX').click()
    out=temp/'export.zmx'
    info.value.save_as(str(out))
    assert digest(out)==digest(BASE)
    page.locator('#again').click()
    page.locator('#seconds').fill('70')
    page.locator('#cycles').select_option('1')
    page.locator('#fitGlass').uncheck()
    page.locator('#submit').click()
    page.get_by_text('运行中',exact=True).first.wait_for(timeout=60000)
    page.locator('[data-cmd="暂停"]').click()
    page.locator('[data-cmd="恢复"]').wait_for(timeout=120000)
    assert page.locator('tr[data-id]').count()>=2
    page.locator('[data-cmd="恢复"]').click()
    page.get_by_text('运行中',exact=True).first.wait_for(timeout=60000)
    page.locator('[data-cmd="停止"]').click()
    page.locator('[data-cmd="暂停"]').wait_for(state='detached',timeout=120000)
    page.locator('#task .chip',has_text='停止').wait_for()
    page.reload()
    page.locator('nav button').first.click()
    page.get_by_text('历史最佳').click()
    page.screenshot(path=str(ROOT.parent/'tmp/AutoLens-check.png'))
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert not errors,errors
    t=read(next(temp.glob('tasks/*/task.json')))
    print(t['state'],t['best'],t['last'],t['events'],flush=True)
    assert t['state']=='停止' and len(t['records'])>=3


def run():
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'tmp') as folder:
        temp=Path(folder)
        shutil.copytree(DATA/'library',temp/'library')
        shutil.copyfile(DATA/'library.json',temp/'library.json')
        import zemax
        zemax.DATA=web.DATA=search.DATA=library.DATA=temp
        with web.ThreadingHTTPServer((web.HOST,0),web.Handler) as http:
            http.address = web.HOST+':'+str(http.server_port)
            http.desk=web.Desk()
            threading.Thread(target=http.serve_forever,daemon=True).start()
            try:
                with sync_playwright() as p:
                    browser=p.chromium.launch(channel='msedge',headless=True)
                    check_browser(browser.new_page(viewport={'width':1460,'height':980}),
                                  'http://'+http.address,temp)
                    browser.close()
                desk=web.Desk()
                t=next(iter(desk.tasks.values()))
                assert t['state']=='停止' and library.resolve_file(desk.rows()[t['best']]).exists()
                print('Browser and restart checks passed')
            finally:
                http.shutdown()
                for e in list(http.desk.running.values()):
                    e.control('停止')
                import time
                while http.desk.running or http.desk.importing:
                    time.sleep(.5)


if __name__=='__main__':
    run()
