'use strict';
// Mockups: sample content, and no button does anything.
// index.html shows all of them; ?s=<id>&theme=light|dark shows one.
const icon = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const btn = (label, variant = 'outline', more = '') => `<button type="button" class="btn" data-variant="${variant}" ${more}>${label}</button>`;
const danger = label => btn(label, 'ghost', 'data-tone="danger"');
const art = name => `<span class="art">${icon('library')}${name ? `<img alt="" src="covers/${name}.jpg">` : ''}</span>`;
const item = (cover, title, status, actions = '', tone = 'muted') => `<div class="item">${cover === null ? '' : art(cover)}<div class="text"><b>${title}</b><span class="${tone}">${status}</span></div>${actions && `<div class="actions">${actions}</div>`}</div>`;
const section = (title, about, rows, action = '') => `<section class="section"><div class="title"><h2>${title}</h2><span class="muted">${about}</span>${action}</div>${rows.join('')}</section>`;
const tabs = (rows, now = 0) => `<nav class="tabs">${rows.map(([name, count], i) => `<a href="#" ${i === now ? 'aria-current="page"' : ''}>${name}${count === undefined ? '' : ` <small>${count}</small>`}</a>`).join('')}</nav>`;
const head = (title, about = '', side = '') => `<header class="head"><div><h1>${title}</h1>${about && `<p class="muted">${about}</p>`}</div>${side}</header>`;
const finder = hint => `<div class="search">${icon('search')}<input class="input" type="search" placeholder="${hint}" aria-label="${hint}"></div>`;
const back = to => `<a class="back" href="#">${icon('back')}${to}</a>`;
const field = (label, value = '', hint = '', more = '') => `<div class="field"><label>${label}</label><input type="text" value="${value}" ${more}>${hint && `<p class="muted">${hint}</p>`}</div>`;
const choice = (label, options, hint = '') => `<div class="field"><label>${label}</label><select>${options.map(o => `<option>${o}</option>`).join('')}</select>${hint && `<p class="muted">${hint}</p>`}</div>`;
const note = (title, about, actions) => `<div class="note">${icon('alert')}<div><b>${title}</b><span class="muted">${about}</span></div><div class="actions">${actions}</div></div>`;
const empty = (name, title, about, actions) => `<div class="empty"><header><figure>${icon(name)}</figure><h2>${title}</h2><p>${about}</p></header><div class="actions">${actions}</div></div>`;
const menu = (label, rows, side = '') => `<div class="menu ${side}">${btn(label, 'outline', 'aria-expanded="true"')}<div role="menu">${rows.join('')}</div></div>`;
const entry = (label, tone = '') => `<button type="button" role="menuitem" ${tone && 'data-tone="danger"'}>${label}</button>`;
const dialog = (title, about, body, foot, kind = 'small') => `<dialog class="box ${kind}"><header><h2>${title}</h2>${about && `<p class="muted">${about}</p>`}</header>${body}<footer>${foot}</footer></dialog>`;
const box = (title, about = '', on = false) => `<label><input class="input" type="checkbox" ${on ? 'checked' : ''}><b>${title}</b>${about && `<span class="muted">${about}</span>`}</label>`;
const message = (text, action = '') => `<p id="notice" class="msg" role="status">${icon('done')}<span>${text}</span>${action && btn(action)}</p>`;
const songs = (rows, names = '') => `<table class="songs ${names}"><tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td class="${i > 1 && /Missing|have it|longer|not on it/.test(c) ? 'warn' : ''}">${c}</td>`).join('')}</tr>`).join('')}</tbody></table>`;

const LIBRARY = [['All', 14], ['Needs attention', 2], ['24-bit', 13], ['Vinyl rips', 3]];
const SETTINGS = [['General'], ['Tools'], ['Files made here']];
const ALBUM = [['Hexagram', '4:09'], ['Needles and Pins', '3:23'], ['Minerva', '4:17'], ['Good Morning Beautiful', '3:28'], ['Deathblow', '5:28'], ['When Girls Telephone Boys', '4:36'], ['Battle-axe', ''], ['Lucky You', '4:10'], ['Bloody Cape', '3:37'], ['Anniversary of an Uninteresting Event', '3:57'], ['Moana', '5:02']];

