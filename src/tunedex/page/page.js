'use strict';
// The rules for icons, buttons, motion and speed: UI-GUIDELINES.md.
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

let state = null, job = {waiting: [], lines: []}, downloads = {}, asked = false, recent = [], disco = null, music = null, asking = '', player = null, match = null, group = null;
const form = {};           // What the person typed, by input id: a redraw puts it back.
const edited = new Set();  // The settings that the person changed and has not saved.
const lost = new Set();    // Pictures that do not exist.
const unfolded = new Set(); // What the person opened: "More options" of a tool, the songs of an album.
const ticks = new Map();   // Duplicate albums ticked or unticked by hand, by folder.
let away = false;          // tunedex does not answer.
let starting = false;      // A task was asked for, and tunedex has not answered yet.
let sending = [];          // The same for downloads.
// The repair that tunedex starts by itself gives way to what the person asks for.
const busy = () => job.running && job.title !== 'Repair' || starting;
// Two requests for the same thing: their title and picture do not count.
const core = ({title, art, error, ...body}) => body;
const like = (a, b) => !!a && !!b && same(core(a), core(b));
// The downloads that wait, with those just asked for: the page shows them at once.
const queued = () => [...job.waiting, ...sending.filter(s => !like(s, job.request) && !job.waiting.some(w => like(w, s)))];
// What a download gets, by the IDs that tunedex answers with in `job.asked`. "Download all" names no song.
const wants = r => r.albums || (r.songs?.length ? r.songs : [r.folder || (r.suspects ? 'suspects' : 'missing')]);
const requested = id => ({searching: 'Searching…', queued: 'Queued'})[job.asked?.[id]] || (sending.some(r => !isImport(r) && wants(r).includes(id)) ? 'Queued' : '');
const stuck = () => job.stuck || []; // Requests of an earlier start that cannot start now, with the reason.
const waitNote = () => busy() ? '<p class="muted">Some buttons are grey: tunedex does one task at a time. Imports and downloads can still join the queue.</p>' : '';
const columns = (...names) => `<thead><tr>${names.map(name => `<th scope="col"><span class="sr-only">${name}</span></th>`).join('')}</tr></thead>`;

// ---- Parts
// The icon of an action, by how its label begins: the same one on every page. The first that fits counts. Labels that are not here have none.
const ACTIONS = [[/^(Play|Listen)\b/, 'play'], [/^Stop looking/, 'hide'], [/^Stop\b/, 'stop'], [/^Compare$/, 'compare'], [/^Download\b/, 'download'], [/^Get a better copy/, 'better'], [/^(Get another copy|Get copies|Try another copy)/, 'another'],
  [/^Try (again|both|all)/, 'retry'], [/^Buy\b/, 'buy'], [/^Import options/, 'options'], [/^Import\b/, 'import'], [/^Restore\b/, 'restore'], [/^See spectrum/, 'spectrum'], [/^(Open in )?MusicBrainz|^Search on/, 'external'], [/^Show log/, 'log'],
  [/^(Look for new folders|Look now|Ask again|Check again|Search again)/, 'refresh'], [/^(Looking|Asking|Searching)\b/, 'running'], [/^Queued/, 'queued'], [/^Choose a match/, 'choose'], [/^Copy\b/, 'copy'], [/^Delete\b/, 'trash'], [/^Remove\b/, 'remove'],
  [/^Show again/, 'show'], [/^Hide$/, 'hide'], [/^Save for later/, 'later'], [/^Undo/, 'undo'], [/^Find missing songs/, 'gaps'], [/in Discover$/, 'discover'], [/^Wrong match/, 'disc'], [/^Get tags/, 'tags']];
const labelled = label => { const found = ACTIONS.find(([words]) => words.test(label)); return (found ? icon(found[1]) : '') + label; };
const button = (label, variant, data, off = false) => `<button type="button" class="btn" data-variant="${variant}" ${data} ${off ? 'disabled' : ''}>${labelled(label)}</button>`;
const link = (label, href, variant = 'outline') => `<a class="btn" data-variant="${variant}" href="${e(href)}" ${href.startsWith('#') ? '' : 'target="_blank" rel="noreferrer"'}>${labelled(label)}</a>`;
// `src` may name an icon ("#person") for what has no picture.
const art = src => `<span class="art">${icon(src?.startsWith('#') ? src.slice(1) : 'library')}${src && !src.startsWith('#') && !lost.has(src) ? `<img loading="lazy" alt="" src="${e(src)}">` : ''}</span>`;
// The buttons of a row say which row it is: a screen reader may read them without the rest. `title` is HTML.
const named = (title, actions) => actions.replace(/(<(button|a|summary)\b[^>]*>)(.*?)<\/\2>/gs, (_, open, tag, label) => `${open}${label}${label === title ? '' : `<span class="sr-only">: ${title}</span>`}</${tag}>`);
const songName = s => `${s.title}, ${s.album}`; // The same song may be on two albums.
const item = (src, title, status, actions = '', tone = 'muted', name = title, href = '') => `<div class="item">${src === null ? '' : href ? `<a href="${href}" tabindex="-1" aria-hidden="true">${art(src)}</a>` : art(src)}<div class="text"><b>${href ? `<a href="${href}">${e(title)}</a>` : e(title)}</b><span class="${tone}">${status}</span></div>${actions && `<div class="actions">${named(e(name), actions)}</div>`}</div>`;
const section = (title, about, rows, action = '') => rows.length ? `<section class="section"><div class="title"><h2>${title}</h2><span class="muted">${about}</span>${action}</div>${rows.join('')}</section>` : '';
const tabs = (label, rows, now) => `<nav class="tabs" aria-label="${label}">${rows.map(([id, href, name, count]) => `<a href="${href}" ${id === now ? 'aria-current="page"' : ''}>${name}${count === undefined ? '' : ` <small>${count}</small>`}</a>`).join('')}</nav>`;
const head = (title, about = '', side = '', kind = '') => `<header class="head ${kind}"><div><h1>${title}</h1>${about && `<p class="muted">${about}</p>`}</div>${side}</header>`;
const finder = (id, hint) => `<div class="search">${icon('search')}<input class="input" type="search" id="${id}" placeholder="${hint}" aria-label="${hint}"></div>`;
const empty = (name, title, about, actions = '') => `<div class="empty"><header><figure>${icon(name)}</figure><h2>${title}</h2><p>${about}</p></header><div class="actions">${actions}</div></div>`;
const note = (title, about, actions) => `<div class="note">${icon('alert')}<div><b>${title}</b><span class="muted">${about}</span></div><div class="actions">${named(title, actions)}</div></div>`;
const menu = (label, rows, side = '') => `<details class="menu ${side}"><summary class="btn" data-variant="outline">${label === dots ? label : labelled(label) + icon('open')}</summary><div>${rows.join('')}</div></details>`;
const dots = `${icon('more')}<span class="sr-only">More</span>`;
const nothing = (words, clear) => empty('search', `Nothing fits “${e(words)}”`, 'Check the spelling, or look for the artist in Discover.', button('Clear the search', 'outline', `data-clear="${clear}"`) + button('Look in Discover', 'outline', `data-find="${e(words)}"`));
const LOADING = `<div class="covers" role="status" aria-label="Loading">${'<div class="album"><span class="ghosted"></span><span class="line"></span></div>'.repeat(8)}</div>`;
// While something is looked for: what it is, and rows in the shape of what comes.
const waiting = words => `<p class="muted" role="status">${words}</p><div class="section" aria-hidden="true">${'<div class="item"><span class="art"></span><div class="text"><span class="line"></span><span class="line"></span></div></div>'.repeat(3)}</div>`;
const by = (album, artist) => artist ? `${album} by ${artist}` : album;
const cover = album => `/cover?id=${album.id}`;

// ---- What the library lacks
const hasKey = () => state.settings.values.slskd_key;
const albumOf = (artist, album) => state.albums.find(a => key(a.artist, a.album) === key(artist, album));
const bits = song => parseInt(song.quality) || 0; // "24/96"; 0 for "MP3".
const nameOf = a => `${a.artist} - ${a.album}`; // As in no-hires.txt.
const under = a => a.songs.some(song => bits(song) < 24);
const suspects = () => state.suspects.filter(s => !s.ok);
const low = () => state.albums.filter(a => under(a) && !state.noHires.includes(nameOf(a)));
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
  const found = wants(body).map(requested), now = found.every(Boolean) ? found[0] : '';
  return button(now || label, variant, `data-ask="${e(JSON.stringify(body))}"`, now);
};
const failed = d => ['held', 'partial', 'failed'].includes(d?.state);
const again = d => d.songs ? ` tunedex looks for another copy within ${d.again ? 'the hour' : 'a day'}.` : '';
const progress = d => ({
  active: () => `Downloading · ${d.songs ? `${d.songs - d.left} of ${plural(d.songs, 'song')}` : `${d.percent}%`}${d.checking ? ` · ${d.checking} in the virus check` : ''}`,
  checking: () => `Downloaded, in the virus check${d.songs ? ` · ${d.songs - d.checking} of ${plural(d.songs, 'song')} through` : ''}`,
  held: () => (d.songs ? `${plural(d.left, 'song')} did not come out of the virus check.` : 'Did not come out of the virus check.') + again(d),
  partial: () => `${plural(d.left, 'song')} did not arrive.${again(d)}`,
  failed: () => `The download failed.${again(d)}`,
  done: () => 'Downloaded, look in the Inbox'})[d.state]();
const copyOf = (s, variant) => ask({tool: 'download', songs: [s.id], title: by(s.title, s.artist), art: `/cover?id=${s.album_id}`}, 'Get another copy', variant);
const betterOf = (a, variant) => ask({tool: 'better', folder: a.folder, title: by(a.album, a.artist), art: cover(a)}, 'Get a better copy', variant);
const songsOf = (row, variant) => ask({tool: 'download', songs: row.songs.map(s => s.id), title: `${plural(row.songs.length, 'song')} of ${by(row.album, row.artist)}`, art: row.of ? cover(row.of) : ''}, `Download ${plural(row.songs.length, 'song')}`, variant);
const titles = row => row.songs.length ? row.songs.map(s => s.title + (downloads[s.id] ? ` (${progress(downloads[s.id]).toLowerCase()})` : '')).join(', ')
  : `Track ${row.holes.join(', ')}. A search finds the titles. It leaves out live songs, and those you have on another album.`;
