"""Small text helpers shared by the engine's modules."""

from __future__ import annotations

import textwrap


def brief(text: str, width: int) -> str:
    """Text on one line, cut at a whole word with an ellipsis when longer than width, so a shortened line reads as
    shortened. A single word longer than width is cut inside it."""
    text = ' '.join(text.split())
    if len(text) <= width:
        return text
    cut = textwrap.shorten(text, width, placeholder=' …')
    return cut if cut != '…' else text[: width - 1] + '…'