const inbox = (open = true) => head('Inbox', 'New music on its way into your library', tabs([['Now', 8], ['Replaced files', 3]]))
  + `<div class="bar">${finder('Search the Inbox')}<div class="actions">${btn('Look for new folders', 'ghost')}${btn('Import options')}</div></div>`
  + note('A source folder is not there', '/mnt/usb/music. Connect the disk, or change the folder in Settings.', btn('Open Settings'))
  + section('Did not arrive', 'The other person went offline, or the virus check stopped the file', [
    item('origin', 'Origin of Symmetry by Muse', '2 songs did not arrive. groovedex looks for another copy within the hour.', (open ? menu(icon('more') + '<span class="sr-only">More</span>', [entry('Copy the search words'), entry('Remove from the list', 'danger')], 'end-side') : btn(icon('more') + '<span class="sr-only">More</span>')) + btn('Try another copy'), 'warn'),
    item('gore', 'Hearts/Wires by Deftones', 'Did not come out of the virus check.', btn(icon('more') + '<span class="sr-only">More</span>') + btn('Try another copy'), 'warn')], btn('Try both again'))
  + section('Needs your choice', 'No match was sure enough', [item('deftones', 'Deftones by Deftones', '10 of 11 songs', btn('Skip') + btn('Choose a match', 'primary'))])
  + `<section class="section"><div class="title"><h2>Ready to import</h2><span class="muted">In your source folders</span>${btn('Import all 4')}</div>
    <div class="sub"><b>Deftones</b>${btn('Import all 3 by Deftones', 'ghost')}</div>${[['', 'White Pony', 'New album · 11 songs'], ['eyes', 'Diamond Eyes', 'New album · 14 songs'], ['ohms', 'Ohms', 'New album · 10 songs']].map(([c, t, s]) => item(c, t, s, btn('Choose a match') + btn('Import', 'primary'))).join('')}
    <div class="sub"><b>Generic Animal</b></div>${item('', 'Il canto dell’asino', 'New album · 11 songs', btn('Choose a match') + btn('Import', 'primary'))}</section>`
  + section('On the way', 'You can close this page, downloads go on', [item('holes', 'Black Holes and Revelations by Muse', 'Downloading · 7 of 11 songs', '<div class="progress"><span style="width:64%"></span></div>')]);

// Automatic import: the switch is in Settings; these show what it does.
const INBOX = [['Now', 3], ['Replaced files', 3], ['Automatic imports', 4]];
const automatic = () => head('Inbox', 'New music on its way into your library', tabs(INBOX))
  + `<div class="bar">${finder('Search the Inbox')}<div class="actions">${btn('Look for new folders', 'ghost')}${btn('Import options')}</div></div>`
  + `<p class="muted">Automatic import is on. Last look 3 minutes ago. <a class="inline" href="#">Change in Settings</a></p>`
  + section('Needs your choice', 'No match was sure enough', [item('deftones', 'Deftones by Deftones', '10 of 11 songs · tried by itself at 14:05, again tomorrow', btn('Skip') + btn('Choose a match', 'primary'))])
  + section('Ready to import', 'These import by themselves', [
    item('ohms', 'Ohms by Deftones', 'New album · 10 songs · in about 18 minutes, if nothing new arrives', btn('Choose a match') + btn('Import now')),
    item('eyes', 'Diamond Eyes by Deftones', 'New album · 14 songs · at the next look', btn('Choose a match') + btn('Import now'))], btn('Import both now'));
const history = () => head('Inbox', 'New music on its way into your library', tabs(INBOX, 2))
  + section('Automatic imports', 'Newest first. Looks that found nothing new are not listed.', [
    item(null, 'Today, 14:05', '1 album added: White Pony by Deftones · 1 needs your choice', btn('Show log', 'ghost') + btn('Choose a match')),
    item(null, 'Today, 09:40', 'Finished with problems. 1 album added: The Resistance by Muse', btn('Show log'), 'warn'),
    item(null, 'Yesterday, 22:15', '2 albums added: Drones and Absolution by Muse', btn('Show log', 'ghost')),
    item(null, '19 December 2026, 18:30', 'Nothing added · 1 needed your choice', btn('Show log', 'ghost'))]);

const duplicates = () => back('Tools') + head('Duplicate albums', 'All songs of these albums are also in a larger album', btn('Remove 2 albums', 'primary'))
  + `<div class="section">${[['absolution', 'Absolution by Muse', '2003 · 14 songs · all are also in Absolution (XX Anniversary), 28 songs', true], ['eyes', 'Diamond Eyes by Deftones', '2010 · 11 songs · all are also in Diamond Eyes (Deluxe), 14 songs', true], ['showbiz', 'Showbiz by Muse', '1999 · 12 songs · this copy sounds better than the larger album', false]]
    .map(([c, t, s, on]) => `<div class="pick"><input class="input" type="checkbox" aria-label="Remove ${t}" ${on ? 'checked' : ''}>${item(c, t, s, btn('Compare songs'))}</div>`).join('')}</div>
  <p class="muted">Removed files go to the Inbox, under Replaced files. You can restore them from there.</p>`;

