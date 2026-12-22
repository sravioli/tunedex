'use strict';
const $ = id => document.getElementById(id);
// Names come from file tags: every value goes through here before it joins HTML.
const e = v => String(v ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const icon = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const clock = s => s ? `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, '0')}` : '';
const upper = s => s.charAt(0).toUpperCase() + s.slice(1);
const list = words => new Intl.ListFormat('en').format(words);
const day = seconds => new Date(seconds * 1000).toLocaleDateString('en-GB', {day: 'numeric', month: 'long', year: 'numeric'});
const size = n => n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.ceil(n / 1e6)} MB`;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const key = (artist, album) => `${artist}\n${album}`.toLowerCase();

let state = null, job = {waiting: [], lines: []}, downloads = {}, recent = [], disco = null, match = null;
const form = {};           // What the person typed, by input id: a redraw puts it back.
const later = new Set();   // Folders skipped until the page is reloaded.
const lost = new Set();    // Pictures that do not exist.

// ---- Parts
const button = (label, variant, data, off = false) => `<button type="button" class="btn" data-variant="${variant}" ${data} ${off ? 'disabled' : ''}>${label}</button>`;
const link = (label, href, variant = 'outline') => `<a class="btn" data-variant="${variant}" href="${e(href)}" ${href.startsWith('#') ? '' : 'target="_blank" rel="noreferrer"'}>${label}</a>`;
const art = src => `<span class="art">${icon('library')}${src && !lost.has(src) ? `<img loading="lazy" alt="" src="${e(src)}">` : ''}</span>`;
const item = (src, title, status, actions = '', tone = 'muted') => `<div class="item">${src === null ? '' : art(src)}<div class="text"><b>${e(title)}</b><span class="${tone}">${status}</span></div>${actions && `<div class="actions">${actions}</div>`}</div>`;
const section = (title, about, rows, action = '') => rows.length ? `<section class="section"><div class="title"><h2>${title}</h2><span class="muted">${about}</span>${action}</div>${rows.join('')}</section>` : '';
const stack = rows => rows.length ? `<div class="section">${rows.join('')}</div>` : '';
const tabs = (label, rows, now) => `<nav class="tabs" aria-label="${label}">${rows.map(([id, href, name, count]) => `<a href="${href}" ${id === now ? 'aria-current="page"' : ''}>${name}${count === undefined ? '' : ` <small>${count}</small>`}</a>`).join('')}</nav>`;
const head = (title, about = '', side = '', kind = '') => `<header class="head ${kind}"><div><h1>${title}</h1>${about && `<p class="muted">${about}</p>`}</div>${side}</header>`;
const finder = (id, hint) => `<div class="search">${icon('search')}<input class="input" type="search" id="${id}" placeholder="${hint}" aria-label="${hint}"></div>`;
const empty = (name, title, about, actions = '') => `<div class="empty"><header><figure>${icon(name)}</figure><h2>${title}</h2><p>${about}</p></header><div class="actions">${actions}</div></div>`;
const by = (album, artist) => artist ? `${album} by ${artist}` : album;
const cover = album => `/cover?id=${album.id}`;

// ---- What the library lacks
const hasKey = () => state.settings.values.slskd_key;
const albumOf = (artist, album) => state.albums.find(a => key(a.artist, a.album) === key(artist, album));
const bits = song => parseInt(song.quality) || 0; // "24/96"; 0 for "MP3".
const under = a => a.songs.some(song => bits(song) < 24);
const suspects = () => state.suspects.filter(s => !s.ok);
const low = () => state.albums.filter(a => under(a) && !state.noHires.includes(`${a.artist} - ${a.album}`));
// Per album: the missing track numbers, and the titles as far as "Find missing songs" found them.
function missing() {
  const rows = new Map();
  for (const a of state.albums) if (a.holes.length) rows.set(key(a.artist, a.album), {artist: a.artist, album: a.album, holes: a.holes, songs: [], search: a.search, of: a});
  for (const s of state.wanted) {
    const id = key(s.artist, s.album), of = albumOf(s.artist, s.album);
    if (!rows.has(id)) rows.set(id, {artist: s.artist, album: s.album, holes: [], songs: [], search: of?.search, of});
    rows.get(id).songs.push(s);
  }
  return [...rows.values()];
}
const lacks = row => row.songs.length || row.holes.length;
const stops = notes => notes.join(' ').match(/stops at ([\d.]+) kHz/)?.[1];
const why = s => stops(s.notes) ? `the sound stops at ${stops(s.notes)} kHz` : s.notes.join('; ');

// ---- Downloads. The page sends a title and a picture along, so that the queue can show them.
const ask = (body, label, variant = 'primary') => {
  const now = same(job.request, body) ? 'Searching…' : job.waiting.some(w => same(w, body)) ? 'Queued' : '';
  return button(now || label, variant, `data-ask="${e(JSON.stringify(body))}"`, now);
};
const failed = d => ['held', 'partial', 'failed'].includes(d?.state);
const again = d => d.songs && d.again ? ' tunedex looks for another copy within the hour.' : '';
const progress = d => ({
  active: () => `Downloading · ${d.songs ? `${d.songs - d.left} of ${plural(d.songs, 'song')}` : `${d.percent}%`}${d.checking ? ` · ${d.checking} in the virus check` : ''}`,
  checking: () => `Downloaded, in the virus check${d.songs ? ` · ${d.songs - d.checking} of ${plural(d.songs, 'song')} through` : ''}`,
  held: () => (d.songs ? `${plural(d.left, 'song')} did not come out of the virus check.` : 'Did not come out of the virus check.') + again(d),
  partial: () => `${plural(d.left, 'song')} did not arrive.${again(d)}`,
  failed: () => `The download failed.${again(d)}`,
  done: () => 'Downloaded, look in the Inbox'})[d.state]();
const copyOf = (s, label = 'Get another copy') => ask({tool: 'download', songs: [s.id], title: by(s.title, s.artist), art: `/cover?id=${s.album_id}`}, label);
const betterOf = (a, variant) => ask({tool: 'better', folder: a.folder, title: by(a.album, a.artist), art: cover(a)}, 'Get a better copy', variant);
const songsOf = row => ask({tool: 'download', songs: row.songs.map(s => s.id), title: `${plural(row.songs.length, 'song')} of ${by(row.album, row.artist)}`, art: row.of ? cover(row.of) : ''}, `Download ${plural(row.songs.length, 'song')}`);
const titles = row => row.songs.length ? row.songs.map(s => s.title + (downloads[s.id] ? ` (${progress(downloads[s.id]).toLowerCase()})` : '')).join(', ')
  : `Track ${row.holes.join(', ')}. “Find missing songs” in Settings, Tools, looks up the titles.`;
const searchFor = url => url ? link('Search on Qobuz', url) : '';

// ---- The pages
const GROUPS = {
  artist: ['Group by artist', a => a.artist || 'Unknown artist'], decade: ['Group by decade', a => a.year ? `${Math.floor(a.year / 10)}0s` : 'Unknown year'],
  genre: ['Group by genre', a => upper(a.genres[0] || 'No genre')], quality: ['Group by quality', a => a.quality], none: ['Not grouped', () => '']};
const libraryTabs = now => tabs('Which albums', [
  ['', '#library', 'All', state.albums.length], ['attention', '#library/attention', 'Needs attention', suspects().length + missing().length + low().length],
  ['24-bit', '#library/24-bit', '24-bit', state.albums.filter(a => !under(a)).length], ['vinyl', '#library/vinyl', 'Vinyl rips', state.albums.filter(a => a.vinyl).length],
  ...(state.left ? [['left', '#library/left', 'Left to rebuild', state.left.filter(a => !a.done).length]] : [])], now);

const pages = {
  library(tab = '') {
    const waiting = state.waiting.filter(w => !w.downloading).length;
    if (!state.albums.length && tab !== 'left') return head('Library') + empty('library', 'Your library is empty', `Import the albums you have downloaded and they show up here.${waiting ? ` ${waiting} ${waiting === 1 ? 'is' : 'are'} waiting in the Inbox.` : ''}`, link('Open Settings', '#settings') + link('Open Inbox', '#inbox', 'primary'));
    const top = side => head('Library', plural(state.albums.length, 'album'), side, 'library');
    if (tab === 'attention') return top('') + libraryTabs(tab) + attention();
    if (tab === 'left' && state.left) return top('') + libraryTabs(tab) + stack(state.left.filter(a => !a.done).map(a => item(null, by(a.album, a.artist), plural(a.tracks, 'song'), searchFor(a.search))));
    const words = (form.find || '').trim().toLowerCase(), group = form.group in GROUPS ? form.group : 'artist', holes = new Map(missing().map(row => [row.of, lacks(row)]));
    const shown = state.albums.filter(a => (tab !== '24-bit' || !under(a)) && (tab !== 'vinyl' || a.vinyl)
      && [`${a.artist} ${a.album}`, ...a.genres, ...a.songs.flatMap(s => [s.title, s.artist])].some(v => v.toLowerCase().includes(words)));
    const card = a => `<a class="album" href="#album/${a.id}">${art(cover(a))}<span><b>${e(a.album)}</b><span class="muted">${e([group === 'artist' ? '' : a.artist, a.year || '', (a.quality.includes(',') ? 'Mixed quality' : a.quality) + (a.vinyl ? ' vinyl rip' : '')].filter(Boolean).join(' · '))}</span>
      ${a.fakes ? `<span class="warn">${plural(a.fakes, 'suspect song')}</span>` : ''}${holes.get(a) ? `<span class="warn">${plural(holes.get(a), 'missing song')}</span>` : ''}</span></a>`;
    return top(finder('find', 'Search albums, songs or genres')) + `<div class="bar">${libraryTabs(tab)}<select class="select" id="group" aria-label="Group the albums">${Object.entries(GROUPS).map(([id, [name]]) => `<option value="${id}">${name}</option>`).join('')}</select></div>`
      + (Object.entries(Object.groupBy(shown, GROUPS[group][1])).sort(([a], [b]) => a.localeCompare(b, undefined, {numeric: true}))
        .map(([name, albums]) => `<section class="group">${name && `<div class="title"><h2>${e(name)}</h2><span class="muted">${plural(albums.length, 'album')}</span></div>`}<div class="covers">${albums.map(card).join('')}</div></section>`).join('') || '<p class="muted">No album fits.</p>');
  },

  album(id) {
    const a = state.albums.find(a => String(a.id) === id);
    if (!a) return pages.library();
    const fakes = suspects().filter(s => s.album_id === a.id), row = missing().find(row => row.of === a), x = a.edition, several = a.songs.at(-1)?.disc > 1;
    const facts = [['Format', [x.media, x.country && country(x.country), x.note].filter(Boolean).join(', ')], ['Label', x.label], ['Catalogue number', x.number], ['Genres', a.genres.length ? upper(a.genres.join(', ')) : ''], ['Added', a.added ? day(a.added) : '']].filter(([, v]) => v);
    const note = (title, about, actions) => `<div class="note">${icon('alert')}<div><b>${title}</b><span class="muted">${about}</span></div><div class="actions">${actions}</div></div>`;
    return `<a class="back" href="#library">${icon('back')}Library</a><header class="top">${art(cover(a))}<div><h1>${e(a.album)}</h1><p class="artist">${e(a.artist)}</p>
      <p class="muted">${[a.year || '', plural(a.tracks, 'song'), `${Math.round(a.songs.reduce((n, s) => n + s.seconds, 0) / 60)} min`].filter(Boolean).join(' · ')}</p>
      <div class="badges">${[...a.quality.split(', '), a.vinyl ? 'Vinyl rip' : '', x.media, upper(a.genres[0] || '')].filter(Boolean).map(v => `<span class="badge" data-variant="secondary">${e(v)}</span>`).join('')}</div>
      <div class="actions">${hasKey() ? betterOf(a, 'outline') : ''}${a.release ? link('Open in MusicBrainz', `https://musicbrainz.org/release/${encodeURIComponent(a.release)}`) : ''}${button('Remove album', 'ghost', `data-remove="${e(a.folder)}" data-tone="danger"`, job.running)}</div></div></header>`
      + fakes.map(s => note(`“${e(s.title)}” is probably not real ${e(s.quality)}`, downloads[s.id] ? e(progress(downloads[s.id])) : stops(s.notes) ? `The sound stops at ${stops(s.notes)} kHz, so it was likely made from a lower-quality file.` : `${e(upper(why(s)))}.`,
        button('It’s fine', 'ghost', `data-ok="${e(s.path)}"`) + button('See spectrum', 'outline', `data-spectrum="${e(s.path)}"`) + (hasKey() ? copyOf(s) : searchFor(s.search)))).join('')
      + (row ? note(lacks(row) === 1 ? '1 song is missing' : `${lacks(row)} songs are missing`, e(titles(row)), searchFor(row.search) + (hasKey() && row.songs.length ? songsOf(row) : '')) : '')
      + `<div class="columns"><table class="songs"><tbody>${a.songs.map(s => `<tr><td>${several ? `${s.disc}-` : ''}${s.number || ''}</td><td>${e(s.title)}${s.artist ? ` <span class="muted">${e(s.artist)}</span>` : ''}</td><td>${s.notes.length ? `<span class="badge warn" data-variant="outline" title="${e(s.notes.join('; '))}">Suspect</span>` : ''}</td><td>${e(s.quality)}</td><td>${clock(s.seconds)}</td></tr>`).join('')}</tbody></table>
      ${facts.length ? `<aside class="panel"><h2>About this edition</h2><dl>${facts.map(([name, v]) => `<div><dt>${name}</dt><dd>${e(v)}</dd></div>`).join('')}</dl></aside>` : ''}</div>`;
  },

  inbox(tab = '') {
    const rows = state.waiting.filter(w => !w.downloading && !later.has(w.folders[0])), choose = rows.filter(w => w.skipped), ready = rows.filter(w => !w.skipped), coming = onTheWay();
    const top = head('Inbox', 'New music on its way into your library', tabs('Inbox', [['', '#inbox', 'Now', rows.length + coming.length], ['replaced', '#inbox/replaced', 'Replaced files', state.replaced.length]], tab));
    if (tab === 'replaced') return top + (stack(state.replaced.map(r => {
      const paths = e(JSON.stringify(r.files.map(f => f.path)));
      return item(albumOf(r.artist, r.album) ? cover(albumOf(r.artist, r.album)) : '', by(r.album, r.artist), `${plural(r.files.length, 'old file')} · ${size(r.size)} · ${day(r.when)}`,
        button('Delete for good', 'ghost', `data-tone="danger" data-delete="${paths}" data-what="${e(`${plural(r.files.length, 'old file')} of ${r.album}`)}"`, job.running) + button('Restore', 'outline', `data-restore="${paths}"`, job.running));
    })) || empty('inbox', 'No replaced files', 'When a better copy replaces a song, or you remove an album, the old files show up here.'));
    const gone = state.sources.filter(s => !s.found).map(s => s.path);
    const problem = (gone.length ? `<p class="bad">Source folder not found: ${e(gone.join(', '))}</p>` : '') + (downloads.error ? `<p class="bad">${e(downloads.error)}</p>` : '');
    if (!rows.length && !coming.length) return top + problem + (state.sources.length ? empty('inbox', 'Everything is imported', 'New downloads and new folders in your source folders show up here.', link('Find an artist', '#discover'))
      : empty('inbox', 'No source folder', 'Set the folders where your music arrives, and they show up here.', link('Open Settings', '#settings')));
    const status = w => {
      const [artist, album] = [w.joins.split(' – ')[0], w.joins.split(' – ').slice(1).join(' – ')];
      const fake = w.joins && suspects().some(s => s.artist === artist && s.album === album && w.extra.some(t => t.toLowerCase() === s.title.toLowerCase()));
      return [fake ? `Replaces the suspect song in ${album}, if this copy is better` : w.joins ? `Adds ${list(w.extra)} to ${album}` : [w.skipped ? '' : 'New album', plural(w.tracks, 'song')].filter(Boolean).join(' · '),
        !w.joins && w.extra.length ? `includes ${list(w.extra)} from another folder` : '', w.holes.length ? `track ${w.holes.join(', ')} missing` : ''].filter(Boolean).join(' · ');
    };
    const row = (w, actions) => item(`/cover?folder=${encodeURIComponent(w.folders[0])}`, by(w.joins && w.extra.length === 1 ? w.extra[0] : w.album || w.name, w.artist), e(status(w)), actions);
    const pick = (w, variant) => link('Choose a match', `#match/${encodeURIComponent(w.folders[0])}`, variant);
    const all = ready.flatMap(w => w.folders);
    return top + problem + section('Needs your choice', 'No match was sure enough', choose.map(w => row(w, button('Skip', 'outline', `data-later="${e(w.folders[0])}"`) + pick(w, 'primary'))))
      + section('Ready to import', 'In your source folders', ready.map(w => row(w, pick(w, 'outline') + button('Import', 'primary', `data-import="${e(JSON.stringify(w.folders))}"`, job.running))),
        ready.length > 1 ? button(ready.length === 2 ? 'Import both' : `Import all ${ready.length}`, 'outline', `data-import="${e(JSON.stringify(all))}"`, job.running) : '')
      + section('On the way', 'You can close this page, downloads go on', coming);
  },

  match(folder) {
    const w = state.waiting.find(w => w.folders?.[0] === folder);
    if (!w) return pages.inbox();
    if (match?.folder !== folder) startMatch(w);
    const m = match, off = job.running;
    const where = d => d.filter(Boolean).map(v => /^X?[A-Z]{2}$/.test(v) ? country(v) : v === 'Digital Media' ? 'Digital' : v);
    const picture = x => `https://coverartarchive.org/release/${encodeURIComponent(x.release)}/front-250`;
    const take = (x, variant) => button('Import as this', variant, `data-release="${e(x.release)}"`, off);
    const open = (x, best) => {
      const songs = [...x.tracks.map(t => [t.number, t.title, [t.file === t.title ? 'Same title' : `Your file: ${t.file}`, Math.abs(t.seconds) > 5 ? `${Math.abs(t.seconds)} s ${t.seconds > 0 ? 'longer' : 'shorter'}` : ''].filter(Boolean).join(', '), Math.abs(t.seconds) > 5]),
        ...x.missing.map(t => [...t.match(/^([\d-]+)\. (.*)$/s)?.slice(1) ?? ['', t], 'You don’t have it', true])].sort((a, b) => String(a[0]).localeCompare(String(b[0]), undefined, {numeric: true}));
      const flaws = [x.missing.length ? `${plural(x.missing.length, 'song')} missing` : '', x.extra.length ? `not on it, so not imported: ${list(x.extra)}` : ''].filter(Boolean);
      return `<article class="release"><div>${art(picture(x))}<div class="text"><h2>${e(x.album)}</h2><span class="muted">${e([x.artist, x.year || '', ...where(x.details), plural(x.total, 'song')].filter(Boolean).join(' · '))}</span>
        <span class="${flaws.length ? 'warn' : ''}">${e([`${Math.round(x.score)}% match`, ...flaws].join(', '))}</span></div>
        ${best ? '' : button('Close', 'ghost', `data-compare="${e(x.release)}"`)}${/^https:\/\//.test(x.url) ? link('MusicBrainz', x.url, 'ghost') : ''}${take(x, best ? 'primary' : 'outline')}</div>
        <table class="songs names"><tbody>${songs.map(([number, title, about, bad]) => `<tr><td>${e(number)}</td><td>${e(title)}</td><td class="${bad ? 'warn' : ''}">${e(about)}</td></tr>`).join('')}</tbody></table></article>`;
    };
    const results = m.error ? `<p class="bad">${e(m.error)}</p>` : m.loading ? '<p class="muted">Searching MusicBrainz…</p>' : !m.list.length ? '<p class="muted">No release found. Change the artist or album, or paste a MusicBrainz link.</p>'
      : m.list.map((x, i) => i === 0 || m.open.has(x.release) ? open(x, i === 0) : item(picture(x), x.album, e([x.year || '', plural(x.total, 'song'), `${Math.round(x.score)}% match`].filter(Boolean).join(' · ')), button('Compare songs', 'outline', `data-compare="${e(x.release)}"`) + take(x, 'outline'))).join('');
    return `<a class="back" href="#inbox">${icon('back')}Inbox</a>${head('Which release is this?', `${e(by(w.album || w.name, w.artist))} · ${plural(w.tracks, 'song')} in the folder`)}
      <div class="columns match"><div class="section" aria-live="polite">${results}</div><form class="panel" id="research"><h2>Not in the list?</h2>
      ${field('match-artist', 'Artist')}${field('match-album', 'Album')}${field('match-release', 'or MusicBrainz link', '', 'placeholder="https://musicbrainz.org/…"')}
      <button class="btn" data-variant="outline" ${m.loading ? 'disabled' : ''}>Search again</button><hr><b>Import it as it is</b><p class="muted">Keeps the tags of the files, without MusicBrainz.</p>${button('Import as it is', 'outline', 'data-asis', off)}</form></div>`;
  },

  discover(tab = '') {
    const d = disco || {}, get = hasKey();
    let html = head('Discover', 'Find what an artist has made and get the albums you lack', `<form id="artist">${finder('artist-name', 'Search for an artist')}</form>`)
      + (recent.length ? `<div class="actions"><span class="muted">Recent</span>${recent.slice(0, 8).map(a => button(e(a.name), 'outline', `data-artist="${e(a.id)}" title="${e(a.details.join(', '))}"`)).join('')}</div>` : '');
    if (d.loading) return html + '<p class="muted">Asking MusicBrainz…</p>';
    if (d.error) return html + `<p class="bad">${e(d.error)}</p>`;
    if (d.artists && !d.groups) return html + (d.artists.length ? section('Which one?', '', d.artists.map(a => item(null, a.name, e(a.details.join(', ')), button('Show albums', 'outline', `data-artist="${e(a.id)}"`)))) : '<p class="muted">MusicBrainz knows no such artist.</p>');
    if (!d.groups) return html;
    const albums = d.groups.filter(g => g.kind === 'Albums').toReversed(), lacking = albums.filter(g => g.mark !== 'have'), chosen = lacking.filter(g => d.chosen.has(g.id));
    const marks = {have: 'In library', incomplete: 'Incomplete in library', waiting: 'In the Inbox'};
    const card = g => {
      const now = downloads[g.id] && g.mark !== 'have' && downloads[g.id].state !== 'done' ? progress(downloads[g.id]) : '', on = d.chosen.has(g.id) && g.mark !== 'have';
      return `<button type="button" class="album" data-choose="${e(g.id)}" ${get && g.mark !== 'have' ? `aria-pressed="${on}"` : 'disabled'}>${art(`https://coverartarchive.org/release-group/${encodeURIComponent(g.id)}/front-250`)}<span><b>${e(g.title)}</b><span class="muted">${e([g.date.slice(0, 4), on ? 'Selected' : now || marks[g.mark]].filter(Boolean).join(' · '))}</span></span></button>`;
    };
    return html + `<div class="head"><div><h2>${e(d.artist.name)}</h2><p class="muted">You have ${albums.length - lacking.length} of ${plural(albums.length, 'studio album')}</p></div>
      ${tabs('Which albums', [['', '#discover', 'All', albums.length], ['lacking', '#discover/lacking', 'Not in library', lacking.length]], tab)}${get ? button(chosen.length ? `Download ${plural(chosen.length, 'album')}` : 'Choose albums to download', 'primary', 'data-getmany', !chosen.length) : ''}</div>
      ${get ? '' : '<p class="muted">To download albums from here, add an slskd API key in Settings.</p>'}<div class="covers">${(tab === 'lacking' ? lacking : albums).map(card).join('')}</div>`;
  },

  settings(tab = '') {
    const top = head('Settings', '', tabs('Settings', [['', '#settings', 'General'], ['tools', '#settings/tools', 'Tools'], ['files', '#settings/files', 'Files made here']], tab));
    return top + (tab === 'tools' ? tools() : tab === 'files' ? files() : general());
  },
};

