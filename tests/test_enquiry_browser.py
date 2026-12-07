"""Exercise contact navigation and the review/send flow with intercepted HTTP replies."""
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

from browser_audit import BASE, CHROME


ORIGIN = 'https://www.goldcoastcommercialrepairs.com.au'
PREFILL = {
    'service': 'roofing-waterproofing',
    'property': 'hotels-resorts',
    'article': 'storm-season-roofs-gutters',
}
QUERY = '&'.join(f'{key}={value}' for key, value in PREFILL.items())
FORM_VALUES = {
    'name': 'Local test',
    'email': 'test@example.com',
    'suburb': 'Broadbeach',
    'message': 'Local browser test only.',
}


def verify_form(browser, base, prefix):
    responses = iter([(502, False), (200, True), (202, False), (202, True)])
    requests = []

    def reply(route):
        request = route.request
        requests.append((request.headers['idempotency-key'], request.post_data_json))
        status, accepted = next(responses)
        route.fulfill(status=status, json={'accepted': accepted})

    with browser.new_context(permissions=['clipboard-read', 'clipboard-write']) as context:
        page = context.new_page()
        page.route('**/api/enquiry', reply)
        page.goto(base + prefix + '/contact/?' + QUERY + '&name=ignore&email=ignore&message=ignore')
        page.wait_for_selector('#enquiry-form')
        for key, value in PREFILL.items():
            assert page.locator('#' + key).input_value() == value
        assert page.locator('link[rel=canonical]').get_attribute('href') == ORIGIN + prefix + '/contact/'
        assert all(page.locator('#' + key).input_value() == '' for key in FORM_VALUES)
        page.locator('#service').select_option('building-maintenance')
        page.locator('#email').fill('test@example.com')
        link = page.locator('.lang-switch')
        assert parse_qs(urlsplit(link.get_attribute('href')).query) == {
            **{key: [value] for key, value in PREFILL.items()},
            'service': ['building-maintenance'],
        }
        link.click()
        page.wait_for_selector('#enquiry-form')
        other = '' if prefix else '/zh'
        assert urlsplit(page.url).path == other + '/contact/'
        assert page.locator('#service').input_value() == 'building-maintenance'
        assert page.locator('#article').input_value() == PREFILL['article']
        assert page.locator('#property').input_value() == PREFILL['property']
        assert page.locator('#email').input_value() == ''
        assert page.locator('link[rel=canonical]').get_attribute('href') == ORIGIN + other + '/contact/'
        link.click()
        page.wait_for_selector('#enquiry-form')
        assert urlsplit(page.url).path == prefix + '/contact/'

        for key, value in FORM_VALUES.items():
            page.locator('#' + key).fill(value)
        page.locator('#enquiry-form button[type=submit]').click()
        assert page.locator('#enquiry-result').is_visible() and not requests
        page.locator('#copy-enquiry').click()
        page.wait_for_function("navigator.clipboard.readText().then(t => t.includes('Local browser test'))")
        with page.expect_download() as download:
            page.locator('#download-enquiry').click()
        assert FORM_VALUES['message'] in Path(download.value.path()).read_text(encoding='utf-8')
        assert not requests

        send = page.locator('#send-enquiry')
        message = page.locator('[data-enquiry-send-status]')
        for failure in (502, 200, 202):
            with page.expect_response('**/api/enquiry') as reply_event:
                send.click()
            assert reply_event.value.status == failure
            page.wait_for_function("!document.querySelector('#send-enquiry').disabled")
            assert ('未能确认' if prefix else 'could not confirm') in message.inner_text()
        with page.expect_response('**/api/enquiry') as reply_event:
            send.evaluate('button => {button.click(); button.click()}')
        assert reply_event.value.status == 202
        page.wait_for_function(
            """document.querySelector('[data-enquiry-send-status]').textContent.includes(
                document.documentElement.lang.startsWith('zh') ? '需求已提交。' : 'Enquiry submitted.')"""
        )
        assert send.is_disabled()
        send.dispatch_event('click')
        page.wait_for_timeout(100)
        assert len(requests) == 4 and len({key for key, _ in requests}) == 1
        assert all(payload['language'] == ('zh' if prefix else 'en') for _, payload in requests)
        assert all(payload['service'] == 'building-maintenance' for _, payload in requests)

        page.goto(base + prefix + '/contact/?service=forged&property=unknown&article=missing&email=private')
        page.wait_for_selector('#enquiry-form')
        assert all(page.locator('#' + key).input_value() == '' for key in PREFILL)
        assert not urlsplit(link.get_attribute('href')).query

    with browser.new_context(java_script_enabled=False) as context:
        page = context.new_page()
        page.goto(base + prefix + '/contact/?' + QUERY)
        assert page.locator('#enquiry-form').is_hidden()
        assert page.locator('noscript a[href="tel:+61450666876"]').is_visible()
        assert page.locator('noscript a[href="mailto:melbournecommercialrepairs.au@outlook.com"]').is_visible()
        assert page.locator('link[rel=canonical]').get_attribute('href') == ORIGIN + prefix + '/contact/'
    print(prefix or '/en', 'prefill/switch/no-JS/review/copy/download/retry/202/deduplication: passed')


if __name__ == '__main__':
    base = sys.argv[1] if len(sys.argv) > 1 else BASE
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        for prefix in ('', '/zh'):
            verify_form(browser, base, prefix)
        browser.close()
