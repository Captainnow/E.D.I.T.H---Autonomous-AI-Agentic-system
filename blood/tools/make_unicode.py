"""Writes unicode_data.blood: the Unicode foldings Blood's library doesn't have yet.

COMPAT: characters that only look different (fullwidth, maths, ligatures) -> plain ones.
FOLD:   Python's str.casefold() for every character it changes.
Run again if EDITH moves to a newer Python:  python tools/make_unicode.py
"""

import pathlib
import sys
import unicodedata as u


def rows(change):
    out = []
    for c in map(chr, range(0x110000)):
        if 0xD800 <= ord(c) <= 0xDFFF:
            continue
        new = change(c)
        if new is not None:
            out.append(f"{ord(c):x} " + " ".join(f"{ord(x):x}" for x in new))
    return ";".join(out)


def compat(c):
    k = u.normalize("NFKD", c)
    return k if k != u.normalize("NFD", c) else None


def fold(c):
    f = c.casefold()
    return f if f != c else None


text = (
    "/// Made by tools/make_unicode.py. Don't edit by hand.\n"
    f"/// Unicode {u.unidata_version}, from Python {sys.version.split()[0]}.\n"
    "namespace edith.norm\n\n"
    f'priv const COMPAT: str = "{rows(compat)}"\n\n'
    f'priv const FOLD: str = "{rows(fold)}"\n'
)
pathlib.Path(__file__).parent.parent.joinpath("unicode_data.blood").write_text(
    text, encoding="utf-8", newline="\n"
)