function attention() {
  const fakes = suspects(), rows = missing(), poor = low(), get = hasKey();
  if (!fakes.length && !rows.length && !poor.length) return empty('check', 'Nothing needs attention', 'No song is missing or suspect, as far as tunedex can tell.', button('Check the library again', 'outline', 'data-check', job.running));
  const mixed = a => { const kinds = a.quality.split(', '), worse = kinds.filter(q => (parseInt(q) || 0) < 24), rest = kinds.filter(q => !worse.includes(q)); return rest.length ? `Some songs are ${list(worse)}, the others ${list(rest)}` : a.quality; };
  const wanted = rows.flatMap(row => row.songs);
  return section('Suspect songs', 'The sound does not match the quality of the file', fakes.map(s => item(`/cover?id=${s.album_id}`, s.title, e(downloads[s.id] ? progress(downloads[s.id]) : `${by(s.album, s.artist)} · ${s.quality}, but ${why(s)}`),
      button('See spectrum', 'outline', `data-spectrum="${e(s.path)}"`) + (get ? copyOf(s) : searchFor(s.search)))), get && fakes.length > 1 ? ask({tool: 'download', suspects: true, title: 'Copies of all suspect songs', art: ''}, 'Get copies of all', 'outline') : '')
    + section('Missing songs', 'On the release, but not in your library', rows.map(row => item(row.of ? cover(row.of) : '', by(row.album, row.artist), e(titles(row)), searchFor(row.search) + (get && row.songs.length ? songsOf(row) : ''))),
      get && wanted.length > 1 ? ask({tool: 'download', songs: [], title: 'All missing songs', art: ''}, 'Download all', 'outline') : '')
    + section('Under 24-bit', 'A better version may exist', poor.map(a => item(cover(a), by(a.album, a.artist), e(mixed(a)), button('No better version exists', 'outline', `data-nohires="${e(`${a.artist} - ${a.album}`)}"`) + (get ? betterOf(a) : searchFor(a.search)))));
}

