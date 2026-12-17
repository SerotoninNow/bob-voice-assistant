"""Turn a stream of text deltas into speakable sentences."""

from __future__ import annotations

import re

# End of sentence: . ! ? (optionally followed by quotes/brackets), then whitespace.
_BOUNDARY = re.compile(r"""([.!?…]+["')\]]*)\s+""")
_MARKDOWN = re.compile(r"[*_`#>|~]+")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
# Bare web addresses (search results come with them): dropped, not read out.
# Trailing punctuation stays, so "...forecast.gov." keeps its full stop.
_URL = re.compile(r"""(?:https?://|www\.)[^\s()<>\[\]]*[^\s()<>\[\].,;:!?'"]""")
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([.,;:!?])")
_BULLET = re.compile(r"^\s*(?:[-•]|\d+[.)])\s+", re.MULTILINE)

MIN_CHARS = 20  # don't send tiny fragments like "Hi." on their own unless at the end

# The first piece of a reply may also end at a comma, semicolon, colon or dash, so the
# voice can start sooner (Kokoro takes about 1 s per 30 characters on this CPU). Not a
# comma before a digit, so "December 17, 2026" stays together.
_FIRST_BOUNDARY = re.compile(r"""([,;:—–]+["')\]]*)\s+(?!\d)""")
FIRST_MIN_CHARS = 6


def clean(text: str) -> str:
    """Strip markdown that slipped through so it isn't read aloud."""
    text = _LINK.sub(r"\1", text)
    text = _URL.sub("", text)
    text = _EMPTY_BRACKETS.sub("", text)
    text = _BULLET.sub("", text)
    text = _MARKDOWN.sub("", text)
    text = re.sub(r"\s+", " ", text)
    return _SPACE_BEFORE_PUNCT.sub(r"\1", text).strip()


class SentenceSplitter:
    def __init__(self) -> None:
        self._buf = ""
        self._first = True  # nothing emitted yet in this reply

    def feed(self, delta: str) -> list[str]:
        """Add streamed text; return any sentences that are now complete."""
        self._buf += delta
        out: list[str] = []
        start = 0
        if self._first:
            m = _FIRST_BOUNDARY.search(self._buf)
            s = _BOUNDARY.search(self._buf)
            if m and (not s or m.start() < s.start()) and len(self._buf[:m.end(1)].strip()) >= FIRST_MIN_CHARS:
                out.append(self._buf[:m.end(1)])
                start = m.end()
        for m in _BOUNDARY.finditer(self._buf, start):
            candidate = self._buf[start:m.end(1)]
            if len(candidate.strip()) >= MIN_CHARS:
                out.append(candidate)
                start = m.end()
        # Also break on blank lines (paragraphs).
        self._buf = self._buf[start:]
        if "\n\n" in self._buf:
            head, _, self._buf = self._buf.rpartition("\n\n")
            out.append(head)
        out = [s for s in (clean(x) for x in out) if s]
        if out:
            self._first = False
        return out

    def flush(self) -> list[str]:
        """Return whatever is left at the end of the reply."""
        rest, self._buf = clean(self._buf), ""
        return [rest] if rest else []