const replaced = () => head('Inbox', 'New music on its way into your library', tabs([['Now', 8], ['Replaced files', 3]], 1))
  + `<section class="section"><div class="title"><h2>Replaced files</h2><span class="muted">3 albums, 1.4 GB. Nothing is deleted until you say so.</span>${danger('Delete all for good')}</div>
    <div class="item open">${art('absolution')}<div class="text"><b>Absolution by Muse</b><span class="muted">3 old files · 210 MB · 22 December 2026</span></div><div class="actions">${btn('Hide songs', 'ghost') + danger('Delete for good') + btn('Restore all 3')}</div>
      <div class="inner">${[['Time Is Running Out', '16/44.1 · 28 MB'], ['Butterflies and Hurricanes', '16/44.1 · 36 MB'], ['Thoughts of a Dying Atheist', '16/44.1 · 24 MB']].map(([t, s]) => `<div><b>${t}</b><span class="muted">${s}</span>${danger('Delete') + btn('Restore')}</div>`).join('')}</div></div>
    ${item('gore', 'Gore by Deftones', '1 old file · 112 MB · 22 December 2026', danger('Delete for good') + btn('Restore'))}
    ${item('eyes', 'Diamond Eyes by Deftones', '11 old files · 1.1 GB · 20 December 2026', btn('Show songs', 'ghost') + danger('Delete for good') + btn('Restore all 11'))}</section>`;

const discover = (kind = 0) => {
  const card = ([cover, title, year, mark, on]) => `<div class="release-card"><button type="button" class="album" ${/In library$/.test(mark) ? 'disabled' : `aria-pressed="${!!on}"`}>${art(cover)}<span><b>${title}</b><span class="${/Incomplete/.test(mark) ? 'warn' : 'muted'}">${[year, on ? 'Selected' : mark].filter(Boolean).join(' · ')}</span></span></button><a href="#">See songs</a></div>`;
  return head('Discover', 'Find what an artist has made and get the albums you lack', finder('Search for an artist'))
    + `<div class="head artist"><span class="art face">${icon('discover')}</span><div><h2>Muse</h2><p class="muted">Group, United Kingdom · list of 22 December 2026 · <a href="#" style="text-decoration:underline;text-underline-offset:3px">Check MusicBrainz again</a></p></div>${btn(kind ? 'Select all 3 you lack' : 'Select all 4 you lack')}${kind ? btn('Choose EPs to download', 'primary', 'disabled') : btn('Download 2 albums', 'primary')}</div>
    <div class="bar">${tabs([['Albums', 9], ['EPs', 3], ['Singles', 40], ['Live', 6], ['Compilations', 2]], kind)}<select class="select" aria-label="Which ones"><option>All</option><option>Not in library</option></select></div>
    <div class="covers">${(kind ? [['', 'Dead Star / In Your World', 2002, ''], ['', 'Muscle Museum EP', 1999, ''], ['', 'Muse EP', 1998, '']] : [['', 'Will of the People', 2022, ''], ['', 'Simulation Theory', 2018, 'Downloading · 40%'], ['', 'Drones', 2015, ''], ['', 'The 2nd Law', 2012, '', 1], ['', 'The Resistance', 2009, '', 1], ['holes', 'Black Holes and Revelations', 2006, 'In the Inbox'], ['absolution', 'Absolution', 2003, 'Incomplete in library'], ['origin', 'Origin of Symmetry', 2001, 'In library'], ['showbiz', 'Showbiz', 1999, 'In library']]).map(card).join('')}</div>`;
};