// The searches that run and wait, then the downloads, then the folders that still grow.
function onTheWay() {
  const asked = (request, status, actions) => item(request.art || '', request.title || 'Download', status, actions);
  const send = request => `data-stop="${e(JSON.stringify(request))}"`;
  const group = id => /^[0-9a-f-]{36}$/.test(id) ? `https://coverartarchive.org/release-group/${id}/front-250` : '';
  const song = id => { const s = state.suspects.find(s => s.id === id) || state.wanted.find(s => s.id === id), a = s && albumOf(s.artist, s.album); return a ? cover(a) : ''; };
  const searches = [...(job.request ? [asked(job.request, `Searching Soulseek${job.request.tool === 'better' ? ' for a better copy' : ''}`, button('Stop', 'outline', send(job.request), job.stopping))] : []),
    ...job.waiting.map(request => asked(request, 'In the queue', button('Remove from queue', 'outline', send(request))))];
  return [...(downloads.error ? [] : Object.entries(downloads)).filter(([, d]) => d.state !== 'done').map(([id, d]) => item(d.songs ? group(id) : song(id), d.title, e(progress(d)),
      d.state === 'active' ? `<div class="progress" role="progressbar" aria-label="${e(d.title)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${d.percent}"><span style="width:${d.percent}%"></span></div>`
        : failed(d) ? ask({...(d.songs ? {tool: 'repair', albums: [id]} : {tool: 'download', songs: [id]}), title: d.title, art: d.songs ? group(id) : song(id)}, 'Try another copy', 'outline') : '', failed(d) ? 'warn' : 'muted')), ...searches,
    ...state.waiting.filter(w => w.downloading).map(w => item('', w.name, 'Still downloading'))];
}

