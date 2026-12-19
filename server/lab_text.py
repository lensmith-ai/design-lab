"""The one rule for text that came from a note or a page. Used by the server (on the way in), by the status list and by the
brief maker (on the way out), so all three remove the same characters. Python standard library only.

A character is removed when it is:
  - a control character (Unicode category Cc), except newline and tab in multi-line text;
  - a format character (Cf): zero-width space, joiner and non-joiner, word joiner, byte order mark, soft hyphen,
    the bidirectional marks, embeddings, overrides and isolates, and the Tag characters U+E0000 to U+E007F;
  - a line or paragraph separator (Zl, Zp), a surrogate (Cs), a private-use (Co) or an unassigned (Cn) code point;
  - a variation selector (U+FE00 to U+FE0F, U+E0100 to U+E01EF, U+180B to U+180F), the combining grapheme joiner U+034F,
    or a Hangul filler (U+115F, U+1160, U+3164, U+FFA0).
Everything else is kept as it was typed. Emoji that are built with a zero-width joiner or a variation selector fall apart
into their pieces; that is the price of removing every invisible character.
"""
import unicodedata

DROP_CATEGORIES = frozenset(('Cc', 'Cf', 'Zl', 'Zp', 'Cs', 'Co', 'Cn'))
INVISIBLE = frozenset([0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0] + list(range(0x180B, 0x1810)) + list(range(0xFE00, 0xFE10))
                      + list(range(0xE0100, 0xE01F0)))


def is_kept(ch: str, multiline: bool = True) -> bool:
    if ch == '\n' or ch == '\t':
        return multiline
    o = ord(ch)
    return o not in INVISIBLE and unicodedata.category(ch) not in DROP_CATEGORIES


def clean_block(s, limit: int) -> str:
    """Multi-line text (a note's words): newlines and tabs stay, every other removed character goes; trimmed; capped."""
    s = str(s if s is not None else '').replace('\r\n', '\n').replace('\r', '\n')
    return ''.join(ch for ch in s if is_kept(ch)).strip()[:limit]


def clean_line(s, limit: int) -> str:
    """One line (a selector, a page address, the text copied from a page): removed characters and all whitespace runs become
    one space; trimmed; capped."""
    s = str(s if s is not None else '')
    s = ''.join(ch if is_kept(ch, multiline=False) else ' ' for ch in s)
    return ' '.join(s.split())[:limit]
