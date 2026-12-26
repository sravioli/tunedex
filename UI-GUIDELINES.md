# Guidelines for the page

Rules for everyone who changes `src/groovedex/page/`, people and agents. They describe what the page does now. If a change
needs another rule, change the rule here in the same commit.

The aim: a calm page that answers at once. An icon or a movement must tell the person something. If it only decorates,
leave it out.

## Before you add something

1. Look for a part that exists. Settings is made with [Lit](https://lit.dev), in `settings.js`, and what such pages share
   is in `parts.js`. The rest of the page is built from the functions near the top of `page.js`:

   | You need                               | Use                                             |
   | -------------------------------------- | ----------------------------------------------- |
   | A button, a link that looks like one   | `button()`, `link()`                            |
   | A button that puts a task in the queue | `ask()`: it also shows when the task is waiting |
   | A menu                                 | `menu()`                                        |
   | A row with a cover, text and actions   | `item()`, in a `section()`                      |
   | Tabs, a search field                   | `tabs()`, `finder()`                            |
   | A cover, or an icon in its place       | `art()`                                         |
   | A page with nothing to show            | `empty()`                                       |
   | A page that still loads                | `waiting()`                                     |
   | A question before something is lost    | `sure()`                                        |
   | A short message, with "Undo"           | `say()`, and `fail()` for an error              |

2. Take colors from the variables of Basecoat (`--muted`, `--border`, `--primary`) and our `--warning`. Never write a
   color for one theme only.
3. Put every value that comes from a file, a service or the person through `e()` before it joins HTML. Not in a template
   of Lit, which does so by itself.
4. Lit is the only library for scripts, in `vendor/`. Add no other one, no build step, and nothing from another server.
   The security policy in `ui.py` stays as it is.

## Icons

- Icons come from [Lucide](https://lucide.dev), as a `<symbol>` in `index.html`. Do not draw your own or mix sets.
- An icon stands beside its label. Only well-known actions go without one (play, close, more), and those need an
  `aria-label`.
- One action has one icon on every page. The list is `ACTIONS` in `parts.js`: `button()`, `link()` and `menu()` find the
  icon by the first words of the label. For a new action, add a line there, not an icon at the button.
- States have their icons in `SIGNS`, tools in `TOOLS`. Each card of Settings has one too, as `card()` in `settings.js`.
- No icons on headings, tabs, "Close", "Cancel" or "It's fine".

## Buttons and lists

- A list has one filled button at most, for the whole list. The buttons in its rows are `outline`. If there is one row
  only, its main action may be filled.
- The label says what happens: "Remove 2 albums", not "OK".
- Rare or dangerous actions go into the menu at the end of the row. What deletes has `data-tone="danger"`.
- Give "Undo" where the action can be taken back. Ask first with `sure()` where it cannot.
- A row that leads to an album opens it wherever it is pressed. Pass the address to `item()` as `href`.
- Say why a button is off.
- Lists that can grow go through `begin()`: 200 rows, then "Show all".

## Motion

Movement shows what changed: where something came from, or where it went.

| What                                        | How long      |
| ------------------------------------------- | ------------- |
| Under the pointer, small fades              | 120 to 160 ms |
| Tabs, rows that close, dialogs, the player  | 120 to 200 ms |
| A switch, fields that come in, "Save"       | 160 to 180 ms |
| A cover that opens its album                | 260 ms        |
| Progress bars                               | 400 ms        |
| Endless: the bars of the song, the spinners | While it runs |

- Things leave faster than they come, and use the curve `--ease`.
- Never make a click wait for an animation.
- Move only `transform`, `translate`, `scale`, `rotate` and `opacity`. Colors may fade. The row that closes and the
  progress bars are the exceptions.
- With reduced motion nothing moves. In CSS, put movement in `@media (prefers-reduced-motion: no-preference)`. In
  JavaScript, use `move()`, which checks it.
- Effects under the pointer belong in `@media (hover: hover)`. A touch screen must reach the same action without them.
- When nothing changes, nothing moves, except while a song plays or a task runs.

Do not add: covers that zoom or tilt, rows that lift, glows, gradients, blur, bounce, cards that come in one after
another, numbers that count up, colors taken from covers, or "sparkles".

## Speed

- Build a page as a string in `pages`, then let `draw()` put it in place. It changes only what differs, so the focus, open
  menus and running animations stay. Do not write to `#view` yourself.
  A page made with Lit gives a template in place of the string.
- Show the result of a press at once. If groovedex must answer first, use `hold()`: the button shows that it works.
- Show what is known, and fill in the rest when it comes. No empty page while something loads.
- Think of 3000 albums. A search or a change to one album should take less than 0.1 s, and a whole page less than 0.3 s.

## Everyone can use it

- Everything works with the keyboard, and the focus stays where the person was, also after a redraw and on the way back.
- Each button has a name of its own for a screen reader. `item()` adds the album or song to it.
- Color is never the only sign: "Suspect" also has an icon and a word.
- On a phone, targets are at least 40 px high, and nothing scrolls sideways.

## Words

Short, plain sentences. Name the thing as the person knows it. Say what happened and what to do next. "The library cannot
be read" and "Try again", not an error code alone. A heading has a capital only at its start.

## Before you commit

1. Run the tests of the page:
   `uv run pytest tests/test_accessibility.py tests/test_redraw.py tests/test_lit.py tests/test_page.py`. They
   check the names of buttons, contrast, missing icons, the focus and redraws. They do not see how the page looks.
2. Look at the page yourself: dark and light, at 1440, 850 and 390 px, with reduced motion, in Chromium and Firefox. Do
   not use your real library: groovedex may start tasks by itself.
3. If you changed what a person can do, update [docs/page.md](docs/page.md).