function country(code) {
  if (code === 'XW') return 'Worldwide';
  if (code === 'XE') return 'Europe';
  try { return new Intl.DisplayNames('en', {type: 'region'}).of(code); } catch { return code; }
}

// ---- Settings
const field = (id, label, hint = '', more = '') => `<div class="field"><label for="${id}">${label}</label><input type="text" id="${id}" ${more}>${hint && `<p class="muted">${hint}</p>`}</div>`;
const choice = (id, label, options, hint) => `<div class="field"><label for="${id}">${label}</label><select id="${id}">${options.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select><p class="muted">${hint}</p></div>`;
function general() {
  const {genius_token: token, slskd_key: slskd} = state.settings.values;
  const part = (title, about, fields) => `<section class="about"><div><h2>${title}</h2><p class="muted">${about}</p></div><div class="panel">${fields}</div></section>`;
  const secret = (id, label, saved, yes, no) => field(id, label, saved ? yes : no, `autocomplete="off" ${saved ? 'placeholder="••••••••••••"' : ''}`).replace('type="text"', 'type="password"');
  return `<form id="settings" style="display:contents">
    ${part('Folders', 'Where your music is and where new music arrives.', field('set-library', 'Library folder', 'tunedex ties its records to this path, so do not rename the folder later.', 'required')
      + '<div class="field"><label for="set-source">Source folders</label><textarea class="textarea" id="set-source" rows="1"></textarea><p class="muted">Where the album folders to import are. One folder per line.</p></div>'
      + field('set-old', 'Old library', 'The library that this one replaces. Sets up the “Left to rebuild” filter in Library.', 'placeholder="Not set"')
      + '<label class="toggle"><span><b>Import new folders by themselves</b><span class="muted">Every 5 minutes, sure matches only. Folders wait until nothing new arrived for half an hour.</span></span><input class="input" type="checkbox" role="switch" id="set-auto"></label>')}
    ${part('What to keep', 'Used when a song or album exists in several versions.', choice('set-keep', 'Version of a song', [['', 'No preference'], ['explicit', 'Explicit (album version)'], ['clean', 'Clean'], ['radio', 'Radio edit']], 'For missing songs and duplicate albums.')
      + choice('set-prefer', 'Edition of an album', [['', 'Default (the larger edition)'], ['deluxe', 'The larger edition'], ['standard', 'The standard edition']], 'For duplicate albums.'))}
    ${part('Connections', 'Optional services. Saved keys are never shown.', secret('set-slskd_key', 'slskd API key', slskd, 'A key is saved. Type a new one to replace it.', 'Downloads from Soulseek. The README tells how to make one.')
      + field('set-slskd_url', 'slskd address', 'Leave it as it is if slskd runs on this computer.', 'placeholder="http://127.0.0.1:5030"')
      + secret('set-genius_token', 'Genius token', token, 'A token is saved. Genius is the last source of lyrics.', 'Adds Genius as the last source of lyrics.')
      + (slskd || token ? `<div class="actions">${slskd ? button('Delete the key', 'ghost', 'data-tone="danger" data-forget="slskd_key"', job.running) : ''}${token ? button('Delete the token', 'ghost', 'data-tone="danger" data-forget="genius_token"', job.running) : ''}</div>` : ''))}
    <div class="end"><button class="btn" ${job.running ? 'disabled' : ''}>Save</button></div></form>`;
}
function tools() {
  const tool = (id, title, about, options, label, more = '') => `<form class="tool" data-tool="${id}"><div><h2>${title}</h2><p class="muted">${about}</p>${options.length ? `<div class="options">${options.map(([name, text]) => `<label><input class="input" type="checkbox" id="${id}-${name}"> ${text}</label>`).join('')}</div>` : ''}${more}</div>
    <button class="btn" data-variant="outline" ${job.running ? 'disabled' : ''}>${label}</button></form>`;
  return `<div class="section">${tool('check', 'Check the library', 'Tests every file and its tags, volume, cover, lyrics and audio quality. Changes nothing.', [['fast', 'Skip the audio test (faster)']], 'Check')
    + tool('missing', 'Find missing songs', 'Lists the songs that your albums lack. Changes nothing in the library.', [['live', 'Also live songs'], ['no-fingerprint', 'Match by title and length only (faster)'], ['m3u', 'Make a playlist file']], 'Find')
    + tool('dedupe', 'Find duplicate albums', 'Lists the albums whose songs are all in a larger album. Changes nothing.', [['no-fingerprint', 'Do not compare the sound'], ['force', 'Also incomplete albums']], 'Find')
    + tool('lyrics', 'Get lyrics', 'Looks for word-synced lyrics for every song.', [['force', 'Also songs that have them']], 'Get lyrics')
    + tool('playlist', 'Playlist from Spotify', 'Export the playlist at <a target="_blank" rel="noreferrer" href="https://exportify.net">exportify.net</a>, then choose the CSV file here.', [['yes', 'Update it if it exists']], 'Choose file', '<input type="file" id="csv" accept=".csv" hidden>')
    + tool('diff', 'Compare with another folder', 'Shows what differs between this library and another one. Changes nothing.', [], 'Compare', field('diff-other', 'Other folder', '', 'placeholder="/home/…" required'))
    + tool('backup', 'Back up', 'Saves the library database, the import history and your marks. Your music and settings are not in it.', [], 'Back up')}</div>`;
}
const files = () => stack(state.files.map(f => item(null, f, f.endsWith('.zip') ? 'Backup' : /\.m3u8?$/.test(f) ? 'Playlist' : 'List of songs',
    (f.endsWith('.zip') ? button('Restore', 'outline', `data-unzip="${e(f)}"`, job.running) : '') + `<a class="btn" data-variant="outline" download="${e(f)}" href="/file?name=${encodeURIComponent(f)}">Download</a>`)))
  || empty('settings', 'No files yet', 'Backups, playlists and lists of missing songs show up here.', link('Open Tools', '#settings/tools'));