const tool = (title, about, options, label, more = '') => `<form class="tool"><div><h2>${title}</h2><p class="muted">${about}</p>${options.length ? `<div class="options">${options.map(([o, on]) => `<label><input class="input" type="checkbox" ${on ? 'checked' : ''}> ${o}</label>`).join('')}</div>` : ''}${more}</div>${btn(label)}</form>`;
const opened = (...fields) => `<details class="more" open><summary>More options</summary><div class="pair">${fields.join('')}</div></details>`;
const VERSION = ['As in Settings', 'Explicit', 'Clean', 'Radio edit'];
const tools = () => head('Settings', '', tabs(SETTINGS, 1)) + `<div class="section">
  ${tool('Check the library', 'Tests every file and its tags, volume, cover, lyrics and audio quality. Changes nothing.', [['Only songs not checked yet', 1], ['Skip the audio test (faster)']], 'Check')}
  ${tool('Find missing songs', 'Lists the songs that your albums lack. Changes nothing in the library.', [['Also live songs'], ['Match by title and length only (faster)'], ['Make a playlist file']], 'Find', opened(choice('Version of a song, this time', VERSION, 'If you have this version, the others are left out.')))}
  ${tool('Find duplicate albums', 'Lists the albums whose songs are all in a larger album. You choose which ones to remove.', [['Do not compare the sound'], ['Also incomplete albums']], 'Find', opened(choice('Version never to lose', VERSION), choice('Edition to keep', ['As in Settings', 'The larger edition', 'The standard edition'])))}
  ${tool('Get lyrics', 'Looks for word-synced lyrics for every song.', [['Also songs that have them']], 'Get lyrics', opened(field('Songs at the same time', '4', 'The lyrics sites limit requests, so keep it low.', 'inputmode="numeric"')))}
  ${tool('Playlist from Spotify', 'Export the playlist at <a href="#">exportify.net</a>, then choose the CSV file here.', [['Update it if it exists']], 'Choose file')}
  ${tool('Compare with another folder', 'Shows what differs between this library and another one. Changes nothing.', [], 'Compare', field('Other folder', '', '', 'placeholder="/home/…"'))}
  ${tool('Back up', 'Saves the library database, the import history and your marks. Your music and settings are not in it.', [], 'Back up')}</div>`;

const match = () => back('Inbox') + head('Which release is this?', 'Diamond Eyes by Deftones · 12 songs in the folder') + `<div class="columns match"><div class="section">
  ${item('eyes', 'Diamond Eyes (Deluxe)', '2010 · 14 songs · 84% match', btn('Compare songs') + btn('Import as this', 'primary'))}
  <article class="release"><div>${art('eyes')}<div class="text"><h2>Diamond Eyes</h2><span class="muted">Deftones · 2010 · CD, United States · 11 songs</span><span class="warn">71% match, 1 of your songs is not on it</span></div>${btn('Close', 'ghost') + btn('MusicBrainz', 'ghost') + btn('Import as this')}</div>
  ${songs([[1, 'Diamond Eyes', 'Same title'], [2, 'Royal', 'Same title'], [3, 'CMND/CTRL', 'Your file: Cmnd Ctrl'], [4, 'You’ve Seen the Butcher', 'Same title'], [5, 'Beauty School', 'Same title'], [6, 'Prince', 'Same title'], [7, 'Rocket Skates', 'Same title, 24 s longer'], [8, 'Sextape', 'Same title'], [9, 'Risk', 'Same title'], [10, '976‐EVIL', 'Same title'], [11, 'This Place Is Death', 'Same title'], ['', 'Do You Believe', 'Your song is not on it, so it is not imported']], 'names')}</article>
  ${item('', 'Diamond Eyes', '2010 · 3 songs · 41% match', btn('Compare songs') + btn('Import as this'))}</div>
  <form class="panel"><h2>Not in the list?</h2>${field('Artist', 'Deftones')}${field('Album', 'Diamond Eyes')}${field('or MusicBrainz link', '', '', 'placeholder="https://musicbrainz.org/…"')}${btn('Search again')}<hr><b>Import it as it is</b><p class="muted">Keeps the tags of the files, without MusicBrainz.</p>${btn('Import as it is')}</form></div>`;

const album = more => back('Library') + `<header class="top">${art('deftones')}<div><h1>Deftones</h1><p class="artist">Deftones</p><p class="muted">2003 · 10 songs · 42 min</p><div class="badges">${['24/96', 'CD', 'Alternative metal'].map(b => `<span class="badge" data-variant="secondary">${b}</span>`).join('')}</div>
  <div class="actions">${btn('Get a better copy')}${btn('Open in MusicBrainz')}${more}</div></div></header>`
  + note('1 song is missing', '7. Battle-axe', btn('Search on Qobuz') + btn('Download 1 song', 'primary'))
  + `<div class="columns">${songs(ALBUM.map(([t, l], i) => [i + 1, t, '', l ? '24/96' : 'Missing', l]))}
  <aside class="panel"><h2>About this edition</h2><dl>${[['Format', 'CD, United States'], ['Label', 'Maverick'], ['Genres', 'Alternative metal, shoegaze'], ['Added', '22 December 2026'], ['Folder', 'Deftones/2003 - Deftones']].map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl></aside></div>`;

