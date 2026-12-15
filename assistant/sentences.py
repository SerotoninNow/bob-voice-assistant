"""Turn a stream of text deltas into speakable sentences."""

from __future__ import annotations

import re

# End of sentence: . ! ? (optionally followed by quotes/brackets), then whitespace.
_BOUNDARY = re.compile(r"""([.!?…]+["')\]]*)\s+""")
_MARKDOWN = re.compile(r"[*_`#>|~]+")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_BULLET = re.compile(r"^\s*(?:[-•]|\d+[.)])\s+", re.MULTILINE)

MIN_CHARS = 20  # don't send tiny fragments like "Hi." on their own unless at the end


def clean(text: str) -> str:
    """Strip markdown that slipped through so it isn't read aloud."""
    text = _LINK.sub(r"\1", text)
    text = _BULLET.sub("", text)
    text = _MARKDOWN.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


class SentenceSplitter:
    def __init__(self) -> None:
        self._buf = ""

    def feed(self, delta: str) -> list[str]:
        """Add streamed text; return any sentences that are now complete."""
        self._buf += delta
        out: list[str] = []
        start = 0
        for m in _BOUNDARY.finditer(self._buf):
            candidate = self._buf[start:m.end(1)]
            if len(candidate.strip()) >= MIN_CHARS:
                out.append(candidate)
                start = m.end()
        # Also break on blank lines (paragraphs).
        self._buf = self._buf[start:]
        if "\n\n" in self._buf:
            head, _, self._buf = self._buf.rpartition("\n\n")
            out.append(head)
        return [s for s in (clean(x) for x in out) if s]

    def flush(self) -> list[str]:
        """Return whatever is left at the end of the reply."""
        rest, self._buf = clean(self._buf), ""
        return [rest] if rest else []