// ---- Drawing
const route = () => { const [page, ...rest] = (location.hash.slice(1) || 'library').split('/'); return [Object.hasOwn(pages, page) ? page : 'library', rest.length ? decodeURIComponent(rest.join('/')) : undefined]; };
let shown = '', place = '';
function draw() {
  if (!state) return;
  const [page, rest] = route(), here = {album: 'library', match: 'inbox'}[page] || page, moved = place !== location.hash;
  const inbox = state.waiting.filter(w => !w.downloading && !later.has(w.folders[0])).length + onTheWay().length;
  const nav = [['library', 'Library', state.albums.length], ['inbox', 'Inbox', inbox || ''], ['discover', 'Discover', ''], ['settings', 'Settings', '']]
    .map(([id, name, count]) => `<a href="#${id}" ${id === here ? 'aria-current="page"' : ''}>${icon(id)}<span>${name}</span><small>${count}</small></a>`).join('');
  if ($('nav').dataset.now !== nav) keepFocus(() => { $('nav').innerHTML = $('nav').dataset.now = nav; });
  // An open list of choices would close: the next redraw does it.
  if (!moved && document.activeElement?.tagName === 'SELECT' && $('view').contains(document.activeElement)) return;
  if (page === 'settings') { form['set-auto'] ??= state.settings.auto; for (const [k, v] of Object.entries(state.settings.values)) if (!['genius_token', 'slskd_key'].includes(k)) form[`set-${k}`] ??= v; }
  form.group ??= 'artist';
  const html = pages[page](rest);
  if (html !== shown || moved) keepFocus(() => {
    $('view').innerHTML = shown = html;
    for (const [id, value] of Object.entries(form)) { const input = $(id); if (input?.type === 'checkbox') input.checked = value; else if (input) input.value = value; }
  });
  if (moved) {
    const first = !place;
    place = location.hash;
    document.title = `${$('view').querySelector('h1')?.textContent || 'tunedex'} · tunedex`;
    if (!first) { scrollTo(0, 0); $('view').focus({preventScroll: true}); }
  }
}
// A redraw makes new elements: give the focus back to the one that stands for the old one.
function keepFocus(change) {
  const old = document.activeElement, mark = el => el.id || JSON.stringify([{...el.dataset, now: ''}, el.getAttribute('href')]), before = old && mark(old), at = old?.selectionStart;
  change();
  if (!old || old === document.body || old.isConnected) return;
  const now = [...document.querySelectorAll(old.tagName)].find(el => mark(el) === before);
  now?.focus({preventScroll: true});
  if (at != null && now?.setSelectionRange) try { now.setSelectionRange(at, at); } catch {} // Not every input has a caret.
}
const DOING = {Import: 'Importing', check: 'Checking the library', missing: 'Finding missing songs', dedupe: 'Finding duplicate albums', lyrics: 'Getting lyrics', playlist: 'Making a playlist',
  diff: 'Comparing', backup: 'Backup', remove: 'Removing an album', restore: 'Restoring old files', delete: 'Deleting old files', rematch: 'Changing the match'};
