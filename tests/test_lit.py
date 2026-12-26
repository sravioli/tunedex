"""Settings in a real browser: Lit, the modules and the policy of the page."""

import http.server
import json
import re
import subprocess
import threading

from test_accessibility import STATE
from test_redraw import BROWSER, pytestmark  # noqa: F401

from groovedex import ui

VALUES = {"library": "/<b>lib", "source": "/in", "old": "", "keep": "clean", "server": "", "server_url": "", "slskd_key": True, "genius_token": False, "server_key": False}
CHECKS = """
const $ = id => document.getElementById(id), found = {}, until = async done => { while (!done()) await new Promise(go => setTimeout(go, 10)); };
const type = (id, value) => { $(id).focus(); $(id).value = value; $(id).dispatchEvent(new Event('input', {bubbles: true})); };
const open = async (tab, id) => { location.hash = tab; await until(() => $(id)); };
await until(() => $('set-library'));
found.saved = $('set-library').value === '/<b>lib' && $('set-keep').value === 'clean' && !document.querySelector('#view b b');
const field = $('set-old'); type('set-old', '/old');
const bar = document.querySelector('.save').getBoundingClientRect(); found.near = bar.bottom <= innerHeight + 1 && $('settings').getBoundingClientRect().bottom > innerHeight;
found.kept = $('set-old') === field && document.activeElement === field && document.body.textContent.includes('Unsaved changes');
await open('#settings/services', 'set-genius_token');
found.empty = $('set-slskd_key').value === '' && $('set-genius_token').value === ''; type('set-genius_token', 'secret');
await open('#settings/devices', 'set-server');
found.hidden = !$('set-server_url'); type('set-server', 'plex');
found.shown = !!$('set-server_url') && !$('set-server_user') && document.activeElement === $('set-server');
type('set-server_url', 'http://x');
document.querySelector('[data-discard]').click(); await until(() => !$('set-server_url'));
found.discarded = $('set-server').value === '' && !document.querySelector('.save button');
document.querySelector('[data-undo]').click(); await until(() => $('set-server_url'));
found.undone = $('set-server').value === 'plex' && $('set-server_url').value === 'http://x';
document.querySelector('.save button:not([type])').click();
await until(() => $('notice')?.textContent.includes('Settings saved'));
found.all = await (await fetch('/sent')).json();
await open('#settings/services', 'set-genius_token');
found.cleared = $('set-genius_token').value === '' && !document.body.textContent.includes('Unsaved changes');
await open('#settings', 'set-library'); type('set-library', ''); await open('#settings/devices', 'set-server');
document.querySelector('.save button:not([type])').click(); await until(() => $('set-library'));
found.needed = (await (await fetch('/sent')).json()).library === '/<b>lib';
location.hash = '#library'; await until(() => !$('settings')); await open('#settings', 'set-library');
found.back = $('set-library').value === '';
document.title = JSON.stringify(found);
"""


def test_settings_in_a_browser(tmp_path):
    values, sent = dict(VALUES), []

    class Page(http.server.BaseHTTPRequestHandler):
        def answer(self, body, kind="application/json"):
            self.send_response(200)
            for name, value in (("Content-Type", kind), ("Content-Length", len(body)), ("Content-Security-Policy", ui.POLICY)):
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path in ui.PAGE_FILES:
                name, kind = ui.PAGE_FILES[path]
                body = (ui.PAGE / name).read_bytes()
                return self.answer(body.replace(b"</body>", b'<script type="module" src="/checks.js"></script></body>') if path == "/" else body, kind)
            if path == "/checks.js":
                return self.answer(CHECKS.encode(), "text/javascript")
            state = STATE | {"settings": {"path": "/config.toml", "auto": False, "values": values}, "job": STATE["job"] | {"running": False, "waiting": [], "request": None}}
            return self.answer(json.dumps({"/api/state": state, "/sent": sent[-1] if sent else {}}.get(path, {})).encode())

        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
            if self.path == "/api/settings":
                sent.append(body)
                values.update({name: name == "genius_token" or value for name, value in body.items() if name != "auto"})
            self.answer(b"{}")

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        shown = subprocess.run([BROWSER, "--headless=new", "--no-sandbox", "--disable-gpu", "--force-prefers-reduced-motion", f"--user-data-dir={tmp_path / 'profile'}", "--virtual-time-budget=8000", "--dump-dom",
                                f"http://127.0.0.1:{server.server_address[1]}/#settings"], capture_output=True, text=True, timeout=60, check=True).stdout
    finally:
        server.shutdown()
        server.server_close()
    title = re.search("<title>(.*?)</title>", shown)[1]
    assert title.startswith("{"), title  # Else the checks did not come to their end.
    found = json.loads(title.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"))
    everything = found.pop("all")
    assert everything["old"] == "/old" and everything["genius_token"] == "secret" and (everything["server"], everything["server_url"]) == ("plex", "http://x")
    assert "slskd_key" not in everything  # Empty: the saved one stays.
    assert all(found.values()), found
