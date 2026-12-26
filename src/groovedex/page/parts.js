// What the pages made with Lit share. Lit escapes each value by itself.
import {html, nothing} from './lit.js';

export const WAIT = 'Some buttons are grey: groovedex does one task at a time. Imports and downloads can still join the queue.';
// The icon of an action, by how its label begins: the same one on every page. The first that fits counts. Labels that are not here have none.
const ACTIONS = [[/^(Play|Listen)\b/, 'play'], [/^Stop looking/, 'hide'], [/^Stop\b/, 'stop'], [/^Compare$/, 'compare'], [/^Download\b/, 'download'], [/^Get a better copy/, 'better'], [/^(Get another copy|Get copies|Try another copy)/, 'another'],
  [/^Try (again|both|all)/, 'retry'], [/^Buy\b/, 'buy'], [/^Import options/, 'options'], [/^Import\b/, 'import'], [/^Restore\b/, 'restore'], [/^See spectrum/, 'spectrum'], [/^(Open in )?(MusicBrainz|Bandcamp|Discogs)$|^Search on|^Add it to MusicBrainz/, 'external'], [/^Show log/, 'log'],
  [/^(Look for new folders|Look now|Ask again|Check again|Check slskd|Search again)/, 'refresh'], [/^(Looking|Asking|Searching)\b/, 'running'], [/^Queued/, 'queued'], [/^Choose a match/, 'choose'], [/^Copy\b/, 'copy'], [/^Delete\b/, 'trash'], [/^Remove\b/, 'remove'],
  [/^Show again/, 'show'], [/^Hide$/, 'hide'], [/^Save for later/, 'later'], [/^(Undo|Discard)/, 'undo'], [/^Find missing songs/, 'gaps'], [/in Discover$/, 'discover'], [/^Wrong match/, 'disc'], [/^Get tags/, 'tags'],
  [/^Edit$/, 'edit'], [/^Change cover/, 'image'], [/^Show all tags/, 'table'], [/^Show back cover/, 'booklet'], [/^Open in player/, 'player'], [/^Shuffle/, 'mix'], [/^Numbers$/, 'numbers'], [/^Save the list/, 'file'],
  [/^Ask (Bandcamp|Discogs) too|^Search for\b/, 'search'], [/^Ask it now/, 'refresh'], [/^Take back/, 'undo'], [/^(Translate|Hide the translation)$/, 'translate'], [/^(No stars|\d stars?)$/, 'star'], [/^Favorite$/, 'heart'], [/^Not a favorite$/, 'unheart']];
export const iconOf = label => ACTIONS.find(([words]) => words.test(label))?.[1];
export const icon = name => html`<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
export const labelled = label => html`${iconOf(label) ? icon(iconOf(label)) : nothing}${label}`;
export const head = title => html`<header class="head"><div><h1>${title}</h1></div></header>`;
export const tabs = (label, rows, now) => html`<nav class="tabs" aria-label="${label}">${rows.map(([id, href, name]) => html`<a href="${href}" aria-current="${id === now ? 'page' : nothing}">${name}</a>`)}</nav>`;
