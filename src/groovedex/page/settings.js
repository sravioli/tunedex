// The section Settings, and the setup while there is no library.
import {html, live, nothing} from './lit.js';
import {WAIT, head, icon, labelled, tabs} from './parts.js';

// Each secret: its name, and what is no longer done without it.
export const KEYS = {
  slskd_key: ['slskd key', 'Downloads from Soulseek stop working until you add a key.'],
  genius_token: ['Genius token', 'Genius is then no longer a source of lyrics.'],
  acoustid_key: ['AcoustID key', 'You can then no longer share fingerprints.'],
  setlist_key: ['setlist.fm key', 'You can then no longer make playlists of concerts.'],
  discogs_token: ['Discogs token', 'You can then no longer ask Discogs for a match.'],
  musicbrainz_token: ['MusicBrainz token', 'You can then no longer add your albums to your collection.'],
  translator_key: ['translator key', 'You can then no longer translate lyrics.'],
  server_key: ['key of the music server', 'The server may then refuse to look for new files.'],
};
const TABS = [['', '#settings', 'General'], ['services', '#settings/services', 'Services'], ['devices', '#settings/devices', 'Phone and server']];

const section = (title, about, cards, action = nothing) => html`<section class="section"><div class="title"><h2>${title}</h2><span class="muted">${about}</span>${action}</div>${cards}</section>`;