const act = (what, who, status, buttons) => `<div class="act"><small class="muted">${what}</small><b>${who}</b><span class="${/problem/.test(status) ? 'warn' : 'muted'}">${status}</span><div>${buttons}</div></div>`;
const states = () => head('Small states', 'Each one appears inside the screens, not as a page of its own') + `<div class="states">
  <section><h2>The box in the sidebar</h2><div class="row">${act('Searching Soulseek', 'Ohms by Deftones', '2 more in the queue', btn('Stop all') + btn('Show log', 'ghost'))}${act('Importing', 'White Pony by Deftones', 'Finished', btn('Show log', 'ghost') + btn('Close', 'ghost'))}${act('Checking the library', '14 albums', 'Finished with problems', btn('Show log') + btn('Close', 'ghost'))}</div></section>
  <section><h2>Short messages, bottom right</h2><div class="row">${[['Added to the queue', ''], ['Skipped until you reload the page', 'Undo'], ['Folder path copied', '']].map(([t, a]) => `<div class="msg">${icon('done')}<span>${t}</span>${a && btn(a)}</div>`).join('')}<div class="msg"><span class="bad">The library is busy with another task. Try again when it ends.</span></div></div></section>
  <section><h2>Loading albums</h2><div class="frame"><div class="covers" aria-label="Loading">${'<div class="album"><span class="ghosted"></span><span><span class="line"></span></span></div>'.repeat(4)}</div></div></section>
  <section><h2>The page cannot reach groovedex</h2><div class="frame">${empty('alert', 'groovedex is not running', 'Start it again with “groovedex ui”. This page comes back by itself.', btn('Try again'))}</div></section>
  <section><h2>No results</h2><div class="frame">${empty('search', 'Nothing fits “metalica”', 'Check the spelling, or look for the artist in Discover.', btn('Clear the search') + btn('Look in Discover'))}</div></section>
  <section><h2>Without an slskd key</h2>${note('Downloads are off', 'Add an slskd API key to get songs from Soulseek. Everything else works without it.', btn('Open Settings'))}</section></div>`;

const general = () => head('Settings', '', tabs(SETTINGS)) + `<section class="about"><div><h2>Folders</h2><p class="muted">Where your music is and where new music arrives.</p></div><div class="panel">${field('Library folder', '~/Music/library', 'groovedex ties its records to this path, so do not rename the folder later.')}${field('Source folders', '~/slsk/verified', 'Where the album folders to import are. One folder per line.')}${field('Old library', '', 'Sets up the “Left to rebuild” filter in Library.', 'placeholder="Not set"')}<label class="toggle"><span><b>Import new folders by themselves</b><span class="muted">Every 5 minutes, sure matches only. Folders wait until nothing new arrived for half an hour.</span></span><input type="checkbox" role="switch" class="input"></label></div></section>
  <section class="about"><div><h2>What to keep</h2><p class="muted">Used when a song or album exists in several versions.</p></div><div class="panel">${choice('Version of a song', ['No preference'], 'For missing songs and duplicate albums.')}${choice('Edition of an album', ['The larger edition'], 'For duplicate albums.')}</div></section>
  <section class="about"><div><h2>Connections</h2><p class="muted">Optional services. Saved keys are never shown.</p></div><div class="panel">${field('slskd API key', '', 'A key is saved. Type a new one to replace it.', 'placeholder="••••••••••••"')}${field('slskd address', '', 'Leave it empty if slskd runs on this computer.', 'placeholder="http://127.0.0.1:5030"')}${field('Genius token', '', 'A token is saved. Genius is the last source of lyrics.', 'placeholder="••••••••••••"')}<div class="actions">${danger('Delete the key')}${danger('Delete the token')}</div></div></section>
  <div class="head"><div><p class="muted">Saved in ~/.config/groovedex/config.toml</p></div>${btn('Save', 'primary')}</div>`;

