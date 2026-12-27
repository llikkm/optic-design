"""Smoke-test the offline comparison using the locally installed Edge."""
import sys
from pathlib import Path
from urllib.parse import unquote
from playwright.sync_api import sync_playwright
from review_abcd import read


def check(root):
    expected = read(root/'汇总.json')
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width':1360, 'height':950}, offline=True)
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto((root/'四组实验对照.html').as_uri())
        assert page.locator('nav button').count() == len(expected), errors
        for case, item in expected.items():
            page.locator(f'button[data-c="{case}"]').click()
            assert item['state'] in page.locator('#info').inner_text()
            assert page.locator('#dispatch tbody tr').count() == item['rounds']
            assert page.locator('#pick tbody tr').count() == item['inputs']
            assert page.locator('#rounds tr.active').get_attribute('data-k') == item['best']['存档']
            steps=page.locator('#trace g[data-step]')
            if steps.count():
                steps.first.click()
                assert steps.first.get_attribute('data-step') in page.locator('#focus h2').first.inner_text()
                steps.last.press('Enter')
                assert item['best']['存档'] in page.locator('#focus h2').first.inner_text()
            rows = page.locator('#rounds tbody tr')
            assert rows.count() == item['completed'] + len(item['selected'])
            for row in rows.all():
                row.click()
                assert row.get_attribute('data-k') in page.locator('#focus h2').first.inner_text()
                link = page.locator('#focus a').get_attribute('href')
                assert (root/unquote(link)).is_file()
                assert page.locator('#focus svg circle').count() == 93
            print(case, rows.count(), '存档可切换')
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.body.scrollWidth <= innerWidth')
        browser.close()
    assert not errors, errors


if __name__=='__main__':
    check(Path(sys.argv[1]).resolve())