let shownLog = null;
function drawJob(now) {
  job = now;
  const what = DOING[job.title] || (job.request || /download|better|repair/i.test(job.title) ? 'Searching Soulseek' : job.title), queue = job.waiting.length;
  const html = !job.title ? '' : `<div role="status"><p class="what">${e(what)}</p> ${job.request?.title ? `<p class="who">${e(job.request.title)}</p>` : ''}
    <p class="muted queue">${job.running && job.stopping ? 'Stopping' : queue ? `${queue} more in the queue` : job.running ? '' : job.failed ? 'Finished with problems' : 'Finished'}</p></div>
    <div>${job.running ? button(queue ? 'Stop all' : 'Stop', 'outline', 'data-stop', job.stopping) : ''}${button('Show log', 'ghost', 'data-log')}</div>`;
  const box = $('activity');
  box.hidden = !html; box.toggleAttribute('data-running', job.running);
  if (box.dataset.now !== html) keepFocus(() => { box.innerHTML = box.dataset.now = html; });
  const stop = $('log').querySelector('[data-stop]');
  stop.hidden = !job.running; stop.disabled = job.stopping; stop.textContent = queue ? 'Stop all' : 'Stop';
  const log = job.lines.join('\n'), lines = $('lines');
  if (shownLog === log) return;
  const end = lines.scrollHeight - lines.scrollTop - lines.clientHeight < 40;
  lines.replaceChildren(...colored(shownLog = log));
  if (end) lines.scrollTop = lines.scrollHeight;
}
// Terminal colors as spans: the codes of "\x1b[1;32m" become the classes a1 and a32. A reset has no style.
const colored = text => text.split(/\x1b\[([\d;]*)m/).reduce((spans, part, i, parts) => {
  if (i % 2 || !part) return spans;
  const span = document.createElement('span');
  span.className = (parts[i - 1] ?? '').split(';').map(code => `a${+code}`).join(' ');
  span.textContent = part;
  return [...spans, span];
}, []);
function openLog() { if (!$('log').open) $('log').showModal(); $('lines').scrollTop = $('lines').scrollHeight; }
function openSpectrum(path) {
  const s = state.suspects.find(s => s.path === path);
  if (!s) return;
  const rate = parseFloat(s.quality.split('/')[1]) || 44.1, cut = stops(s.notes), box = $('spectrum');
  const about = !cut ? `${upper(s.notes.join('; '))}.` : `${cut < rate / 4 * 1.05 ? 'The top half is empty: the' : 'The'} sound stops at ${cut} kHz, but a ${rate} kHz file has room up to ${rate / 2} kHz. It was probably ${/lossy/.test(s.notes.join()) ? 'made from a lossy file' : 'converted from a smaller file'}, so it takes more space without sounding better.`;
  box.innerHTML = `<header><h2 id="spectrum-title">Spectrum of “${e(s.title)}”</h2><p class="muted">One minute of the song. Height is pitch, brightness is loudness.</p></header>
    <div class="plot"><div><span>${rate / 2} kHz</span><span>${rate / 4} kHz</span><span>0</span></div><img alt="The spectrum could not be drawn" src="/spectrum?path=${encodeURIComponent(path)}"></div><p>${e(about)}</p>
    <footer>${button('Close', 'ghost', 'data-close')}${button('It’s fine', 'outline', `data-ok="${e(path)}"`)}${hasKey() ? copyOf(s) : searchFor(s.search)}</footer>`;
  box.showModal();
}

// ---- Talking to the server
let hush;
function say(message) { const box = $('notice'); box.hidden = false; box.textContent = message; clearTimeout(hush); hush = setTimeout(() => { box.hidden = true; }, 8000); }
async function call(path, body) {
  const response = await fetch(path, body && {method: 'POST', headers: {'X-Tunedex': '1', 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const answer = await response.json();
  if (!response.ok) throw Error(answer.error);
  return answer;
}
let polling = false;
async function load() {
  try {
    state = await call('/api/state');
    drawJob(state.job); draw(); loadDownloads();
    if (job.running && !polling) { polling = true; setTimeout(poll, 1000); }
  } catch (error) { say(`Cannot read the library: ${error.message}`); }
}
async function poll() {
  try {
    const before = [job.request, job.waiting, job.stopping];
    drawJob(await call('/api/job'));
    if (!job.running) { polling = false; await load(); return refreshMarks(); }
    setTimeout(poll, 1000);
    if (!same([job.request, job.waiting, job.stopping], before)) load(); // The next one of the queue started: show what the last one did.
  } catch (error) { say(`tunedex does not answer: ${error.message}`); setTimeout(poll, 5000); }
}
async function loadDownloads() {
  if (!state?.settings.values.slskd_key || document.hidden || route()[0] === 'settings') return;
  let now;
  try { now = await call('/api/downloads'); } catch (error) { now = {error: error.message}; }
  if (same(now, downloads)) return;
  const arrivals = all => Object.values(all).map(d => [d.state, d.checking]), changed = !same(arrivals(now), arrivals(downloads));
  downloads = now;
  draw();
  if (changed && !job.running) load();
}
async function act(path, body) {
  try { await call(path, body); await load(); return true; } catch (error) { say(error.message); return false; }
}
const run = body => act('/api/run', body);
async function startMatch(w) {
  Object.assign(form, {'match-artist': w.artist, 'match-album': w.album, 'match-release': ''});
  await loadMatches(w.folders);
}
async function loadMatches(folders) {
  const mine = match = {folder: folders[0], folders, loading: true, error: '', list: [], open: new Set()};
  const wanted = {folders, artist: form['match-artist'], album: form['match-album'], release: form['match-release']};
  await null; // Called while drawing: that comes first.
  draw();
  try { mine.list = await call('/api/matches', wanted); } catch (error) { mine.error = error.message; }
  mine.loading = false;
  if (match === mine) draw();
}
async function startImport(folders, more = {}) {
  if (await act('/api/import', {folders, ...more}) && route()[0] === 'match') location.hash = '#inbox';
}
async function loadRecent() { try { recent = await call('/api/recent'); draw(); } catch {} } // Only a shortcut.
async function loadDiscography(artist) {
  const mine = disco = {loading: true, chosen: new Set()};
  if (location.hash !== '#discover') location.hash = '#discover';
  draw();
  try {
    if (!artist) { mine.artists = await call('/api/artists', {name: form['artist-name'] || ''}); const exact = mine.artists.filter(a => a.exact); if (exact.length === 1) artist = exact[0]; }
    if (artist) Object.assign(mine, {artist, groups: (await call('/api/discography', {artist, fresh: false})).groups});
  } catch (error) { mine.error = error.message; }
  mine.loading = false;
  if (disco === mine) { draw(); loadRecent(); }
}
// After a task: which albums the library has now.
async function refreshMarks() {
  const mine = disco;
  if (!mine?.groups) return;
  try { mine.groups = (await call('/api/discography', {artist: mine.artist, fresh: false})).groups; draw(); } catch (error) { say(error.message); }
}
async function getAlbums() {
  const albums = disco.groups.filter(g => disco.chosen.has(g.id) && g.mark !== 'have'), artist = disco.artist;
  disco.chosen.clear();
  // One request each: each one can then be stopped, or taken out of the queue.
  for (const g of albums) try {
    await call('/api/run', {tool: 'discography', artist: artist.id, albums: [g.id], title: by(g.title, artist.name), art: `https://coverartarchive.org/release-group/${g.id}/front-250`});
  } catch (error) { say(error.message); break; }
  load();
}

const options = prefix => Object.fromEntries(Object.entries(form).filter(([k]) => k.startsWith(prefix + '-')).map(([k, v]) => [k.slice(prefix.length + 1), v]));
async function saveSettings(values) {
  try {
    await call('/api/settings', values);
    Object.keys(form).filter(k => k.startsWith('set-')).forEach(k => delete form[k]);
    shown = ''; // The fields go back to what is saved.
    await load(); say('Settings saved');
  } catch (error) { say(error.message); }
}

// ---- Events
document.addEventListener('click', async event => {
  if (event.target.tagName === 'DIALOG') return event.target.close(); // Outside the box: on the backdrop.
  const b = event.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if ('close' in d) b.closest('dialog').close();
  else if ('log' in d) openLog();
  else if ('stop' in d) { b.disabled = true; act('/api/stop', d.stop ? {request: JSON.parse(d.stop)} : {}); }
  else if (d.ask) { $('spectrum').close(); run(JSON.parse(d.ask)); }
  else if (d.spectrum) openSpectrum(d.spectrum);
  else if (d.ok) { if (confirm('Treat this song as genuine? The page cannot undo this yet.')) { $('spectrum').close(); act('/api/ok', {path: d.ok, ok: true}); } }
  else if (d.nohires) { if (confirm('Stop listing this album under 24-bit? The page cannot undo this yet.')) act('/api/no-hires', {name: d.nohires, recorded: true}); }
  else if (d.remove) { if (confirm('Remove this album from the library? Its files go to Inbox, Replaced files.') && await run({tool: 'remove', folder: d.remove})) location.hash = '#library'; }
  else if (d.import) startImport(JSON.parse(d.import));
  else if (d.later) { later.add(d.later); draw(); }
  else if (d.compare) { if (!match.open.delete(d.compare)) match.open.add(d.compare); draw(); }
  else if (d.release) startImport(match.folders, {release: d.release});
  else if ('asis' in d) startImport(match.folders, {'as-is': true});
  else if (d.restore) run({tool: 'replaced', action: 'restore', paths: JSON.parse(d.restore)});
  else if (d.delete) { if (confirm(`Delete ${d.what} for good? This cannot be undone.`)) run({tool: 'replaced', action: 'delete', paths: JSON.parse(d.delete)}); }
  else if (d.unzip) { if (confirm(`Put the data of ${d.unzip} back? The present data is saved first. Your music files do not change.`)) run({tool: 'backup', restore: d.unzip}); }
  else if (d.artist) loadDiscography([...(disco?.artists || []), ...recent].find(a => a.id === d.artist));
  else if (d.choose) { if (!disco.chosen.delete(d.choose)) disco.chosen.add(d.choose); draw(); }
  else if ('getmany' in d) getAlbums();
  else if ('check' in d) { if (await run({tool: 'check'})) openLog(); }
  else if (d.forget) { if (confirm(d.forget === 'slskd_key' ? 'Delete the saved slskd key?' : 'Delete the saved Genius token?')) saveSettings({[d.forget]: ''}); }
});
document.addEventListener('submit', async event => {
  event.preventDefault();
  const f = event.target;
  if (f.id === 'artist') { if ((form['artist-name'] || '').trim()) loadDiscography(); }
  else if (f.id === 'research') loadMatches(match.folders);
  else if (f.id === 'settings') {
    const values = options('set');
    for (const name of ['genius_token', 'slskd_key']) if (!values[name]) delete values[name]; // Empty: keep the saved one.
    saveSettings(values);
  }
  else if (f.dataset.tool === 'playlist') $('csv').click();
  else if (f.dataset.tool) { const tool = f.dataset.tool; if (await run({tool, ...options(tool), ...(tool === 'dedupe' ? {'dry-run': true} : {})})) openLog(); }
});
document.addEventListener('change', async event => {
  const file = event.target.id === 'csv' && event.target.files[0];
  if (file && await run({tool: 'playlist', ...options('playlist'), filename: file.name, content: await file.text()})) openLog();
});
document.addEventListener('input', event => {
  const input = event.target;
  if (!input.id || input.type === 'file') return;
  form[input.id] = input.type === 'checkbox' ? input.checked : input.value;
  if (input.id === 'group') { input.blur(); draw(); $('group').focus(); }
  else if (input.id === 'find') draw();
});
document.addEventListener('error', event => { if (event.target.tagName === 'IMG' && event.target.closest('.art')) { lost.add(event.target.getAttribute('src')); event.target.remove(); } }, true);
addEventListener('hashchange', () => { draw(); loadDownloads(); });
addEventListener('focus', () => { if (state && !job.running) load(); });
setInterval(loadDownloads, 5000);
load();
loadRecent();
