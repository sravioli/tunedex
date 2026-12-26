"""The page for a keyboard and a screen reader: contrast, and buttons that say what they are for."""

import json
import re
import shutil
import subprocess
from collections import Counter
from html import unescape
from html.parser import HTMLParser

import pytest
from page_script import script, source

from groovedex import config, matches, ui

CSS = (ui.PAGE / "page.css").read_text()
BASE = (ui.PAGE / "vendor/basecoat.css").read_text()
ID = "{}c9f1380-2516-4fc9-a3e6-f9f61941d090"


# ---- Contrast (WCAG 2.2, 1.4.3)

def variables(theme: str) -> dict[str, str]:
    """The colors of the theme: those of Basecoat, with ours on top."""
    found = dict(re.findall(r"--([\w-]+):\s*(oklch\([\d. ]+\))", re.search(re.escape(theme) + r"\s*\{(--(?:radius|background)[^}]*)\}", BASE)[1]))
    return found | dict(re.findall(r"--([\w-]+):(#\w{6})", "".join(re.findall(rf"^{re.escape(theme)}{{(.*)}}", CSS, re.MULTILINE))))


def linear(color: str) -> tuple[float, ...]:
    """Linear sRGB."""
    if color.startswith("#"):
        return tuple(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
                     for value in (int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)))
    import math
    light, chroma, hue = map(float, color[6:-1].split())
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    x, y, z = ((light + p * a + q * b) ** 3 for p, q in ((0.3963377774, 0.2158037573), (-0.1055613458, -0.0638541728), (-0.0894841775, -1.2914855480)))
    return tuple(min(1, max(0, value)) for value in (
        4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
        -0.0041960863 * x - 0.7034186147 * y + 1.7076147010 * z))


def contrast(one: str, other: str) -> float:
    low, high = sorted(sum(part * weight for part, weight in zip(linear(color), (0.2126, 0.7152, 0.0722), strict=True)) for color in (one, other))
    return (high + 0.05) / (low + 0.05)


def test_the_formula():
    assert contrast("#ffffff", "#000000") == pytest.approx(21) and contrast("oklch(1 0 0)", "oklch(0 0 0)") == pytest.approx(21, abs=0.01)
    assert contrast("#737373", "#ffffff") == pytest.approx(contrast("oklch(.556 0 0)", "oklch(1 0 0)"), abs=0.05)


# A rule of page.css, and the backgrounds that its text is on.
TEXTS = {".muted": ("background", "card"), ".warn": ("background", "card"), ".bad": ("background", "card"), "#activity .what": ("background",),
         ".btn[data-tone=danger]": ("background",), ".panel dt": ("card",), ".back": ("background",)}


@pytest.mark.parametrize("theme", [":root", ".dark"])
def test_small_text_can_be_read(theme):
    colors = variables(":root") | variables(theme)
    assert {"background", "card", "muted", "muted-foreground", "sidebar", "sidebar-accent", "warning", "destructive"} <= colors.keys()
    for rule, backgrounds in TEXTS.items():
        name = re.search(rf"{re.escape(rule)}{{[^}}]*?(?<![\w-])color:var\(--([\w-]+)\)", CSS)[1]
        for background in backgrounds:
            assert contrast(colors[name], colors[background]) >= 4.5, (rule, name, background)


def test_a_count_has_the_color_of_its_link():
    """Grey on the grey of a chosen tab or section has too little contrast."""
    for rule in ("#nav small", "nav.tabs small"):
        styles = re.findall(rf"(?<![\w>]){re.escape(rule)}{{([^}}]*)}}", CSS)
        assert styles and not any("color" in style for style in styles), rule


def test_the_focus_is_not_behind_the_bar_of_a_phone():
    phone = CSS.split("@media(max-width:767px){")[1]
    room, bar = (int(re.search(pattern, phone)[1]) for pattern in (r"scroll-padding-bottom:(\d+)px", r"main{padding:20px 16px (\d+)px"))
    assert room >= bar


# ---- Names

def song(title, number=1, notes=()):
    return {"id": 10 + number, "disc": 1, "number": number, "title": title, "seconds": 200, "artist": "", "quality": "16/44.1", "notes": list(notes), "rating": 0, "favorite": False, "plays": None, "edited": []}


def album(number, title, **more):
    return {"id": number, "folder": f"/lib/Muse/{title}", "release": ID.format(number), "artistId": ID.format(9), "artist": "Muse", "album": title, "year": 1999,
            "tracks": 2, "quality": "16/44.1", "vinyl": False, "holes": ["3"], "fakes": 1, "bits": 16, "songs": [song("Uno", 1, ["stops at 16.0 kHz"]), song("Two", 2)],
            "genres": ["rock"], "broad": "Rock", "rating": 0, "favorite": False, "plays": None, "added": 1e9, "edition": {"media": "CD", "country": "GB"}, "types": ["album"], "country": "GB", "search": "https://www.qobuz.com/search?q=muse"} | more


def suspect(number, on, ok=False):
    return {"path": f"/lib/{number}.flac", "item": 20 + number, "album_id": number, "id": f"Muse / {on} / Uno", "title": "Uno", "artist": "Muse", "album": on, "quality": "24/96",
            "notes": ["stops at 16.0 kHz"], "ok": ok, "search": "https://www.qobuz.com/search?q=x"}


def folder(name, **more):
    return {"folders": [f"/in/{name}"], "name": name, "artist": "Muse", "album": name, "tracks": 9, "joins": "", "extra": [], "holes": [], "ready": True,
            "skipped": False, "auto": None, "downloading": False, "parts": {}} | more


def wait(tool, title, **more):
    return {"tool": tool, "title": title, "art": ""} | more


def old(number, title):
    return {"folder": f"r{number}", "artist": "Muse", "album": title, "size": 5e6, "when": 1e9,
            "files": [{"path": f"r{number}/{at}", "title": f"Song {at}", "quality": "MP3", "size": 1e6, "now": "24/96", "now_id": 30 + at} for at in (1, 2)]}


def double(number, title):
    return {"id": number, "folder": f"/lib/{title}", "artist": "Muse", "album": title, "year": 1999, "tracks": 1, "lost": [], "reasons": [],
            "kept": {"album": "Deluxe", "tracks": 3}, "songs": [{"title": "Uno", "quality": "16/44.1", "kept": "24/96"}]}


def download(title, state):
    return {"title": title, "artist": "Muse", "state": state, "songs": 9, "left": 3, "percent": 40, "checking": 0, "again": 0}


def release(number):
    return {"release": ID.format(number), "album": "Showbiz", "artist": "Muse", "year": 1999, "country": ("GB", "US", "JP")[number - 1], "details": [("GB", "US", "JP")[number - 1], "CD", "DG"], "total": 12, "score": 97,
            "url": f"https://musicbrainz.org/release/{number}", "tracks": [], "missing": ["3. Lost"], "extra": [], "reasons": [], "song_reasons": [], "hint": []}


# Two or more of everything that the page lists.
STATE = {
    "library": "/lib", "found": True, "programs": [], "version": "1.2.3", "looked": True, "sources": [{"path": "/in", "found": True}], "old": "/old", "oldKnown": True, "albums": [album(1, "Showbiz"), album(2, "Drones"), album(3, "Absolution")],
    "suspects": [suspect(1, "Showbiz"), suspect(2, "Drones"), suspect(3, "Fine", ok=True), suspect(4, "Good", ok=True)], "unchecked": 3,
    "files": [{"name": name, "when": 1e9 + at * 1e5} for at, name in enumerate(("groovedex-backup-1.zip", "groovedex-backup-2.zip", "a.m3u8", "missing.csv"))],
    "waiting": [folder("One"), folder("Two"), folder("Three", artist="Tool"), folder("Four", skipped=True), folder("Five", skipped=True),
                folder("Six", damaged=["2.flac"]), folder("Seven", damaged=["1 <i>.mp3", "2.mp3"], skipped=True)],
    "looking": [{"id": ID.format(at), "title": f"Rare {at}", "artist": "Muse", "album": "", "last": 1e9, "search": "https://www.qobuz.com/search?q=r"} for at in (5, 6)],
    "hiddenDownloads": [{"id": "Low / Far / Out", "title": "Out", "artist": "Low"}, {"id": ID.format(3), "title": "Whole", "artist": "Low"}],
    "hidden": [{"folder": f"/in/{name}", "name": name} for name in ("H1", "H2")], "left": [{"artist": "Tool", "album": name, "tracks": 9, "done": False, "search": "https://www.qobuz.com/search?q=t"} for name in ("L1", "L2")],
    "job": {"title": "Download", "running": True, "stopping": False, "failed": False, "number": 1, "first": 0, "lines": [], "done": 0, "total": 0, "unit": "song", "albums": [], "after": "",
            "problems": {}, "reason": "", "request": wait("download", "Song A", songs=["a"]), "stuck": [wait("better", f"Stuck {at}", folder=f"s{at}", error="no slskd") for at in (1, 2)],
            "waiting": [wait("download", "Song B", songs=["b"]), wait("download", "Song C", songs=["c"]), wait("import", "New D", folders=["/in/D"]), wait("import", "New E", folders=["/in/E"])], "asked": {}},
    "rules": [{"name": f"Rule <i>{at}", "rule": f"year:199{at}..", "songs": at} for at in (1, 2)], "replaced": [old(1, "Showbiz"), old(2, "Drones")], "wanted": [{"id": "Muse / Drones / Lost", "title": "Lost", "artist": "Muse", "album": "Drones"}, {"id": "Muse / Absolution / Gone", "title": "Gone", "artist": "Muse", "album": "Absolution"}],
    "noHires": ["Muse - Absolution"], "duplicates": [double(1, "Showbiz"), double(2, "Drones")],
    "settings": {"path": "/config.toml", "auto": False, "values": {"library": "/lib", "source": "/in", "old": "/old", "keep": "", "prefer": "", "slskd_url": "", "slskd_key": True, "genius_token": True}},
    "automatic": None, "imports": [{"when": 1.7e9 + at * 1e5, "added": [], "waiting": ["/in/Four"], "failed": False, "log": f"l{at}"} for at in (1, 2)],
}
DISCO = {"artist": {"id": ID.format(9), "name": "Muse", "details": ["GB"]}, "time": 1e9, "loading": False, "groups": [
    {"id": ID.format(at), "title": title, "kind": "Albums", "date": "1999", "mark": mark} for at, title, mark in ((1, "Showbiz", "have"), (2, "Drones", ""), (3, "Absolution", "incomplete"))]}
DOWNLOADS = {ID.format(at): download(f"Album {at}", state) for at, state in ((7, "failed"), (8, "partial"), (4, "active"))}
RECENT = [{"id": ID.format(at), "name": name, "details": ["GB"]} for at, name in ((9, "Muse"), (8, "Tool"))]

