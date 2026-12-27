"""Open the archived tasks in Edge and run a real standalone diagnosis on round 11."""
import threading
import time
from zipfile import ZipFile
from playwright.sync_api import sync_playwright
from zemax import DATA, ROOT, read
import workbench as web

OLD='20261224-154601-773742-6014c6'
NEW='20261224-160017-863333-7f919b'


def run():
    assert all(read(p)['state'] not in ('启动中','运行中','暂停中','停止中') for p in DATA.glob('tasks/*/task.json'))
    with web.ThreadingHTTPServer((web.HOST,0),web.Handler) as http:
        http.address=web.HOST+':'+str(http.server_port)
        http.desk=web.Desk()
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='msedge',headless=True)
                page=browser.new_page(viewport={'width':1500,'height':1080})
                errors=[]
                page.on('pageerror',lambda exc:errors.append(str(exc)))
                page.goto('http://'+http.address)
                page.locator(f'[data-task="{NEW}"]').click()
                page.locator('.diagnosis').first.wait_for()
                assert '0.4308' in page.locator('.numbers').inner_text()
                assert '2 套玻璃' in page.locator('#work').text_content()
                page.screenshot(path=str(ROOT.parent/'tmp/AutoLens-adaptive.png'))
                with page.expect_download() as m:
                    page.locator('.diagnosis a').first.click()
                with ZipFile(m.value.path()) as z:
                    assert {'diagnosis.json','summary.json','RayFan.txt','SeidelCoefficients.txt'}<=set(z.namelist())
                page.locator(f'[data-task="{OLD}"]').click()
                page.locator(f'tr[data-id="{OLD}-r00011"]').click()
                page.locator('#diagnose').click()
                page.locator('#lengthTest').check()
                page.locator('#submit').click()
                page.get_by_text('运行中',exact=True).first.wait_for(timeout=60000)
                task=next(iter(http.desk.running))
                print('Diagnosis',task,flush=True)
                page.locator('#task .chip',has_text='诊断完成').wait_for(timeout=360000)
                page.locator('.diagnosis').first.wait_for()
                print(page.locator('.diagnosis .line').first.text_content(),flush=True)
                assert '60 μm' in page.locator('.diagnosis').first.text_content()
                assert '总长对照' in page.locator('#work').text_content()
                assert not errors,errors
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=str(ROOT.parent/'tmp/AutoLens-diagnostic.png'))
                browser.close()
                print('UI checks passed')
        finally:
            http.shutdown()
            while http.desk.running:
                time.sleep(.5)


if __name__=='__main__':
    run()
