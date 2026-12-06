"""Ephemeral Sonos sign-in for archiving static web application resources."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .source_links import discover_urls
from .web_archive import APPS, allowed_asset, capture


class LoginRequired(Exception):
    """An actionable sign-in blocker; never include account or session data."""


def static_url(url: str, host: str) -> str | None:
    """Keep only same-origin static paths; discard sensitive URL parameters."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or parsed.hostname != host or parsed.port not in (None, 443)
                or parsed.username or parsed.password):
            return None
    except ValueError:
        return None
    clean = urlunsplit(('https', host, parsed.path, '', ''))
    return clean if allowed_asset(clean, host) else None


def capture_authenticated(app: str, destination: Path, capture_id: str | None,
                          pending_urls, email: str, password: str):
    """Use a real, in-memory browser session; persist only static asset bytes."""
    if app != 'controller' or not email or not password:
        raise ValueError('authenticated capture requires Sonos controller credentials')
    try:
        from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, sync_playwright
    except ImportError as error:
        raise LoginRequired('browser-not-installed') from error

    host = urlsplit(APPS[app]['entry_url']).hostname
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            context = browser.new_context(accept_downloads=False)
            page = context.new_page()
            responses = {}

            def observe(response):
                url = static_url(response.url, host)
                if url:
                    responses[url] = response

            page.on('response', observe)
            try:
                page.goto(APPS[app]['entry_url'], wait_until='domcontentloaded', timeout=45000)
                page.locator('input[name="username"]').wait_for(timeout=30000)
                page.locator('input[name="username"]').fill(email)
                page.locator('input[name="password"]').fill(password)
                responses.clear()
                page.locator('input#okta-signin-submit').click()
                try:
                    page.wait_for_url(
                        lambda url: urlsplit(str(url)).hostname == host and
                        '/login' not in urlsplit(str(url)).path,
                        wait_until='domcontentloaded', timeout=60000,
                    )
                except BrowserTimeout as error:
                    challenge = page.locator('input[autocomplete="one-time-code"], '
                                              'input[name*="otp"], input[name*="code"]').count()
                    reason = 'interactive-verification-required' if challenge else 'sign-in-not-completed'
                    raise LoginRequired(reason) from error
                try:
                    page.wait_for_load_state('networkidle', timeout=12000)
                except BrowserTimeout:
                    pass  # A running player may poll continuously; loaded static responses still exist.
                html = page.content().encode('utf-8')
                discovered = {url for raw in discover_urls(page.url, html)
                              if (url := static_url(raw, host))}
                discovered.update(responses)

                def check_body(body):
                    # A static URL must not cause literal account credentials
                    # to be archived if the site unexpectedly personalizes it.
                    if email.encode().lower() in body.lower() or password.encode() in body:
                        raise OSError('authenticated-response-contains-account-credentials')
                    return body

                def fetch(url):
                    if url == APPS[app]['entry_url']:
                        return {'requested_url': url, 'final_url': APPS[app]['entry_url'],
                                'status': 200, 'redirects': [],
                                'headers': {'content-type': 'text/html'}, 'body': html}
                    if static_url(url, host) != url:
                        raise ValueError('authenticated fetch is restricted to same-origin static assets')
                    observed = responses.get(url)
                    if observed is not None and observed.status == 200:
                        try:
                            body = observed.body()
                        except BrowserError:
                            body = None
                        if body is not None:
                            return {'requested_url': url, 'final_url': url, 'status': 200,
                                    'redirects': [],
                                    'headers': {'content-type': observed.headers.get('content-type', '')},
                                    'body': check_body(body)}
                    try:
                        remote = context.request.get(
                            url, timeout=60000, headers={'referer': APPS[app]['entry_url']})
                    except BrowserError as error:
                        raise OSError('authenticated-static-request-failed') from error
                    final = urlsplit(remote.url)
                    # Never put signed URLs or cookie/set-cookie headers in a receipt.
                    final_url = urlunsplit((final.scheme, final.netloc, final.path, '', ''))
                    return {'requested_url': url, 'final_url': final_url, 'status': remote.status,
                            'redirects': [],
                            'headers': {'content-type': remote.headers.get('content-type', '')},
                            'body': check_body(remote.body())}

                document, metadata = capture(
                    app, destination, capture_id, pending_urls=pending_urls,
                    initial_urls=sorted(discovered), fetcher=fetch, authenticated=True)
                if not any(row.get('outcome') == 'captured' and
                           urlsplit(row['requested_url']).path.endswith(('.js', '.css'))
                           for row in document['resources']):
                    raise LoginRequired('authenticated-frontend-assets-unavailable')
                return document, metadata
            except BrowserTimeout as error:
                raise LoginRequired('login-page-unavailable') from error
            except BrowserError as error:
                raise LoginRequired('browser-sign-in-failed') from error
        finally:
            browser.close()