MUSIC = {"looked": 1.7e9, "asked": True, "saved": [{"id": ID.format("7a"), "kind": "saved", "name": "Low <Roar>"}], "hidden": [{"id": ID.format("a"), "kind": "release", "name": "Old by Muse"}, {"id": ID.format("b"), "kind": "artist", "name": "Creed"}],
         "releases": [{"id": ID.format(at), "title": title, "kind": kind, "date": date, "artist": "Low", "artist_id": ID.format("e"), "announced": out, "mark": mark}
                      for at, title, kind, date, out, mark in (("c", "Hey What", "Albums", "2026-11-05", False, ""), ("d", "Songs", "EPs", "2026-10", False, "incomplete"),
                                                               ("f", "Later", "Albums", "2027-02-01", True, ""))],
         "artists": [{"id": ID.format(at), "name": name, "about": "", "because": because} for at, name, because in (
             ("5", "Placebo", ["Muse", "Low"]), ("6", "<i>Karnivool", ["Tool"]))]}

# page.js in Node, with a browser that does nothing.
HARNESS = """
const vm = require('node:vm'), {readFileSync} = require('node:fs');
const {script, data, code} = JSON.parse(readFileSync(0, 'utf8')), made = {};
const element = () => { const el = {addEventListener() {}, toggleAttribute() {}, querySelector: () => element(), querySelectorAll: () => [], setAttribute() {}, focus() {}, play: async () => {}, pause() {}, load() {}, contains: () => false, removeAttribute(name) { delete el[name]; }, parentElement: {}, getBoundingClientRect: () => ({}), scrollTo() {}, replaceChildren() {}, hidePopover() {}, showPopover() {}, dataset: {}, style: {}}; return el; };
const document = {...element(), getElementById: id => made[id] ??= element(), body: element(), createElement: element, hidden: false};
const world = vm.createContext({document, ResizeObserver: class { observe() {} }, URL, console, location: {hash: ''}, history: {replaceState() {}}, addEventListener() {}, matchMedia: () => ({matches: true}), setInterval() {}, setTimeout() {}, clearTimeout() {}, requestAnimationFrame() {}, cancelAnimationFrame() {}, scrollTo() {}, scrollY: 0, fetch: () => new Promise(() => {}), data, made});
vm.runInContext(script, world);
vm.runInContext('renew = (box, html) => { box.innerHTML = html; }', world); // It needs a real document: test_redraw.py.
Promise.resolve(vm.runInContext(`(async () => { state = data.state; job = data.state.job; job.end = 0; downloads = data.downloads; asked = true; recent = data.recent; music = JSON.parse(JSON.stringify(data.music)); disco = {...data.disco, chosen: new Set()}; ${code} })()`, world))
  .then(found => { process.stdout.write(JSON.stringify(found), () => process.exit(0)); }, error => { console.error(error); process.exit(1); });
"""
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def page(code: str, whole=None, **state):
    result = subprocess.run(["node", "-e", HARNESS], capture_output=True, text=True, timeout=30, input=json.dumps({
        "script": script(), "code": code,
        "data": {"state": whole or STATE | state, "downloads": DOWNLOADS, "disco": DISCO, "recent": RECENT, "music": MUSIC, "releases": [release(at) for at in (1, 2, 3)]}}))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class Names(HTMLParser):
    """The name of each button, as a screen reader says it, and of what a menu opens."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.found, self.open = [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag in ("button", "summary"):
            self.open = [dict(attrs).get("aria-label"), ""]

    def handle_data(self, data):
        if self.open:
            self.open[1] += data

    def handle_endtag(self, tag):
        if tag in ("button", "summary"):
            label, text = self.open
            self.found.append(" ".join((label or text).split()))
            self.open = None


OPEN = "unfolded.add('r1'); unfolded.add('r2'); unfolded.add('dup /lib/Showbiz');"
MATCH = "match = {folder: '%s', folders: ['x'], loading: false, error: '', list: data.releases, open: new Set([data.releases[1].release])};"
CHECKED = """checked = {name: 'Trip', loading: false, error: '', change: 'created', missing: [{id: 'Low / Far / Lost', title: 'Lost', artist: 'Low', album: 'Far', search: 'https://www.qobuz.com/search?q=Low+Lost'},
    {id: 'Low / Far / Lost', title: 'Lost', artist: 'Low', album: 'Far', search: 'https://www.qobuz.com/search?q=Low+Lost'}, {id: 'Air / Moon / Sexy', title: 'Sexy', artist: 'Air', album: 'Moon', search: 'https://www.qobuz.com/search?q=Air'}],
  found: [{id: 'Muse / Showbiz / Uno', title: 'Uno', artist: 'Muse', album: 'Showbiz', item: 11, how: 'isrc'}, {id: 'Muse / Showbiz / To', title: 'To <i>', artist: 'Muse', album: 'Showbiz', item: 12, how: 'close title'}]};
  state.albums[0].songs[1].notes = [];"""
RESULTS = {
    "check": {"when": 1.7e9, "checked": 9, "lyrics": {"word": 1, "line": 2, "plain": 3, "none": 3}, "warnings": [
        *({"kind": "no synced lyrics", "path": f"Muse/Showbiz/01-0{at} - {title}.flac", "text": ""} for at, title in ((1, "Uno"), (2, "<i>To"))),
        {"kind": "cover under 1000 px", "path": "Tool/Lateralus/01-01 - Grudge.flac", "text": "600x500"}, {"kind": "probably upsampled, or made from a lossy file", "path": "a.flac", "text": "x"},
        {"kind": "albums sharing tracks with another album of the same artist", "path": None, "text": "Muse - Drones: all its tracks are also in Muse - B: Sides, `groovedex dedupe` can remove it"},
        *({"kind": "sound changed without groovedex", "path": path, "text": ""} for path in ("Muse/Showbiz/01-01 - Uno.flac", "Muse/Drones/01-01 - Uno.flac", "<i>x/y.mp3")),
        *({"kind": "leftover files", "path": path, "text": ""} for path in ("Muse/Showbiz/a.txt", "Muse/Showbiz/a.log", "<i>.nfo")),
        {"kind": "<i>a new kind", "path": None, "text": "Nobody - <i>knows: x"}]},
    "diff": {"when": 1.7e9, "other": "/<i>old", "only_first": [{"name": "Muse - Mine", "tracks": 1, "quality": "16-bit/44.1 kHz"}], "only_second": [{"name": "Muse - <i>Theirs", "tracks": 2, "quality": "MP3"}],
             "missing": [{"name": "Muse - Both", "first": [], "second": ["<i>Two"]}], "better": [{"name": "Muse - Both", "first": "16-bit", "second": "24-bit", "best": "second"}]},
    "listenbrainz": {"when": 1.7e9, "playlists": [{"name": f"Weekly <i>{name}", "file": file, "missing": [{"id": f"Low / Far / {name}", "title": name, "artist": "Low", "album": "Far", "search": "https://www.qobuz.com/search?q=Low"}],
                                                    "found": [{"id": "Muse / Showbiz / Uno", "title": "Uno", "artist": "Muse", "album": "Showbiz", "item": 11, "how": "title"},
                                                              {"id": "Muse / Showbiz / To", "title": "Too", "artist": "Muse", "album": "Showbiz", "item": 12, "how": "close title"}]} for name, file in (("Jams", "/lib/j.m3u8"), ("New", None))]}}
PAGES = {
    "library": "''", "numbers": "'numbers'", "attention": "'attention'", "left": "'left'", "album": "'1'", "inbox": "''", "replaced files": "'replaced'", "automatic imports": "'automatic'",
    "match": "'/in/Four'", "rematch": "'1'", "discover": f"'{ID.format(9)}/Albums'", "for you": "''", "settings": "''", "services": "'services'", "devices": "'devices'", "maintenance": "'maintenance'", "playlists": "''", "duplicates": "'duplicates'", "playlist": "'checked'",
    "other folders": "'folders'", "check": "'checked'", "comparison": "'compared'", "listenbrainz": "'listenbrainz/1'"}
FUNCTION = {"for you": "discover", "numbers": "library", "attention": "library", "left": "library", "replaced files": "inbox", "automatic imports": "inbox", "services": "settings", "devices": "settings", "maintenance": "library", "duplicates": "library", "playlist": "playlists", "other folders": "inbox", "check": "library", "comparison": "library", "listenbrainz": "playlists"}


@pytest.mark.parametrize("name", PAGES)
def test_each_button_says_what_it_is_for(name):
    code = "done = ['/in/One/CD', '/in/Two/CD'];" + OPEN + (CHECKED if name == "playlist" else "") + (MATCH % {"match": "/in/Four", "rematch": "/lib/Muse/Showbiz"}[name] if name in ("match", "rematch") else "")
    html = page(f"{code} return pages.{FUNCTION.get(name, name)}({PAGES[name]});", results=RESULTS)
    names = Names(html).found
    assert all(names) and not [one for one, times in Counter(names).items() if times > 1], names
    assert len(names) >= {"library": 0, "settings": 1, "automatic imports": 2, "check": 0, "comparison": 0, "numbers": 1, "devices": 0}.get(name, 3), names


def test_a_match_says_why():
    """Each name that beets can give has words, and so has each fact."""
    from beets import config as beets_config
    weights = list(beets_config["match"]["distance_weights"].keys())
    reasons, hints = page("return [Object.keys(REASONS), Object.keys(HINTS)];")
    assert len(weights) > 15 and sorted(reasons) == sorted(weights) and sorted(hints) == sorted(matches.FACTS)
    code = MATCH % "/in/Four" + """match.songs = '1. "Uno" <i> - Muse (3:45)\\n2. Two - Muse (1:00)';
        Object.assign(data.releases[0], {reasons: [{name: 'media', share: 3.2}, {name: '<i>new', share: 1}], hint: ['year', '<i>newer'], tracks: [{number: 1, title: 'Uno', file: 'Uno', seconds: 0}, {number: 2, title: 'Two', file: 'To', seconds: 0}],
          song_reasons: [{number: 1, title: 'Uno', reasons: [{name: 'track_index', share: 9}]}, {number: 2, title: 'Two', reasons: [{name: 'track_title', share: 9}]}]});
        data.releases[2].reasons = [{name: 'year', share: 0.5}]; const all = pages.match('/in/Four'); match.songs = ''; return [all, pages.match('/in/Four')];"""
    html, without = page(code)
    assert "Points lost: kind of medium 3.2, &#60;i&#62;new 1" in html and "Points lost: year 0.5" in html and "<i>" not in html
    assert "United Kingdom" in html and "Congo" not in html and ", CD" in html  # CD is a country too.
    assert "Higher in the list because the folder names its year, &#60;i&#62;newer" in html
    assert "Same title, differs in: number of the song" in html and "<td class=\"\">Your file: To</td>" in html
    assert 'data-copy="1. &#34;Uno&#34; &#60;i&#62; - Muse (3:45)\n2. Two - Muse (1:00)"' in html and 'href="https://musicbrainz.org/release/add"' in html
    assert "Copy the song list" in html and "MusicBrainz lacks it?" not in without


def test_the_preferred_editions_are_in_settings():
    html = page("return pages.settings('');")
    assert "Preferred editions" in html and 'id="set-prefer_country"' in html and 'id="set-prefer_original"' in html


def test_the_music_server_is_in_settings():
    values = STATE["settings"]["values"]
    code = "job.running = false; return pages.settings('devices');"
    without, with_one = (page(code, settings=STATE["settings"] | {"values": values | more}) for more in ({"server": "", "server_key": False}, {"server": "plex", "server_key": True}))
    assert "Music server" in without and "Ask it now" not in without and not any("music server" in name for name in Names(without).found)
    assert {"Ask it now", "Delete the key of the music server"} <= set(Names(with_one).found) and 'type="password" id="set-server_key"' in with_one


def test_an_empty_key_keeps_the_saved_one():
    values = STATE["settings"]["values"] | {"server": "plex", "server_url": "http://x", "server_key": True}
    sent = page("""const sent = []; location.hash = '#settings'; draw(); const first = {...form}; form['set-server_key'] = ''; form['set-genius_token'] = 'new';
        const values = options('set'); for (const name of Object.keys(values)) if (isKey(name) && !values[name]) delete values[name]; return [first, values];""",
                settings=STATE["settings"] | {"values": values})
    assert "set-server_key" not in sent[0] and "server_key" not in sent[1] and sent[1]["genius_token"] == "new" and sent[1]["server"] == "plex"


def test_the_pictures_of_artists_come_one_after_another():
    values = STATE["settings"]["values"]
    code = SERVER + """const sent = []; const real = fetch; let at_once = 0, most = 0;
        fetch = async (path, request) => { if (path !== '/api/picture') return real(path, request); most = Math.max(most, ++at_once); sent.push(JSON.parse(request.body)); await null; at_once--; return {ok: true, json: async () => 'https://commons.wikimedia.org/<i>' + sent.length}; };
        location.hash = '%s'; draw(); for (let i = 0; i < 99; i++) await null; draw(); return [sent, most, view()];"""
    albums = [album(1, "Showbiz"), album(2, "Drones"), album(3, "Lateralus", artist="Tool", artistId=ID.format(8)), album(4, "None", artist="Nobody", artistId="")]
    off, _, html = page(code % "#library", albums=albums)
    assert off == [] and "wikimedia" not in html
    settings = STATE["settings"] | {"values": values | {"artist_pictures": "yes"}}
    assert page(code % "#inbox", albums=albums, settings=settings)[0] == []
    sent, most, html = page(code % "#library", albums=albums, settings=settings)
    assert [one["artist"] for one in sent] == [ID.format(9), ID.format(8)] and all(one["library"] for one in sent) and most == 1
    assert html.count("https://commons.wikimedia.org/&#60;i&#62;") == 2


def test_the_back_cover_and_the_player_of_an_album():
    code = SERVER + """answers['/api/scans'] = {scans: [{what: 'Back', note: '<i>', small: 'https://coverartarchive.org/1.jpg', large: 'https://coverartarchive.org/2.jpg'}, {what: 'Booklet', note: '', small: 'x', large: 'y'}]};
        const box = document.getElementById('scans'), html = pages.album('1'); box.showModal = () => { box.open = true; }; await openScans(1); const some = box.innerHTML;
        answers['/api/scans'] = {scans: []}; await openScans(1); const none = box.innerHTML; answers['/api/scans'] = 'It is <off>'; await openScans(1);
        await openPlayer(1); return [html, some, none, box.innerHTML, asked_for];"""
    html, some, none, off, sent = page(code)
    assert "Open in player" in html and "Show back cover and booklet" in html
    assert 'alt="Back, picture 1"' in some and 'alt="Booklet, picture 2"' in some and "<i>" not in some and "Close" in Names(some).found
    assert "no such pictures" in none and "It is &#60;off&#62;" in off and ["/api/open", {"album": 1}] in sent
    assert "Show back cover" not in page("return pages.album('1');", albums=[album(1, "Showbiz", release="")])


def test_the_albums_you_lack():
    rows = [{"id": ID.format(at), "title": title, "kind": kind, "date": "1999-01", "artist": "Low <i>", "artist_id": ID.format("7e")} for at, title, kind in (("1", "Hey", "Albums"), ("2", "Ho", "EPs"))]
    rows.append(rows[0] | {"id": ID.format("3"), "title": "Showbiz", "artist": "Muse"})  # It came in since.
    code = "job.running = %s; job.title = 'lacking'; return [pages.discover('lacking'), pages.discover(''), artistOf('%s')?.name];"
    html, home, artist = page(code % ("false", ID.format("7e")), results={"lacking": {"when": 1.7e9, "albums": rows}}, job=STATE["job"] | {"waiting": [], "request": None})
    assert "<i>" not in html and artist == "Low <i>" and 'href="#discover/lacking"' in home and "2 releases" in html
    assert {"Download: Hey by Low <i>", "Show albums: Ho by Low <i>"} <= set(names := Names(html).found) and len(names) == len(set(names)) and "Showbiz" not in html
    empty, _, _ = page(code % ("false", "x"), results={"lacking": {"when": 1.7e9, "albums": []}})
    assert "You lack nothing" in empty and "Asking MusicBrainz." in page(code % ("true", "x"))[0]


def test_sharing_is_asked_first():
    code = SERVER + """let agree = false; const questions = []; sure = async (...words) => { questions.push(words); return agree; }; openLog = () => {}; job.running = false;
        const press = async tool => { const texts = SHARES[tool](); if (await sure(...texts, 'Send')) await run({tool: 'share', where: tool.slice(6)}); };
        for (const tool of Object.keys(SHARES)) { agree = false; await press(tool); const before = asked_for.length; agree = true; await press(tool); if (before) throw Error('sent'); asked_for.splice(0); }
        return [questions, pages.library('maintenance'), Object.keys(SHARES)];"""
    questions, html, tools = page(code)
    assert len(questions) == 2 * len(tools) and all(re.search(r"\d", " ".join(words)) for words in questions)
    assert [f'data-tool="{tool}"' in html for tool in tools] == [True] * len(tools) and sorted(tool[6:] for tool in tools) == sorted(ui.SHARED)


def test_the_playlist_of_a_concert():
    last = {"when": 1.7e9, "file": "/lib/Muse - <i>.m3u8", "missing": RESULTS["listenbrainz"]["playlists"][0]["missing"], "found": RESULTS["listenbrainz"]["playlists"][0]["found"]}
    home, html, none = page("job.running = false; const all = [pages.playlists(''), pages.playlists('concert')]; state.results = {}; return [...all, pages.playlists('concert')];", results={"concert": last})
    assert 'id="concert-link"' in home and 'href="#playlists/concert"' in home and "Muse - &#60;i&#62;" in html and "<i>" not in html
    assert "Not in your library" in html and "Similar title" in html and "Not in your library" not in none


def test_other_services_are_asked_after_a_press():
    code = MATCH % "/in/Four" + """const all = [pages.match('/in/Four')]; state.settings.values.discogs_token = true; all.push(pages.match('/in/Four'));
        form.also = ['bandcamp']; match.unanswered = ['Bandcamp <i>']; Object.assign(data.releases[1], {source: 'Bandcamp', url: 'https://art.bandcamp.com/album/x'}); Object.assign(data.releases[0], {source: 'MusicBrainz'}); all.push(pages.match('/in/Four'));
        state.albums[0].release = ''; state.albums[0].elsewhere = 'https://www.discogs.com/release/1'; const own = pages.album('1');
        const sent = []; call = async (path, body) => { sent.push(body); return {matches: [], song_list: '', unanswered: []}; };
        await startMatch(['/in/Four'], 'Low', 'Far'); form.also = ['bandcamp']; await loadMatches(match.folders, false); await startMatch(['/lib/Muse/Showbiz'], 'Low', 'Far', true);
        match.loading = false; match.folder = state.albums[0].folder; return [...all, own, sent.map(body => body.also), pages.rematch('1')];"""
    without, both, asked, album, sent, rematch = page(code)
    offers = lambda html: re.findall(r'data-asktoo="(\w+)"', html)  # noqa: E731
    assert (offers(without), offers(both), offers(asked), offers(rematch)) == (["bandcamp"], ["bandcamp", "discogs"], ["discogs"], [])
    assert "From Bandcamp" in asked and "cannot find its missing songs" in asked and "From Bandcamp" not in both and "Bandcamp &#60;i&#62; did not answer" in asked
    assert "https://art.bandcamp.com/album/x" in asked and "Open in Discogs" in album and "From Discogs" in album and "Get tags again" not in album
    assert sent == [[], ["bandcamp"], []]


def test_what_went_wrong_beside_a_task_is_said():
    job = STATE["job"] | {"running": False, "waiting": [], "request": None, "title": "check", "failed": False, "problems": {"server": [{"path": None, "text": "Kodi <i>is off"}]}}
    html, more = page("document.getElementById('problems').showModal = () => {}; drawJob(job); openProblems(); return [document.getElementById('activity').innerHTML, document.getElementById('problems').innerHTML];", job=job)
    assert "Finished with 1 problem" in html and "Show problems" in html
    assert "The music server does not answer" in more and "Kodi &#60;i&#62;is off" in more


def test_each_icon_is_there():
    """A name without a drawing shows nothing, and no error."""
    there = set(re.findall(r'<symbol id="i-([\w-]+)"', (ui.PAGE / "index.html").read_text()))
    code = source()
    used = set(re.findall(r"""icon\('([\w-]+)'\)|item\('#([\w-]+)'|empty\('([\w-]+)'|(?:card|choice)\('(\w+)'""", code)) | {(name,) for name in re.findall(r"""\$?/, '([\w-]+)'\]""", code)}
    names = {name for found in used for name in found if name} | set(page("return [...Object.values(TOOLS), ...Object.values(SIGNS), ...Object.keys(SECTIONS)];"))
    assert len(names) > 40 and names <= there, names - there
    assert set(re.findall(r"""\btool\('([\w-]+)'""", code)) <= set(page("return Object.keys(TOOLS);"))


def test_an_artist_with_the_name_of_an_action():
    html = page("recent = [{id: 'x', name: 'Play', details: []}]; return pages.discover('');")
    assert "<span>Play</span></button>" in html


def test_the_results_of_the_tasks():
    code = "job.running = false; return [pages.library('checked'), pages.library('compared'), pages.playlists('listenbrainz'), pages.playlists('listenbrainz/1'), pages.library('maintenance')];"
    check, diff, jams, new, tools = page(code, results=RESULTS)
    assert not any("<i>" in html for html in (check, diff, jams, new))
    assert re.findall("<h2>(.*?)</h2>", check) == ["No lyrics that follow the song", "Small cover", "Songs that are on two albums", "The sound has changed", "Leftover files", "&#60;i&#62;a new kind"]
    assert "a.txt and a.log" in check and "&#60;i&#62;.nfo" in check and Names(check).found == ["It’s fine: Muse/Showbiz/01-01 - Uno.flac", "It’s fine: Muse/Drones/01-01 - Uno.flac", "It’s fine: <i>x/y.mp3"]
    assert "Showbiz by Muse" in check and "600 × 500" in check and "All its tracks are also in Muse - B: Sides<" in check and 'href="#library/attention"' in check and "groovedex dedupe" not in check
    assert re.findall("<h2>(.*?)</h2>", diff) == ["Only in the other folder", "Only in your library", "Not the same songs", "Better in the other folder"]
    assert "Only in your library: &#60;i&#62;Two" in diff and "Only on the other side" not in diff
    assert "Similar title" in jams and "No playlist was made" in new and "No playlist was made" not in jams and jams.count("aria-current") == 1
    assert [tools.count(f'href="{address}"') for address in ("#library/checked", "#library/compared")] == [1, 1]
    code = "job.running = %s; job.title = 'check'; return pages.library('checked');"
    assert "No result yet" in page(code % "false") and 'role="status"' in (runs := page(code % "true", results=RESULTS)) and "Showbiz" not in runs


def test_damaged_folders_in_the_inbox():
    inbox, match, ready, sent = page("""const sent = []; askFor = async requests => { sent.push(...requests); return []; }; job.running = false;
      const html = [pages.inbox(), pages.match('/in/Six'), ready().map(w => w.name)]; await startImport(['/in/Six'], {release: 'x'}); await startImport(['/in/One']); return [...html, sent];""")
    part = inbox.split("<h2>Damaged</h2>")[1].split("</section>")[0]
    assert "Damaged: 1 song (2.flac)" in part and "Damaged: 2 songs (1 &#60;i&#62;.mp3 and 2.mp3)" in part and part.count("Import anyway") == 2 and "<i>" not in part
    assert "Six" not in inbox.split("<h2>Ready to import</h2>")[1] and "Seven" not in inbox.split("<h2>Needs your choice</h2>")[1] and "1 damaged" in match
    assert ready == ["One", "Two", "Three"] and [request.get("damaged") for request in sent] == [True, None]


def test_zips_loose_songs_and_mixed_folders_in_the_inbox():
    rows = [folder("Art - <Alb>.zip", zip=True, artist="", album="<Alb>", tracks=12), folder("one.mp3", tracks=1, album="Lonely"), folder("Mix", albums=3), folder("Left", albums=2, skipped=True)]
    html, sent = page("""const sent = []; askFor = async requests => { sent.push(...requests); return []; }; job.running = false;
      await startImport(['/in/Mix'], {'by-tags': true}); return [pages.inbox(), sent];""", waiting=rows)
    assert "Zip · 12 songs" in html and "<Alb>" not in html and "of 3 albums" in html
    buttons = re.findall(r'<button[^>]*data-bytags="([^"]*)"[^>]*>(.*?)</button>', html)
    assert len(buttons) == 2 and "/in/Mix" in buttons[1][0] and all("Import by the album tags" in label and "sr-only" in label for _, label in buttons)
    assert 'data-hearfolder="/in/one.mp3"' in html and "data-hearfolder=\"/in/Art" not in html
    assert sent[0]["by-tags"] is True and sent[0]["folders"] == ["/in/Mix"]


def test_past_imports():
    html = page("return pages.inbox('automatic');", imports=[{"when": 1.7e9, "added": ["A by B"], "waiting": [], "failed": False, "log": "", "here": True, "videos": 1},
                                                             {"when": 1.6e9, "added": ["C by D"], "waiting": [], "failed": False, "log": "x"}])
    assert "1 album added: A by B · 1 video left out" in html and "Automatic · 1 album added: C by D" in html and html.count("Automatic") == 1


def test_a_name_begins_with_what_is_seen_and_is_safe():
    names = Names(page("return item('', '<b>Uno</b> & $& \"x\"', '', button('Import', 'primary', 'data-x'));")).found
    assert names == ['Import: <b>Uno</b> & $& "x"']


def test_discover_says_what_it_found():
    said = """
        const said = [], live = document.getElementById('live');
        Object.defineProperty(live, 'textContent', {set: text => said.push(text), get: () => said.at(-1)});
        const answers = {'/api/artists': %s, '/api/discography': {groups: data.disco.groups, time: 1}};
        fetch = async path => ({ok: true, json: async () => { if (!answers[path]) throw Error('MusicBrainz does not answer'); return answers[path]; }});
        form['artist-name'] = 'Muse'; location.hash = '#discover'; await loadDiscography(%s); return said;"""
    muse = json.dumps(DISCO["artist"])
    assert page(said % ("[]", muse))[:2] == ["Searching MusicBrainz…", "3 releases by Muse"]
    assert page(said % ("[]", "null"))[1] == "MusicBrainz knows no such artist"
    assert page(said % (json.dumps([one | {"exact": False} for one in RECENT]), "null"))[1] == "2 artists found. Choose one."
    assert page(said % ("null", "null"))[1] == "MusicBrainz does not answer"


def test_a_medium_or_a_label_is_no_country():
    html = page(MATCH % "/in/Four" + "return pages.match('/in/Four');")
    assert "United Kingdom · CD · DG" in html and "Congo" not in html


def test_a_long_list_begins_with_its_first_rows():
    many = [album(number, f"Album {number}", holes=[], fakes=0) for number in range(1, 252)]
    first, whole = page("const first = pages.library('attention'); unfolded.add('under 24-bit'); return [first, pages.library('attention')];", albums=many, noHires=[], wanted=[], suspects=[])
    assert "Show all 251" in Names(first).found and first.count('<div class="item">') == 200
    assert "Show all 251" not in Names(whole).found and whole.count('<div class="item">') == 251


def test_a_search_in_needs_attention():
    some, none = page("form.find = 'DRONES'; const some = pages.library('attention'); form.find = 'zzz'; return [some, pages.library('attention')];")
    assert "Drones by Muse" in some and "Showbiz" not in some and "Get copies of all" not in some  # "All" would be more than what is shown.
    assert "Nothing fits" in none and "Nothing needs attention" not in none
    assert "1 of 3 albums" in page("form.find = 'drones'; return pages.library('');")


def test_unsaved_changes_are_said():
    before, after = page("const before = pages.settings(); edited.add('set-old'); return [before, pages.settings()];")
    assert "Unsaved changes" not in before and "Unsaved changes" in after
    assert not {"Save", "Discard"} & set(Names(before).found) and {"Save", "Discard"} <= set(Names(after).found)


def test_a_month_keeps_its_capital():
    assert page("return [within(1e9), within(Date.now() / 1000)].map(text => text.split(' at ')[0]);") == ["9 September 2001", "today"]


def test_the_progress_shows_beside_the_queue():
    html = page("drawJob(job); return document.getElementById('activity').innerHTML;", job=STATE["job"] | {"done": 120, "total": 300})
    assert "120 of 300 songs · 4 more in the queue" in html


def test_a_library_that_cannot_be_read_at_first():
    html = page(SERVER + "state = null; answers['/api/state'] = 'no <database>'; await load(); return view();")
    assert "no &#60;database&#62;" in html and Names(html).found == ["Try again"]


def test_stop_can_be_pressed_again():
    running = STATE["job"]
    for stopping, word in ((False, "Stop all"), (True, "Stop at once")):
        html = page("drawJob(job); return document.getElementById('activity').innerHTML + pages.inbox();", job=running | {"stopping": stopping})
        assert word in Names(html).found and f"{word.replace(' all', '')}: Song A" in Names(html).found and " disabled>Stop" not in html


# ---- The setup

NEW = {
    "library": "", "sources": [], "albums": [], "waiting": [], "programs": [{"name": "flac", "without": "`groovedex check` finds less"}, {"name": "fpcalc", "without": "no sound"}], "setup": {"timer": True},
    "job": STATE["job"] | {"title": "", "running": False, "request": None, "waiting": [], "stuck": [], "number": 0},
    "settings": {"path": "/config.toml", "auto": False, "values": {"library": "", "source": "/in", "old": "/old", "keep": "", "prefer": "", "slskd_url": "", "slskd_key": True, "genius_token": False}}}
# What the server gets and answers. `answers`: by path, an error if it is a text.
SERVER = """
    document.querySelector = () => null; // No open menu: it would hold back a redraw.
    const asked_for = [], answers = {'/api/state': data.state, '/api/downloads': {}};
    fetch = async (path, request) => { const name = path.split('?')[0], answer = answers[name] ?? {ok: true}; asked_for.push([name, request?.body && JSON.parse(request.body)]);
        return {ok: typeof answer !== 'string', json: async () => typeof answer === 'string' ? {error: answer} : JSON.parse(JSON.stringify(answer))}; };
    const view = () => document.getElementById('view').innerHTML, field = id => document.getElementById(id).value;
"""


@pytest.mark.parametrize("address", ["", "#library", "#inbox", "#settings", "#library/maintenance", "#playlists", "#album/1", "#setup"])
def test_the_setup_is_all_there_is(address):
    html, nav, library, source = page(SERVER + f"location.hash = '{address}'; draw(); return [view(), document.getElementById('nav').innerHTML, field('set-library'), field('set-source')];", NEW)
    assert nav == "" and (library, source) == ("", "/in") and "first import makes it" in html
    names = Names(html).found
    assert "Save" in names and all(names) and len(set(names)) == len(names)
    fields = re.findall(r'<(?:input|textarea|select)[^>]* id="([^"]+)"', html)
    assert {"set-library", "set-source"} <= set(fields) and not {"set-old", "set-keep", "set-prefer"} & set(fields)
    for name in fields:  # In its label, or named by it.
        assert f'for="{name}"' in html or re.search(rf'<label(?:(?!</label>).)*id="{name}"', html, re.S), name


def test_what_was_typed_stays():
    typed = "form['set-library'] = '/typed'; edited.add('set-library'); draw(); "
    assert page(SERVER + typed + "await load(); draw(); return [form['set-library'], field('set-library')];", NEW) == ["/typed", "/typed"]
    left, said, html = page(SERVER + typed + """answers['/api/settings'] = 'no such directory: /typed';
        await saveSettings({library: '/typed'}); return [form['set-library'], document.getElementById('alarm').textContent, view()];""", NEW)
    assert left == "/typed" and said == "no such directory: /typed" and 'id="set-library"' in html


def test_the_setup_looks_for_a_library_and_nothing_else():
    assert page(SERVER + "asked = false; draw(); await look(); await look(); return asked_for.map(one => one[0]);", NEW) == ["/api/state"] * 2


@pytest.mark.parametrize(("sources", "address"), [([{"path": "/in", "found": True}], "#inbox"), ([], "#library")])
def test_after_the_setup(sources, address):
    code = SERVER + f"location.hash = '#inbox'; draw(); form['set-library'] = '/lib'; edited.add('set-library'); answers['/api/state'] = {json.dumps(STATE | {'sources': sources, 'job': NEW['job']})};"
    for after in ("await saveSettings({library: '/lib'});", "await look();"):
        hash_now, html, typed = page(f"{code} {after} return [location.hash, view(), Object.keys(form).filter(name => name.startsWith('set-'))];", NEW)
        assert hash_now == address and 'id="set-library"' not in html and typed == []


def test_the_services_of_the_setup():
    html = page(SERVER + "draw(); return view();", NEW)
    assert re.findall(r'type="(\w+)" id="set-(slskd_key|slskd_url|genius_token)"', html) == [("password", "slskd_key"), ("text", "slskd_url"), ("password", "genius_token")]
    assert html.count("Key saved") == 1
    # What the check said, also to a screen reader. An error stays until it is closed.
    check = """form['set-slskd_url'] = 'http://x'; form['set-slskd_key'] = 'k'; edited.add('set-slskd_url'); draw(); answers['/api/slskd'] = %s; await checkSlskd();
        return [asked_for.at(-1), document.getElementById('%s').textContent, view().includes('Checking')];"""
    for answer, box, said in (({"problem": ""}, "live", "slskd answers"), ({"problem": "wrong key"}, "alarm", "wrong key"), ("no address", "alarm", "no address")):
        assert page(SERVER + check % (json.dumps(answer), box), NEW) == [["/api/slskd", {"url": "http://x", "key": "k"}], said, False]


def test_the_programs_and_the_timer_of_the_setup():
    html = page(SERVER + "draw(); return view();", NEW)
    assert "flac is not installed" in html and "<code>groovedex check</code> finds less" in html and "Check again" in Names(html).found
    assert not re.search(r'id="set-auto"[^>]*disabled', html)
    code = SERVER + "form['set-library'] = '/typed'; edited.add('set-library'); draw(); answers['/api/state'].programs = []; answers['/api/state'].setup = {timer: false}; await load(); return [view(), field('set-library')];"
    html, typed = page(code, NEW)
    assert "is not installed" not in html and typed == "/typed" and re.search(r'id="set-auto"[^>]*disabled', html) and "systemd" in html


def test_a_setup_that_is_saved_but_not_the_timer():
    code = SERVER + f"draw(); answers['/api/state'] = {json.dumps(STATE | {'job': NEW['job']})}; answers['/api/settings'] = 'saved, but not the automatic import'; await saveSettings({{auto: true}});"
    assert page(code + "return [location.hash, document.getElementById('alarm').textContent];", NEW) == ["#inbox", "saved, but not the automatic import"]


def test_a_button_that_works_keeps_the_focus():
    code = """
        const button = () => ({dataset: {refresh: ''}, getAttribute: () => null, focus() { document.activeElement = this; }}), b = button(), drawn = button(), other = button();
        document.querySelectorAll = () => [drawn]; document.activeElement = b;
        await hold(b, async () => { document.activeElement = %s; }); return [document.activeElement === drawn, document.activeElement === other, b.disabled];"""
    assert page(code % "document.body") == [True, False, False]
    assert page(code % "other") == [False, True, False]  # The person went on.


def test_the_new_arrivals_are_asked_for_once_there_is_a_library():
    code = SERVER + f"answers['/api/recent'] = []; await load(); const before = asked_for.length; answers['/api/state'] = {json.dumps(STATE | {'job': NEW['job']})}; await load(); await load(); return [before, asked_for.filter(one => one[0] === '/api/recent').length];"
    assert page(code, NEW) == [1, 1]


# ---- Discover before a search

ASKED = """
    const sent = [], said = [], live = document.getElementById('live'), answers = {'/api/discover': data.music, '/api/hide-music': {ok: true}, '/api/new': {ok: true}, '/api/suggest': {ok: true}};
    Object.defineProperty(live, 'textContent', {set: text => said.push(text), get: () => said.at(-1)});
    fetch = async (path, options) => { sent.push([path, options?.body && JSON.parse(options.body)]); const answer = answers[path];
      return {ok: !answer?.error, json: async () => structuredClone(answer ?? {error: 'nobody'})}; };
    const structuredClone = value => JSON.parse(JSON.stringify(value)), shows = () => pages.discover('');
"""


def rows(html: str) -> dict[str, str]:
    """The rows of the lists, by their title, without tags."""
    return {re.search(r"<b>(.*?)</b>", row)[1]: re.sub(r"<[^>]+>", "|", row) for row in html.split('<div class="item">')[1:]}


def test_discover_begins_with_what_is_new():
    html = page("return pages.discover('');")
    shown = rows(html)
    assert list(shown) == ["Hey What", "Songs", "Later", "Placebo", "&#60;i&#62;Karnivool", "Low &#60;Roar&#62;", "Old by Muse", "Creed"]
    assert "Low · Album · 5 November 2026" in shown["Hey What"] and "Low · EP · October 2026 · Incomplete in library" in shown["Songs"]
    assert "Album · 1 February 2027 · Not out yet" in shown["Later"]
    assert [name for name in shown if "Download" in shown[name]] == ["Hey What", "Songs"]
    assert "You have Muse and Low" in shown["Placebo"] and "Checked: " in html and "Look now" in html and "Ask again" in html
    without = page("data.state.settings.values.slskd_key = ''; return pages.discover('');")
    assert "Download" not in "".join(rows(without).values()) and "Downloads are off" in without  # The reason.


def test_before_the_first_question_to_listenbrainz():
    html = page("music = {...data.music, looked: null, releases: [], asked: false, artists: []}; return pages.discover('');")
    assert "IDs of up to 50 of your artists, and nothing else" in html and "ListenBrainz" in html and "Find artists" in html and "Not checked yet" in html and "brought out nothing" not in html
    assert "last 90 days" in html
    assert page(f"{ASKED} location.hash = '#discover'; draw(); await null; return sent.map(one => one[0]);") == ["/api/discover"]


@pytest.mark.parametrize(("search", "lists"), [
    ("{loading: true}", False), ("{error: 'no answer'}", False), ("{artists: data.recent.map(a => ({...a, exact: false}))}", False), ("{artists: []}", False),
    ("null", True), ("data.disco", True)])
def test_a_search_and_the_lists(search, lists):
    assert ("New from your artists" in page(f"disco = {search}; return pages.discover('');")) == lists


def test_an_open_artist_is_no_list():
    here = DISCO["artist"]["id"]
    html = page(f"return pages.discover('{here}/Albums');")
    assert "New from your artists" not in html and 'href="#discover"' in html and "Listen" in html
    assert "New from your artists" in page(f"return pages.discover('{ID.format(7)}');")  # Nobody knows that artist.
    # Those of the lists open too, although they are not among the recent ones.
    assert page(f"disco = null; recent = []; return [artistOf('{ID.format('e')}'), artistOf('{MUSIC['artists'][0]['id']}').name];") == [
        {"id": ID.format("e"), "name": "Low", "details": []}, "Placebo"]


def test_not_for_me():
    placebo = {"kind": "artist", "id": MUSIC["artists"][0]["id"], "name": "Placebo"}
    during, sent, said, after = page(f"""{ASKED}
        const going = hideMusic({json.dumps(placebo)}), during = music.artists.map(a => a.name);
        answers['/api/discover'] = {{...data.music, artists: data.music.artists.slice(1)}}; await going;
        const notice = document.getElementById('notice');
        await hideMusic({json.dumps(placebo)}, false);
        answers['/api/hide-music'] = {{error: 'not in the list'}}; answers['/api/discover'] = data.music; await hideMusic({json.dumps(placebo)});
        return [during, sent.filter(one => one[1]), said, music.artists.length];""")
    assert during == ["<i>Karnivool"] and after == 2  # At once; and back if it failed.
    assert [one[1]["hide"] for one in sent] == [True, False, True] and sent[0] == ["/api/hide-music", {"kind": "artist", "id": placebo["id"], "hide": True}]


def test_saving_for_later():
    placebo = {"kind": "saved", "id": MUSIC["artists"][0]["id"], "name": "Placebo"}
    html, during, sent, said, known = page(f"""{ASKED}
        const html = pages.discover(''), going = hideMusic({json.dumps(placebo)}), during = [music.artists.map(a => a.name)]; await going;
        const removing = hideMusic({json.dumps(MUSIC["saved"][0])}, false); during.push(music.saved.length); await removing;
        return [html, during, sent.filter(one => one[1]).map(one => one[1]), said, artistOf({json.dumps(MUSIC["saved"][0]["id"])})?.name];""")
    assert "Saved for later" in html and "Low &#60;Roar&#62;" in html and html.count("Save for later") == 2
    assert during == [["<i>Karnivool"], 0] and known == "Low <Roar>"  # "Show albums" works on it.
    assert [(one["kind"], one["hide"]) for one in sent] == [("saved", True), ("saved", False)]


def test_asking_again():
    busy, said, problem = page(f"""{ASKED}
        const going = askMusic('new'), busy = pages.discover(''); await askMusic('suggest'); await going;
        answers['/api/suggest'] = {{error: 'ListenBrainz did not answer about Low.'}}; await askMusic('suggest');
        return [busy, said, sent.map(one => one[0])];""")
    assert "Looking…" in busy and said[:2] == ["Asking MusicBrainz…", "3 new releases"]
    assert problem == ["/api/new", "/api/discover", "/api/suggest", "/api/discover"]  # One at a time. The lists come although it failed.


PLAYER = """
    const audio = document.getElementById('audio'), box = document.getElementById('player'), at = id => document.getElementById(id), did = [], seen = [];
    Object.assign(audio, {paused: true, currentTime: 0, play: async () => { audio.paused = false; did.push('play'); }, pause: () => { audio.paused = true; did.push('pause'); }, load: () => did.push('load'),
                          removeAttribute: name => { delete audio[name]; }});
    const look = () => seen.push([box.hidden, audio.src, `${at('player-song').textContent} by ${at('player-artist').textContent}`, at('player-about').textContent, at('player-next').disabled, at('player-switch').hidden]);
    const first = state.albums[0], old = state.replaced[0], both = () => play('compare x', [oldSong(old.files[0], old), songAt('Song 1', 'Muse', '24/96', 'id=31')], 0, true);
"""


HEARD = "const said = []; Object.defineProperty(document.getElementById('live'), 'textContent', {set: text => said.push(text)});"


def test_the_player_of_an_album():
    seen, said, did, alive = page(HEARD + PLAYER + """
        play('album 1', songsIn(first)); look(); nextSong(); look(); const alive = !!player; nextSong(); look();
        return [seen, said, did, [alive, !!player]];""")
    assert seen[0] == [False, "/audio?id=11", "Uno by Muse", "16/44.1", False, True] and seen[1][:5] == [False, "/audio?id=12", "Two by Muse", "16/44.1", True]
    assert seen[2][:2] == [True, None] and alive == [True, False]
    assert said == ["Playing: Uno by Muse, 16/44.1", "Playing: Two by Muse, 16/44.1"] and did == ["play", "play", "pause", "load"]  # load: its connection ends.


def test_stop_is_on_the_song_that_plays():
    def stops(html):
        return [name for name in Names(html).found if name.startswith("Stop")]
    one, two, both, shut = page(PLAYER + """
        play('', songsIn(first), 0); const one = pages.album('1'); nextSong(); const two = pages.album('1');
        play('album 1', songsIn(first)); const all = pages.album('1'); closePlayer(); return [one, two, all, pages.album('1')];""")
    assert (stops(one), stops(two), stops(both), stops(shut)) == (["Stop: Uno"], ["Stop: Two"], ["Stop", "Stop: Uno"], [])
    html = page("play('', [suspectSong(state.suspects[0])]); return pages.library('attention');")
    assert len(stops(html)) == 1 and 'id=21' in html


def test_previews_share_the_player():
    code = f"""{ASKED}{PLAYER}
        const low = {{id: '{ID.format("e")}', name: 'Low'}};
        answers['/api/listen'] = {{songs: [{{title: 'Days', url: 'https://x.dzcdn.net/1'}}]}};
        play('', songsIn(first)); await listen(low); look();
        const late = listen(low); play('', songsIn(first)); await late; look();
        const twice = listen(low); closePlayer(); await twice; look();
        answers['/api/listen'] = {{songs: []}}; await listen(low); look();
        await listen(low); return seen;"""
    seen = page(code)
    assert seen[0][:4] == [False, "https://x.dzcdn.net/1", "Days by Low", "Preview"]
    assert seen[1][:2] == [False, "/audio?id=11"]  # The answer came after the person had started something else.
    assert seen[2][0] and seen[3][0]
    assert "Stop" in Names(page("player = {key: `artist ${data.disco.artist.id}`, songs: [], at: 0}; return pages.discover('%s');" % DISCO["artist"]["id"])).found[0:9]


def test_a_song_that_cannot_be_played():
    code = PLAYER + """
        fetch = async () => ({ok: true, json: async () => state.job});
        play('album 1', songsIn(first)); await cannotPlay(); look(); const told = at('notice').innerHTML || said.at(-1);
        fetch = async () => { throw new Error(); }; const before = said.length;
        play('album 1', songsIn(first)); await cannotPlay(); return [seen, told, said.slice(before)];"""
    seen, told, later = page(HEARD + code)
    assert seen[0][0] and "“Uno” cannot be played" in told  # And the next song does not begin.
    assert not any("cannot be played" in text for text in later)  # groovedex is gone, not the song.


def test_the_focus_stays_with_the_player():
    code = PLAYER + """
        const got = []; for (const id of ['player-toggle', 'view']) at(id).focus = () => got.push(id);
        play('album 1', songsIn(first)); document.activeElement = at('player-next'); nextSong();
        box.contains = () => true; closePlayer(); return got;"""
    assert page(code) == ["player-toggle", "view"]


def test_another_library_closes_the_player():
    code = PLAYER + """
        play('album 1', songsIn(first)); const same = JSON.parse(JSON.stringify(state)); call = async () => same; await load(); const kept = !!player;
        call = async () => ({...same, library: '/other'}); await load(); return [kept, !!player];"""
    assert page(code) == [True, False]


def test_compare():
    code = HEARD + PLAYER + """
        audio.duration = 200; both(); look(); audio.currentTime = 90; did.length = 0;
        switchFile(); look(); audio.currentTime = 0; switchFile(); switchFile(); goOn(); const same = [audio.currentTime, audio.src, [...did]];
        audio.pause(); did.length = 0; audio.currentTime = 50; switchFile(); audio.currentTime = 0; goOn(); const paused = [audio.currentTime, [...did]];
        audio.currentTime = 150; switchFile(); audio.currentTime = 0; audio.duration = 100; goOn(); return [seen, same, paused, audio.currentTime, said];"""
    seen, same, paused, shorter, said = page(code)
    assert seen[0] == [False, "/audio?replaced=r1%2F1", "Song 1 by Muse", "Old file · MP3", True, False]
    assert seen[1][1:4] == ["/audio?id=31", "Song 1 by Muse", "Present file · 24/96"]
    assert same == [90, "/audio?id=31", ["play"]]  # Two quick presses: the position is that of before the first one.
    assert paused == [50, []] and shorter == 0
    assert said[:2] == ["Playing: Song 1 by Muse, Old file · MP3", "Playing: Song 1 by Muse, Present file · 24/96"]


def test_the_player_shows_the_album():
    where = """const where = () => [at('player-album').textContent, at('player-song').href, at('player-album').href, at('player-art').innerHTML];"""
    first, low, compared = page(PLAYER + where + """
        play('album 1', songsIn(first)); const one = where(); play('', [{title: 'Days', artist: 'Low', quality: 'Preview', url: 'https://x.dzcdn.net/1'}]); const two = where();
        state.albums[0].songs[0].id = 31; play('', [oldSong(old.files[0], old)]); return [one, two, where()];""")
    assert first[:3] == ["Showbiz", "#album/1", "#album/1"] and 'src="/cover?id=1"' in first[3]
    assert low[:3] == ["", None, None] and "<img" not in low[3]  # A preview is of no album here.
    assert compared[:2] == ["Showbiz", "#album/1"]  # The album of the file that took its place.


def test_a_checked_playlist():
    html, bare, made, same, none, wrong = page(CHECKED + """state.settings.values.slskd_key = true;
        const html = pages.playlists('checked'); state.settings.values.slskd_key = false; const bare = pages.playlists('checked');
        checked.change = 'updated'; const made = pages.playlists('checked'); checked.change = 'same'; const same = pages.playlists('checked');
        checked = {name: ''}; const none = pages.playlists('checked'); checked = {name: 'x', error: 'no <b>'}; return [html, bare, made, same, none, pages.playlists('checked')];""")
    names = Names(html).found
    assert "2 of 5 songs are in your library" in html and "<i>" not in html
    assert names.count("Download: Lost by Low") == 1 and "Download all 2" in names  # It is in the playlist twice.
    asked = [json.loads(unescape(one)) for one in re.findall(r'data-ask="([^"]*)"', html)]
    assert {json.dumps(one["songs"]) for one in asked} == {json.dumps(songs) for songs in (["Low / Far / Lost", "Air / Moon / Sexy"], ["Low / Far / Lost"], ["Air / Moon / Sexy"], ["Muse / Showbiz / To"])}
    assert all(one["tool"] == "download" and one["playlist"] is True for one in asked)
    heard = [json.loads(unescape(one))["url"] for one in re.findall(r'data-hear="([^"]*)"', html)]
    assert heard == ["/audio?id=12", "/audio?id=11"] and html.index("Similar title") < html.index("In your library<")  # What needs a look comes first.
    assert "data-ask" not in bare and "Downloads are off" in bare and "Buy" in bare
    assert "Make playlist" in html and "Update playlist" in made and "Make playlist" not in same and "up to date" in same
    assert "Choose file" in none and "Make playlist" not in none and "no <b>" not in wrong and "no " in wrong and "Make playlist" not in wrong


def test_the_last_check_counts():
    seen = page(f"""{ASKED}
        const wait = []; call = (path, body) => new Promise((done, no) => wait.push([body, done, no])); const good = {{change: 'same', missing: [], found: []}};
        const one = checkPlaylist({{filename: 'a.csv', content: 'A'}}), two = checkPlaylist({{filename: 'b.csv', content: 'B'}});
        wait[1][1]({{name: 'b', ...good}}); await two; wait[0][1]({{name: 'a', ...good}}); await one; const name = checked.name;
        const again = checkPlaylist(); const kept = [checked.name, checked.loading]; wait[2][2](Error('gone')); await again;
        return [name, kept, wait.map(w => w[0]), checked.error, checked.loading];""")
    assert seen == ["b", ["b", True], [{"filename": "a.csv", "content": "A"}, {"filename": "b.csv", "content": "B"}, {}], "gone", False]


def test_a_folder_can_be_heard_before_its_import():
    asked, seen, during, name, none = page(f"""{ASKED}{PLAYER}
        const one = state.waiting[0]; answers['/api/songs'] = {{songs: [{{title: 'Uno', artist: 'Muse', quality: 'MP3', folder: '/in/One', file: 'CD 1/a&b.mp3'}}, {{title: 'Two', artist: 'Muse', quality: 'MP3', folder: '/in/One', file: 'c.mp3'}}]}};
        await hearFolder(one); look(); const during = pages.inbox(), name = [at('player-album').textContent, at('player-art').innerHTML]; nextSong(); look();
        answers['/api/songs'] = {{songs: []}}; await hearFolder(one); look(); return [sent, seen, during, name, said];""")
    assert asked == [["/api/songs", {"folders": ["/in/One"]}]] * 2
    assert [one[1:3] for one in seen[:2]] == [["/audio?folder=%2Fin%2FOne&file=CD%201%2Fa%26b.mp3", "Uno by Muse"], ["/audio?folder=%2Fin%2FOne&file=c.mp3", "Two by Muse"]]
    names = Names(during).found
    assert "Stop: One by Muse" in names and "Play: Two by Muse" in names and "Play: Four by Muse" in names  # Also those that need a choice.
    assert name[0] == "One" and "/cover?folder=%2Fin%2FOne" in name[1]
    assert seen[2][0] and "There is no song to play in One" in none[-1]


def test_the_play_button_of_a_song_is_at_its_number():
    html = page("return pages.album('1');")
    first = re.search(r"<tbody><tr>(<td.*?</td>)", html, re.DOTALL)[1]
    assert 'data-at="0"' in first and Names(first).found == ["Play: Uno"] and "<span>1</span>" in first
    assert html.count("<th ") == 6 and "Missing" in html


def test_a_cover_names_two_qualities():
    code = "state.albums[0].quality = '16/44.1, 24/96'; const two = pages.library(''); state.albums[0].quality = '24/96, 16/44.1, MP3'; return [two, pages.library('')];"
    two, three = page(code)
    assert "16/44.1, 24/96" in two and "Mixed quality" not in two and "Mixed quality" in three


def test_space_plays_and_pauses():
    """Everywhere, but not where the person writes or ticks a box."""
    code = PLAYER + """
        const press = (target, more = {}) => { let stopped = false; did.length = 0; spaceKey({type: 'keydown', key: ' ', target, preventDefault() { stopped = true; }, ...more}); return [stopped, ...did]; };
        const button = {tagName: 'BUTTON'}, input = (type, value = '') => ({tagName: 'INPUT', type, value}), closed = press(button);
        play('album 1', songsIn(first));
        return [closed, press(button), press({tagName: 'BODY'}), press(input('range', '3')), press(input('search')), press(button, {repeat: true}), press(button, {type: 'keyup'}),
          press(input('search', 'mu')), press(input('checkbox', 'on')), press({tagName: 'TEXTAREA', value: 'a'}), press({tagName: 'SELECT', value: ''}), press(button, {ctrlKey: true}), press(button, {key: 'Enter'})];"""
    closed, *plays, held, up, typed, ticked, area, choice, ctrl, enter = page(code)
    assert plays == [[True, "pause"], [True, "play"], [True, "pause"], [True, "play"]]  # An empty search field has the focus on some pages.
    assert held == up == [True]  # Once for each press, and the button under the focus is not pressed as well.
    assert closed == typed == ticked == area == choice == ctrl == enter == [False]


def test_the_song_before():
    code = PLAYER + """
        play('album 1', songsIn(first)); nextSong(); audio.currentTime = 9; did.length = 0; songBefore(); const again = [player.at, audio.currentTime];
        songBefore(); const before = player.at; audio.currentTime = 1; songBefore(); return [again, before, [player.at, audio.currentTime]];"""
    assert page(code) == [[1, 0], 0, [0, 0]]  # Late in a song: its start. Then the one before. Before the first one there is none.


LYRICS = [{"at": None, "parts": [[None, "By <b>someone"]]}, {"at": 2.0, "parts": [[2.0, "First "], [2.5, "line"]]}, {"at": 6.0, "parts": []}, {"at": 8.0, "parts": [[8.0, "Last"]]}]


def test_the_lyrics_follow_the_song():
    html, at, plain, none = page(f"""const lines = {json.dumps(LYRICS)};
        return [lyricsOf(lines), [0, 2, 5.9, 6, 99].map(now => lineAt(lines, now)), lyricsOf([{{at: null, parts: [[null, 'One']]}}, {{at: null, parts: []}}]), lyricsOf([])];""")
    assert at == [-1, 1, 1, 2, 3]
    assert Names(html).found == ["First line", "No words", "Last"] and html.count("data-line=") == 3 and "<b>" not in html
    assert 'data-from="2.5"' in html and "<button" not in plain and "Get lyrics" in none


def test_the_lyrics_belong_to_the_song_that_plays():
    code = PLAYER + """
        const paths = [], wait = {}, panel = at('lyrics'), open = () => [panel.hidden, !!at('view').inert, at('player-lyrics').hidden];
        call = path => { paths.push(path); return new Promise(done => wait[path] = title => done({lines: [{at: null, parts: [[null, title]]}]})); };
        play('album 1', songsIn(first)); const one = showLyrics(); nextSong();
        wait['/api/lyrics?id=12']('Second'); await new Promise(done => setImmediate(done)); wait['/api/lyrics?id=11']('First'); await one;
        const text = panel.innerHTML, shown = open(); hideLyrics(); const shut = open();
        showLyrics(); play('', [{title: 'Days', artist: 'Low', quality: 'Preview', url: 'https://x.dzcdn.net/1'}]); const preview = open();
        play('album 1', songsIn(first)); showLyrics(); closePlayer(); return [paths.slice(0, 2), text, shown, shut, preview, open()];"""
    asked, text, shown, shut, preview, closed = page(code.replace("await new Promise(done => setImmediate(done));", "await null; await null; await null; await null;"))
    assert asked == ["/api/lyrics?id=11", "/api/lyrics?id=12"] and "Second" in text and "First" not in text  # The late answer is of the song before.
    assert shown == [False, True, False] and shut[:2] == closed[:2] == [True, False] and preview == [True, False, True]


def test_a_translation_is_under_its_line():
    code = PLAYER + """
        const paths = [], panel = at('lyrics'); let answer = {lines: ['Erste <i>', '', 'Letzte']};
        panel.querySelector = () => ({focus() {}, getAttribute: () => null, dataset: {}, disabled: false});
        call = async (path, body) => { paths.push([path, body]); if (path !== '/api/translate') return {lines: [{at: 1, parts: [[null, 'First']]}, {at: 2, parts: []}, {at: 3, parts: [[null, 'Last']]}]}; if (!answer) throw Error('off'); return answer; };
        play('album 1', songsIn(first)); await showLyrics(); const without = panel.innerHTML; await translateLyrics(); const none = paths.length;
        Object.assign(state.settings.values, {translator_key: true, translate_to: 'de'}); await showLyrics(); const plain = panel.innerHTML, before = paths.length;
        await translateLyrics(); const under = panel.innerHTML; await translateLyrics(); const back = panel.innerHTML; answer = null; await translateLyrics();
        return [without, plain, under, back, panel.innerHTML, paths.slice(before)];"""
    without, plain, both, back, failed, asked = page(code)
    assert "data-translate" not in without and "Translate" in Names(plain).found and "<small>" not in plain
    assert "<small>Erste &#60;i&#62;</small>" in both and both.count("<small>") == 2 and "Hide the translation" in Names(both).found
    assert back == plain == failed and asked[0] == ["/api/translate", {"id": "11"}] and len(asked) == 2


def test_the_buttons_of_the_player_have_names():
    html = (ui.PAGE / "index.html").read_text()
    player = re.search(r'<section id="player".*?</section>', html, re.DOTALL)[0]
    assert all(Names(player).found) and {"Previous song", "Next song", "Lyrics", "Close the player"} <= set(Names(player).found)
    assert re.findall(r'type="range"[^>]*aria-label="(\w+)"', player) == ["Position", "Volume"] and 'id="lyrics"' in html


def test_the_theme_can_be_switched():
    """The button chooses the other theme and keeps it. Back at the computer's theme, the page follows the computer again."""
    code = """
    const vm = require('node:vm'), script = require('node:fs').readFileSync(0, 'utf8'), kept = {}, seen = [];
    const open = (matches, blocked) => {
      const on = {}, names = new Set(), system = {matches, addEventListener: (_, run) => { on.change = run; }};
      const classList = {contains: name => names.has(name), toggle: (name, yes) => { if (yes) names.add(name); else names.delete(name); }};
      const no = () => { throw new Error('blocked'); };
      const localStorage = blocked ? {getItem: no, setItem: no, removeItem: no}
        : {getItem: key => kept[key] ?? null, setItem: (key, value) => { kept[key] = value; }, removeItem: key => { delete kept[key]; }};
      vm.runInNewContext(script, {localStorage, matchMedia: () => system, document: {documentElement: {classList}, addEventListener: (_, run) => { on.click = run; }}});
      const look = () => seen.push(names.has('dark'));
      look();
      return {click: hit => { on.click({target: {closest: () => hit}}); look(); }, system: dark => { system.matches = dark; on.change(); look(); }};
    };
    const first = open(true); first.click(null); first.click({}); first.system(false); first.system(true);
    const second = open(true); second.click({}); second.system(false);
    open(true, true).click({});
    console.log(JSON.stringify([seen, kept]));"""
    result = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30, input=(ui.PAGE / "theme.js").read_text())
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [[True, True, False, False, False] + [False, True, False] + [True, False], {}]
    assert "Switch between light and dark" in Names((ui.PAGE / "index.html").read_text()).found


def test_compare_needs_a_song_in_the_library():
    code = "unfolded.add('r1'); const [r] = state.replaced; r.files[1].now_id = null; return pages.inbox('replaced');"
    names = Names(page(code, replaced=[old(1, "Showbiz")])).found
    assert sum("Compare" in name for name in names) == 1 and sum(name.startswith("Play") for name in names) == 2


def test_the_player_is_not_in_what_is_redrawn():
    html = (ui.PAGE / "index.html").read_text()
    view = re.search(r'<main id="view".*?</main>', html, re.DOTALL)[0]
    assert 'id="audio"' in html and 'id="audio"' not in view


def test_the_name_at_listenbrainz_is_in_settings_and_playlists():
    settings = STATE["settings"] | {"values": STATE["settings"]["values"] | {"listenbrainz_user": "<b>x"}}
    without, with_it, form = (page("return pages.playlists('');"), page("return pages.playlists('');", settings=settings), page("return pages.settings('services');"))
    assert "Enter your ListenBrainz name in Settings first" in without and "Enter your ListenBrainz name" not in with_it and "<b>x" not in with_it
    assert 'data-tool="listenbrainz"' in without and 'id="set-listenbrainz_user"' in form


def test_the_phone_folder_is_named_in_maintenance():
    settings = STATE["settings"] | {"values": STATE["settings"]["values"] | {"phone": "/mnt/<b>x"}}
    without, with_it, form = (page("return pages.library('maintenance');"), page("return pages.library('maintenance');", settings=settings), page("return pages.settings('devices');"))
    assert "Choose its folder in Settings first" in without and "/mnt/&#60;b&#62;x" in with_it and "<b>x" not in with_it
    choices = re.search(r'id="set-phone_quality">(.*?)</select>', form)[1]
    assert set(re.findall(r'value="([\w-]*)"', choices)) == {"", *config.QUALITIES} - {"opus-160"}


def test_what_is_not_there_is_said():
    fine, bad, empty, left = page("""const all = () => pages.library('') + pages.library('attention'); const fine = all();
        state.found = state.looked = state.oldKnown = false; const bad = all(), left = pages.library('left');
        state.albums = []; return [fine, bad, pages.library(''), left];""")
    for text in ("The library folder is not there", "Nobody has looked for missing songs yet"):
        assert text not in fine and text in bad
    assert Names(bad).found.count("Find missing songs: Nobody has looked for missing songs yet") == 1
    assert "is not there" not in empty  # A new library: the first import makes its folder.
    assert "Nothing is known about the old library" in left and "/old" in left and "Everything is rebuilt" not in left


def test_shops_stay_beside_downloads():
    html = page("return pages.library('attention');")
    for title in ("Suspect songs", "Under 24-bit"):
        part = html.split(f"<h2>{title}</h2>")[1].split("</section>")[0]
        assert part.count("Search on Qobuz") == part.count("data-ask=") - ("Get copies of all" in part) > 0


def test_settings_say_what_is_missing():
    before, after = page("""const before = pages.settings('') + pages.settings('services'); state.programs = [{name: 'flac', without: '`groovedex check` finds less'}]; return [before, pages.settings('')];""")
    assert "All of them are installed" in before and "groovedex 1.2.3" in before and "data-check-slskd" in before
    assert "flac is not installed" in after and "<code>groovedex check</code>" in after


def test_the_inbox_shows_the_folders():
    html = page("return pages.inbox('');")
    for folders in STATE["waiting"]:
        assert all(f"{folder}" in re.sub(r"<[^>]*>", " ", html) for folder in folders.get("folders") or [folders["path"]])


def test_settings_holds_only_settings():
    settings, maintenance, playlists = page("return [['', 'services', 'devices'].map(tab => pages.settings(tab)).join(''), pages.library('maintenance'), pages.playlists('')];")
    tools = [re.findall(r'data-tool="([\w-]+)"', html) for html in (settings, maintenance, playlists)]
    assert tools == [[], ["check", "missing", "dedupe", "lyrics", "tags", "changed", "covers", "clean", "backup", "unzip", "phone", "clear", "diff", "share-acoustid", "share-musicbrainz"], ["playlist", "listenbrainz", "concert", "listens", "mix", "smart"]]
    files = [re.findall(r'href="/file\?name=([^"]*)"', html) for html in (settings, maintenance, playlists)]
    assert files == [[], ["groovedex-backup-1.zip", "groovedex-backup-2.zip", "missing.csv"], ["a.m3u8"]]


def test_a_backup_can_be_restored_into_an_empty_library():
    empty, maintenance = page("state.albums = []; return [pages.library(''), pages.library('maintenance')];")
    assert "Your library is empty" in empty and 'href="#library/maintenance"' in empty and "data-unzip" in maintenance


def test_each_link_of_the_page_leads_somewhere():
    """A part that has moved leaves no link to its old place."""
    code = source()
    assert set(re.findall(r"#(?:settings|playlists)/\w+", code)) == {"#playlists/checked", "#playlists/listenbrainz", "#playlists/concert", "#settings/services", "#settings/devices"}
    assert not re.search(r"\bin Tools\b|Open Tools", code)


# ---- Correct by hand (007, story 5)

def test_the_marks_of_a_song():
    songs = [song("Uno", 1) | {"rating": 3, "favorite": True}, song("Two", 2)]
    html = page("return pages.album('1');", albums=[album(1, "Showbiz", songs=songs)], job=STATE["job"] | {"running": False})
    names = Names(html).found
    assert "33 stars, favorite: Uno" in names and "No stars: Two" in names and "No stars: Showbiz" in names  # The first 3 is for the eyes only.
    assert '{"song":11,"rating":5}' in unescape(html) and '{"song":11,"favorite":false}' in unescape(html) and '{"album":1,"rating":4}' in unescape(html)
    assert '{"song":11,"rating":3}' not in unescape(html)  # It has them.


def test_the_albums_with_the_most_stars_come_first():
    albums = [album(1, "Low"), album(2, "High", songs=[song("Uno") | {"rating": 4}, song("Two", 2)]), album(3, "Middle", songs=[song("Uno") | {"rating": 2}])]
    html = page("form.group = 'stars'; return pages.library('');", albums=albums)
    assert html.index("High") < html.index("Middle") < html.index("Low")


def test_the_edit_of_an_album_and_a_song():
    albums = [album(1, "Show<i>biz", songs=[song("U<i>no", 1) | {"edited": ["title", "year"]}, song("Two", 2)])]
    code = """job.running = false; const sent = []; run = async body => { sent.push(body); }; $('edit').close = () => {}; $('edit').showModal = () => {};
      openEdit(1); const whole = $('edit').innerHTML;
      openEdit(1); editing.song = '11'; drawEdit(); const one = $('edit').innerHTML;
      form['edit-title'] = 'Uno'; await sendEdit({values: {title: 'Uno'}}); await sendEdit({reset: ['title']}); return {whole, one, sent, before: editing.before};"""
    found = page(code, albums=albums)
    assert "<i>" not in found["whole"] and "<i>" not in found["one"]
    assert "Take back: Year" in Names(found["whole"]).found and "Take back: Title" in Names(found["one"]).found and "Take back: Artist" not in Names(found["one"]).found
    assert found["sent"] == [{"tool": "edit", "folder": "/lib/Muse/Show<i>biz", "song": "1-1", "values": {"title": "Uno"}},
                             {"tool": "edit", "folder": "/lib/Muse/Show<i>biz", "song": "1-1", "reset": ["title"]}]


def test_the_covers_to_choose_from():
    html = page("""job.running = false; choosingCover = {id: 1, error: '', list: [{number: 1, source: '<i>Shop', width: 3000, height: 3000, link: 'x'}, {number: 2, source: 'Else', width: 600, height: 600, link: 'y'}]};
      drawCovers(); return $('covers').innerHTML;""")
    names = Names(html).found
    assert "Use this: cover 1, from <i>Shop" in names and "Use this: cover 2, from Else" in names and "<i>" not in html
    assert "/cover?candidate=2" in html


def test_a_replaced_cover_cannot_be_played():
    kept = old(1, "Showbiz") | {"files": [{"path": "r1/cover.jpg", "title": "Cover", "quality": "", "size": 1e5, "now": "", "now_id": None, "cover": True}]}
    names = Names(page("return pages.inbox('replaced');", replaced=[kept])).found
    assert any(name.startswith("Restore") for name in names) and not any(name.startswith(("Play", "Compare")) for name in names)


# ---- What groovedex knows (007, story 2)

KNOWN = {
    "album": {"id": 1, "original": "1999-10-04", "barcode": "123", "discs": [{"disc": 1, "title": "<i>Day"}], "sources": ["/in/<b>Showbiz"], "art_source": "iTunes", "extras": ["Scans/<b>back.jpg", "rip.log"],
              "links": [{"name": "Spotify", "url": "https://open.spotify.com/album/x"}],
              "credits": [{"field": "producers", "people": [{"name": 'John "Mutt" <b>Lange', "what": "", "songs": []}, {"name": "Paul", "what": "", "songs": ["Uno"]}]},
                          {"field": "djmixers", "people": [{"name": "Paul", "what": "", "songs": []}]},
                          {"field": "performers", "people": [{"name": "Paul", "what": "guitar", "songs": ["Two"]}, {"name": "Paul", "what": "bass", "songs": []}]}]},
    "songs": [{"id": 11, "number": 1, "title": "Uno", "versions": [{"id": 12, "album_id": 2, "title": "Uno <live>", "artist": "Muse", "album": "Drones"}],
               "tags": [{"name": "title", "file": "<i>Old", "database": "Uno", "differs": True}, {"name": "year", "file": "1999", "database": "1999", "differs": False}]},
              {"id": 12, "number": 2, "title": "Two", "versions": [], "tags": [{"name": "title", "file": None, "database": "Two", "differs": False}]}]}
ANSWERED = SERVER + f"answers['/api/album'] = {json.dumps(KNOWN)}; const settle = async () => {{ draw(); for (let i = 0; i < 20; i++) await null; }};"


def test_an_album_shows_who_made_it():
    html = page(ANSWERED + "location.hash = '#album/1'; await settle(); return view();")
    names = Names(html).found
    assert {'John "Mutt" <b>Lange: Producers', "Paul: Producers", "Paul: DJ mixers", "Paul: Performers, guitar", "Paul: Performers, bass", "Show all tags"} <= set(names)
    assert len(set(names)) == len(names)
    assert "on Uno" in html and "4 October 1999" in html and "United Kingdom" in html and "1: &#60;i&#62;Day" in html and "/in/&#60;b&#62;Showbiz" in html
    assert "Files that came along" in html and "Scans/&#60;b&#62;back.jpg, rip.log" in html
    assert 'href="https://open.spotify.com/album/x"' in html and "<b>Lange" not in html
    searches = [unescape(one) for one in re.findall(r'data-search="([^"]*)"', html)]
    assert searches[0] == r'producers:"John \"Mutt\" <b>Lange"' and searches[2] == 'djmixers:"Paul"'
    bare = page("return pages.album('1');")  # Before the answer.
    assert "<h2>Credits" not in bare and re.search(r"disabled><svg[^>]*><use[^>]*></svg>Show all tags", bare)


def test_all_tags_of_a_song():
    code = ANSWERED + "location.hash = '#album/1'; await settle(); const box = document.getElementById('tags'); box.showModal = () => {}; openTags('1'); const first = box.innerHTML; drawTags(1); return [first, box.innerHTML];"
    one, two = page(code)
    assert one.count(">Different<") == 1 and "&#60;i&#62;Old" in one and "Uno (1 difference)" in one and 'href="#album/2"' in one and "&#60;live&#62;" in one
    assert "The file cannot be read" in two and "Different" not in two and "Other versions" not in two


def test_a_search_with_a_field_asks_groovedex():
    search = ANSWERED + "answers['/api/search'] = %s; form.find = %s; draw(); const before = view(); await settle(); return [before, view(), asked_for];"
    before, html, asked = page(search % ({"songs": [12], "albums": [1]}, json.dumps('producers:"Paul"')))
    assert "Searching" in before and [name for name, _ in asked] == ["/api/search"]
    assert 'href="#album/1"' in html and 'href="#album/2"' not in html and Names(html).found[-1] == "Play: Two, Showbiz"
    _, html, _ = page(search % (json.dumps({"error": "There is no field 'yera'. Did you mean 'year'? <b>", "meant": "year", "wrong": "yera"}), "'yera:1999'"))
    assert "Did you mean &#39;year&#39;? &#60;b&#62;" in html
    _, html, _ = page(search % ({"songs": [], "albums": []}, "'year:1800'"))
    assert "Nothing fits" in html and Names(html).found[-1] == "Clear the search" and "Save as playlist" not in Names(html).found
    _, html, asked = page(search % ({"songs": [], "albums": []}, "'drones'"))
    assert asked == [] and 'href="#album/2"' in html and 'href="#album/1"' not in html


def test_a_long_search_begins_with_200_songs_and_the_last_answer_stays_until_the_new_one_comes():
    songs = [song(f"Song {at}", at) for at in range(1, 302)]
    ids = [one["id"] for one in songs]
    short, whole, meanwhile, nothing = page(f"""form.find = 'year:1999'; answers.search = {{path: PATHS.search(fieldSearch()), data: {{songs: {ids}, albums: [1]}}}};
        const short = pages.library(''); unfolded.add('songs that fit'); const whole = pages.library('');
        form.find = 'year:2000'; answers.search = {{path: PATHS.search(fieldSearch()), data: null, last: answers.search.data}}; const meanwhile = pages.library('');
        answers.search.last = {{songs: [], albums: []}}; return [short, whole, meanwhile, pages.library('')];""", albums=[album(1, "Long", songs=songs)])
    assert short.count("<tr><td>") == 200 and "Show all 301" in short and whole.count("<tr><td>") == 301 and "Show all" not in whole
    assert "Searching…" in meanwhile and 'href="#album/1"' in meanwhile and "Searching…" in nothing and "Nothing fits" not in nothing


def test_kinds_of_albums_have_a_mark_and_a_filter():
    plain, marked, live = page("""const plain = pages.library(''); state.albums[0].types = ['album', 'live']; state.albums[1].types = ['ep'];
        const marked = pages.library(''); form.kind = 'live'; return [plain, marked, pages.library('')];""")
    assert 'id="kind"' not in plain and "Live" not in plain
    assert 'id="kind"' in marked and "Live albums" in marked and "Compilations" not in marked and "· Live<" in marked and "· EP<" in marked
    assert re.findall(r'class="album" href="#album/(\d)"', live) == ["1"]


def test_groups_by_the_country_of_the_artist():
    assert "<h2>United Kingdom</h2>" in (html := page("state.albums[0].country = ''; form.group = 'country'; return pages.library('');")) and "<h2>Unknown country</h2>" in html


def test_the_numbers():
    stats = {"songs": 9, "seconds": 7200, "bytes": 3e9, "by": {"decade": {"1990s": 2, "": 1}, "format": {"FLAC": 3}, "genre": {"<i>rock": 3}, "country": {"GB": 2, "": 1}}}
    code = ANSWERED + f"answers['/api/stats'] = {json.dumps(stats)}; location.hash = '#library/numbers'; await settle(); return view();"
    files = [{"name": "albums.csv", "when": 1e9}]
    html = page(code, files=files, job=NEW["job"])
    assert all(text in html for text in ("2.0 hours", "3.0 GB", "1990s", "Unknown year", "&#60;i&#62;rock", "United Kingdom", "Unknown country", 'href="/file?name=albums.csv"'))
    assert Names(html).found == ["Save the list of albums"]
    assert "albums.csv" not in page("return pages.playlists('');", files=files)


# ---- Searches that stay (007, story 4)

def test_a_wrong_field_offers_the_right_one():
    code = """form.find = 'yera:1995 bitdepth:24 -yera:1996'; answers.search = {path: PATHS.search(fieldSearch()), data: {error: "There is no field 'yera'.", meant: 'year', wrong: 'yera'}}; return pages.library('');"""
    html = page(code)
    assert "Search for year:1995 bitdepth:24 -year:1996" in Names(html).found and "Save as playlist" not in Names(html).found


def test_a_search_can_be_saved_and_shuffled():
    code = """form.find = 'year:1999'; unfolded.add('rule'); answers.search = {path: PATHS.search(fieldSearch()), data: {songs: [11], albums: [1]}}; const html = pages.library('');
      return [html, shuffled().map(s => s.title), (form.find = '', pages.library(''), shuffled().length)];"""
    html, songs, everything = page(code)
    assert everything == 6
    assert "Save as playlist" in Names(html).found and 'id="rule-name"' in html and songs == ["Uno"]
    assert {"How to search by field", "Shuffle"} <= {name.removeprefix("?") for name in Names(html).found}


def test_the_rules_are_listed():
    html = page("return pages.playlists('');")
    assert "Show songs: Rule <i>1" in Names(html).found and "year:1991.. · 1 song" in html and "Rule <i>" not in html
    assert "Rock" in page("form.group = 'broad'; return pages.library('');")


def test_plays_are_shown_only_if_they_are_known():
    unknown, known, order = page("""const before = pages.album('1'); state.albums.forEach((a, i) => { a.plays = i; a.songs.forEach(s => s.plays = i); });
      form.group = 'plays'; const html = pages.library(''); return [before, pages.album('2') + pages.album('1'), [...html.matchAll(/href="#album\\/(\\d+)"/g)].map(m => m[1])];""")
    assert "Played" not in unknown and "Never" in known and "0×" in known and "1×" in known and "<dd>1 time</dd>" in known
    assert list(dict.fromkeys(order)) == ["3", "2", "1"]