const findMissing = () => button('Find missing songs', 'outline', 'data-findmissing', busy());
const noKey = () => hasKey() ? '' : note('Downloads are off', 'Add an slskd API key to get songs from Soulseek. Everything else works without it.', link('Open Settings', '#settings'));
const songBy = id => state.suspects.find(s => s.id === id) || state.wanted.find(s => s.id === id);
// The automatic import: when it takes a folder, as the lists say it.
const hour = seconds => new Date(seconds * 1000).toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'});
const moment = seconds => { const days = Math.round((new Date(seconds * 1000).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 864e5); return `${{'-1': 'Yesterday', 0: 'Today', 1: 'Tomorrow'}[days] || day(seconds)}, ${hour(seconds)}`; };
const within = seconds => moment(seconds).replace(/^[A-Z]/, c => c.toLowerCase()).replace(',', ' at'); // Inside a sentence. A month keeps its capital.
function turn(w) {
  if (!w.auto) return '';
  const minutes = Math.ceil((w.auto.at - Date.now() / 1000) / 60), soon = minutes <= 0 ? 'at the next look' : w.auto.tried ? within(w.auto.at) : `in about ${plural(minutes, 'minute')}, if nothing new arrives`;
  return w.auto.tried ? `tried by itself, again ${soon}` : `${w.skipped ? 'tries again by itself ' : ''}${soon}`;
}
const front = id => `https://coverartarchive.org/release-group/${encodeURIComponent(id)}/front-250`;
// A download as the lists show it: an album has the ID of its release group.
function shownDownload(id, d) {
  const s = d.songs ? null : songBy(id), a = s && albumOf(s.artist, s.album), artist = d.songs ? d.artist : s?.artist || id.split(' / ')[0]; // A song of a playlist is in no list.
  return {title: by(d.title, artist), words: [artist, d.title].filter(Boolean).join(' '), art: d.songs ? /^[0-9a-f-]{36}$/.test(id) ? front(id) : '' : a ? cover(a) : ''};
}
const broken = () => downloads.error ? [] : Object.entries(downloads).filter(([, d]) => failed(d));
const retryOf = ([id, d]) => { const {title, art} = shownDownload(id, d); return {...(d.songs ? {tool: 'repair', albums: [id]} : {tool: 'download', songs: [id]}), title, art}; };
// The folders to import. tunedex says which ones are ready; those just asked for are not.
const arrived = () => state.waiting.filter(w => w.ready && !sending.some(r => r.folders?.some(folder => w.folders.includes(folder))));
const ready = () => arrived().filter(w => !w.skipped);
// The import that runs: a bar for each album. The steps take turns, so the bar counts steps, not seconds.
const isImport = request => request?.tool === 'import';
const importsWaiting = () => queued().filter(isImport);
const importing = () => job.running && job.albums || []; // An older tunedex does not send them.
const STEPS = {'': 'Waiting for its turn', lookup: 'Looking for the match', matched: 'Match found', gain: 'Measuring the loudness', cover: 'Getting the cover', files: 'Writing the files', done: 'Imported'};
const SIGNS = {'': 'queued', done: 'done', found: 'done', skip: 'question', unchanged: 'done', failed: 'failed'};
const ENDS = {done: 'Imported', found: 'Match found', skip: 'Needs your choice after this import', unchanged: 'Nothing new or better to import', failed: 'Not imported, the log says why'};
const names = {}; // By folder, with the album that its songs are for: an imported one is no longer in the state.
const rowName = w => by(w.joins && w.extra.length === 1 ? w.extra[0] : w.album || w.name, w.artist);
const importRows = () => [...importing().map(({folder, step}) => {
  const [title, into] = names[folder] || [folder.split('/').pop()], what = (into ? `Goes into ${into} · ` : '') + (ENDS[step] || STEPS[step]), keys = Object.keys(STEPS), percent = step in ENDS ? 100 : Math.round(100 * keys.indexOf(step) / (keys.length - 1));
  return item(`/cover?folder=${encodeURIComponent(folder)}`, title, (step in SIGNS ? icon(SIGNS[step]) : '') + e(what),
    step in ENDS && !['done', 'found'].includes(step) ? '' : `<div class="progress" role="progressbar" aria-label="${e(title)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}" aria-valuetext="${e(ENDS[step] || STEPS[step])}"><span style="width:${percent}%"></span></div>`, ['skip', 'failed'].includes(step) ? 'warn' : 'muted');
}), ...importsWaiting().map(r => item(r.art || '', r.title, `${icon('queued')}In the queue`, button('Remove from queue', 'outline', `data-stop="${e(JSON.stringify(r))}"`)))];
// By the names of records.py. The two about loudness go together.
const PROBLEMS = {
  'no track gain': ['No loudness value', 'They play, but may sound louder or quieter than the rest.'], 'no album gain': ['No loudness value', 'They play, but may sound louder or quieter than the rest.'],
  'no cover': ['No cover', 'They play, but your player shows no picture.'], 'decode errors': ['Damaged sound', 'The file is damaged. Get another copy.'], unreadable: ['Not readable', 'The file is damaged, or not a music file. Get another copy.'],
  'a video, not a song': ['A video, not a song', 'It plays, but holds a film. Get the song instead.'],
  'missing tags': ['Missing details', 'The file lacks its title, artist, album or number.'], 'PMEDIA tags left': ['Leftover tags', 'The file still has advertising from where it was downloaded.'],
  'not in the beets database': ['Not known to tunedex', 'The file is in the library folder, but was not imported.'], 'in the beets database but the file is gone': ['File is gone', 'tunedex knows the song, but the file is not there.'],
  'never copied to the library, import the album again': ['Not in the library folder', 'An import was cut off before it copied the song. Import the album again.'],
  'not imported': ['Not imported', 'The files are still where they were. Import them again once the reason is gone.'], 'not removed': ['Not removed', 'The album is still in your library.'],
  'not downloaded': ['Not found on Soulseek', 'tunedex looks again every day.'], service: ['No answer from a service', 'Try again in a few minutes.'],
  'not on the phone': ['Not in the copy for the phone', 'The other songs are. The log says why.'],
  'step failed': ['A step did not work', 'The rest was done. The log says more.']};
const problemGroups = () => {
  const groups = {};
  for (const [key, files] of Object.entries(job.problems || {})) { const [title, about] = PROBLEMS[key] || [upper(key), '']; (groups[title] ||= {about, files: new Map()}); files.forEach(({path, text}) => groups[title].files.set(path || text, text)); }
  return Object.entries(groups);
};
const troubled = () => new Set(problemGroups().flatMap(([, g]) => [...g.files.keys()])).size;
function openProblems() {
  const line = ([file, text]) => { // A file, a folder, "Artist / Album / Title", or only a text: a downloaded album has an ID.
    if (file === text || /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/.test(file)) return `<li>${e(text || file)}</li>`;
    const parts = file.split('/').map(part => part.trim()).filter(Boolean), name = parts.pop() || file;
    return `<li><b>${e(name.replace(/\.\w{2,4}$/, '').replace(/^[\d-]+ - /, ''))}</b> <span class="muted">${e([parts.slice(-2).join(' · '), text].filter(Boolean).join(': '))}</span></li>`; };
  $('problems').innerHTML = `<header><h2 id="problems-title">${plural(troubled(), 'problem')}</h2><p class="muted">What did not go well in the last task.</p></header>
    ${problemGroups().map(([title, g]) => `<section><h3>${e(title)} <small class="muted">${g.files.size}</small></h3><p class="muted">${e(g.about)}</p><ul>${[...g.files].map(line).join('')}</ul></section>`).join('')}
    <footer>${button('Close', 'outline', 'data-close')}</footer>`;
  $('problems').showModal();
}
const AFTER = {lyrics: 'Getting lyrics for the new songs', check: 'Checking the new songs'};
// The page has the address of a Qobuz search: the other shop gets the same words.
const searchFor = (url, label = 'Buy') => url ? menu(label, [['Qobuz', url], ['Bandcamp', `https://bandcamp.com/search?q=${encodeURIComponent(new URL(url).searchParams.get('q'))}`]].map(([name, href]) => `<a href="${e(href)}" target="_blank" rel="noreferrer">${labelled(`Search on ${name}`)}</a>`), 'end-side') : '';
// What nobody shared. One that slskd has by now is under "On the way" or "Did not arrive".
const lookingRows = fits => state.looking.filter(l => !downloads[l.id] && fits(l.title, l.artist, l.album)).map(l => item(l.album ? (a => a ? cover(a) : '')(albumOf(l.artist, l.album)) : front(l.id), by(l.title, l.artist),
  `${l.album ? `Song of ${e(l.album)} · ` : ''}Last search ${ago(l.last)}`, button('Stop looking', 'ghost', `data-hide="${e(l.id)}"`) + searchFor(l.search)
  + ask({tool: l.album ? 'download' : 'repair', [l.album ? 'songs' : 'albums']: [l.id], title: by(l.title, l.artist), art: l.album ? '' : front(l.id)}, 'Look now', 'outline')));

// ---- The pages
const GROUPS = {
  artist: ['Group by artist', a => a.artist || 'Unknown artist'], decade: ['Group by decade', a => a.year ? `${Math.floor(a.year / 10)}0s` : 'Unknown year'],
  genre: ['Group by genre', a => upper(a.genres[0] || 'No genre')], quality: ['Group by quality', a => a.quality], none: ['Not grouped', () => '']};
const libraryTabs = now => tabs('Which albums', [
  ['', '#library', 'All', state.albums.length], ['attention', '#library/attention', 'Needs attention', suspects().length + missing().length + low().length],
  ['24-bit', '#library/24-bit', '24-bit', state.albums.filter(a => !under(a)).length], ['vinyl', '#library/vinyl', 'Vinyl rips', state.albums.filter(a => a.vinyl).length],
  ...(state.left ? [['left', '#library/left', 'Left to rebuild', state.oldKnown ? state.left.filter(a => !a.done).length : undefined]] : []), ['maintenance', '#library/maintenance', 'Maintenance']], now);

const noLibrary = () => state.found || !state.albums.length ? '' : note('The library folder is not there', `${e(state.library)}. Connect the disk, or change the folder in Settings.`, link('Open Settings', '#settings'));
const pages = {
  library(tab = '') {
    if (tab === 'duplicates') return duplicates();
    if (tab === 'checked') return checkedLibrary();
    if (tab === 'compared') return compared();
    const top = (side, about = plural(state.albums.length, 'album')) => head('Library', about, side, 'library') + noLibrary(), waiting = arrived().length;
    if (tab === 'maintenance') return top('') + libraryTabs(tab) + waitNote() + maintenance();
    if (!state.albums.length && tab !== 'left') return head('Library') + empty('library', 'Your library is empty', `Import the albums you have downloaded and they show up here.${waiting ? ` ${waiting} ${waiting === 1 ? 'is' : 'are'} waiting in the Inbox.` : ''}`, link('Restore a backup', '#library/maintenance') + link('Open Settings', '#settings') + link('Open Inbox', '#inbox', 'primary'));
    if (tab === 'attention') return top(finder('find', 'Search albums and songs')) + libraryTabs(tab) + attention();
    if (tab === 'left' && state.left && !state.oldKnown) return top('') + libraryTabs(tab) + empty('alert', 'Nothing is known about the old library', `tunedex has no records of ${e(state.old)}. Only a library that tunedex made has them. Check the folder in Settings.`, link('Open Settings', '#settings'));
    if (tab === 'left' && state.left) return top('') + libraryTabs(tab) + (section('Left to rebuild', 'In your old library, but not in this one yet', state.left.filter(a => !a.done).map(a => item('', by(a.album, a.artist), `${plural(a.tracks, 'song')} in the old library`, searchFor(a.search) + button('Find in Discover', 'outline', `data-find="${e(a.artist)}"`))))
      || empty('check', 'Everything is rebuilt', 'This library has every album of the old one.'));
    const words = (form.find || '').trim().toLowerCase(), group = form.group in GROUPS ? form.group : 'artist', holes = new Map(missing().map(row => [row.of, lacks(row)]));
    const shown = state.albums.filter(a => (tab !== '24-bit' || !under(a)) && (tab !== 'vinyl' || a.vinyl)
      && [`${a.artist} ${a.album}`, ...a.genres, ...a.songs.flatMap(s => [s.title, s.artist])].some(v => v.toLowerCase().includes(words)));
    const card = a => `<div class="tile"><a class="album" href="#album/${a.id}">${art(cover(a))}<span><b>${e(a.album)}</b><span class="muted">${e([group === 'artist' ? '' : a.artist, a.year || '', (a.quality.split(', ').length > 2 ? 'Mixed quality' : a.quality) + (a.vinyl ? ' vinyl rip' : '')].filter(Boolean).join(' · '))}</span>
      ${a.fakes ? `<span class="warn">${icon('alert')}${plural(a.fakes, 'suspect song')}</span>` : ''}${holes.get(a) ? `<span class="warn">${icon('missing')}${plural(holes.get(a), 'missing song')}</span>` : ''}</span></a>${a.songs.length ? hearCover(a) : ''}</div>`;
    return top(finder('find', 'Search albums, songs or genres'), words ? `${shown.length} of ${plural(state.albums.length, 'album')}` : undefined) + `<div class="bar">${libraryTabs(tab)}<select class="select" id="group" aria-label="Group the albums">${Object.entries(GROUPS).map(([id, [name]]) => `<option value="${id}">${name}</option>`).join('')}</select></div>`
      + (Object.entries(Object.groupBy(shown, GROUPS[group][1])).sort(([a], [b]) => a.localeCompare(b, undefined, {numeric: true}))
        .map(([name, albums]) => `<section class="group ${albums.length > 100 ? 'long' : ''}">${name && `<div class="title"><h2>${e(name)}</h2><span class="muted">${plural(albums.length, 'album')}</span></div>`}<div class="covers">${albums.map(card).join('')}</div></section>`).join('') || (words ? nothing(form.find.trim(), 'find') : '<p class="muted">No album here.</p>'));
  },

  album(id) {
    const a = state.albums.find(a => String(a.id) === id);
    if (!a) return pages.library();
    const fakes = suspects().filter(s => s.album_id === a.id), row = missing().find(row => row.of === a), x = a.edition, several = a.songs.at(-1)?.disc > 1;
    const facts = [['Format', [x.media, x.country && country(x.country), x.note].filter(Boolean).join(', ')], ['Label', x.label], ['Catalogue number', x.number], ['Genres', a.genres.length ? upper(a.genres.join(', ')) : ''], ['Added', a.added ? day(a.added) : ''],
      ['Folder', a.folder.startsWith(`${state.library}/`) ? a.folder.slice(state.library.length + 1) : a.folder]].filter(([, v]) => v);
    const place = (disc, number) => `${several ? `${disc}-` : ''}${number || ''}`;
    // The missing songs in their places. Their titles only if there is one for each gap.
    const gaps = a.holes.map((hole, i) => ({at: hole.includes('-') ? hole.split('-').map(Number) : [1, Number(hole)], title: row?.songs.length === a.holes.length ? row.songs[i].title : 'Missing song'}));
    const lines = [...a.songs.map((s, i) => ({at: [s.disc, s.number], html: `<td>${hearFrom(a, songsIn(a)[i], i, place(s.disc, s.number))}</td><td>${e(s.title)}${s.artist ? ` <span class="muted">${e(s.artist)}</span>` : ''}</td><td>${s.notes.length ? `<span class="badge warn" data-variant="outline" title="${e(s.notes.join('; '))}">${icon('alert')}Suspect</span>` : ''}</td><td>${e(s.quality)}</td><td>${clock(s.seconds)}</td>`})),
      ...gaps.map(({at, title}) => ({at, html: `<td>${place(...at)}</td><td class="lost">${e(title)}</td><td><span class="badge warn" data-variant="outline">${icon('missing')}Missing</span></td><td></td><td></td>`}))].sort((p, q) => p.at[0] - q.at[0] || p.at[1] - q.at[1]);
    return `<a class="back" href="${e(from)}">${icon('back')}Library</a><header class="top">${art(cover(a))}<div><h1>${e(a.album)}</h1><p class="artist">${e(a.artist)}</p>
      <p class="muted">${[a.year || '', plural(a.tracks, 'song'), `${Math.round(a.songs.reduce((n, s) => n + s.seconds, 0) / 60)} min`].filter(Boolean).join(' · ')}</p>
      <div class="badges">${[...a.quality.split(', '), a.vinyl ? 'Vinyl rip' : '', x.media, upper(a.genres[0] || '')].filter(Boolean).map(v => `<span class="badge" data-variant="secondary">${e(v)}</span>`).join('')}</div>
      <div class="actions">${a.songs.length ? button(player?.key === `album ${a.id}` ? 'Stop' : 'Play', 'primary', `data-playalbum="${a.id}"`) : ''}${hasKey() ? betterOf(a, 'outline') : ''}${a.release ? link('Open in MusicBrainz', `https://musicbrainz.org/release/${encodeURIComponent(a.release)}`) : ''}${menu('More', [`<a href="#rematch/${a.id}">${labelled('Wrong match?')}</a>`, ...(a.release ? [`<button type="button" data-tags="${e(a.folder)}" data-what="${e(by(a.album, a.artist))}" ${busy() ? 'disabled' : ''}>${labelled('Get tags again')}${busy() ? ' (tunedex is busy)' : ''}</button>`] : []), `<button type="button" data-copy="${e(a.folder)}" data-said="Folder path copied">${labelled('Copy the folder path')}</button>`, `<hr><button type="button" data-remove="${e(a.folder)}" data-what="${e(by(a.album, a.artist))}" data-tone="danger" ${busy() ? 'disabled' : ''}>${icon('trash')}Remove album${busy() ? ' (tunedex is busy)' : ''}</button>`])}</div></div></header>`
      + fakes.map(s => note(`“${e(s.title)}” is probably not real ${e(s.quality)}`, downloads[s.id] ? e(progress(downloads[s.id])) : stops(s.notes) ? `The sound stops at ${stops(s.notes)} kHz, so it was likely made from a lower-quality file.` : `${e(upper(why(s)))}.`,
        button('It’s fine', 'ghost', `data-ok="${e(s.path)}"`) + hear(suspectSong(s)) + button('See spectrum', 'outline', `data-spectrum="${e(s.path)}"`) + searchFor(s.search) + (hasKey() ? copyOf(s) : ''))).join('')
      + (row ? note(lacks(row) === 1 ? '1 song is missing' : `${lacks(row)} songs are missing`, e(titles(row)), searchFor(row.search) + (!row.songs.length ? findMissing() : hasKey() ? songsOf(row) : '')) + (row.songs.length ? '' : waitNote()) : '')
      + `<div class="columns"><table class="songs heard">${columns('Number', 'Title', 'Note', 'Quality', 'Length')}<tbody>${lines.map(line => `<tr>${line.html}</tr>`).join('')}</tbody></table>
      ${facts.length ? `<aside class="panel"><h2>About this edition</h2><dl>${facts.map(([name, v]) => `<div><dt>${name}</dt><dd>${e(v)}</dd></div>`).join('')}</dl></aside>` : ''}</div>`;
  },

  inbox(tab = '') {
    const all = arrived(), coming = onTheWay(), bad = broken(), now = importRows(), halted = stuck().map(r => item(r.art || '', r.title || 'Task', icon('failed') + e(r.error), button('Remove from queue', 'outline', `data-stop="${e(JSON.stringify(r))}"`), 'warn'));
    const top = head('Inbox', 'New music on its way into your library', tabs('Inbox', [['', '#inbox', 'Now', all.length + coming.length + bad.length + now.length + halted.length], ['replaced', '#inbox/replaced', 'Replaced files', state.replaced.length], ...(state.imports.length ? [['automatic', '#inbox/automatic', 'Past imports', state.imports.length]] : []), ['folders', '#inbox/folders', 'Other folders']], tab));
    if (tab === 'automatic') return top + imports();
    if (tab === 'folders') return top + otherFolders();
    if (tab === 'replaced') return top + waitNote() + replaced();
    const gone = state.sources.filter(s => !s.found).map(s => s.path);
    const problem = (gone.length ? note(gone.length === 1 ? 'A source folder is not there' : `${gone.length} source folders are not there`, `${e(gone.join(', '))}. Connect the disk, or change the folder in Settings.`, link('Open Settings', '#settings')) : '')
      + (downloads.error ? note('slskd does not answer', e(downloads.error), link('Open Settings', '#settings')) : '')
      + (state.automatic ? `<p class="muted">Automatic import is on. ${state.automatic.last ? `Last look ${ago(state.automatic.last)}. ` : ''}<a class="inline" href="#settings">Change in Settings</a></p>` : '');
    const more = rows => menu(dots, [`<button type="button" data-hidefolders="${rows}">${labelled('Remove from the list')}</button>`, `<hr><button type="button" data-trash="${rows}" data-tone="danger">${labelled('Delete the files')}</button>`], 'end-side');
    const hidden = section('Hidden by you', 'Not offered for import. The files are still there.', state.hidden.map(h => item(`/cover?folder=${encodeURIComponent(h.folder)}`, h.name, e(h.folder.slice(0, -h.name.length - 1)), button('Show again', 'outline', `data-showfolder="${e(h.folder)}"`))))
      + section('Downloads that you took off the list', 'tunedex does not look for these', (state.hiddenDownloads || []).map(h => item(null, by(h.title, h.artist), h.id.includes(' / ') ? 'Song' : 'Album', button('Show again', 'outline', `data-showdownload="${e(h.id)}"`))));
    const refresh = variant => button('Look for new folders', variant, 'data-refresh');
    if (!all.length && !coming.length && !bad.length && !now.length && !halted.length && !state.looking.length) return top + problem + (state.sources.length ? empty('inbox', 'Everything is imported', 'New downloads and new folders in your source folders show up here.', refresh('outline') + link('Find an artist', '#discover')) + hidden
      : empty('inbox', 'No source folder', 'Set the folders where your music arrives, and they show up here.', link('Open Settings', '#settings')));
    const words = (form.inbox || '').trim().toLowerCase(), fits = (...values) => values.some(v => (v || '').toLowerCase().includes(words));
    const rows = all.filter(w => fits(w.artist, w.album, w.name, by(w.album, w.artist), ...w.extra)), choose = rows.filter(w => w.skipped), sure = rows.filter(w => !w.skipped);
    const status = w => {
      const [artist, album] = [w.joins.split(' – ')[0], w.joins.split(' – ').slice(1).join(' – ')];
      const fake = w.joins && suspects().some(s => s.artist === artist && s.album === album && w.extra.some(t => t.toLowerCase() === s.title.toLowerCase()));
      return [fake ? `Replaces the suspect song in ${album}, if this copy is better` : w.joins ? `Adds ${list(w.extra)} to ${album}` : [w.skipped ? '' : 'New album', plural(w.tracks, 'song')].filter(Boolean).join(' · '),
        !w.joins && w.extra.length ? `includes ${list(w.extra)} from another folder` : '', w.holes.length ? `track ${w.holes.join(', ')} missing` : '', turn(w)].filter(Boolean).join(' · ');
    };
    const heard = w => button(player?.key === `folder ${w.folders[0]}` ? 'Stop' : 'Play', 'ghost', `data-hearfolder="${e(w.folders[0])}" ${waits(`folder ${w.folders[0]}`)}`);
    const row = (w, actions) => item(`/cover?folder=${encodeURIComponent(w.folders[0])}`, rowName(w), `${e(status(w))}<br>${e(w.folders.join(', '))}`, heard(w) + actions);
    const pick = (w, variant) => link('Choose a match', `#match/${encodeURIComponent(w.folders[0])}`, variant);
    const take = (some, label, variant, full = '') => button(label, variant, `${full && `aria-label="${e(full)}"`} data-import="${e(JSON.stringify(some.flatMap(w => w.folders)))}"`);
    const many = n => n === 2 ? 'both' : `all ${n}`;
    const artists = Object.entries(Object.groupBy(sure, w => w.artist || 'Unknown artist')).sort(([a], [b]) => a.localeCompare(b));
    const broke = bad.map(([id, d]) => [id, d, shownDownload(id, d)]).filter(([, , shown]) => fits(shown.title));
    const shown = (words ? '' : section('Did not start', 'They were in the queue when tunedex stopped. It tries them again at its next start', halted) + section('Importing', AFTER[job.after] || 'You can close this page, the import goes on', now)) + section('Did not arrive', 'The other person went offline or kept you waiting for a day, or the virus check stopped the file', broke.map(([id, d, {title, words, art}]) => item(art, title, icon('failed') + e(progress(d)),
        ask(retryOf([id, d]), 'Try another copy', 'outline') + menu(dots, [`<button type="button" data-copy="${e(words)}" data-said="Search words copied">${labelled('Copy the search words')}</button>`, `<button type="button" data-hide="${e(id)}" data-tone="danger">${labelled('Remove from the list')}</button>`], 'end-side'), 'warn')),
        broke.length > 1 ? button(`Try ${many(broke.length)} again`, 'outline', 'data-retryall') : '')
      + section('Needs your choice', 'No match was sure enough', choose.map(w => row(w, pick(w, choose.length > 1 ? 'outline' : 'primary') + more(e(JSON.stringify(w.folders))))))
      + section('Ready to import', sure.length && sure.every(w => w.auto) ? 'These import by themselves' : 'In your source folders', artists.map(([artist, some]) => (artists.length > 1 ? `<div class="sub"><b>${e(artist)}</b>${some.length > 1 ? take(some, `Import ${many(some.length)}`, 'ghost', `Import ${many(some.length)} by ${artist}`) : ''}</div>` : '') + some.map(w => row(w, pick(w, 'outline') + take([w], w.auto ? 'Import now' : 'Import', w.auto || sure.length > 1 ? 'outline' : 'primary') + more(e(JSON.stringify(w.folders))))).join('')),
        sure.length > 1 ? take(sure, `Import ${many(sure.length)}${sure.every(w => w.auto) ? ' now' : ''}`, sure.every(w => w.auto) ? 'outline' : 'primary') : '')
      + (words ? '' : section('On the way', 'You can close this page, downloads go on', coming)
        + section('Not found yet', 'Nobody shared these. tunedex looks again every day.', lookingRows(fits)) + hidden);
    const set = Object.values(options('import')).filter(Boolean).length;
    return top + `<div class="bar">${finder('inbox', 'Search the Inbox')}<div class="actions">${refresh('ghost')}${button(set ? `Import options (${set})` : 'Import options', 'outline', 'data-options')}</div></div>` + problem + (shown || nothing(form.inbox.trim(), 'inbox'));
  },

  match(folder) {
    const w = state.waiting.find(w => w.folders?.[0] === folder);
    if (!w) return pages.inbox();
    if (match?.folder !== folder) startMatch(w.folders, w.artist, w.album);
    return releases({back: ['Inbox', '#inbox'], title: 'Which release is this?', about: `${by(w.album || w.name, w.artist)} · ${plural(w.tracks, 'song')} in the folder`,
      take: (x, variant) => button('Import as this', variant, `data-release="${e(x.release)}"`), extra: 'not on it, so not imported',
      aside: `<b>Import it as it is</b><p class="muted">Keeps the tags of the files, without MusicBrainz.</p>${button('Import as it is', 'outline', 'data-asis')}`});
  },

  rematch(id) {
    const a = state.albums.find(a => String(a.id) === id);
    if (!a) return pages.library();
    if (match?.folder !== a.folder) startMatch([a.folder], a.artist, a.album, true);
    const x = a.edition, page = `https://musicbrainz.org/release/${encodeURIComponent(a.release)}`;
    return releases({back: [e(a.album), `#album/${a.id}`], title: 'Which release is this album?', about: `${by(a.album, a.artist)} · ${plural(a.tracks, 'song')} in your library`, current: a.release,
      first: item(cover(a), a.album, e(['In use now', a.year || '', [x.media, x.country && country(x.country)].filter(Boolean).join(', '), plural(a.tracks, 'song')].filter(Boolean).join(' · ')), a.release ? link('MusicBrainz', page) : ''),
      take: (x, variant) => button('Use this release', variant, `data-rematch="${e(x.release)}"`, busy()), extra: 'not on it, so they stay in the old album',
      aside: '<b>What happens</b><p class="muted">The songs get the names, tags and folder of the release you choose. Songs that are not on it stay in the old album.</p>'});
  },

  discover(rest = '') {
    const [who, ...kindPath] = rest.split('/'), tab = kindPath.join('/'), known = who && disco?.artist?.id !== who && !disco?.loading && artistOf(who);
    if (known) loadDiscography(known); // A bookmark, or the way back in the browser.
    const d = disco || {}, get = hasKey(), searches = !d.artist && (d.loading || d.error || d.artists);
    let html = (who ? `<a class="back" href="#discover">${icon('back')}Discover</a>` : '') + head('Discover', 'Find what an artist has made and get the albums you lack', `<form id="artist">${finder('artist-name', 'Search for an artist')}</form>`)
      + (recent.length ? `<div class="actions"><span class="muted">Recent</span>${recent.slice(0, 8).map(a => button(`<span>${e(a.name)}</span>`, 'outline', `data-artist="${e(a.id)}" title="${e(a.details.join(', '))}"`)).join('')}</div>` : '') + noKey();
    if (who ? d.artist?.id !== who && !d.loading : !searches) return html + forYou();
    if (d.loading) return html + LOADING;
    if (d.error) return html + `<p class="bad">${e(d.error)}</p>`;
    if (d.artists && !d.groups) {
      const alike = d.artists.filter(a => a.exact).length, own = a => state.albums.filter(album => album.artistId === a.id).length;
      return html + (d.artists.length ? section(alike > 1 ? `Which “${e(form['artist-name'])}”?` : 'Which one?', alike > 1 ? `${alike} artists have this name` : 'No artist has exactly this name', d.artists.map(a => item('#person', a.name, e([about(a), own(a) ? `You have ${plural(own(a), 'album')}` : ''].filter(Boolean).join(' · ')), button('Show albums', own(a) ? 'primary' : 'outline', `data-artist="${e(a.id)}"`))))
        : empty('search', 'MusicBrainz knows no such artist', 'Check the spelling, or try another name of the artist.'));
    }
    const kinds = [...new Set(d.groups.map(g => g.kind))], kind = kinds.includes(tab) ? tab : kinds[0];
    const some = d.groups.filter(g => g.kind === kind).toReversed(), chosen = chosenGroups(), lacking = lackingGroups(kind), every = lacking.length && lacking.every(g => d.chosen.has(g.id));
    const word = new Set(chosen.map(g => g.kind)).size > 1 ? 'release' : NOUNS[chosen[0]?.kind || kind];
    const marks = {have: 'In library', incomplete: 'Incomplete in library', waiting: 'In the Inbox'};
    const card = g => {
      const now = g.mark === 'have' ? '' : requested(g.id) || (downloads[g.id] && downloads[g.id].state !== 'done' ? progress(downloads[g.id]) : ''), on = d.chosen.has(g.id) && g.mark !== 'have';
      return `<div class="release-card"><button type="button" class="album" data-choose="${e(g.id)}" ${get && g.mark !== 'have' && !requested(g.id) ? `aria-pressed="${on}"` : 'disabled'}>${art(front(g.id))}<i class="tick">${icon('check')}</i><span><b>${e(g.title)}</b><span class="${!on && !now && g.mark === 'incomplete' ? 'warn' : 'muted'}">${e([g.date.slice(0, 4), on ? 'Selected' : now || marks[g.mark]].filter(Boolean).join(' · '))}</span></span></button>
        ${named(e(g.title), `<button type="button" class="songs-link" data-group="${e(g.id)}">See songs</button>`)}</div>`;
    };
    const shown = form.which === 'lacking' ? some.filter(g => g.mark !== 'have') : some;
    return html + `<div class="head artist ${chosen.length ? 'chosen' : ''}"><span class="art face">${icon('person')}${d.picture && !lost.has(d.picture) ? `<img alt="" src="${e(d.picture)}">` : ''}</span><div><h2>${e(d.artist.name)}</h2><p class="muted">${e([about(d.artist), d.time ? `list of ${day(d.time)}` : ''].filter(Boolean).join(' · '))} · <button type="button" class="inline" data-fresh>Check MusicBrainz again</button></p></div>
      ${listenTo(d.artist)}${get && lacking.length ? button(every ? 'Select none' : lacking.length === 1 ? 'Select the one you lack' : `Select all ${lacking.length} you lack`, 'outline', 'data-selectall') : ''}${get && kind ? button(chosen.length ? `Download ${plural(chosen.length, word)}` : `Choose ${word}s to download`, 'primary', 'data-getmany', !chosen.length) : ''}</div>`
      + (kind ? `<div class="bar">${tabs('Kinds of releases', kinds.map(name => [name, `#discover/${d.artist.id}/${name}`, name, d.groups.filter(g => g.kind === name).length]), kind)}<select class="select" id="which" aria-label="Which ones"><option value="all">All</option><option value="lacking">Not in library</option></select></div>
      ${shown.length ? `<div class="covers">${shown.map(card).join('')}</div>` : '<p class="muted">You have all of these.</p>'}` : '<p class="muted">MusicBrainz lists no releases of this artist.</p>');
  },

  playlists(tab = '') {
    return tab === 'checked' ? playlist() : tab.startsWith('listenbrainz') ? recommended(Number(tab.split('/')[1]) || 0) : head('Playlists', 'From the songs in your library') + waitNote() + playlistTools();
  },

  settings: () => head('Settings') + waitNote() + general(),
};

// What the player can play, and the buttons for it.
const songAt = (title, artist, quality, at, album) => ({title, artist, quality, album, url: `/audio?${at}`}); // `album`: its name, and its number in the library or its cover.
const plays = song => !player?.compare && player?.songs[player.at]?.url === song.url;
const songsIn = a => a.songs.map(s => songAt(s.title, s.artist || a.artist, s.quality, `id=${s.id}`, {id: a.id, name: a.album}));
const suspectSong = s => songAt(s.title, s.artist, s.quality, `id=${s.item}`, {id: s.album_id, name: s.album});
const hear = song => button(plays(song) ? 'Stop' : 'Play', 'outline', `data-hear="${e(JSON.stringify(song))}"`);
// The number of a song is its play button.
const hearFrom = (a, song, at, number) => `<button type="button" class="number" data-playalbum="${a.id}" data-at="${at}" ${plays(song) ? 'data-plays' : ''} aria-label="${plays(song) ? 'Stop' : 'Play'}: ${e(song.title)}"><span>${plays(song) ? '<span class="bars"><i></i><i></i><i></i></span>' : number}</span>${icon(plays(song) ? 'stop' : 'play')}</button>`;
// On a cover, for the pointer: the keyboard has "Play" on the album, and half as many stops here.
const hearCover = (a, on = player?.key === `album ${a.id}`) => `<button type="button" class="btn play" data-size="icon" data-playalbum="${a.id}" tabindex="-1" ${on ? 'data-on' : ''} aria-label="${on ? 'Stop' : 'Play'}: ${e(by(a.album, a.artist))}">${icon(on ? 'stop' : 'play')}</button>`;
const nowOn = (f, r) => ({id: f.now_id && state.albums.find(a => a.songs.some(s => s.id === f.now_id))?.id, name: r.album}); // Where the file is that took its place.
const oldSong = (f, r) => songAt(f.title, r.artist, f.quality, `replaced=${encodeURIComponent(f.path)}`, nowOn(f, r));
const hearOld = (f, r) => hear(oldSong(f, r)) + (f.now_id ? button(player?.key === `compare ${f.path}` ? 'Stop comparing' : 'Compare', 'outline',
  `data-both="${e(JSON.stringify({key: `compare ${f.path}`, songs: [oldSong(f, r), songAt(f.title, r.artist, f.now, `id=${f.now_id}`, nowOn(f, r))]}))}"`) : '');

const waits = key => player?.key === key && !player.songs.length ? 'aria-busy="true"' : ''; // tunedex still looks for the songs.
// Someone that a list of Discover names.
const artistOf = id => {
  const r = music?.releases.find(r => r.artist_id === id), a = music && [...music.artists, ...music.saved].find(a => a.id === id);
  return [...(disco?.artists || []), ...recent].find(a => a.id === id) || a && {id, name: a.name, details: a.about ? [a.about] : []}
    || r && {id, name: state.albums.find(a => a.artistId === id)?.artist || r.artist, details: []};
};
const listenTo = artist => button(player?.key === `artist ${artist.id}` ? 'Stop' : 'Listen', 'outline', `data-listen="${e(artist.id)}" ${waits(`artist ${artist.id}`)}`);
const dated = value => value.length > 7 ? day(new Date(`${value}T12:00`) / 1000) : new Date(`${value}-15T12:00`).toLocaleDateString('en-GB', {month: 'long', year: 'numeric'});
const hiding = (kind, id, name) => e(JSON.stringify({kind, id, name}));
// Discover before a search: what is new from the artists of the library, and who fits them.
function forYou() {
  if (!music) return LOADING;
  const part = (title, about, action, rows) => `<section class="section"><div class="title"><h2>${title}</h2><span class="muted">${about}</span>${action}</div>${rows}</section>`;
  const news = music.releases.map(r => {
    const now = requested(r.id) || (downloads[r.id] && downloads[r.id].state !== 'done' ? progress(downloads[r.id]) : ''), name = by(r.title, r.artist);
    const facts = [r.artist, upper(NOUNS[r.kind]), dated(r.date), r.announced ? 'Not out yet' : now || (r.mark ? 'Incomplete in library' : '')];
    return item(front(r.id), r.title, e(facts.filter(Boolean).join(' · ')), (hasKey() && !r.announced && !now ? button('Download', music.releases.length > 1 ? 'outline' : 'primary', `data-getnew="${e(r.id)}"`) : '')
      + button('Show albums', 'outline', `data-artist="${e(r.artist_id)}"`) + button('Hide', 'ghost', `data-hidemusic="${hiding('release', r.id, name)}"`), 'muted', name);
  }).join('');
  const fitting = music.artists.map(a => item('#person', a.name, e([`You have ${list(a.because)}`, a.about].filter(Boolean).join(' · ')),
    listenTo(a) + button('Show albums', 'outline', `data-artist="${e(a.id)}"`) + button('Save for later', 'outline', `data-hidemusic="${hiding('saved', a.id, a.name)}"`) + button('Not for me', 'ghost', `data-hidemusic="${hiding('artist', a.id, a.name)}"`))).join('');
  const ask = (path, label, busy, variant) => button(asking === path ? busy : label, variant, `data-askmusic="${path}"`);
  return part('New from your artists', music.looked ? `Checked: ${moment(music.looked)}` : 'Not checked yet', ask('new', 'Look now', 'Looking…', 'outline'),
    news || '<p class="muted">They brought out nothing in the last 90 days that you lack. tunedex looks once a day.</p>')
    + part('Artists you may like', music.asked ? 'What people hear together with your artists, from ListenBrainz' : '', music.asked ? ask('suggest', 'Ask again', 'Asking…', 'outline') : '',
      !music.asked ? `<p class="muted">tunedex can ask ListenBrainz, a free service, what people hear together with your artists. It sends the MusicBrainz IDs of up to 50 of your artists, and nothing else about you or your music.</p><div class="actions">${ask('suggest', 'Find artists', 'Asking…', 'primary')}</div>`
        : fitting || '<p class="muted">ListenBrainz knows no other artist that fits.</p>')
    + section('Saved for later', 'Artists to come back to', music.saved.map(a => item('#person', a.name, '',
      listenTo(a) + button('Show albums', 'outline', `data-artist="${e(a.id)}"`) + button('Remove', 'ghost', `data-showmusic="${hiding('saved', a.id, a.name)}"`))))
    + section('Hidden by you', 'These stay off the lists', music.hidden.map(h => item(null, h.name, h.kind === 'artist' ? 'Artist' : 'Release', button('Show again', 'ghost', `data-showmusic="${hiding(h.kind, h.id, h.name)}"`))));
}

const NOUNS = {Albums: 'album', EPs: 'EP', Singles: 'single', Live: 'live album', Compilations: 'compilation', Other: 'release'};
const about = artist => artist.details.map(v => /^X?[A-Z]{2}$/.test(v) ? country(v) : v).join(', ');
const chosenGroups = () => disco.groups.filter(g => disco.chosen.has(g.id) && g.mark !== 'have');
// Neither in the library, nor in the Inbox, nor on their way.
const lackingGroups = kind => disco.groups.filter(g => g.kind === kind && !g.mark && !requested(g.id) && !['active', 'checking'].includes(downloads[g.id]?.state));

// The releases that MusicBrainz offers for a folder of the Inbox, or for an album of the library.
function releases({back: [from, href], title, about, take, extra, aside, first = '', current}) {
  const m = match, where = x => x.details.map((v, i) => !i && v === x.country ? country(v) : v === 'Digital Media' ? 'Digital' : v); // The country is the first, if it is known.
  const picture = x => `https://coverartarchive.org/release/${encodeURIComponent(x.release)}/front-250`;
  const edition = x => [x.album, x.year || '', ...where(x), plural(x.total, 'song')].filter(Boolean).join(', '); // Several have the same title.
  const open = (x, best) => {
    const songs = [...x.tracks.map(t => [t.number, t.title, [t.file === t.title ? 'Same title' : `Your file: ${t.file}`, Math.abs(t.seconds) > 5 ? `${Math.abs(t.seconds)} s ${t.seconds > 0 ? 'longer' : 'shorter'}` : ''].filter(Boolean).join(', '), Math.abs(t.seconds) > 5]),
      ...x.missing.map(t => [...t.match(/^([\d-]+)\. (.*)$/s)?.slice(1) ?? ['', t], 'You don’t have it', true])].sort((a, b) => String(a[0]).localeCompare(String(b[0]), undefined, {numeric: true}));
    const flaws = [x.missing.length ? `${plural(x.missing.length, 'song')} missing` : '', x.extra.length ? `${x.extra.length} of your songs ${x.extra.length === 1 ? 'is' : 'are'} not on it` : ''].filter(Boolean);
    return `<article class="release"><div>${art(picture(x))}<div class="text"><h2>${e(x.album)}</h2><span class="muted">${e([x.artist, x.year || '', ...where(x), plural(x.total, 'song')].filter(Boolean).join(' · '))}</span>
      <div class="badges"><span class="badge" data-variant="secondary">${Math.round(x.score)}% match</span>${best ? '<span class="badge" data-variant="outline">Best match</span>' : ''}</div>${flaws.length ? `<span class="warn">${icon('alert')}${e(upper(flaws.join(', ')))}</span>` : ''}</div>
      ${named(e(edition(x)), (best ? '' : button('Close', 'ghost', `data-compare="${e(x.release)}"`)) + (/^https:\/\//.test(x.url) ? link('MusicBrainz', x.url, 'ghost') : '') + take(x, best ? 'primary' : 'outline'))}</div>
      <table class="songs names">${columns('Number', 'Title', 'Your file')}<tbody>${[...songs, ...x.extra.map(t => ['', t, upper(extra), true])].map(([number, title, about, bad]) => `<tr><td>${e(number)}</td><td>${e(title)}</td><td class="${bad ? 'warn' : ''}">${e(about)}</td></tr>`).join('')}</tbody></table></article>`;
  };
  const found = m.list.filter(x => x.release !== current);
  const results = m.error ? `<p class="bad">${e(m.error)}</p>` : m.loading ? waiting('Searching MusicBrainz…') : !found.length ? `<p class="muted">No ${m.list.length ? 'other ' : ''}release found. Change the artist or album, or paste a MusicBrainz link.</p>`
    : found.map((x, i) => i === 0 || m.open.has(x.release) ? open(x, i === 0) : item(picture(x), x.album, e([x.year || '', where(x).slice(0, 2).join(', '), plural(x.total, 'song'), `${Math.round(x.score)}% match`].filter(Boolean).join(' · ')), button('Compare songs', 'outline', `data-compare="${e(x.release)}"`) + take(x, 'outline'), 'muted', edition(x))).join('');
  return `<a class="back" href="${href}">${icon('back')}${from}</a>${head(title, e(about))}${current === undefined ? '' : waitNote()}
    <div class="columns match"><div class="section">${first}${results}</div><form class="panel" id="research"><h2>Not in the list?</h2>
    ${field('match-artist', 'Artist')}${field('match-album', 'Album')}${field('match-release', 'or MusicBrainz link', '', 'placeholder="https://musicbrainz.org/…"')}
    <button class="btn" data-variant="outline" ${m.loading ? 'disabled' : ''}>${labelled('Search again')}</button><hr>${aside}</form></div>`;
}

// A long list begins with 200 rows: thousands take seconds to lay out.
const begin = (id, all, row) => all.length <= 200 || unfolded.has(id) ? all.map(row) : [...all.slice(0, 200).map(row), `<div class="actions">${button(`Show all ${all.length}`, 'outline', `data-unfold="${id}"`)}</div>`];
function attention() {
  const words = (form.find || '').trim().toLowerCase(), fits = (...values) => values.some(v => (v || '').toLowerCase().includes(words)), get = hasKey();
  const fakes = suspects().filter(s => fits(s.title, s.artist, s.album)), rows = missing().filter(row => fits(row.artist, row.album, ...row.songs.map(s => s.title))), poor = low().filter(a => fits(a.artist, a.album));
  const main = all => all.length > 1 ? 'outline' : 'primary', to = id => id ? `#album/${id}` : '';
  const mixed = a => { const kinds = a.quality.split(', '), worse = kinds.filter(q => (parseInt(q) || 0) < 24), rest = kinds.filter(q => !worse.includes(q)); return rest.length ? `Some songs are ${list(worse)}, the others ${list(rest)}` : a.quality; };
  const wanted = rows.flatMap(row => row.songs);
  const hidden = section('Hidden by you', 'tunedex no longer reports these', [
    ...state.suspects.filter(s => s.ok).map(s => item(`/cover?id=${s.album_id}`, by(s.title, s.artist), 'You said that the sound is fine', hear(suspectSong(s)) + button('See spectrum', 'ghost', `data-spectrum="${e(s.path)}"`) + button('Show again', 'outline', `data-notok="${e(s.path)}"`), 'muted', songName(s))),
    ...state.albums.filter(a => under(a) && state.noHires.includes(nameOf(a))).map(a => item(cover(a), by(a.album, a.artist), 'You said that it does not exist in 24-bit, here or with “tunedex hi-res” in the terminal', button('Show again', 'outline', `data-hires="${e(nameOf(a))}"`)))]);
  const look = state.looked ? '' : note('Nobody has looked for missing songs yet', 'Until then, only gaps in the track numbers show that a song is missing.', findMissing());
  if (words && !fakes.length && !rows.length && !poor.length) return nothing(form.find.trim(), 'find');
  if (!fakes.length && !rows.length && !poor.length) return look + empty('check', 'Nothing needs attention', 'No song is missing or suspect, as far as tunedex can tell.', button('Check the library again', 'outline', 'data-check', busy())) + waitNote() + hidden;
  return noKey() + look + section('Suspect songs', 'The sound does not match the quality of the file', begin('suspect songs', fakes, s => item(`/cover?id=${s.album_id}`, s.title, e(downloads[s.id] ? progress(downloads[s.id]) : `${by(s.album, s.artist)} · ${s.quality}, but ${why(s)}`),
      hear(suspectSong(s)) + button('See spectrum', 'outline', `data-spectrum="${e(s.path)}"`) + searchFor(s.search) + (get ? copyOf(s, main(fakes)) : ''), 'muted', songName(s), to(s.album_id))), get && !words && fakes.length > 1 ? ask({tool: 'download', suspects: true, title: 'Copies of all suspect songs', art: ''}, 'Get copies of all') : '')
    + section('Missing songs', 'On the release, but not in your library', begin('missing songs', rows, row => item(row.of ? cover(row.of) : '', by(row.album, row.artist), e(titles(row)), searchFor(row.search) + (get && row.songs.length ? songsOf(row, main(wanted)) : ''), 'muted', undefined, to(row.of?.id))),
      (get && !words && wanted.length > 1 ? ask({tool: 'download', songs: [], title: 'All missing songs', art: ''}, 'Download all') : '') + (state.looked && rows.some(row => !row.songs.length) ? findMissing() : ''))
    + section('Under 24-bit', 'A better version may exist', begin('under 24-bit', poor, a => item(cover(a), by(a.album, a.artist), e(mixed(a)), button('No better version exists', 'outline', `data-nohires="${e(nameOf(a))}"`) + searchFor(a.search, 'Buy in 24-bit') + (get ? betterOf(a, 'outline') : ''), 'muted', undefined, to(a.id)))) + hidden;
}

function replaced() {
  const all = state.replaced, count = all.reduce((n, r) => n + r.files.length, 0);
  const paths = files => e(JSON.stringify(files.map(f => f.path))), n = files => files.length > 1 ? ` all ${files.length}` : '';
  const actions = (files, what, some = '') => button(some ? 'Delete' : 'Delete for good', 'ghost', `data-tone="danger" data-delete="${paths(files)}" data-what="${e(what)}"`, busy()) + button(`Restore${n(files)}`, 'outline', `data-restore="${paths(files)}"`, busy());
  return section('Replaced files', `${plural(all.length, 'album')}, ${size(all.reduce((n, r) => n + r.size, 0))}. Nothing is deleted until you say so.`, all.map(r => {
    const open = unfolded.has(r.folder), of = albumOf(r.artist, r.album), several = r.files.length > 1;
    return `<div class="item open">${art(of ? cover(of) : '')}<div class="text"><b>${e(by(r.album, r.artist))}</b><span class="muted">${plural(r.files.length, 'old file')} · ${size(r.size)} · ${day(r.when)}</span></div>
      <div class="actions">${named(e(by(r.album, r.artist)), (several ? button(open ? 'Hide songs' : 'Show songs', 'ghost', `data-unfold="${e(r.folder)}" aria-expanded="${open}"`) : hearOld(r.files[0], r)) + actions(r.files, `${plural(r.files.length, 'old file')} of ${r.album}`))}</div>
      ${several && open ? `<div class="inner">${r.files.map(f => `<div><b>${e(f.title)}</b><span class="muted">${e([f.quality, size(f.size)].join(' · '))}</span>${named(e(by(f.title, r.album)), hearOld(f, r) + actions([f], `the old file of “${f.title}”`, 'one'))}</div>`).join('')}</div>` : ''}</div>`;
  }), count > 1 ? button('Delete all for good', 'ghost', `data-tone="danger" data-deleteall`, busy()) : '')
    || empty('inbox', 'No replaced files', 'When a better copy replaces a song, or you remove an album, the old files show up here.');
}

// The source folders that were imported before, and any other folder.
let done = null;
async function loadImported() {
  try { done = await call('/api/imported'); } catch (error) { fail(error.message); }
  draw();
}
function otherFolders() {
  const set = Object.values(options('import')).filter(Boolean).length;
  return section('Import another folder', 'It does not need to be in your source folders', [`<form class="tool" data-tool="folder"><div><h3>Folder with music</h3><p class="muted">An album, an artist or more. Sure matches are imported, the others wait in the Inbox for your choice.</p>${field('folder-path', 'Folder', '', 'placeholder="/home/…" required')}</div>
    <div class="actions">${button(set ? `Import options (${set})` : 'Import options', 'ghost', 'data-options')}<button class="btn" data-variant="outline">${labelled('Import')}</button></div></form>`])
    + (!done ? waiting('Reading your source folders…') : section('Imported before', 'Still in your source folders', done.map(folder => { const name = folder.split('/').pop(), rows = e(JSON.stringify([folder]));
      return item(`/cover?folder=${encodeURIComponent(folder)}`, name, e(folder.slice(0, -name.length - 1)), menu(dots, [`<button type="button" data-trash="${rows}" data-tone="danger">${labelled('Delete the files')}</button>`], 'end-side') + button('Import again', 'outline', `data-again="${e(folder)}"`), 'muted', folder); }))
      || '<p class="muted">Folders that are imported show up here, as long as they are in your source folders.</p>');
}

const ago = seconds => { const minutes = Math.max(0, Math.round(Date.now() / 60000 - seconds / 60)); return minutes < 60 ? `${plural(minutes, 'minute')} ago` : within(seconds); };
function imports() {
  return section('Past imports', 'Newest first. Those that you started here stay until tunedex stops.', state.imports.map(r => {
    const open = r.waiting.map(folder => state.waiting.find(w => w.folders?.includes(folder))).filter(Boolean), n = r.waiting.length;
    const about = [r.here ? '' : 'Automatic', r.failed ? 'Finished with problems' : '', r.added.length ? `${plural(r.added.length, 'album')} added: ${list(r.added)}` : 'Nothing added', n ? `${n} ${open.length ? n === 1 ? 'needs' : 'need' : 'needed'} your choice` : '', r.videos ? `${plural(r.videos, 'video')} left out` : ''].filter(Boolean).join(' · ');
    return item(r.failed ? '#alert' : n && open.length ? '#question' : '#done', moment(r.when), e(about), (r.log ? button('Show log', r.failed ? 'outline' : 'ghost', `data-autolog="${e(r.log)}"`) : '')
      + (open.length ? link('Choose a match', open.length === 1 ? `#match/${encodeURIComponent(open[0].folders[0])}` : '#inbox') : ''), r.failed ? 'warn' : 'muted');
  }));
}

const ticked = row => ticks.get(row.folder) ?? !row.reasons.length;
function duplicates() {
  const rows = state.duplicates, chosen = (rows || []).filter(ticked), looking = job.running && job.title === 'dedupe';
  const top = `<a class="back" href="#library/maintenance">${icon('back')}Maintenance</a>` + head('Duplicate albums', 'All songs of these albums are also in a larger album', rows?.length && !looking ? button(chosen.length ? `Remove ${plural(chosen.length, 'album')}` : 'Choose albums to remove', 'primary', 'data-dedupe', !chosen.length || busy()) : '');
  if (looking) return top + '<p class="muted" role="status">Comparing the albums. This can take some minutes.</p>';
  if (!rows) return top + empty('double', 'Not looked for yet', '“Find duplicate albums” in Maintenance fills this list.', link('Open Maintenance', '#library/maintenance'));
  if (!rows.length) return top + empty('check', 'No duplicate albums', 'No album has all its songs in a larger album.', link('Open Maintenance', '#library/maintenance'));
  return top + waitNote() + `<div class="section">${rows.map(row => {
    const id = `dup ${row.folder}`, open = unfolded.has(id), name = by(row.album, row.artist);
    const line = [row.year || '', plural(row.tracks, 'song'), row.lost.length ? `in place of it: ${row.kept.album}, ${plural(row.kept.tracks, 'song')}` : `all are also in ${row.kept.album}, ${plural(row.kept.tracks, 'song')}`].filter(Boolean).join(' · ');
    const songs = row.songs.map(s => `<div><b>${e(s.title)}</b><span class="${s.kept ? 'muted' : 'warn'}">${e(s.kept ? `${s.quality} here, ${s.kept} there` : `${s.quality}, only here`)}</span></div>`).join('');
    return `<div class="pick"><input class="input" type="checkbox" data-tick="${e(row.folder)}" aria-label="Remove ${e(name)}" ${ticked(row) ? 'checked' : ''}><div class="item open">${art(cover(row))}<div class="text"><b>${e(name)}</b><span class="muted">${e(line)}</span>
      ${row.reasons.length ? `<span class="warn">${e(upper(row.reasons.join('; ')))}</span>` : ''}${row.lost.length ? `<span class="warn">${e(`You would lose: ${list(row.lost)}`)}</span>` : ''}</div><div class="actions">${named(e(name), button(open ? 'Hide songs' : 'Compare songs', 'outline', `data-unfold="${e(id)}" aria-expanded="${open}"`))}</div>${open ? `<div class="inner">${songs}</div>` : ''}</div></div>`;
  }).join('')}</div><p class="muted">Removed files go to the Inbox, under Replaced files. You can restore them from there.</p>`;
}

// The playlist that was checked last. tunedex keeps it, so it can be checked again after an import.
let checked = null;
async function checkPlaylist(file) {
  const before = file?.filename ? {name: file.filename, file} : checked || {name: ''}, mine = checked = {...before, loading: true, error: ''};
  draw();
  let found;
  try { found = await call('/api/playlist', file || {}); } catch (error) { found = {...before, error: error.message}; }
  if (checked === mine) { checked = {...found, loading: false}; draw(); }
}
function playlist() {
  const {name, loading, error, missing, found, change} = checked || {name: '', loading: true};
  const choose = variant => button(missing ? 'Choose another file' : 'Choose file', variant, 'data-choosecsv', loading);
  const top = (title, about, actions = '') => `<a class="back" href="#playlists">${icon('back')}Playlists</a>` + head(title, about, actions);
  const rename = `<form class="tool" data-tool="name"><div>${field('playlist-name', 'Name of the playlist', 'Empty: the name of the file.', `placeholder="${e(name)}"`)}</div><button class="btn" data-variant="outline" ${loading ? 'disabled' : ''}>Change name</button></form>`;
  if (error) return top(e(name || 'Playlist'), '') + note('The playlist cannot be checked', e(error), choose('outline')) + (checked.file || missing ? rename : '');
  if (loading && !missing) return top(e(name || 'Playlist'), '') + waiting('Looking for the songs in your library…');
  if (!missing) return top('Playlist', '') + empty('csv', 'No playlist checked yet', 'Export a playlist from Spotify at <a class="inline" target="_blank" rel="noreferrer" href="https://exportify.net">exportify.net</a>, then choose the CSV file here.', choose('primary'));
  return top(e(name), `${found.length} of ${plural(found.length + missing.length, 'song')} ${found.length === 1 ? 'is' : 'are'} in your library`,
      `<div class="actions">${choose('ghost')}${button('Check again', 'outline', 'data-checkagain', loading)}${change === 'same' ? '' : button(change === 'updated' ? 'Update playlist' : 'Make playlist', 'primary', 'data-makeplaylist', busy() || loading || !found.length)}</div>`)
    + `<div class="progress" aria-hidden="true"><span style="width:${100 * found.length / (found.length + missing.length || 1)}%"></span></div>` + waitNote() + (change === 'same' ? '<p class="muted">The playlist in your library folder is up to date.</p>' : '') + songLists(name, missing, found) + rename;
}
// Which songs of a playlist the library has, lacks, or has under a similar title.
function songLists(name, missing, found) {
  const get = hasKey(), here = new Map(state.albums.flatMap(a => a.songs.map((s, i) => [s.id, [a, s, i]]))), once = songs => [...new Map(songs.map(s => [s.id, s])).values()];
  const lacks = once(missing), close = once(found.filter(s => s.how === 'close title')), sure = found.filter(s => s.how !== 'close title');
  const wantIt = (songs, title, label, variant) => ask({tool: 'download', playlist: true, songs: songs.map(s => s.id), title, art: ''}, label, variant);
  const coming = s => downloads[s.id] && !failed(downloads[s.id]), left = lacks.filter(s => !coming(s) && !requested(s.id));
  const have = (s, about, more = '') => { const [a, song, i] = here.get(s.item) || []; return a ? item(cover(a), song.title, about(a, song), hear(songsIn(a)[i]) + more, 'muted', by(song.title, song.artist || a.artist)) : item('#note', s.title, 'No longer in your library'); };
  return (lacks.length ? noKey() : '')
    + section('Not in your library', '', lacks.map(s => item('#note', by(s.title, s.artist), e(downloads[s.id] ? progress(downloads[s.id]) : s.album), searchFor(s.search) + (get && !coming(s) ? wantIt([s], by(s.title, s.artist), 'Download', 'outline') : ''))),
      get && left.length > 1 ? wantIt(left, `${plural(left.length, 'song')} of ${name}`, `Download all ${left.length}`, 'outline') : '')
    + section('Similar title', 'Listen to check that it is the right song', close.map(s => have(s, a => e(`${by(a.album, a.artist)} · the playlist has “${s.title}” by ${s.artist}`), get && !coming(s) ? wantIt([s], by(s.title, s.artist), 'Download the right one', 'outline') : '')))
    + section('In your library', '', sure.map(s => have(s, (a, song) => `${e(`${by(a.album, a.artist)} · ${song.quality}`)}${song.notes.length ? ' · <span class="warn">Suspect</span>' : ''}`)));
}

// The last result of a task, on a page of its own. `body` and `about` get it.
function result(tool, title, back, doing, none, about, body) {
  const last = state.results?.[tool], runs = job.running && job.title === tool;
  return `<a class="back" href="#${back[0]}">${icon('back')}${back[1]}</a>` + head(title, last && !runs ? `${about(last)} · ${moment(last.when)}` : '')
    + (runs ? `<p class="muted" role="status">${doing}</p>` : last ? body(last) : empty(TOOLS[tool], 'No result yet', none, link(`Open ${back[1]}`, `#${back[0]}`)));
}
const MAINTENANCE = ['library/maintenance', 'Maintenance'];
const few = names => names.length > 5 ? `${names.slice(0, 4).join(', ')} and ${names.length - 4} more` : list(names);
// By the kinds of check.py. Those without a text are under "Needs attention".
const WARNINGS = {
  'no MusicBrainz match (imported as-is)': ['No match', 'Imported with the tags of the files. “Wrong match?” on the album finds its release.'],
  'cover under 1000 px': ['Small cover', 'The picture is less than 1000 pixels wide or high'], 'no synced lyrics': ['No lyrics that follow the song', '“Get lyrics” in Maintenance looks for them'],
  'probably upsampled, or made from a lossy file': null, 'albums missing tracks': null,
  'albums sharing tracks with another album of the same artist': ['Songs that are on two albums', '“Find duplicate albums” in Maintenance lists the albums that you can remove'],
  'albums holding the same track more than once': ['The same song more than once', 'In the same version, on one album'], 'albums with live tracks': ['Live songs', '']};
function checkedLibrary() {
  return result('check', 'Check of the library', MAINTENANCE, 'Checking the library. This can take some minutes.', '“Check the library” in Maintenance fills this list.', r => `${plural(r.checked, 'song')} checked`, r => {
    const folders = new Map(state.albums.map(a => [a.folder, a])), names = new Map(state.albums.map(a => [`${a.artist} - ${a.album}`, a])), open = a => a ? link('Open album', `#album/${a.id}`, 'ghost') : '';
    // A warning about an album is "NAME: what", one about a song has its file. Those become a row for each album.
    const ofAlbum = ({text}) => { const at = [...text.matchAll(/: /g)].map(m => m.index).find(at => names.has(text.slice(0, at))), a = names.get(text.slice(0, at)); return a ? item(cover(a), by(a.album, a.artist), e(upper(text.slice(at + 2).split(', `tunedex')[0])), open(a)) : item('', text, ''); };
    const ofSongs = rows => Object.entries(Object.groupBy(rows, w => w.path.split('/').slice(0, -1).join('/'))).map(([folder, songs]) => {
      const a = folders.get(`${state.library}/${folder}`), title = path => path.split('/').pop().replace(/\.\w{2,4}$/, '').replace(/^[\d-]+ - /, ''), sizes = [...new Set(songs.map(w => w.text).filter(Boolean))];
      return item(a ? cover(a) : '', a ? by(a.album, a.artist) : folder || 'Library folder', e([a && songs.length === a.songs.length ? 'All songs' : few(songs.map(w => title(w.path))), few(sizes).replace(/(\d)x(\d)/g, '$1 × $2')].filter(Boolean).join(' · ')), open(a)); });
    const kinds = Object.entries(Object.groupBy(r.warnings, w => w.kind)).filter(([kind]) => WARNINGS[kind] !== null);
    const {word = 0, line = 0, plain = 0, none = 0} = r.lyrics, other = r.warnings.some(w => WARNINGS[w.kind] === null);
    return `<p class="muted">Lyrics: ${word} word by word, ${line} line by line, ${plain} without times, ${none} without lyrics.${other ? ' Suspect and missing songs are under <a class="inline" href="#library/attention">Needs attention</a>.' : ''}</p>`
      + (kinds.map(([kind, rows]) => { const [title, about] = WARNINGS[kind] || [upper(e(kind)), '']; return section(title, about, rows[0].path === null ? rows.map(ofAlbum) : ofSongs(rows)); }).join('')
      || empty('check', 'Nothing to improve', 'Every song has its match, a large cover and lyrics that follow it.'));
  });
}
function compared() {
  return result('diff', 'Comparison', MAINTENANCE, 'Reading the tags of both folders. This can take some minutes.', '“Compare with another folder” in Maintenance fills this list.', r => `With ${e(r.other)}`, r => {
    const album = a => item(null, a.name, `${plural(a.tracks, 'song')} · ${e(a.quality)}`), better = best => r.better.filter(a => a.best === best).map(a => item(null, a.name, `${e(a.first)} here, ${e(a.second)} there`));
    const lacks = (where, songs) => songs.length ? `Only ${where}: ${few(songs)}` : '';
    return section('Only in the other folder', '', r.only_second.map(album)) + section('Only in your library', '', r.only_first.map(album))
      + section('Not the same songs', 'Both have the album', r.missing.map(a => item(null, a.name, e([lacks('on the other side', a.first), lacks('in your library', a.second)].filter(Boolean).join(' · ')))))
      + section('Better in the other folder', '', better('second')) + section('Better in your library', '', better('first'))
      || empty('check', 'No difference', 'Both have the same albums, with the same songs in the same quality.');
  });
}
function recommended(at) {
  return result('listenbrainz', 'Playlists from ListenBrainz', ['playlists', 'Playlists'], 'Asking ListenBrainz for your playlists.', '“Playlists from ListenBrainz” makes them.', r => plural(r.playlists.length, 'playlist'), r => {
    const one = r.playlists[at] || r.playlists[0];
    if (!one) return empty('library', 'ListenBrainz has no playlists for you now', 'It makes them from time to time, once it knows some weeks of your listening.');
    return tabs('Playlists', r.playlists.map((p, i) => [p.name, `#playlists/listenbrainz/${i}`, e(p.name), `${p.found.length}/${p.found.length + p.missing.length}`]), one.name) + waitNote()
      + (one.file ? '' : '<p class="muted">No playlist was made: none of its songs is in your library.</p>') + songLists(one.name, one.missing, one.found);
  });
}

// The searches that run and wait, then the downloads, then the folders that still grow.
function onTheWay() {
  const asked = (request, status, actions) => item(request.art || '', request.title || 'Download', status, actions);
  const send = request => `data-stop="${e(JSON.stringify(request))}"`;
  const searches = [...(job.request && !isImport(job.request) ? [asked(job.request, `${icon('running')}Searching Soulseek${job.request.tool === 'better' ? ' for a better copy' : ''}`, button(job.stopping ? 'Stop at once' : 'Stop', 'outline', send(job.request)))] : []),
    ...queued().filter(request => !isImport(request)).map(request => asked(request, `${icon('queued')}In the queue`, button('Remove from queue', 'outline', send(request))))];
  return [...(downloads.error ? [] : Object.entries(downloads)).filter(([, d]) => ['active', 'checking'].includes(d.state)).map(([id, d]) => { const {title, art} = shownDownload(id, d); return item(art, title, e(progress(d)),
      d.state === 'active' ? `<div class="progress" role="progressbar" aria-label="${e(title)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${d.percent}"><span style="width:${d.percent}%"></span></div>` : ''); }), ...searches,
    ...state.waiting.filter(w => w.downloading).map(w => item('', w.name, `Still downloading<br>${e(w.path)}`))];
}

function country(code) {
  if (code === 'XW') return 'Worldwide';
  if (code === 'XE') return 'Europe';
  try { return new Intl.DisplayNames('en', {type: 'region'}).of(code); } catch { return code; }
}

// ---- Settings
const field = (id, label, hint = '', more = '') => `<div class="field"><label for="${id}">${label}</label><input type="text" id="${id}" ${more}>${hint && `<p class="muted">${hint}</p>`}</div>`;
const choice = (id, label, options, hint) => `<div class="field"><label for="${id}">${label}</label><select id="${id}">${options.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select><p class="muted">${hint}</p></div>`;
const part = (title, about, fields) => `<section class="about"><div><h2>${title}</h2><p class="muted">${about}</p></div><div class="panel">${fields}</div></section>`;
const secret = (id, label, saved, yes, no) => field(id, label, saved ? yes : no, `autocomplete="off" ${saved ? 'placeholder="••••••••••••"' : ''}`).replace('type="text"', 'type="password"');
const folders = (more = '') => field('set-library', 'Library folder', `tunedex ties its records to this path, so do not rename the folder later.${more}`, 'required')
  + '<div class="field"><label for="set-source">Source folders</label><textarea class="textarea" id="set-source" rows="1"></textarea><p class="muted">Where the album folders to import are. One folder per line.</p></div>';
const services = ({slskd_key: slskd, genius_token: token}, check = '', forget = () => '') => secret('set-slskd_key', 'slskd API key', slskd, 'A key is saved. Type a new one to replace it.', 'Downloads from Soulseek. docs/soulseek.md tells how to make one.') + forget('slskd_key', 'Delete the key')
  + field('set-slskd_url', 'slskd address', 'Leave it as it is if slskd runs on this computer.', 'placeholder="http://127.0.0.1:5030"') + check
  + secret('set-genius_token', 'Genius token', token, 'A token is saved. Genius is the last source of lyrics.', 'Adds Genius as the last source of lyrics.') + forget('genius_token', 'Delete the token');
const byItself = (timer = true) => `<label class="toggle"><span><b>Import new folders by themselves</b><span class="muted">${timer ? 'Every 5 minutes, sure matches only. Folders wait until nothing new arrived for half an hour.' : 'This needs systemd, which is not here.'}</span></span><input class="input" type="checkbox" role="switch" id="set-auto" ${timer ? '' : 'disabled'}></label>`;
const slskdCheck = () => `<div class="actions">${button('Check slskd', 'outline', 'data-check-slskd')}</div>`;
const programs = () => part('Programs', 'tunedex uses them for some of its work.', (state.programs.map(({name, without}) => `<div><b>${e(name)} is not installed</b><p class="muted">Without it: ${e(without).replace(/`([^`]+)`/g, '<code>$1</code>')}.</p></div>`).join('') || '<p class="muted">All of them are installed.</p>')
  + `<div class="actions">${button('Check again', 'outline', 'data-refresh')}</div>`);
// While there is no library: in place of every page. The form is the one of Settings.
function setup() {
  return head('Set up tunedex', 'Only the library folder is needed. You can change everything later in Settings.') + `<form id="settings" style="display:contents">
    ${part('Folders', 'Where your music is and where new music arrives.', folders(' If it is not there yet, the first import makes it.') + byItself(state.setup.timer))}
    ${part('Connections', 'Optional services. Saved keys are never shown.', services(state.settings.values, slskdCheck()))}
    ${programs()}
    <div class="head"><div><p class="muted">Will be saved in ${e(state.settings.path)}</p></div><button class="btn">Save</button></div></form>`;
}
function general() {
  const {slskd_key: slskd} = state.settings.values;
  return `<form id="settings" style="display:contents">
    ${part('Folders', 'Where your music is and where new music arrives.', folders()
      + field('set-old', 'Old library', 'The library that this one replaces. Sets up the “Left to rebuild” filter in Library.', 'placeholder="Not set"')
      + byItself())}
    ${part('What to keep', 'Used when a song or album exists in several versions.', choice('set-keep', 'Version of a song', [['', 'No preference'], ['explicit', 'Explicit (album version)'], ['clean', 'Clean'], ['radio', 'Radio edit']], 'For missing songs and duplicate albums.')
      + choice('set-prefer', 'Edition of an album', [['', 'Default (the larger edition)'], ['deluxe', 'The larger edition'], ['standard', 'The standard edition']], 'For duplicate albums.'))}
    ${part('Phone', 'A smaller copy of the library. “Copy for the phone” in Library, under Maintenance, makes it.', field('set-phone', 'Phone folder', 'Where the copy is kept, on this computer or a disk. It must be there already, and must not be in the library or a source folder.', 'placeholder="Not set"')
      + choice('set-phone_quality', 'Quality', [['', 'Opus 160 (about 70 MB an hour)'], ['opus-96', 'Opus 96 (smallest)'], ['opus-128', 'Opus 128'], ['opus-192', 'Opus 192'], ['opus-256', 'Opus 256'], ['mp3-320', 'MP3 320 (for old players)'], ['flac-16', 'FLAC, 16-bit (no loss for CD quality)'], ['original', 'The original files']], 'Another quality makes the songs again. Lossy songs are always copied as they are.'))}
    ${part('Connections', 'Optional services. Saved keys are never shown.', services(state.settings.values, slskdCheck(), (name, label) => state.settings.values[name] ? `<div>${button(label, 'ghost', `data-tone="danger" data-forget="${name}"`, busy())}</div>` : '')
      + (slskd ? choice('set-clear_downloads', 'Clear imported downloads', [['', 'Only by hand'], ['yes', 'After each import']], 'Moves Soulseek downloads whose songs are all in the library to the trash, also those of earlier imports, and takes them off the list of slskd. By hand: in Library, under Maintenance.') : '')
      + field('set-listenbrainz_user', 'ListenBrainz name', 'Your user name there, not a token. For “Playlists from ListenBrainz” in Playlists.', 'placeholder="Not set" autocomplete="off"'))}
    ${programs()}
    <div class="head save ${edited.size ? 'unsaved' : ''}"><div><p class="muted">${edited.size ? '<b>Unsaved changes</b>' : `Saved in ${e(state.settings.path)} · tunedex ${e(state.version)}`}</p></div><button class="btn" ${busy() ? 'disabled' : ''}>Save</button></div></form>`;
}
// The form of a command: its tick boxes and fields are `<id>-<option>`.
const TOOLS = {check: 'checkup', missing: 'gaps', dedupe: 'double', lyrics: 'lyrics', tags: 'tags', backup: 'archive', unzip: 'unpack', phone: 'phone', clear: 'clean', diff: 'compare', playlist: 'csv', listenbrainz: 'radio', smart: 'smart'};
const tool = (id, title, about, options, label, more = '') => `<form class="tool" data-tool="${id}">${icon(TOOLS[id])}<div><h3>${title}</h3><p class="muted">${about}</p>${options.length ? `<div class="options">${options.map(([name, text]) => `<label><input class="input" type="checkbox" id="${id}-${name}"> ${text}</label>`).join('')}</div>` : ''}${named(title, more)}</div>
  ${named(title, `<button class="btn" data-variant="outline" ${busy() ? 'disabled' : ''}>${label}</button>`)}</form>`;
const rare = (id, ...fields) => `<details class="more" data-fold="${id}" ${unfolded.has(id) ? 'open' : ''}><summary>More options</summary><div class="pair">${fields.join('')}</div></details>`;
const versions = [['', 'As in Settings'], ['explicit', 'Explicit'], ['clean', 'Clean'], ['radio', 'Radio edit']];
const isBackup = ({name}) => name.endsWith('.zip'), ofLibrary = file => isBackup(file) || /^missing\.(csv|m3u8)$/.test(file.name);
const files = (which, about) => section('Files made here', about, state.files.filter(which).map(file => { const {name, when} = file, backup = isBackup(file); return item(backup ? '#archive' : /\.m3u8?$/.test(name) ? '#playlists' : '#file', backup ? `Backup of ${day(when)}` : name, e(backup ? `Library database, import history and your marks · ${name}` : /\.m3u8?$/.test(name) ? 'Playlist' : name === 'missing.csv' ? 'List of missing songs' : 'List of songs'),
  (backup ? button('Restore', 'outline', `data-unzip="${e(name)}"`, busy()) : '') + `<a class="btn" data-variant="outline" download="${e(name)}" href="/file?name=${encodeURIComponent(name)}">${labelled('Download')}</a>`); }));
const RESULTS = {dedupe: '#library/duplicates', check: '#library/checked', diff: '#library/compared', listenbrainz: '#playlists/listenbrainz'};
const lastOf = tool => state.results?.[tool] ? ` <a class="inline" href="${RESULTS[tool]}">See the last result</a>` : '';
const maintenance = () => section('Checks', 'What is wrong, missing or double', [
  tool('check', 'Check the library', 'Tests every file and its tags, volume, cover, lyrics and audio quality. Changes nothing.' + lastOf('check'), [...(state.unchecked ? [['unchecked', `Only the sound of ${plural(state.unchecked, 'song')} not checked yet`]] : []), ['fast', 'Skip the audio test (faster)']], 'Check'),
  tool('missing', 'Find missing songs', 'Lists the songs that your albums lack. Changes nothing in the library.', [['live', 'Also live songs'], ['no-fingerprint', 'Match by title and length only (faster)'], ['m3u', 'Make a playlist file']], 'Find', rare('missing', choice('missing-keep', 'Version of a song, this time', versions, 'If you have this version, the others are left out.'))),
  tool('dedupe', 'Find duplicate albums', 'Lists the albums whose songs are all in a larger album. You choose which ones to remove.', [['no-fingerprint', 'Do not compare the sound']], 'Find', rare('dedupe', choice('dedupe-keep', 'Version never to lose', versions, ''), choice('dedupe-prefer', 'Edition to keep', [['', 'As in Settings'], ['deluxe', 'The larger edition'], ['standard', 'The standard edition']], ''))),
  tool('lyrics', 'Get lyrics', 'Looks for the lyrics of every song, with a time for each word if possible. Takes only lyrics that are sure to be right.', [['force', 'Also check songs that have them'], ['dry-run', 'Only say what would change']], 'Get lyrics', rare('lyrics', field('lyrics-lyrics-jobs', 'Songs at the same time', 'The lyrics sites limit requests, so keep it low.', 'inputmode="numeric" pattern="[1-9][0-9]?" placeholder="4"'))),
  tool('tags', 'Get tags', 'Takes the tags of every album from MusicBrainz again: names, dates, genres, and credits such as composers, producers and performers. Replaces tags that you changed by hand. Lyrics, covers and folders stay.', [['dry-run', 'Only say what would change']], 'Get tags')])
  + section('Copies', 'Of the library, or to compare it with', [
  tool('backup', 'Back up', 'Saves the library database, the import history and your marks. Your music and settings are not in it.', [], 'Back up'),
  tool('unzip', 'Restore a backup from a file', 'For a backup that you keep elsewhere, such as on another disk. Those made here are below.', [], 'Restore', field('unzip-path', 'Backup', 'Only use backups that you made.', 'placeholder="/mnt/…/tunedex-backup.zip" required')),
  tool('phone', 'Copy for the phone', state.settings.values.phone ? `Brings the copy in ${e(state.settings.values.phone)} up to date, with your playlists. Only new and changed songs are made.` : 'Keeps a smaller copy of the library. Choose its folder in Settings first.', [['push', 'Then send it to the phone by USB'], ['dry-run', 'Only say what would change']], 'Make'),
  ...(hasKey() ? [tool('clear', 'Clear imported downloads', 'Moves the Soulseek downloads whose songs are all in the library to the trash, and takes them off the list of slskd. Other files in your source folders, such as torrents, stay.', [['dry-run', 'Only say what would go']], 'Clear')] : []),
  tool('diff', 'Compare with another folder', 'Shows what differs between this library and another one. Changes nothing.' + lastOf('diff'), [], 'Compare', field('diff-other', 'Other folder', '', 'placeholder="/home/…" required'))])
  + files(ofLibrary, 'Backups and lists of missing songs');
const playlistTools = () => section('New playlists', '', [
  tool('playlist', 'Check a playlist from Spotify', 'Shows which of its songs are in your library, to hear them, download the others or make the playlist. Export it at <a target="_blank" rel="noreferrer" href="https://exportify.net">exportify.net</a>, then choose the CSV file here. <a class="inline" href="#playlists/checked">See the last one</a>', [], 'Choose file'),
  tool('listenbrainz', 'Playlists from ListenBrainz', (state.settings.values.listenbrainz_user ? 'Makes the playlists that ListenBrainz has for you now, from the songs in your library. The lists of the songs that you lack are in “Files made here”.' : 'Makes the playlists that ListenBrainz has for you now. Enter your ListenBrainz name in Settings first.') + lastOf('listenbrainz'), [['yes', 'Also replace a playlist of mine that has the same name']], 'Make'),
  tool('smart', 'Smart playlists', 'Songs of the last 30 days, 24-bit songs and one list for each genre. They stay up to date after each import, until you delete them from the library folder.', [], 'Make')])
  + files(file => !ofLibrary(file), 'Playlists, and lists of the songs that you lack');

// ---- Drawing
const route = () => { const [page, ...rest] = (location.hash.slice(1) || 'library').split('/'); return [Object.hasOwn(pages, page) ? page : 'library', rest.length ? decodeURIComponent(rest.join('/')) : undefined]; };
let shown = '', place = '', from = '#library';
const seen = {};  // How far each page was scrolled.
// A redraw may replace elements: not while the person presses a button, or has a menu or a list of choices open.
let pressed = false, choosing = 0, late = false;
const holding = () => pressed || morphing || document.querySelector('#view .menu[open]') || (document.activeElement?.tagName === 'SELECT' && $('view').contains(document.activeElement) && Date.now() < choosing);
function release() { if (late && !holding()) { late = false; draw(); } }
// ---- Motion. It shows what changed. None with reduced motion, and none for what the keyboard does often.
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const move = (el, frames, duration, more) => el && !still() ? el.animate(frames, {duration, easing: 'cubic-bezier(.2,0,0,1)', ...more}).finished.catch(() => {}) : undefined;
const spot = el => el?.getBoundingClientRect();
// The mark of the chosen tab or section slides from where it was.
function glide(now, was, down = false) {
  const is = spot(now);
  if (is && was && !typed) move(now, [{transformOrigin: '0 0', transform: down ? `translateY(${was.top - is.top}px)` : `translateX(${was.left - is.left}px) scaleX(${was.width / is.width})`}, {transformOrigin: '0 0', transform: 'none'}], 200, {pseudoElement: '::before'});
}
// A row that the person takes off the list closes first. A row of a list only: not a notice on an album.
async function close(row) {
  if (row?.matches('.item')) await move(row, [{height: `${row.offsetHeight}px`, overflow: 'clip'}, {height: 0, paddingBlock: 0, marginBottom: '-12px', borderWidth: 0, opacity: 0, overflow: 'clip'}], 180);
}
// Between the lists and an album its cover moves, and nothing else. Redraws wait: they would end it.
let morphing = null;
async function go(from, to) {
  const album = address => address.match(/^#album\/\d+$/)?.[0], id = album(from) || album(to);
  const find = () => [...document.querySelectorAll(`#view .top>.art, #view a[href="${id}"] .art`)].find(el => spot(el).bottom > 0 && spot(el).top < innerHeight);
  const old = id && !album(from) !== !album(to) && document.startViewTransition && !still() && find();
  if (!old) return draw();
  let now, around;
  old.style.viewTransitionName = 'cover';
  const mine = morphing = document.startViewTransition(() => {
    old.removeAttribute('style');
    draw();
    now = find();
    if (!now) return;
    now.style.viewTransitionName = 'cover';
    around = [now.closest('.group'), now.closest('.tile')].filter(Boolean);
    for (const el of around) el.style.contentVisibility = 'visible'; // What is new is skipped until its first frame, and has no picture then.
  });
  mine.ready.catch(() => {}); // The next one may cut it short.
  try { await mine.finished; } finally { for (const el of [now, ...around || []]) el?.removeAttribute('style'); if (morphing === mine) { morphing = null; release(); } }
}
function draw() {
  if (away) {
    $('activity').hidden = true;
    const html = '<h1 class="sr-only">tunedex</h1>' + empty('alert', 'tunedex is not running', 'Start it again with “tunedex ui”. This page comes back by itself.', button('Try again', 'outline', 'data-refresh'));
    if (shown !== html) $('view').innerHTML = shown = html;
    return;
  }
  if (!state) return;
  const [page, rest] = route(), here = {album: 'library', rematch: 'library', match: 'inbox'}[page] || page, moved = place !== (location.hash || '#library');
  const inbox = state.setup ? 0 : arrived().length + onTheWay().length + broken().length + importRows().length + stuck().length;
  const nav = state.setup ? '' : Object.entries(SECTIONS)
    .map(([id, name]) => [id, name, {library: state.albums.length, inbox}[id] || ''])
    .map(([id, name, count]) => `<a href="#${id}" ${id === here ? 'aria-current="page"' : ''}>${icon(id)}<span>${name}</span><small>${count}</small></a>`).join('');
  const section = spot($('nav').querySelector('[aria-current]'));
  if ($('nav').dataset.now !== nav) keepFocus(() => { renew($('nav'), $('nav').dataset.now = nav); if (moved) glide($('nav').querySelector('[aria-current]'), section, true); });
  if (!moved && holding()) { late = true; return; }
  if (moved) {
    seen[place] = scrollY;
    if (location.hash === '' || location.hash.startsWith('#library')) from = location.hash || '#library';
  }
  if (state.setup || page === 'settings') { for (const [k, v] of Object.entries({auto: state.settings.auto, ...state.settings.values})) if (!['genius_token', 'slskd_key', ...(state.setup ? ['old', 'keep', 'prefer'] : [])].includes(k) && (form[`set-${k}`] === undefined || moved && !edited.has(`set-${k}`))) form[`set-${k}`] = v; }
  form.group ??= 'artist'; form.which ??= 'all'; form['check-unchecked'] ??= true;
  const html = state.setup ? setup() : pages[page](rest);
  const chosen = () => $('view').querySelector('nav.tabs [aria-current]'), tab = moved ? chosen() : null, bar = tab?.parentElement.ariaLabel, was = spot(tab);
  if (html !== shown || moved) keepFocus(() => {
    const whole = moved || !shown;
    if (whole) $('view').innerHTML = html; else renew($('view'), html);
    shown = html;
    for (const [id, value] of Object.entries(form)) { const input = $(id); if (input?.type === 'checkbox') input.checked = value; else if (input && input.value !== value) input.value = value; }
    if (whole) $('view').querySelectorAll('.tabs [aria-current]').forEach(tab => { tab.parentElement.scrollLeft = tab.offsetLeft - tab.parentElement.offsetLeft - 40; });
    if (was && chosen()?.parentElement.ariaLabel === bar) glide(chosen(), was);
  });
  if (moved) {
    const first = !place, left = place, deeper = /^#(album|rematch|match)\b/.test(place), top = deeper && seen[location.hash || '#library'] || 0;
    place = location.hash || '#library';
    document.title = `${$('view').querySelector('h1')?.textContent || 'tunedex'} · tunedex`;
    if (!first) { scrollTo(0, top); (deeper && [...$('view').querySelectorAll('a:not([tabindex])')].find(a => a.getAttribute('href') === left) || $('view')).focus({preventScroll: true}); }
    if (page === 'discover' && !state.setup) loadMusic();
    if (location.hash === '#inbox/folders' && !state.setup) loadImported();
    if (location.hash === '#playlists/checked' && !state.setup && !checked?.loading) checkPlaylist(); // The library may have changed.
  }
}
// A redraw makes new elements: give the focus back to the one that stands for the old one.
const sign = el => el.id || JSON.stringify([{...el.dataset, now: ''}, el.getAttribute('href')]);
const twin = (tag, signed) => [...document.querySelectorAll(tag)].find(el => sign(el) === signed);
function keepFocus(change) {
  const old = document.activeElement, before = old && sign(old), at = old?.selectionStart;
  change();
  if (!old || old === document.body || old === document.activeElement) return; // One that was moved lost it too.
  const now = old.isConnected ? old : twin(old.tagName, before);
  if (!now) return $('view').focus({preventScroll: true}); // It is gone: go on from the page, not from its start.
  now.focus({preventScroll: true});
  if (at != null && now.setSelectionRange) try { now.setSelectionRange(at, at); } catch {} // Not every input has a caret.
}
// Writes only what differs: what stays keeps its focus, its picture and its animation.
function renew(box, html) {
  const next = document.createElement('template');
  next.innerHTML = html;
  merge(box, next.content);
}
// What an element is about: a row that goes must not turn into the one below it.
const subject = el => el.nodeName + (el.nodeType !== 1 ? '' : el.id || (el.matches('a,button') ? sign(el) : el.querySelector('h1,h2,h3,b')?.textContent ?? ''));
function merge(box, next) {
  const old = [...box.childNodes], now = [...next.childNodes];
  let from = 0, end = 0;
  while (from < old.length && from < now.length && old[from].isEqualNode(now[from])) from++;
  while (end < old.length - from && end < now.length - from && old.at(-1 - end).isEqualNode(now.at(-1 - end))) end++;
  const some = Map.groupBy(old.slice(from, old.length - end), subject), stay = now.slice(from, now.length - end).map(node => [node, some.get(subject(node))?.shift()]);
  for (const gone of [...some.values()].flat()) gone.remove(); // First, so that what stays does not have to move.
  let at = box.childNodes[from] || null;
  for (const [node, here] of stay) {
    if (here && !here.isEqualNode(node)) change(here, node);
    if (here && here === at) at = at.nextSibling; else box.insertBefore(here || node, at);
  }
}
function change(old, now) {
  if (old.nodeType !== 1) { old.nodeValue = now.nodeValue; return; }
  for (const {name} of [...old.attributes]) if (!now.hasAttribute(name)) old.removeAttribute(name);
  for (const {name, value} of now.attributes) if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  if (old.type === 'checkbox') old.checked = now.checked; // Once ticked by hand, it no longer follows the attribute.
  merge(old, now);
}
const DOING = {Import: 'Importing', check: 'Checking the library', missing: 'Finding missing songs', dedupe: 'Finding duplicate albums', lyrics: 'Getting lyrics', tags: 'Getting tags from MusicBrainz', playlist: 'Making a playlist',
  smart: 'Making playlists', clear: 'Clearing imported downloads', listenbrainz: 'Making playlists from ListenBrainz', phone: 'Making the copy for the phone', diff: 'Comparing', backup: 'Backup', remove: 'Removing an album', restore: 'Restoring old files', delete: 'Deleting old files', rematch: 'Changing the match', 'Audio analysis': 'Checking the sound'};
let closed = false, doing = {};  // The box of a finished task was closed; what the task is about, if this page started it.
let shownLog = null, oldLog = null;  // The log on the screen; that of an automatic import, while it is open.
let told = '';
// tunedex sends only the new lines of a log that the page has. `end`: how many lines that log has.
function takeJob(now) {
  const start = job.end - job.lines.length, more = now.number === job.number && now.first >= start && now.first <= job.end;
  now.end = now.first + now.lines.length;
  if (more) now.lines = [...job.lines.slice(0, now.first - start), ...now.lines].slice(-2000);
  drawJob(now);
}
const stopWord = () => job.stopping ? 'Stop at once' : queued().length ? 'Stop all' : 'Stop';
function drawJob(now) {
  job = now;
  if (job.running) closed = false;
  const what = DOING[job.title] || (job.request || /download|better|repair/i.test(job.title) ? 'Searching Soulseek' : job.title), queue = queued().length;
  const who = job.request?.title || (doing.title === job.title && doing.who), albums = importing(),
    done = job.total ? `${job.done} of ${plural(job.total, job.unit || 'song')}` : '',
    count = job.after ? [AFTER[job.after], done].filter(Boolean).join(', ') : albums.length ? `${albums.filter(a => a.step in ENDS).length} of ${plural(albums.length, 'album')}` : done;
  const end = job.running ? '' : job.stopping ? 'Stopped' : job.failed && job.reason ? job.reason : troubled() ? `Finished with ${plural(troubled(), 'problem')}` : job.failed ? 'Finished with problems, see the log' : 'Finished';
  const news = job.title && !closed ? `${what}${who ? `, ${who}` : ''}: ${end || 'started'}` : '';
  if (news && news !== told) $('live').textContent = told = news;
  const html = starting && !job.running ? `<div><p class="what">${icon('running')}Starting…</p></div><div></div>` : !job.title || closed ? '' : `<div><p class="what">${icon(job.running ? 'running' : job.failed || troubled() ? 'alert' : job.stopping ? 'stop' : 'done')}${e(what)}</p> ${who ? `<p class="who">${e(who)}</p>` : ''}
    <p class="${!job.running && job.failed ? 'warn' : 'muted'} queue">${job.running && job.stopping ? 'Stopping' : [job.running ? count : end, queue ? `${queue} more in the queue` : ''].filter(Boolean).join(' · ')}</p></div>
    <div>${job.running ? button(stopWord(), 'outline', 'data-stop') : ''}${!job.running && troubled() ? button('Show problems', 'outline', 'data-problems') : ''}${button('Show log', !job.running && job.failed && !troubled() ? 'outline' : 'ghost', 'data-log')}${job.running ? '' : button('Close', 'ghost', 'data-done')}</div>`;
  const box = $('activity');
  box.hidden = !html || away; box.toggleAttribute('data-running', job.running);
  if (box.dataset.now !== html) keepFocus(() => { renew(box, box.dataset.now = html); });
  const stop = $('log').querySelector('[data-stop]');
  stop.hidden = !job.running || oldLog != null; renew(stop, labelled(stopWord()));
  if ($('log').open) drawLog();
}
function drawLog() {
  const log = oldLog ?? job.lines.join('\n'), lines = $('lines');
  $('log-about').textContent = oldLog == null ? 'What tunedex is doing, line by line' : 'What this automatic import did';
  if (shownLog === log) return;
  const end = lines.scrollHeight - lines.scrollTop - lines.clientHeight < 40, picked = getSelection();
  // Only the new lines are added: a selection in the others stays.
  if (shownLog && log.startsWith(shownLog)) lines.append(...colored((shownLog.match(/\x1b\[[\d;]*m/g)?.at(-1) || '') + log.slice(shownLog.length)));
  else if (!picked.isCollapsed && lines.contains(picked.anchorNode) && job.running && oldLog == null) return; // Old lines were dropped: draw it once nothing is selected.
  else lines.replaceChildren(...colored(log));
  shownLog = log;
  if (end) lines.scrollTop = lines.scrollHeight;
}
// Terminal colors as spans: the codes of "\x1b[1;32m" become the classes a1 and a32. A reset has no style.
const colored = text => text.split(/\x1b\[([\d;]*)m/).reduce((spans, part, i, parts) => {
  if (i % 2 || !part) return spans; // A code, or nothing between two.
  const span = document.createElement('span');
  span.className = (parts[i - 1] ?? '').split(';').map(code => `a${+code}`).join(' ');
  span.textContent = part;
  spans.push(span);
  return spans;
}, []);
function openLog() { if (!$('log').open) $('log').showModal(); drawLog(); $('lines').scrollTop = $('lines').scrollHeight; }
function openSpectrum(path) {
  const s = state.suspects.find(s => s.path === path);
  if (!s) return;
  const rate = parseFloat(s.quality.split('/')[1]) || 44.1, cut = stops(s.notes), box = $('spectrum');
  const about = !cut ? `${upper(s.notes.join('; '))}.` : `${cut < rate / 4 * 1.05 ? 'The top half is empty: the' : 'The'} sound stops at ${cut} kHz, but a ${rate} kHz file has room up to ${rate / 2} kHz. It was probably ${/lossy/.test(s.notes.join()) ? 'made from a lossy file' : 'converted from a smaller file'}, so it takes more space without sounding better.`;
  box.innerHTML = `<header><h2 id="spectrum-title">Spectrum of “${e(s.title)}”</h2><p class="muted">Up to a minute of the song. Height is pitch, brightness is loudness.</p></header>
    <div class="plot"><div><span>${rate / 2} kHz</span><span>${rate / 4} kHz</span><span>0</span></div><p class="muted" role="status">Drawing the spectrum…</p><img alt="" src="/spectrum?path=${encodeURIComponent(path)}"></div><p>${e(about)}</p>
    <footer>${button('Close', 'ghost', 'data-close')}${s.ok ? '' : button('It’s fine', 'outline', `data-ok="${e(path)}"`)}${searchFor(s.search)}${hasKey() ? copyOf(s) : ''}</footer>`;
  box.showModal();
}

// Asks before something that is hard to undo. True if the person agrees.
function sure(title, about, label, tone = 'primary') {
  const box = $('ask');
  box.innerHTML = `<header><h2 id="ask-title">${e(title)}</h2><p class="muted" id="ask-about">${e(about)}</p></header><footer>${button('Cancel', 'outline', 'data-close')}${button(label, tone === 'danger' ? 'outline' : tone, `data-yes ${tone === 'danger' ? 'data-tone="danger"' : ''}`)}</footer>`;
  box.returnValue = '';
  box.showModal();
  return new Promise(resolve => box.addEventListener('close', () => resolve(box.returnValue === 'yes'), {once: true}));
}
const IMPORT = [['dry-run', 'Preview only', 'Shows what would happen in the log. Changes nothing.'], ['fingerprint', 'Also match by sound', 'Helps with badly tagged files. Slower.'], ['partial', 'The folders hold only some songs of each album', 'Missing songs do not count against a match.'],
  ['no-lyrics', 'Do not look for lyrics', ''], ['no-check', 'Do not check the new songs afterwards', ''], ['move', 'Move the files instead of copying them', 'They leave the source folder, so torrents stop sharing them.'], ['force', 'Replace albums that are already in the library', 'The old files go to Replaced files.'],
  ['notify', 'Tell me when it is done', 'With a notification on the desktop.']];
function setImport(values) {
  Object.keys(form).filter(k => k.startsWith('import-')).forEach(k => delete form[k]);
  for (const [k, v] of Object.entries(values)) form[`import-${k}`] = v;
}
function openOptions() {
  const box = $('options'), before = options('import'), all = ready();
  box.innerHTML = `<header><h2 id="options-title">Import options</h2><p class="muted">For the next import only</p></header><div class="checks">${IMPORT.map(([id, title, about]) => `<label><input class="input" type="checkbox" id="import-${id}" ${before[id] ? 'checked' : ''}><b>${title}</b>${about && `<span class="muted">${about}</span>`}</label>`).join('')}</div>${field('import-lyrics-jobs', 'Songs at the same time, for lyrics', 'The lyrics sites limit requests, so keep it low.', `inputmode="numeric" pattern="[1-9][0-9]?" placeholder="4" value="${e(before['lyrics-jobs'])}"`)}
    <footer>${button('Cancel', 'ghost', 'data-close')}${button('Keep for the next import', all.length ? 'outline' : 'primary', 'data-yes')}${all.length ? button(all.length === 1 ? 'Import 1 album' : `Import all ${all.length}`, 'primary', `data-yes data-import="${e(JSON.stringify(all.flatMap(w => w.folders)))}"`) : ''}</footer>`;
  box.returnValue = '';
  box.showModal();
  box.addEventListener('close', () => { if (box.returnValue !== 'yes') setImport(before); draw(); }, {once: true});
}
async function openSongs(id) {
  const g = disco.groups.find(g => g.id === id), mine = group = {g, artist: disco.artist.name, list: null, error: ''};
  drawSongs(); $('songs').showModal();
  try { mine.list = await call('/api/editions', {album: id}); } catch (error) { mine.error = error.message; }
  if (group === mine) drawSongs();
}
function drawSongs(at = 0) {
  const {g, artist, list, error} = group, x = list?.[at], total = x?.tracks.reduce((n, t) => n + (t[3] || 0), 0), discs = x?.tracks.at(-1)[0] > 1;
  const body = error ? `<p class="bad">${e(error)}</p>` : !list ? `<p class="muted" role="status">Asking MusicBrainz…</p><div class="ghosts" aria-hidden="true">${'<span class="line"></span>'.repeat(8)}</div>` : !x ? '<p class="muted">MusicBrainz has no list of songs for it.</p>'
    : `<table class="songs plain">${columns('Number', 'Title', 'Length')}<tbody>${x.tracks.map(([disc, number, title, seconds]) => `<tr><td>${discs ? `${disc}-` : ''}${number}</td><td>${e(title)}</td><td>${clock(seconds)}</td></tr>`).join('')}</tbody></table>
      ${list.length > 1 ? `<div class="field"><label for="edition">Edition</label><select id="edition">${list.map((o, i) => `<option value="${i}" ${i === at ? 'selected' : ''}>${e([[o.media, o.year].filter(Boolean).join(', '), plural(o.tracks.length, 'song'), plural(o.releases, 'release')].join(' · '))}</option>`).join('')}</select></div>` : ''}`;
  $('songs').innerHTML = `<header><h2 id="songs-title">${e(g.title)}</h2><p class="muted">${e([artist, g.date.slice(0, 4), x ? `${plural(x.tracks.length, 'song')}${total ? `, ${Math.round(total / 60)} min` : ''}` : ''].filter(Boolean).join(' · '))}</p></header>${body}
    <footer>${button('Close', 'ghost', 'data-close')}${button('Copy the search words', 'ghost', `data-copy="${e(`${artist} ${g.title}`)}" data-said="Search words copied"`)}${link('Open in MusicBrainz', x ? `https://musicbrainz.org/release/${encodeURIComponent(x.release)}` : `https://musicbrainz.org/release-group/${encodeURIComponent(g.id)}`)}
    ${hasKey() && g.mark !== 'have' ? button(disco.chosen.has(g.id) ? 'Do not select' : 'Select', 'primary', `data-choose="${e(g.id)}"`) : ''}</footer>`;
}

// ---- Talking to the server
let hush, undoing;
function say(message, undo, bad = false) {
  const box = $('notice');
  undoing = undo;
  $(bad ? 'alarm' : 'live').textContent = ''; $(bad ? 'alarm' : 'live').textContent = message;
  box.innerHTML = `${icon(bad ? 'alert' : 'done')}<span class="${bad ? 'bad' : ''}">${e(message)}</span>${undo ? button('Undo', 'outline', 'data-undo') : ''}${bad ? button('Close', 'ghost', 'data-hush') : ''}`;
  box.hidePopover(); box.showPopover(); // On top, also of an open dialog.
  move(box, [{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}], 180);
  lasting = bad; quiet();
  // What was pressed is gone: Undo would be far away for the keyboard.
  if (undo && typed && [document.body, $('view')].includes(document.activeElement)) box.querySelector('[data-undo]').focus();
}
// A message leaves after a while, but not an error, nor while the person is on it.
let lasting = false;
function quiet() { clearTimeout(hush); if (!lasting) hush = setTimeout(() => $('notice').hidePopover(), 8000); }
const fail = message => { if (!away) say(message, null, true); }; // While tunedex is away, the page says so already.
async function call(path, body) {
  let response;
  try { response = await fetch(path, body ? {method: 'POST', headers: {'X-Tunedex': '1', 'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {cache: 'no-store'}); } // Or Chromium waits for the same request before it.
  catch { away = true; draw(); throw Error('tunedex is not running'); }
  if (away) { away = false; shown = ''; drawJob(job); draw(); }
  const answer = await response.json();
  if (!response.ok) throw Error(answer.error);
  return answer;
}
let polling = false, loads = 0;
const follow = () => { if (job.running && !polling) { polling = true; setTimeout(poll, 1000); } };
const have = () => `number=${job.number ?? -1}&known=${job.end || 0}`;
const getJob = () => call(`/api/job?${have()}`);
// True if it worked. Only the newest answer counts: an older one may arrive after it.
async function load() {
  const mine = ++loads;
  try {
    const now = await call(`/api/state?${have()}`);
    if (mine !== loads) return true;
    now.looking ??= []; // An older tunedex does not send them.
    if (state?.setup && !now.setup) { // It has a library now, from here or from a terminal.
      Object.keys(form).filter(name => name.startsWith('set-')).forEach(name => { delete form[name]; edited.delete(name); });
      place = '#setup';
      location.hash = now.sources.length ? '#inbox' : '#library';
    }
    const first = !state || state.setup;
    if (!first && now.library !== state.library) closePlayer(); // The numbers of its songs are those of the other library.
    state = now;
    if (first && !state.setup) loadRecent();
    for (const w of state.waiting) w.folders?.forEach((folder, i) => { const songs = w.parts?.[folder]; names[folder] = songs ? [by(list(songs), w.artist), w.joins ? w.joins.split(' – ').slice(1).join(' – ') : w.album] : [i ? folder.split('/').pop() : by(w.album || w.name, w.artist)]; });
    takeJob(state.job); draw(); loadDownloads(); follow();
    return true;
  } catch (error) {
    if (state || away) fail(`Cannot read the library: ${error.message}`);
    else $('view').innerHTML = shown = '<h1 class="sr-only">tunedex</h1>' + empty('alert', 'The library cannot be read', e(error.message), button('Try again', 'primary', 'data-refresh'));
    return false;
  }
}
async function poll() {
  try {
    const before = [job.request, job.waiting, job.stopping], albums = [job.albums, job.after];
    takeJob(await getJob());
    if (!job.running) { polling = false; await load(); return refreshMarks(); }
    if (!same([job.albums, job.after], albums)) draw();
    setTimeout(poll, 1000);
    if (!same([job.request, job.waiting, job.stopping], before)) { draw(); load(); if (!same(job.request, before[0])) refreshMarks(); } // The next one of the queue started: show what the last one did.
  } catch (error) { fail(`tunedex does not answer: ${error.message}`); setTimeout(poll, 5000); }
}
let looking = false, idle = 0;
async function loadDownloads() {
  if (looking || state?.setup || !state?.settings.values.slskd_key || document.hidden || asked && route()[0] === 'settings') return;
  looking = true;
  let now;
  try { now = await call('/api/downloads'); } catch (error) { now = {error: error.message}; }
  looking = false; idle = 0;
  const first = !asked;
  asked = true;
  const arrivals = all => Object.values(all).map(d => [d.state, d.checking]), changed = !same(arrivals(now), arrivals(downloads));
  if (!first && same(now, downloads)) return;
  downloads = now;
  draw();
  if (changed || first) load(); // Which folders are ready depends on it.
}
// Every 5 seconds. With no download on its way, slskd is asked every 30 seconds.
async function look() {
  if (away || !state) return load();
  if (document.hidden) return;
  if (state.setup) return load(); // A terminal may set the library.
  if (!polling && !starting) try { // Another window, or the repair of the downloads, may have started a task.
    const now = await getJob();
    if (!polling && now.number !== job.number) { takeJob(now); draw(); follow(); load(); } // Which folders are ready depends on it.
  } catch {} // The next look tells.
  if (job.running || ++idle >= 6 || downloads.error || Object.values(downloads).some(d => ['active', 'checking'].includes(d.state))) loadDownloads();
}
// Something small, that the page shows before tunedex has answered. If it fails, the page gets the truth.
async function act(path, body) {
  try { await call(path, body); load(); return true; } catch (error) { await load(); fail(error.message); return false; }
}
// A task: the buttons turn grey at once.
async function start(path, body) {
  if (starting) return false;
  starting = true; drawJob(job); draw();
  let problem = '';
  try { await call(path, body); takeJob(await getJob()); } catch (error) { problem = error.message; }
  starting = false; drawJob(job); draw(); follow(); load();
  if (problem) fail(problem);
  return !problem;
}
async function run(body, who = '') {
  if (who) doing = {title: body.tool, who};
  return start('/api/run', body);
}
// Imports and downloads. They show as queued at once. Returns those that tunedex refused.
async function askFor(requests) {
  const behind = job.running, mine = requests.filter(r => !like(r, job.request) && !queued().some(w => like(w, r))), refused = [];
  if (!mine.length) return refused;
  sending = [...sending, ...mine]; drawJob(job); draw();
  let problem = '';
  try { for (const r of (await call('/api/queue', {requests: mine})).refused) { problem = r.error; refused.push(r.request); } } catch (error) { problem = error.message; refused.push(...mine); }
  try { takeJob(await getJob()); } catch {} // The next look tells.
  sending = sending.filter(s => !mine.includes(s)); drawJob(job); draw(); follow(); load();
  if (problem) fail(problem); else if (behind) say('Added to the queue');
  return refused;
}
async function stop(request) {
  if (job.running && job.stopping && (!request || like(request, job.request))) {
    if (await sure('Stop at once?', 'tunedex finishes the file that it writes, and then stops. Use this only if that takes too long: the file may stay incomplete. Then import its album again.', 'Stop at once', 'danger') && job.running && job.stopping) act('/api/stop', {now: true});
    return;
  }
  if (!request && queued().length && !await sure('Stop everything?', `The task that runs stops, and ${plural(queued().length, 'task')} in the queue ${queued().length === 1 ? 'is' : 'are'} dropped.`, 'Stop all', 'danger')) return;
  if (!request || like(request, job.request)) job.stopping = true;
  job.waiting = request ? job.waiting.filter(w => !like(w, request)) : [];
  if (request) job.stuck = stuck().filter(r => !like(r, request));
  drawJob(job); draw();
  act('/api/stop', request ? {request} : {});
}
const mark = (path, ok) => { const s = state.suspects.find(s => s.path === path); if (s) s.ok = ok; draw(); };
async function hide(path, on, off, name) { if (await act(path, on)) say(`${name} is hidden`, () => act(path, off)); }
async function startMatch(folders, artist, album, library = false) {
  Object.assign(form, {'match-artist': artist, 'match-album': album, 'match-release': ''});
  await loadMatches(folders, library);
}
async function loadMatches(folders, library) {
  const mine = match = {folder: folders[0], folders, library, loading: true, error: '', list: [], open: new Set()};
  const wanted = {folders, library, artist: form['match-artist'], album: form['match-album'], release: form['match-release']};
  await null; // Called while drawing: that comes first.
  draw();
  try { mine.list = await call('/api/matches', wanted); } catch (error) { mine.error = error.message; }
  mine.loading = false;
  if (match === mine) { $('live').textContent = mine.error || `${plural(mine.list.length, 'release')} found`; draw(); }
}
async function startImport(folders, more = {}) {
  const chosen = options('import'), rows = state.waiting.filter(w => folders.includes(w.folders?.[0]));
  const title = rows.length === 1 ? rowName(rows[0]) : plural(rows.length, 'album'), direct = !job.running;
  setImport({});
  if (route()[0] === 'match') location.hash = '#inbox';
  const refused = await askFor([{tool: 'import', folders, ...chosen, ...more, title, art: rows.length === 1 ? `/cover?folder=${encodeURIComponent(folders[0])}` : ''}]);
  if (refused.length) { setImport(chosen); draw(); } else if (chosen['dry-run'] && direct) openLog();
}
async function loadRecent() { try { recent = await call('/api/recent'); draw(); } catch {} } // Only a shortcut.
let musics = 0;
async function loadMusic() {
  const mine = ++musics;
  try { const now = await call('/api/discover'); if (mine === musics) { music = now; draw(); } } catch (error) { if (mine === musics) fail(`Cannot read what is new: ${error.message}`); }
}
// "Look now" and "Find artists": the lists show what is known, also if a service does not answer.
async function askMusic(path) {
  if (asking) return;
  asking = path; draw();
  $('live').textContent = path === 'new' ? 'Asking MusicBrainz…' : 'Asking ListenBrainz…';
  let problem = '';
  try { await call(`/api/${path}`, {}); } catch (error) { problem = error.message; }
  asking = '';
  await loadMusic();
  draw();
  if (problem) fail(problem); else if (music) $('live').textContent = path === 'new' ? plural(music.releases.length, 'new release') : `${plural(music.artists.length, 'artist')} found`;
}
// Also saves an artist for later (kind "saved"): it leaves the suggestions too.
async function hideMusic(one, off = true) {
  const saved = one.kind === 'saved', key = off ? one.kind === 'release' ? 'releases' : 'artists' : saved ? 'saved' : 'hidden';
  music[key] = music[key].filter(x => x.id !== one.id);
  draw();
  let problem = '';
  try { await call('/api/hide-music', {kind: one.kind, id: one.id, hide: off}); } catch (error) { problem = error.message; }
  await loadMusic();
  if (problem) fail(problem); else if (off || saved) say(`${one.name} is ${!saved ? 'hidden' : off ? 'saved for later' : 'not saved any more'}`, () => hideMusic(one, !off));
}
// One player, for songs of the library, replaced files and previews. It stays while the page is redrawn. The last press counts.
// `key`: what was started, for its button. `compare`: the two songs are an old file and the present one.
function play(key, songs, at = 0, compare = false) { player = {key, songs, at, compare}; playSong(); }
// `find` asks tunedex for the songs. Until it answers, the button says "Stop".
async function playLater(key, find, none) {
  closePlayer();
  const mine = player = {key, songs: [], at: 0};
  draw();
  let problem = '';
  try { mine.songs = await find(); } catch (error) { problem = error.message; }
  if (player !== mine) return;
  if (mine.songs.length) return playSong();
  closePlayer();
  if (problem) fail(problem); else say(none);
}
const listen = artist => playLater(`artist ${artist.id}`, async () =>
  (await call('/api/listen', {artist: artist.id})).songs.map(song => ({...song, artist: artist.name, quality: 'Preview'})), `There is no preview of ${artist.name}`);
const hearFolder = w => playLater(`folder ${w.folders[0]}`, async () => (await call('/api/songs', {folders: w.folders})).songs.map(s =>
  songAt(s.title, s.artist, s.quality, `folder=${encodeURIComponent(s.folder)}&file=${encodeURIComponent(s.file)}`, {name: w.album || w.name, cover: `/cover?folder=${encodeURIComponent(s.folder)}`})), `There is no song to play in ${w.name}`);
function playSong() {
  const song = player.songs[player.at], name = by(song.title, song.artist), last = player.compare || player.at + 1 >= player.songs.length;
  const about = [player.compare ? ['Old file', 'Present file'][player.at] : '', song.quality].filter(Boolean).join(' · '), leaves = last && document.activeElement === $('player-next');
  $('player').hidden = false;
  const {album} = song, goal = album?.id ? `#album/${album.id}` : '';
  $('player-song').textContent = song.title;
  $('player-artist').textContent = song.artist;
  $('player-album').textContent = album?.name || '';
  for (const id of ['player-song', 'player-album']) if (goal) $(id).href = goal; else $(id).removeAttribute('href');
  const picture = art(album?.cover || goal && cover(album));
  if ($('player-art').dataset.now !== picture) $('player-art').innerHTML = $('player-art').dataset.now = picture; // Songs of one album share it.
  $('player-about').textContent = about;
  $('player-next').disabled = last;
  $('player-switch').hidden = !player.compare;
  $('player-lyrics').hidden = song.quality === 'Preview';
  if (leaves) $('player-toggle').focus();
  $('live').textContent = `Playing: ${name}, ${about}`;
  $('audio').src = song.url;
  if (!player.moving) $('audio').play().catch(() => {}); // The browser may want another press first.
  if (lyrics) song.quality === 'Preview' ? hideLyrics() : showLyrics();
  draw();
}
const togglePlay = () => { if ($('audio').paused) $('audio').play().catch(() => {}); else $('audio').pause(); };
// The space bar plays and pauses, whatever has the focus: Enter presses a button. Not where a space is written or ticks a box.
function spaceKey(event) {
  const {tagName, type, value} = event.target;
  if (!player || event.key !== ' ' || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  if (tagName === 'SELECT' || ['checkbox', 'radio'].includes(type) || (tagName === 'TEXTAREA' || tagName === 'INPUT' && type !== 'range') && value) return;
  event.preventDefault(); // Also on `keyup`, or Firefox presses the button.
  if (event.type === 'keydown' && !event.repeat) togglePlay();
}
// As players do: first back to the start of the song, then to the one before.
function songBefore() {
  if (!player) return;
  if (player.compare || !player.at || $('audio').currentTime > 3) $('audio').currentTime = 0; else { player.at--; playSong(); }
}
function nextSong() { if (player && ++player.at < player.songs.length) playSong(); else closePlayer(); }
// The other file from the same position. Until that is loaded, the audio element knows no position.
function switchFile() {
  const audio = $('audio');
  if (!player.moving) player.moving = {to: audio.currentTime, paused: audio.paused && !audio.ended};
  player.at = 1 - player.at;
  playSong();
}
function goOn() {
  if (!player?.moving) return;
  const audio = $('audio'), {to, paused} = player.moving;
  player.moving = null;
  if (to < audio.duration) audio.currentTime = to;
  if (!paused) audio.play().catch(() => {});
}
function closePlayer() {
  if (!player) return;
  player = null;
  hideLyrics();
  if ($('player').contains(document.activeElement)) $('view').focus({preventScroll: true});
  $('player').hidden = true;
  $('audio').pause(); $('audio').removeAttribute('src'); $('audio').load(); // Ends its connection too.
  draw();
}
const slide = (input, part) => input.style.setProperty('--slider-value', `${part * 100}%`);
function showTime() {
  const audio = $('audio'), at = $('player-at'), long = Number.isFinite(audio.duration) ? audio.duration : 0, now = clock(audio.currentTime) || '0:00', all = clock(long) || '0:00';
  at.max = Math.ceil(long);
  at.value = audio.currentTime;
  slide(at, long && audio.currentTime / long);
  at.setAttribute('aria-valuetext', `${now} of ${all}`);
  $('player-now').textContent = now;
  $('player-long').textContent = all;
}
function showPlaying() {
  const paused = $('audio').paused;
  $('player-toggle').setAttribute('aria-label', paused ? 'Play' : 'Pause');
  document.body.toggleAttribute('data-playing', !paused); // The icon of the button, and the bars of the song.
}
function showVolume() {
  const {muted, volume} = $('audio'), silent = muted || !volume;
  $('player-volume').value = muted ? 0 : volume * 100;
  slide($('player-volume'), muted ? 0 : volume);
  $('player-mute').setAttribute('aria-pressed', muted);
  $('player-sound').setAttribute('href', silent ? '#i-mute' : '#i-sound');
}

// The lyrics of the song that plays, in place of the page. `lyrics`: null while they are closed; `at`: the line that is sung; `shown`: the line that was scrolled to. `reading`: when the person last moved in them.
let lyrics = null, frame = 0, reading = 0;
const lyricsOf = lines => !lines.length ? '<p class="muted">This file has no lyrics. “Get lyrics” in <a href="#library/maintenance">Maintenance</a> looks for them.</p>' : lines.map(({at, parts}) => {
  const words = parts.map(([from, text]) => `<span${from === null ? '' : ` data-from="${from}"`}>${e(text)}</span>`).join('');
  return at === null ? `<p>${words || '&nbsp;'}</p>` : `<button type="button" data-line="${at}" ${words ? '' : 'aria-label="No words"'}>${words || '<span>♪</span>'}</button>`;
}).join('');
const lineAt = (lines, now) => lines.findLastIndex(({at}) => at !== null && at <= now);
async function showLyrics() {
  const song = player.songs[player.at], mine = lyrics = {lines: null, at: -1}, panel = $('lyrics');
  const show = html => { panel.innerHTML = `<h2 class="sr-only">Lyrics of ${e(by(song.title, song.artist))}</h2><div class="${mine.lines?.some(line => line.at !== null) ? 'timed' : ''}">${html}</div>`; };
  panel.hidden = false; $('view').inert = true; reading = 0;
  $('player-lyrics').setAttribute('aria-pressed', true);
  show('<p class="muted">Reading the lyrics…</p>');
  let lines = [], problem = '';
  try { ({lines} = await call(song.url.replace('/audio', '/api/lyrics'))); } catch (error) { problem = error.message; }
  if (lyrics !== mine) return;
  mine.lines = lines;
  show(problem ? `<p class="muted">The lyrics cannot be read: ${e(problem)}</p>` : lyricsOf(lines));
  panel.scrollTo({top: 0, behavior: 'instant'}); // Not past the lines of the song before.
  followLyrics();
}
function hideLyrics() {
  if (!lyrics) return;
  lyrics = null;
  cancelAnimationFrame(frame);
  if ($('lyrics').contains(document.activeElement)) $('player-lyrics').focus();
  $('lyrics').hidden = true; $('view').inert = false;
  $('player-lyrics').setAttribute('aria-pressed', false);
}
// Lights the line and its words, and keeps the line in sight, unless the person reads elsewhere.
function followLyrics() {
  cancelAnimationFrame(frame);
  if (!lyrics?.lines) return;
  const audio = $('audio'), panel = $('lyrics'), now = audio.currentTime + .05, at = lineAt(lyrics.lines, now), rows = panel.querySelector('.timed')?.children;
  if (!rows) return;
  if (at !== lyrics.at) {
    rows[lyrics.at]?.removeAttribute('aria-current');
    lyrics.at = at;
    rows[at]?.setAttribute('aria-current', true);
  }
  if (rows[at] && at !== lyrics.shown && Date.now() - reading > 4000) {
    lyrics.shown = at;
    panel.scrollTo({top: rows[at].offsetTop - panel.clientHeight * .35});
  }
  if (rows[at]) for (const word of rows[at].children) word.classList.toggle('later', Number(word.dataset.from || 0) > now);
  if (!audio.paused) frame = requestAnimationFrame(followLyrics);
}
async function cannotPlay() {
  if (!player?.songs.length) return;
  const song = player.songs[player.at];
  closePlayer();
  try { await getJob(); } catch {} // Is it tunedex that is gone? Then the page says that.
  fail(song.quality === 'Preview' ? `The preview of “${song.title}” cannot be played. Try again.` : `“${song.title}” cannot be played: this browser does not know the format, or the file is gone.`);
}
async function loadDiscography(artist, fresh = false) {
  const mine = disco = {loading: true, artist, chosen: new Set()};
  $('live').textContent = 'Searching MusicBrainz…';
  const goal = artist ? `#discover/${artist.id}` : '#discover';
  if (!fresh && (artist ? !location.hash.startsWith(goal) : location.hash !== goal)) location.hash = goal;
  draw();
  try {
    if (!artist) { mine.artists = await call('/api/artists', {name: form['artist-name'] || ''}); const exact = mine.artists.filter(a => a.exact); if (exact.length === 1) artist = exact[0]; }
    if (artist && !location.hash.startsWith(`#discover/${artist.id}`)) { mine.artist = artist; if (route()[0] === 'discover') history.replaceState(null, '', `#discover/${artist.id}`); }
    if (artist) Object.assign(mine, {artist}, await call('/api/discography', {artist, fresh}));
  } catch (error) { mine.error = error.message; }
  mine.loading = false;
  if (disco === mine) {
    $('live').textContent = mine.error || (mine.groups ? `${plural(mine.groups.length, 'release')} by ${artist.name}` : mine.artists.length ? `${plural(mine.artists.length, 'artist')} found. Choose one.` : 'MusicBrainz knows no such artist');
    draw(); loadRecent();
  }
  if (mine.groups) try { mine.picture = await call('/api/picture', {artist: artist.id}); if (disco === mine) draw(); } catch {} // Only decoration.
}
// After a task: which albums the library has now.
async function refreshMarks() {
  if (route()[0] === 'discover') loadMusic();
  const mine = disco;
  if (!mine?.groups) return;
  try { mine.groups = (await call('/api/discography', {artist: mine.artist, fresh: false})).groups; draw(); } catch (error) { fail(error.message); }
}
async function getAlbums() {
  const albums = chosenGroups(), artist = disco.artist;
  const mine = disco;
  mine.chosen.clear();
  const refused = await askFor(albums.map(g => ({tool: 'discography', artist: artist.id, albums: [g.id], title: by(g.title, artist.name), art: front(g.id)})));
  for (const request of refused) mine.chosen.add(request.albums[0]);
  if (refused.length) draw();
}

const options = prefix => Object.fromEntries(Object.entries(form).filter(([k]) => k.startsWith(prefix + '-')).map(([k, v]) => [k.slice(prefix.length + 1), v]));
async function saveSettings(values) {
  const save = document.querySelector('#settings button:not([type])');
  if (save) { save.disabled = true; save.ariaBusy = 'true'; }
  try {
    await call('/api/settings', values);
    Object.keys(values).forEach(k => { delete form[`set-${k}`]; edited.delete(`set-${k}`); }); // Not what was typed in other fields.
    shown = ''; // The fields go back to what is saved.
    await load(); say('Settings saved');
  } catch (error) { await load(); fail(error.message); } // All but the automatic import may be saved.
  finally { if (save) { save.disabled = false; save.ariaBusy = null; } }
}
// A button that is off loses the focus: give it back, unless the person went on.
async function hold(b, work) {
  const signed = sign(b), had = document.activeElement === b;
  b.disabled = true; b.ariaBusy = 'true';
  await work();
  b.disabled = false; b.ariaBusy = null;
  if (had && [document.body, b].includes(document.activeElement)) twin('button', signed)?.focus({preventScroll: true});
}
async function checkSlskd() {
  $('live').textContent = 'Asking slskd…'; // To see, its button turns.
  try {
    const {problem} = await call('/api/slskd', {url: form['set-slskd_url'] || '', key: form['set-slskd_key'] || ''});
    if (problem) fail(problem); else say('slskd answers');
  } catch (error) { fail(error.message); }
}

// ---- Events
const outside = (dialog, {clientX: x, clientY: y}) => { const box = dialog.getBoundingClientRect(); return x < box.left || x > box.right || y < box.top || y > box.bottom; };
let downOutside = false;  // A text selection that ends outside does not close a dialog.
document.addEventListener('pointerdown', event => {
  pressed = true; typed = false;
  downOutside = event.target.tagName === 'DIALOG' && outside(event.target, event);
  if (event.target.tagName === 'SELECT') choosing = Date.now() + 15000;
}, true);
for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, () => setTimeout(() => { pressed = false; release(); }), true); // After the click.
addEventListener('blur', () => { pressed = false; release(); });
document.addEventListener('toggle', event => {
  const menu = event.target;
  if (!menu.matches?.('.menu')) return;
  if (!menu.open) release();
  else if (spot(menu.lastElementChild).right > document.documentElement.clientWidth) menu.classList.add('end-side'); // No room on the right.
}, true);
document.addEventListener('focusout', event => {
  if (event.target.tagName === 'SELECT') { choosing = 0; setTimeout(release); }
  const menu = event.target.closest('.menu[open]');
  if (menu && event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false;
  if ($('notice').contains(event.target)) quiet();
});
$('notice').addEventListener('focusin', () => clearTimeout(hush));
$('notice').addEventListener('pointerenter', () => clearTimeout(hush));
$('notice').addEventListener('pointerleave', () => quiet());
document.addEventListener('invalid', event => { const fold = event.target.closest('details'); if (fold) fold.open = true; }, true);
// A closed dialog gives the focus back by itself, unless a redraw replaced the button that opened it.
let opener = '', typed = false;  // `typed`: the last action came from the keyboard.
document.addEventListener('close', () => setTimeout(() => { if (document.activeElement === document.body || document.activeElement.closest('dialog:not([open])')) (twin('button', opener) || $('view')).focus({preventScroll: true}); }), true);
document.addEventListener('click', async event => {
  pressed = false; choosing = 0; // What the click does is drawn at once.
  if (event.target.tagName === 'DIALOG') { if (downOutside && outside(event.target, event)) event.target.close(); return; }
  const b = event.target.closest('button');
  for (const menu of document.querySelectorAll('.menu[open]')) if (b || event.target.closest('.menu a') || !menu.contains(event.target)) menu.open = false;
  if (event.target.closest('a[href="#discover"]') && !disco?.groups) { disco = null; draw(); } // Away from a search.
  if (event.target.closest('a[href^="#"]')) hideLyrics(); // Also to the page that is under them.
  if (!b) return;
  const d = b.dataset;
  if (!b.closest('dialog')) opener = sign(b);
  if ('close' in d) return b.closest('dialog').close();
  if ('yes' in d) b.closest('dialog').close('yes'); // "Import all" in the options goes on below.
  if ('log' in d) openLog();
  else if ('problems' in d) openProblems();
  else if (d.autolog) hold(b, async () => { try { oldLog = await call(`/api/auto-log?id=${d.autolog}`) || 'systemd no longer keeps this log.'; drawJob(job); openLog(); } catch (error) { fail(error.message); } });
  else if ('done' in d) { closed = true; drawJob(job); }
  else if ('undo' in d) { $('notice').hidePopover(); undoing?.(); }
  else if ('hush' in d) $('notice').hidePopover();
  else if ('refresh' in d) hold(b, async () => { if (await load()) say('The list is up to date'); });
  else if ('options' in d) openOptions();
  else if (d.copy) { try { await navigator.clipboard.writeText(d.copy); say(d.said); } catch { fail('The browser did not allow copying'); } }
  else if (d.clear) { form[d.clear] = ''; draw(); $(d.clear)?.focus(); }
  else if (d.find) { form['artist-name'] = d.find; loadDiscography(); }
  else if (d.unfold) { if (!unfolded.delete(d.unfold)) unfolded.add(d.unfold); draw(); }
  else if ('stop' in d) stop(d.stop && JSON.parse(d.stop));
  else if (d.ask) { $('spectrum').close(); askFor([JSON.parse(d.ask)]); }
  else if ('retryall' in d) askFor(broken().map(retryOf));
  else if (d.hide) { await close(b.closest('.item')); delete downloads[d.hide]; state.looking = state.looking.filter(l => l.id !== d.hide); draw(); if (await act('/api/hide-download', {id: d.hide})) say('Removed from the list', () => act('/api/hide-download', {id: d.hide, hide: false})); }
  else if (d.spectrum) openSpectrum(d.spectrum);
  else if ('checkSlskd' in d) hold(b, checkSlskd);
  else if (d.ok) { $('spectrum').close(); await close(b.closest('.item')); mark(d.ok, true); hide('/api/ok', {path: d.ok, ok: true}, {path: d.ok, ok: false}, `“${state.suspects.find(s => s.path === d.ok)?.title}”`); }
  else if (d.notok) { await close(b.closest('.item')); mark(d.notok, false); act('/api/ok', {path: d.notok, ok: false}); }
  else if (d.nohires) { await close(b.closest('.item')); state.noHires.push(d.nohires); draw(); hide('/api/no-hires', {name: d.nohires, recorded: true}, {name: d.nohires, recorded: false}, `“${d.nohires}”`); }
  else if (d.hires) { await close(b.closest('.item')); state.noHires = state.noHires.filter(name => name !== d.hires); draw(); act('/api/no-hires', {name: d.hires, recorded: false}); }
  else if (d.tags) await run({tool: 'tags', folder: d.tags}, d.what);
  else if (d.remove) { if (await sure('Remove this album?', `${d.what}. Its files go to Replaced files in the Inbox, so you can restore them.`, 'Remove album') && await run({tool: 'remove', folder: d.remove}, d.what)) location.hash = '#library'; }
  else if ('dedupe' in d) {
    const rows = state.duplicates.filter(ticked), gone = rows.flatMap(row => row.lost);
    if (await sure(`Remove ${plural(rows.length, 'album')}?`, `${list(rows.map(row => by(row.album, row.artist)))}. ${gone.length ? `You lose ${plural(gone.length, 'song')} that only they have.` : 'The larger albums stay.'} The files go to Replaced files, so you can restore them.`, `Remove ${plural(rows.length, 'album')}`)
      && await run({tool: 'dedupe', folders: rows.map(row => row.folder)})) ticks.clear();
  }
  else if (d.import) startImport(JSON.parse(d.import));
  else if (d.hidefolders) {
    const folders = JSON.parse(d.hidefolders), body = hide => ({folders, hide});
    await close(b.closest('.item'));
    state.waiting = state.waiting.filter(w => !w.folders?.some(f => folders.includes(f))); draw();
    if (await act('/api/hide-folders', body(true))) say('Removed from the list', () => act('/api/hide-folders', body(false)));
  }
  else if (d.showdownload) { await close(b.closest('.item')); state.hiddenDownloads = state.hiddenDownloads.filter(h => h.id !== d.showdownload); draw(); act('/api/hide-download', {id: d.showdownload, hide: false}); }
  else if (d.again) {
    const name = d.again.split('/').pop();
    if (await sure(`Import “${name}” again?`, 'If the album is in your library, these files take its place, also if they are worse. The old ones go to Replaced files.', 'Import again') && !(await askFor([{tool: 'import', ...options('import'), folders: [d.again], force: true, title: name, art: `/cover?folder=${encodeURIComponent(d.again)}`}])).length) { setImport({}); draw(); }
  }
  else if (d.showfolder) { await close(b.closest('.item')); state.hidden = state.hidden.filter(h => h.folder !== d.showfolder); draw(); act('/api/hide-folders', {folders: [d.showfolder], hide: false}); }
  else if (d.trash) {
    const folders = JSON.parse(d.trash), names = folders.map(f => f.split('/').pop()).join(', '), w = state.waiting.find(w => w.folders?.includes(folders[0])), many = folders.length > 1;
    if (await sure('Delete the files?', `${w ? `${by(w.album || w.name, w.artist)}: ` : ''}${names}. ${many ? 'These folders go' : 'The folder goes'} to the trash of your computer. Your library stays as it is.`, 'Delete the files', 'danger')
      && (state.waiting = state.waiting.filter(w => !w.folders?.some(f => folders.includes(f))), draw(), await act('/api/trash', {folders}))) { say('Moved to the trash'); if (done) loadImported(); }
  }
  else if (d.compare) { if (!match.open.delete(d.compare)) match.open.add(d.compare); draw(); }
  else if (d.release) startImport(match.folders, {release: d.release});
  else if (d.rematch) { const a = state.albums.find(a => a.folder === match.folder); if (a && await run({tool: 'rematch', folder: a.folder, release: d.rematch}, by(a.album, a.artist))) { match = null; location.hash = '#library'; } }
  else if ('asis' in d) startImport(match.folders, {'as-is': true});
  else if (d.restore) run({tool: 'replaced', action: 'restore', paths: JSON.parse(d.restore)});
  else if (d.delete) { if (await sure('Delete for good?', `This deletes ${d.what}. You cannot undo it. The songs in your library stay.`, 'Delete for good', 'danger')) run({tool: 'replaced', action: 'delete', paths: JSON.parse(d.delete)}); }
  else if ('deleteall' in d) {
    const files = state.replaced.flatMap(r => r.files);
    if (await sure('Delete all replaced files for good?', `${plural(files.length, 'old file')} of ${plural(state.replaced.length, 'album')}, ${size(state.replaced.reduce((n, r) => n + r.size, 0))}. You cannot undo this. The songs in your library stay.`, `Delete ${plural(files.length, 'file')}`, 'danger')) run({tool: 'replaced', action: 'delete', paths: files.map(f => f.path)});
  }
  else if (d.unzip) { if (await sure('Restore this backup?', `It puts the data of ${d.unzip} back. The present data is saved first. Your music files do not change.`, 'Restore')) run({tool: 'backup', restore: d.unzip}); }
  else if (d.artist) loadDiscography(artistOf(d.artist));
  else if (d.listen) player?.key === `artist ${d.listen}` ? closePlayer() : listen(disco?.artist?.id === d.listen ? disco.artist : artistOf(d.listen));
  else if ('nextsong' in d) nextSong();
  else if ('songbefore' in d) songBefore();
  else if ('toggleplay' in d) togglePlay();
  else if ('mute' in d) $('audio').muted = !$('audio').muted;
  else if ('lyrics' in d) lyrics ? hideLyrics() : showLyrics();
  else if (d.line) { reading = 0; $('audio').currentTime = Number(d.line); }
  else if ('closeplayer' in d) closePlayer();
  else if ('switch' in d) switchFile();
  else if (d.hearfolder) { const w = state.waiting.find(w => w.folders[0] === d.hearfolder); player?.key === `folder ${d.hearfolder}` ? closePlayer() : w && hearFolder(w); }
  else if (d.hear) { const song = JSON.parse(d.hear); plays(song) ? closePlayer() : play('', [song]); }
  else if (d.both) { const {key, songs} = JSON.parse(d.both); player?.key === key ? closePlayer() : play(key, songs, 0, true); }
  else if (d.playalbum) {
    const a = state.albums.find(a => a.id === Number(d.playalbum)), songs = a && songsIn(a), key = `album ${d.playalbum}`;
    if (a) (d.at ? plays(songs[d.at]) : player?.key === key) ? closePlayer() : play(key, songs, Number(d.at || 0));
  }
  else if (d.askmusic) askMusic(d.askmusic);
  else if (d.hidemusic) { await close(b.closest('.item')); hideMusic(JSON.parse(d.hidemusic)); }
  else if (d.showmusic) { await close(b.closest('.item')); hideMusic(JSON.parse(d.showmusic), false); }
  else if (d.getnew) { const r = music.releases.find(r => r.id === d.getnew); askFor([{tool: 'discography', artist: r.artist_id, albums: [r.id], title: by(r.title, r.artist), art: front(r.id)}]); }
  else if ('fresh' in d) loadDiscography(disco.artist, true);
  else if (d.group) openSongs(d.group);
  else if (d.choose) { $('songs').close(); if (!disco.chosen.delete(d.choose)) disco.chosen.add(d.choose); draw(); }
  else if ('selectall' in d) {
    const tab = route()[1], all = lackingGroups(disco.groups.some(g => g.kind === tab) ? tab : disco.groups[0].kind), every = all.every(g => disco.chosen.has(g.id));
    for (const g of all) disco.chosen[every ? 'delete' : 'add'](g.id);
    draw();
  }
  else if ('getmany' in d) getAlbums();
  else if ('choosecsv' in d) $('csv').click();
  else if ('checkagain' in d) checkPlaylist();
  else if ('makeplaylist' in d) {
    const yes = checked.change === 'updated';
    if (yes && !await sure(`Update the playlist “${checked.name}”?`, 'It is in your library folder already. It gets the songs that are found now, in the order of the file.', 'Update')) return;
    if (await run({tool: 'playlist', checked: true, yes})) openLog();
  }
  else if ('findmissing' in d) run({tool: 'missing'}, plural(state.albums.length, 'album'));
  else if ('check' in d) { if (await run({tool: 'check'}, plural(state.albums.length, 'album'))) location.hash = RESULTS.check; }
  else if (d.forget) { const key = d.forget === 'slskd_key'; if (await sure(key ? 'Delete the slskd key?' : 'Delete the Genius token?', key ? 'Downloads from Soulseek stop working until you add a key.' : 'Genius is then no longer a source of lyrics.', 'Delete', 'danger')) saveSettings({[d.forget]: ''}); }
});
document.addEventListener('keydown', event => { typed = true; const menu = event.key === 'Escape' && document.querySelector('.menu[open]'); if (menu) { menu.open = false; menu.querySelector('summary').focus(); } });
document.addEventListener('toggle', event => { const id = event.target.dataset?.fold; if (id) unfolded[event.target.open ? 'add' : 'delete'](id); }, true);
document.addEventListener('submit', async event => {
  event.preventDefault();
  const f = event.target;
  if (f.id === 'artist') { if ((form['artist-name'] || '').trim()) loadDiscography(); }
  else if (f.id === 'research') loadMatches(match.folders, match.library);
  else if (f.id === 'settings') {
    const values = options('set');
    for (const name of ['genius_token', 'slskd_key']) if (!values[name]) delete values[name]; // Empty: keep the saved one.
    saveSettings(values);
  }
  else if (f.dataset.tool === 'playlist') $('csv').click();
  else if (f.dataset.tool === 'name') { const name = form['playlist-name'] || ''; form['playlist-name'] = ''; checkPlaylist({...checked.error && checked.file, name}); }
  else if (f.dataset.tool === 'folder') {
    const path = form['folder-path'].trim(), chosen = options('import');
    if (!(await askFor([{tool: 'import', ...chosen, path, title: path.split('/').filter(Boolean).pop() || path, art: ''}])).length) { setImport({}); form['folder-path'] = ''; location.hash = '#inbox'; draw(); }
  }
  else if (f.dataset.tool === 'unzip') {
    const path = form['unzip-path'].trim();
    if (await sure('Restore this backup?', `It puts the data of ${path} back. Only use backups that you made. The present data is saved first. Your music files do not change.`, 'Restore') && await run({tool: 'backup', path})) openLog();
  }
  else if (f.dataset.tool === 'check' && form['check-unchecked'] && !form['check-fast'] && state.unchecked) { if (await start('/api/analyze', {})) openLog(); }
  else if (f.dataset.tool) {
    const tool = f.dataset.tool;
    if (tool === 'phone' && form['phone-push'] && !form['phone-dry-run'] && !await sure('Send the copy to the phone?', 'Music/tunedex on the phone gets the new and changed files. Files there that left your library are deleted, but only those that tunedex put there.', 'Send')) return;
    if (tool === 'clear' && !form['clear-dry-run'] && !await sure('Clear the imported downloads?', 'Their folders go to the trash of this computer, and Soulseek users can no longer get the files from there. The songs in your library stay.', 'Clear')) return;
    if (!await run({tool, ...options(tool)}, tool === 'check' ? plural(state.albums.length, 'album') : '')) return;
    if (tool === 'dedupe') ticks.clear();
    if (RESULTS[tool]) location.hash = RESULTS[tool]; else openLog();
  }
});
document.addEventListener('change', async event => {
  if (event.target.dataset.tick) { ticks.set(event.target.dataset.tick, event.target.checked); draw(); }
  const file = event.target.id === 'csv' && event.target.files[0];
  if (!file) return;
  const content = await file.text();
  event.target.value = ''; // The same file can be chosen again.
  checkPlaylist({filename: file.name, content});
  location.hash = '#playlists/checked';
});
let typing;
document.addEventListener('compositionend', event => { if (['find', 'inbox'].includes(event.target.id)) { form[event.target.id] = event.target.value; draw(); } });
document.addEventListener('input', event => {
  const input = event.target;
  if (!input.id || input.type === 'file') return;
  if (input.id === 'player-at') { $('audio').currentTime = Number(input.value); return; }
  if (input.id === 'player-volume') { $('audio').muted = false; $('audio').volume = input.value / 100; return; }
  if (input.id === 'edition') { drawSongs(Number(input.value)); return $('edition').focus(); }
  form[input.id] = input.type === 'checkbox' ? input.checked : input.value;
  if (input.id.startsWith('set-') && !edited.has(input.id)) { edited.add(input.id); draw(); }
  if (['group', 'which'].includes(input.id)) { input.blur(); draw(); $(input.id).focus(); }
  else if (['find', 'inbox'].includes(input.id)) { clearTimeout(typing); if (!event.isComposing) typing = setTimeout(draw, 120); }
  // These two exclude each other.
  else if (input.checked && ['check-fast', 'check-unchecked'].includes(input.id)) { const other = input.id === 'check-fast' ? 'check-unchecked' : 'check-fast'; form[other] = false; if ($(other)) $(other).checked = false; }
});
const drawn = new Set(); // Pictures that were there once: they do not fade in again.
document.addEventListener('load', event => { const {tagName, src} = event.target; if (tagName === 'IMG' && !drawn.has(src)) { drawn.add(src); move(event.target, [{opacity: 0}, {opacity: 1}], 200); } }, true);
document.addEventListener('error', event => {
  if (event.target.tagName === 'IMG' && event.target.closest('.plot')) { event.target.previousElementSibling.textContent = 'The spectrum could not be drawn'; event.target.remove(); }
}, true);
document.addEventListener('error', event => { if (event.target.tagName === 'IMG' && event.target.closest('.art')) { lost.add(event.target.getAttribute('src')); event.target.remove(); } }, true);
addEventListener('hashchange', () => { hideLyrics(); document.querySelectorAll('dialog[open]').forEach(box => box.close()); go(place, location.hash || '#library'); loadDownloads(); });
addEventListener('focus', () => { if (state && !busy()) load(); });
$('audio').addEventListener('ended', () => { if (!player?.compare) nextSong(); });
$('audio').addEventListener('error', cannotPlay);
$('audio').addEventListener('loadedmetadata', goOn);
for (const name of ['timeupdate', 'durationchange', 'emptied', 'seeking']) $('audio').addEventListener(name, showTime);
for (const name of ['play', 'pause', 'emptied']) $('audio').addEventListener(name, showPlaying);
for (const name of ['playing', 'seeked']) $('audio').addEventListener(name, followLyrics);
$('audio').addEventListener('volumechange', showVolume);
for (const name of ['keydown', 'keyup']) document.addEventListener(name, spaceKey);
for (const name of ['wheel', 'touchmove', 'pointerdown', 'keydown', 'focusin']) $('lyrics').addEventListener(name, () => { reading = Date.now(); }, {passive: true});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && lyrics && !document.querySelector('dialog[open]')) hideLyrics();
  const step = event.target.id === 'player-at' && {ArrowLeft: -5, ArrowRight: 5}[event.key]; // By seconds a song is long.
  if (step) { event.preventDefault(); $('audio').currentTime = Math.max(0, $('audio').currentTime + step); }
});
$('log').addEventListener('close', () => { oldLog = null; drawJob(job); });
setInterval(look, 5000);
setInterval(() => { if (state?.automatic && !document.hidden && !busy()) load(); }, 60000); // The timer imports without this page.
// Until the library is there: the page in its shape, so that nothing jumps.
const SECTIONS = {library: 'Library', inbox: 'Inbox', discover: 'Discover', playlists: 'Playlists', settings: 'Settings'};
$('view').innerHTML = SECTIONS[route()[0]] ? head(SECTIONS[route()[0]], '&nbsp;') + (route()[0] === 'library' ? '<div class="bar"><span class="ghosted tabs-ghost"></span></div><div class="title"><span class="line"></span></div>' + LOADING : waiting('Reading the library…')) : LOADING;
load();
