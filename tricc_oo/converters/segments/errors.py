"""Messages and errors of the segments and dispatch entries."""

from __future__ import annotations

from typing import Any


def render(code: str, **values: Any) -> str:
    """A message of ``tricc_oo/lang/errors.json`` for the export (shared with DrawTRICC)."""
    from tricc_oo.converters.lang_data import render_message

    return render_message(code, "export", **values)


class TriccSegmentError(ValueError):
    """An intervention's segments that cannot be built.

    Attributes:
        code: ``E_SEGMENT_*`` / ``E_DISPATCH_*``.
        message: The message without the code.
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message

    @classmethod
    def of(cls, code: str, **values: Any) -> "TriccSegmentError":
        """The error with its ``errors.json`` message."""
        return cls(code, render(code, **values))