// id: [title, section of the sidebar, what is new in it, the page]
const SCREENS = {
  album: ['Album, more actions', 'library', '“More” holds the rare actions: correct a wrong match, copy the folder path, remove the album. A missing song shows in its place in the list.', () => album(menu('More', [entry('Wrong match?'), entry('Copy the folder path'), '<hr>', entry('Remove album', 'danger')]))],
  rematch: ['Correct a wrong match', 'library', 'Opens from “Wrong match?”. The same screen as “Choose a match”, but for an album that is in the library.', () => back('Deftones') + head('Which release is this album?', 'Deftones by Deftones · 10 songs in your library') + `<div class="columns match"><div class="section">
    ${item('deftones', 'Deftones', 'In use now · 2003 · CD, United States · 11 songs', btn('MusicBrainz'))}
    <article class="release"><div>${art('deftones')}<div class="text"><h2>Deftones</h2><span class="muted">2003 · CD, Japan · 12 songs</span><span class="warn">2 songs missing</span></div>${btn('MusicBrainz', 'ghost') + btn('Use this release', 'primary')}</div>${songs([...ALBUM.map(([t, l], i) => [i + 1, t, l ? 'Same title' : 'You don’t have it']), [12, 'Bonus song', 'You don’t have it']], 'names')}</article>
    ${item('deftones', 'Deftones', '2003 · Vinyl, Europe · 11 songs · 1 song missing', btn('Compare songs') + btn('Use this release'))}</div>
    <form class="panel"><h2>Not in the list?</h2>${field('Artist', 'Deftones')}${field('Album', 'Deftones')}${field('or MusicBrainz link', '', '', 'placeholder="https://musicbrainz.org/…"')}${btn('Search again')}<hr><b>What happens</b><p class="muted">The songs get the names, tags and folder of the release you choose. Songs that are not on it stay in the old album.</p></form></div>`],
  hidden: ['Hidden by you', 'library', 'What you marked as fine is listed at the end of “Needs attention”, so every mark can be undone. The message offers Undo right away.', () => head('Library', '14 albums') + tabs(LIBRARY, 1)
    + section('Missing songs', 'On the release, but not in your library', [item('deftones', 'Deftones by Deftones', '7. Battle-axe', btn('Search on Qobuz') + btn('Download 1 song', 'primary'))])
    + section('Under 24-bit', 'A better version may exist', [item('fur', 'Around the Fur by Deftones', '16/44.1', btn('No better version exists') + btn('Get a better copy', 'primary'))])
    + section('Hidden by you', 'groovedex no longer reports these', [item('gore', 'Hearts/Wires by Deftones', 'You said that the sound is fine', btn('See spectrum', 'ghost') + btn('Show again')), item('absolution', 'Absolution by Muse', 'You said that no better version exists', btn('Show again'))]) + message('“Hearts/Wires” is hidden', 'Undo')],
  left: ['Left to rebuild', 'library', 'Only there when an old library is set.', () => head('Library', '14 albums') + tabs([...LIBRARY, ['Left to rebuild', 4]], 4)
    + section('Left to rebuild', 'In your old library, but not in this one yet', [['Toxicity by System of a Down', 14], ['Mezmerize by System of a Down', 11], ['The Resistance by Muse', 11], ['Drones by Muse', 12]].map(([t, n]) => item('', t, `${n} songs in the old library`, btn('Search on Qobuz') + btn('Find in Discover'))))],
  inbox: ['Inbox with a lot going on', 'inbox', 'Search, one group per artist with its own import button, failed downloads with one button for all, and a source folder that is not there.', inbox],
  options: ['Import options', 'inbox', 'Opens from “Import options” and applies to the next import only.', () => inbox(false) + dialog('Import options', 'For the next import only', `<div class="checks">${box('Preview only', 'Shows what would happen in the log. Changes nothing.') + box('Also match by sound', 'Helps with badly tagged files. Slower.') + box('The folders hold only some songs of each album', 'Missing songs do not count against a match.') + box('Do not look for lyrics') + box('Do not check the new songs afterwards') + box('Move the files instead of copying them', 'They leave the source folder, so torrents stop sharing them.') + box('Replace albums that are already in the library', 'The old files go to Replaced files.')}</div>`, btn('Cancel') + btn('Import all 4', 'primary'))],
  match: ['Choose a match, songs compared', 'inbox', 'A weaker match opened under the best one: another length, another title, and a song that is not on the release.', match],
  replaced: ['Replaced files', 'inbox', 'Open an album to restore or delete single songs.', replaced],
  deleteall: ['Delete all replaced files', 'inbox', 'The only step that cannot be undone, so it says so and names the size.', () => replaced() + dialog('Delete all replaced files for good?', '15 old files of 3 albums, 1.4 GB. You cannot undo this. The songs in your library stay.', '', btn('Cancel') + btn('Delete 15 files', 'outline', 'data-tone="danger"'))],
  discover: ['Discover, every kind of release', 'discover', 'Tabs for EPs, singles, live albums and compilations, one button to select all that you lack, and the state of each album.', () => discover()],
  eps: ['Discover, EPs', 'discover', 'The same for every kind of release. Nothing is selected yet, so the button waits.', () => discover(1)],
  songs: ['Songs and editions of an album', 'discover', 'Opens from “See songs”.', () => discover() + dialog('The Resistance', 'Muse · 2009 · 11 songs, 54 min', songs([['Uprising', '5:03'], ['Resistance', '5:46'], ['Undisclosed Desires', '3:56'], ['United States of Eurasia', '5:47'], ['Guiding Light', '4:13'], ['Unnatural Selection', '6:55'], ['MK Ultra', '4:06'], ['I Belong to You', '5:38'], ['Exogenesis: Symphony, Part 1', '4:18'], ['Exogenesis: Symphony, Part 2', '3:56'], ['Exogenesis: Symphony, Part 3', '4:37']].map(([t, l], i) => [i + 1, t, l])) + `<div class="field"><label>Edition</label><select><option>CD, 2009 · 11 songs · 8 releases</option><option>Vinyl, 2009 · 11 songs · 2 releases</option></select></div>`, btn('Copy the search words', 'ghost') + btn('Open in MusicBrainz') + btn('Select', 'primary'), 'middle')],
  artists: ['Several artists with the same name', 'discover', 'The details tell them apart.', () => head('Discover', 'Find what an artist has made and get the albums you lack', finder('Search for an artist')) + section('Which “Muse”?', '3 artists have this name', [['Group, United Kingdom, since 1994', 'You have 4 albums'], ['Group, United States, 1970s'], ['Person, Japan']].map(([d, own]) => item('', 'Muse', [d, own].filter(Boolean).join(' · '), btn('Show albums', own ? 'primary' : 'outline'))))],
  tools: ['Tools with all options', 'settings', 'The rare options sit behind “More options”. They apply to one run; Settings keeps the usual choice.', tools],
  duplicates: ['Duplicate albums', 'settings', 'What “Find duplicate albums” shows. You choose what to remove; an album that sounds better starts unticked.', duplicates],
  remove: ['Remove duplicate albums', 'settings', 'The confirmation.', () => duplicates() + dialog('Remove 2 albums?', 'Absolution by Muse and Diamond Eyes by Deftones. The larger albums stay. The files go to Replaced files, so you can restore them.', '', btn('Cancel') + btn('Remove 2 albums', 'primary'))],
  files: ['Files made here', 'settings', 'Backups, playlists and lists, newest first.', () => head('Settings', '', tabs(SETTINGS, 2)) + `<div class="section">${item(null, 'Backup of 22 December 2026', 'Library database, import history and your marks', btn('Restore') + btn('Download'))}${item(null, 'Songs to listen to.m3u', 'Playlist', btn('Download'))}${item(null, 'missing.csv', 'List of missing songs', btn('Download'))}</div>`],
  general: ['Settings', 'settings', 'As approved, plus the path of the settings file at the end.', general],
  spectrum: ['Spectrum', 'library', 'Approved for computers; here for phones and the light theme.', () => album(btn('More')) + dialog('Spectrum of “Hearts/Wires”', 'One minute of the song. Height is pitch, brightness is loudness.', '<div class="plot"><div><span>48 kHz</span><span>24 kHz</span><span>0</span></div><img alt="Spectrum: the top half is empty" src="covers/spectrum.png"></div><p>The top half is empty: the sound stops at 23.8 kHz, but a 96 kHz file has room up to 48 kHz. It was probably converted from a smaller file.</p>', btn('Close', 'ghost') + btn('It’s fine') + btn('Get another copy', 'primary'), '')],
  attention: ['Needs attention', 'library', 'Approved for computers; here for phones and the light theme.', () => head('Library', '14 albums') + tabs([LIBRARY[0], ['Needs attention', 3], LIBRARY[2], LIBRARY[3]], 1)
    + section('Suspect songs', 'The sound does not match the quality of the file', [item('gore', 'Hearts/Wires', 'Gore by Deftones · 24/96, but the sound stops at 23.8 kHz', btn('See spectrum') + btn('Get another copy', 'primary'))], btn('Get copies of all'))
    + section('Missing songs', 'On the release, but not in your library', [item('deftones', 'Deftones by Deftones', '7. Battle-axe', btn('Search on Qobuz') + btn('Download 1 song', 'primary'))], btn('Download all'))
    + section('Under 24-bit', 'A better version may exist', [item('fur', 'Around the Fur by Deftones', '16/44.1', btn('No better version exists') + btn('Get a better copy', 'primary'))])],
  log: ['Log', 'inbox', 'Approved for computers; here for phones and the light theme.', () => inbox(false) + `<dialog id="log"><header><div><h2>Log</h2><p class="muted">What groovedex is doing, line by line</p></div>${btn('Close', 'ghost')}</header><pre>Deftones - Adrenaline (11 items)\n  Match (<span class="a32">98.8%</span>):\n  Deftones - Adrenaline\n  <span class="a33">≠ tracks</span>\n\nFinished. Albums attempted: 1.\n\nSearching Soulseek: Ohms by Deftones</pre><footer>${btn('Stop all')}</footer></dialog>`],
  emptylibrary: ['Empty library', 'library', 'Approved for computers; here for phones and the light theme.', () => head('Library') + empty('library', 'Your library is empty', 'Import the albums you have downloaded and they show up here. 2 are waiting in the Inbox.', btn('Open Settings') + btn('Open Inbox', 'primary'))],
  emptyinbox: ['Empty Inbox', 'inbox', 'Approved for computers; here for phones and the light theme.', () => head('Inbox', 'New music on its way into your library', tabs([['Now', 0], ['Replaced files', 1]])) + empty('inbox', 'Everything is imported', 'New downloads and new folders in your source folders show up here.', btn('Look for new folders') + btn('Find an artist'))],
  fine: ['Nothing needs attention', 'library', 'Approved for computers; here for phones and the light theme.', () => head('Library', '14 albums') + tabs([LIBRARY[0], ['Needs attention', 0], LIBRARY[2], LIBRARY[3]], 1) + empty('check', 'Nothing needs attention', 'No song is missing or suspect, as far as groovedex can tell.', btn('Check the library again'))],
  states: ['Small states', 'library', 'Finished tasks, short messages, loading, errors, no results, and no slskd key.', states],
  automatic: ['Inbox with automatic import', 'inbox', 'When the switch in Settings is on, the Inbox says so, and each folder says when it is imported. You can still import it now.', automatic],
  history: ['What the automatic import did', 'inbox', 'One line per import, with its log. The tab is there once an automatic import has run.', history],
};

