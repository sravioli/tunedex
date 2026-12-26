"""The modules of the page as one script, for tests that read or run it without a server."""

import re

from groovedex import ui

MODULES = ("parts.js", "settings.js")  # Each one after those that it imports.
# Lit draws into a real document. Here a template gives its text. test_lit.py has the real one.
LIT = r"""
export const nothing = Symbol('nothing');
export const live = value => value;
const escaped = value => String(value).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const written = value => value === nothing || value == null ? '' : Array.isArray(value) ? value.map(written).join('') : value.template ? String(value) : escaped(value);
export const html = (texts, ...values) => Object.assign(new String(texts.reduce((all, text, at) => {
  const value = values[at - 1], [, kind, name] = /\s([?.])?([\w-]+)="?$/.exec(all) || [];
  if (kind || name && value === nothing) { // Not a plain attribute: `?name=`, `.name=`, or one that goes.
    all = all.replace(/\s[?.]?[\w-]+="?$/, '');
    if (kind ? value !== nothing && value !== false && value !== '' : false) all += kind === '?' || value === true ? ` ${name}` : ` ${name}="${escaped(value)}"`;
    return all + text.replace(/^"/, '');
  }
  return all + written(value) + text;
})), {template: true});
export const render = template => { document.getElementById('view').innerHTML = String(template); };
"""


def source() -> str:
    """All that is written for the page, without the libraries."""
    return "\n".join((ui.PAGE / name).read_text() for name in (*MODULES, "page.js"))


def script() -> str:
    """Each module in a function of its own, as some names are in more than one."""
    def joined(text: str) -> str:
        text = re.sub(r"^import (\{.*\}) from './(.*)';", r"const \1 = modules['\2'];", text, flags=re.MULTILINE)
        return re.sub(r"^export ", "", text, flags=re.MULTILINE)

    parts = ["'use strict';\nconst modules = {};"]
    for name, text in (("lit.js", LIT), *((name, (ui.PAGE / name).read_text()) for name in MODULES)):
        names = ", ".join(re.findall(r"^export (?:const|function) (\w+)", text, re.MULTILINE))
        parts.append(f"modules['{name}'] = (() => {{\n{joined(text)}\nreturn {{{names}}};\n}})();")
    return "\n".join((*parts, joined((ui.PAGE / "page.js").read_text())))