// `form` holds what the person typed, by input ID, also on the other tabs. "Save" saves all of it.
export function settings({state, form, edited, busy}) {
  const saved = state.settings.values;
  const value = name => form[`set-${name}`] ?? (typeof saved[name] === 'boolean' ? '' : saved[name] ?? '');
  // The card of a tool, for settings: `names` are those in it. With one alone, the title is its label.
  const card = (sign, title, about, names, {fields = nothing, control = nothing} = {}) => html`<div class="tool ${names.some(name => edited.has(`set-${name}`)) ? 'changed' : ''}">${icon(sign)}<div>
    <h3>${names.length === 1 ? html`<label for="set-${names[0]}">${title}</label>` : title}${names.some(name => saved[name] === true) ? html` <span class="badge" data-variant="secondary">${icon('check')}Key saved</span>` : nothing}</h3>
    <p class="muted">${about}</p>${fields === nothing ? nothing : html`<div class="pair">${fields}</div>`}</div>${control}</div>`;
  const input = (name, placeholder = 'Not set') => html`<input type="text" id="set-${name}" placeholder="${placeholder}" autocomplete="off" .value=${live(value(name))}>`;
  const secret = name => html`<input type="password" id="set-${name}" placeholder="${saved[name] ? '••••••••••••' : nothing}" autocomplete="off" .value=${live(value(name))}>
    ${saved[name] ? html`<p class="muted">Type a new one to replace it.${state.setup ? nothing : html` <button type="button" class="inline" data-tone="danger" data-forget="${name}" ?disabled=${busy}>Delete the ${KEYS[name][0]}</button>`}</p>` : nothing}`;
  const only = content => html`<div class="field">${content}</div>`;
  const field = (name, label, content, hint = '', fresh = false) => html`<div class="field ${fresh ? 'fresh' : ''}"><label for="set-${name}">${label}</label>${content}${hint ? html`<p class="muted">${hint}</p>` : nothing}</div>`;
  const select = (name, options) => html`<select class="select" id="set-${name}">${options.map(([id, text]) => html`<option value="${id}" .selected=${live(id === value(name))}>${text}</option>`)}</select>`;
  const choice = (sign, title, about, name, options) => card(sign, title, about, [name], {control: select(name, options)});

  const folders = () => section('Folders', 'Where your music is and where new music arrives', html`
    ${card('library', 'Library folder', `groovedex ties its records to this path, so do not rename the folder later.${state.setup ? ' If it is not there yet, the first import makes it.' : ''}`, ['library'],
      {fields: only(html`<input type="text" id="set-library" required .value=${live(value('library'))}>`)})}
    ${card('inbox', 'Source folders', 'Where the album folders to import are. One folder per line.', ['source'], {fields: only(html`<textarea class="textarea" id="set-source" rows="1" .value=${live(value('source'))}></textarea>`)})}
    ${byItself(state.setup ? state.setup.timer : true)}
    ${state.setup ? nothing : card('archive', 'Old library', 'The library that this one replaces. Sets up the “Left to rebuild” filter in Library.', ['old'], {fields: only(input('old'))})}`);
  const byItself = timer => card('import', 'Import new folders by themselves', timer ? 'Every 5 minutes, sure matches only. Folders wait until nothing new arrived for half an hour.' : 'This needs systemd, which is not here.', ['auto'],
    {control: html`<input class="input" type="checkbox" role="switch" id="set-auto" ?disabled=${!timer} .checked=${live(!!(form['set-auto'] ?? state.settings.auto))}>`});
  const versions = () => section('What to keep', 'When a song or album exists in several versions', html`
    ${choice('note', 'Version of a song', 'For missing songs and duplicate albums.', 'keep', [['', 'No preference'], ['explicit', 'Explicit (album version)'], ['clean', 'Clean'], ['radio', 'Radio edit']])}
    ${choice('double', 'Edition of an album', 'For duplicate albums.', 'prefer', [['', 'Default (the larger edition)'], ['deluxe', 'The larger edition'], ['standard', 'The standard edition']])}`);
  const editions = () => section('Preferred editions', 'The order in “Choose a match” when releases fit nearly the same', html`
    ${card('globe', 'Countries', 'Codes with two letters, the best first. XE is Europe, XW is worldwide. Imports without your choice do not use it.', ['prefer_country'], {fields: only(input('prefer_country', 'GB,XE'))})}
    ${choice('disc', 'First edition', 'The release of the year in which the album came out.', 'prefer_original', [['', 'No preference'], ['yes', 'Before later ones']])}`);
  const programs = () => section('Programs', 'groovedex uses them for some of its work', state.programs.length
    ? state.programs.map(({name, without}) => card('alert', `${name} is not installed`, html`Without it: ${without.split('`').map((text, at) => at % 2 ? html`<code>${text}</code>` : text)}.`, []))
    : card('check', 'All of them are installed', 'Nothing is missing.', []),
  html`<button type="button" class="btn" data-variant="outline" data-refresh>${labelled('Check again')}</button>`);

  const downloads = () => section('Downloads', 'From Soulseek, through slskd', html`
    ${card('download', 'slskd', 'docs/soulseek.md tells how to make a key.', ['slskd_key', 'slskd_url'], {
      fields: html`${field('slskd_key', 'API key', secret('slskd_key'))}${field('slskd_url', 'Address', input('slskd_url', 'http://127.0.0.1:5030'), 'Leave it as it is if slskd runs on this computer.')}`,
      control: html`<button type="button" class="btn" data-variant="outline" data-check-slskd>${labelled('Check slskd')}</button>`})}
    ${saved.slskd_key && !state.setup ? choice('clean', 'Clear imported downloads', 'Moves Soulseek downloads whose songs are all in the library to the trash, also those of earlier imports, and takes them off the list of slskd. By hand: in Library, under Maintenance.', 'clear_downloads', [['', 'Only by hand'], ['yes', 'After each import']]) : nothing}`);
  const genius = () => card('lyrics', 'Genius token', 'Adds Genius as the last source of lyrics.', ['genius_token'], {fields: only(secret('genius_token'))});
  const lyrics = () => section('Lyrics', 'One more source, and translations', html`${genius()}
    ${card('translate', 'Microsoft Translator', 'For “Translate” beside the lyrics of the song that plays. The service gets the lyrics when you press it.', ['translator_key', 'translate_to'], {
      fields: html`${field('translator_key', 'Key', secret('translator_key'))}${field('translate_to', 'Translate to', input('translate_to'), 'The code of a language, such as en, it or pt-BR.')}`})}`);
  const playlists = () => section('Playlists and plays', 'For the tools in Playlists', html`
    ${card('radio', 'ListenBrainz name', 'Your user name there, not a token. For “Playlists from ListenBrainz” and “Update plays”.', ['listenbrainz_user'], {fields: only(input('listenbrainz_user'))})}
    ${card('concert', 'setlist.fm key', 'From setlist.fm/settings/api. Only for “From a concert”.', ['setlist_key'], {fields: only(secret('setlist_key'))})}`);
  const catalogs = () => section('Matches and pictures', 'More to choose from, and faces for your artists', html`
    ${card('search', 'Discogs token', 'From discogs.com/settings/developers. Only for “Ask Discogs too” when you choose a match.', ['discogs_token'], {fields: only(secret('discogs_token'))})}
    ${choice('person', 'Pictures of artists', 'groovedex asks MusicBrainz and Wikidata once for each of your artists. Your browser gets the pictures from Wikimedia.', 'artist_pictures', [['', 'None'], ['yes', 'In the library']])}`);
  const sharing = () => section('Sharing', 'For “Share” in Library, under Maintenance', html`
    ${card('fingerprint', 'AcoustID key', 'Your own key, from acoustid.org/api-key.', ['acoustid_key'], {fields: only(secret('acoustid_key'))})}
    ${card('collection', 'MusicBrainz', 'The token is from musicbrainz.org/account/applications. It is not your password.', ['musicbrainz_user', 'musicbrainz_token'], {
      fields: html`${field('musicbrainz_user', 'User name', input('musicbrainz_user'))}${field('musicbrainz_token', 'Token', secret('musicbrainz_token'))}`})}`);

  const phone = () => section('Phone', 'A smaller copy of the library. “Copy for the phone” in Library, under Maintenance, makes it', html`
    ${card('phone', 'Phone folder', 'Where the copy is kept, on this computer or a disk. It must be there already, and must not be in the library or a source folder.', ['phone'], {fields: only(input('phone'))})}
    ${choice('sound', 'Quality', 'Another quality makes the songs again. Lossy songs are always copied as they are.', 'phone_quality', [['', 'Opus 160 (about 70 MB an hour)'], ['opus-96', 'Opus 96 (smallest)'], ['opus-128', 'Opus 128'], ['opus-192', 'Opus 192'], ['opus-256', 'Opus 256'], ['mp3-320', 'MP3 320 (for old players)'], ['flac-16', 'FLAC, 16-bit (no loss for CD quality)'], ['original', 'The original files']])}
    ${card('smart', 'Only songs that fit', 'A search, as in Library, such as rating:3.. for songs with three stars or more. The others leave the copy, not the library.', ['phone_rule'], {fields: only(input('phone_rule', 'All songs'))})}`);
  const server = () => { const kind = value('server'), fresh = kind !== (saved.server ?? ''); // Just chosen: its fields come in.
    return section('Music server', 'After each change of the library, groovedex asks it to look for new files', card('server', 'Server', 'It reads the same folder as groovedex.', ['server', 'server_url', 'server_user', 'server_key'], {
      fields: html`${field('server', 'Kind', select('server', [['', 'None'], ['subsonic', 'Subsonic, Navidrome, Airsonic'], ['emby', 'Jellyfin, Emby'], ['plex', 'Plex'], ['kodi', 'Kodi'], ['mpd', 'MPD']]))}
        ${kind ? field('server_url', 'Address', input('server_url', kind === 'mpd' ? 'localhost:6600' : 'http://127.0.0.1:4533'), kind === 'mpd' ? 'With its port, without http://.' : 'With its port.', fresh) : nothing}
        ${['subsonic', 'kodi'].includes(kind) ? field('server_user', 'Name', input('server_user'), 'Your name there.', fresh) : nothing}
        ${kind || saved.server_key ? field('server_key', {emby: 'API key', plex: 'Token'}[kind] || 'Password', secret('server_key'), '', fresh) : nothing}`,
      control: saved.server ? html`<button type="button" class="btn" data-variant="outline" data-askserver ?disabled=${busy}>${labelled('Ask it now')}</button>` : nothing})); };

  const save = text => html`<div class="head save ${edited.size ? 'unsaved' : ''}"><div><p class="muted">${edited.size ? html`${icon('edit')}<b>Unsaved changes</b>` : text}</p></div>
    ${edited.size ? html`<button type="button" class="btn" data-variant="outline" data-discard>${labelled('Discard')}</button>` : nothing}
    ${edited.size || state.setup ? html`<button class="btn" ?disabled=${busy}>Save</button>` : nothing}</div>`;
  const pages = {
    '': () => html`${folders()}${versions()}${editions()}${programs()}`,
    services: () => html`<p class="muted">All of them are optional, and asked only for what is said here. Saved keys are never shown.</p>${downloads()}${lyrics()}${playlists()}${catalogs()}${sharing()}`,
    devices: () => html`${phone()}${server()}`,
  };
  return {
    page(tab) {
      const now = Object.hasOwn(pages, tab ?? '') ? tab ?? '' : '';
      return html`${head('Settings')}${tabs('Settings', TABS, now)}${busy ? html`<p class="muted">${WAIT}</p>` : nothing}
        <form id="settings">${pages[now]()}${save(`Saved in ${state.settings.path} · groovedex ${state.version}`)}</form>`;
    },
    // While there is no library: in place of every page.
    setup: () => html`<header class="head"><div><h1>Set up groovedex</h1><p class="muted">Only the library folder is needed. You can change everything later in Settings.</p></div></header>
      <form id="settings">${folders()}${downloads()}${section('Lyrics', 'Optional, like the downloads', genius())}${programs()}${save(`Will be saved in ${state.settings.path}`)}</form>`,
  };
}