const query = new URLSearchParams(location.search), one = SCREENS[query.get('s')], theme = query.get('theme') === 'light' ? 'light' : 'dark';
document.documentElement.classList.toggle('dark', theme === 'dark');
if (one) {
  const id = query.get('s'), nav = [['library', 'Library', id === 'emptylibrary' ? '' : 14], ['inbox', 'Inbox', {emptylibrary: 2, emptyinbox: '', automatic: 3, history: 3}[id] ?? 8], ['discover', 'Discover', ''], ['settings', 'Settings', '']];
  document.getElementById('root').innerHTML = `<div id="side"><p class="brand">groovedex</p><nav id="nav" aria-label="Sections">${nav.map(([page, name, n]) => `<a href="#" ${page === one[1] ? 'aria-current="page"' : ''}>${icon(page)}<span>${name}</span><small>${n}</small></a>`).join('')}</nav></div><main>${one[3]()}</main>`;
  document.title = `${one[0]}, groovedex mockup`;
  document.querySelector('dialog')?.showModal();
  document.activeElement?.blur();
  document.querySelectorAll('.tabs [aria-current]').forEach(tab => { tab.parentElement.scrollLeft = tab.offsetLeft - tab.parentElement.offsetLeft - 60; });
  document.addEventListener('click', event => { if (event.target.closest('a')) event.preventDefault(); });
} else {
  document.body.className = 'overview';
  const other = theme === 'dark' ? 'light' : 'dark';
  document.getElementById('root').innerHTML = `<main><div class="top-bar"><h1>groovedex mockups</h1><a class="btn" data-variant="outline" href="?theme=${other}">Show the ${other} theme</a></div>
    ${Object.entries(SCREENS).map(([id, [title, , about]], i) => `<article id="${id}"><div><h2>${i + 15} ${title}</h2><p class="muted">${about} <a href="?s=${id}&theme=${theme}" target="_blank" style="text-decoration:underline">Open full size</a></p></div>
      <div class="shots">${['wide', 'phone'].map(k => `<div class="shot ${k}"><iframe loading="lazy" title="${title}, ${k === 'wide' ? 'computer' : 'phone'}" src="?s=${id}&theme=${theme}"></iframe></div>`).join('')}</div></article>`).join('')}</main>`;
}
