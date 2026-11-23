"""A tiny SVG writer for the static report charts (matplotlib is not a dependency).

Charts are written against colour roles, not raw hex: the ``<style>`` block defines each
role for light and dark surfaces (the dark steps are chosen for the dark surface, not an
automatic inversion), so a chart opened in a dark-mode viewer stays legible. Categorical
slots follow a fixed order validated for colour-vision deficiency; at most three series
share a plot. Every mark carries a ``<title>``, the native tooltip of a static SVG, and
every chart has a table view in the report beside it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from html import escape

__all__ = ["SERIES", "Svg", "nice_ticks"]

SERIES = ("s1", "s2", "s3")
"""Categorical slots in fixed order: blue, orange, aqua."""

_STYLE = """
svg { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
.surface { fill: #fcfcfb; }
.ink { fill: #0b0b0b; } .ink2 { fill: #52514e; } .muted { fill: #898781; }
.grid { stroke: #e1e0d9; stroke-width: 1; } .axis { stroke: #c3c2b7; stroke-width: 1; }
.ref { stroke: #898781; stroke-width: 1.5; stroke-dasharray: 5 4; fill: none; }
.s1 { fill: #2a78d6; stroke: #2a78d6; } .s2 { fill: #eb6834; stroke: #eb6834; }
.s3 { fill: #1baf7a; stroke: #1baf7a; }
.line { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.band { stroke: none; fill-opacity: 0.14; }
.ring { stroke: #fcfcfb; stroke-width: 2; }
.whisker { stroke: #52514e; stroke-width: 1.5; }
@media (prefers-color-scheme: dark) {
  .surface { fill: #1a1a19; }
  .ink { fill: #f0efec; } .ink2 { fill: #c3c2b7; }
  .grid { stroke: #2c2c2a; } .axis { stroke: #383835; }
  .s1 { fill: #3987e5; stroke: #3987e5; } .s2 { fill: #d95926; stroke: #d95926; }
  .s3 { fill: #199e70; stroke: #199e70; }
  .ring { stroke: #1a1a19; } .whisker { stroke: #c3c2b7; }
}
"""


def nice_ticks(low: float, high: float, count: int = 5) -> list[float]:
    """Round tick values covering [low, high]: the last tick is at or above ``high``."""
    if not math.isfinite(low) or not math.isfinite(high) or high <= low:
        return [low]
    raw = (high - low) / max(count, 1)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    start = math.floor(low / step) * step
    ticks: list[float] = []
    value = start
    while True:
        ticks.append(round(value, 10))
        if value >= high - step * 1e-9:
            return ticks
        value += step


def _fmt(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


class Svg:
    """Accumulates elements; :meth:`render` wraps them with the style block."""

    def __init__(self, width: int, height: int, title: str, description: str) -> None:
        self.width, self.height = width, height
        self.title, self.description = title, description
        self.parts: list[str] = [f'<rect class="surface" width="{width}" height="{height}"/>']

    def add(self, element: str) -> None:
        self.parts.append(element)

    def text(
        self,
        x: float,
        y: float,
        content: str,
        *,
        cls: str = "ink2",
        size: int = 12,
        anchor: str = "start",
        weight: str = "normal",
    ) -> None:
        self.add(
            f'<text x="{x:.1f}" y="{y:.1f}" class="{cls}" font-size="{size}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{escape(content)}</text>'
        )

    def line(self, x1: float, y1: float, x2: float, y2: float, cls: str = "grid") -> None:
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="{cls}"/>')

    def polyline(self, points: Sequence[tuple[float, float]], cls: str, tip: str = "") -> None:
        if len(points) < 2:
            return
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        title = f"<title>{escape(tip)}</title>" if tip else ""
        self.add(f'<polyline points="{path}" class="{cls}">{title}</polyline>')

    def band(
        self, upper: Sequence[tuple[float, float]], lower: Sequence[tuple[float, float]], cls: str
    ) -> None:
        pts = [*upper, *reversed(lower)]
        if len(pts) < 3:
            return
        path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
        self.add(f'<path d="{path}" class="band {cls}"/>')

    def dot(self, x: float, y: float, cls: str, tip: str, r: float = 4.5) -> None:
        circle = f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" class="{cls} ring">'
        self.add(f"{circle}<title>{escape(tip)}</title></circle>")

    def hbar(self, x0: float, x1: float, y: float, *, thickness: float, cls: str, tip: str) -> None:
        """A horizontal bar from x0 (baseline, square) to x1 (4px rounded data end)."""
        r = min(4.0, max(x1 - x0, 0.0) / 2, thickness / 2)
        top, bottom = y - thickness / 2, y + thickness / 2
        path = (
            f"M{x0:.1f},{top:.1f} H{x1 - r:.1f} Q{x1:.1f},{top:.1f} {x1:.1f},{top + r:.1f} "
            f"V{bottom - r:.1f} Q{x1:.1f},{bottom:.1f} {x1 - r:.1f},{bottom:.1f} H{x0:.1f} Z"
        )
        self.add(f'<path d="{path}" class="{cls}"><title>{escape(tip)}</title></path>')

    def legend(self, x: float, y: float, items: Sequence[tuple[str, str]], *, kind: str = "dot") -> None:
        """A one-row legend: ``(css class, label)`` pairs."""
        cursor = x
        for cls, label in items:
            if kind == "line":
                self.line(cursor, y - 4, cursor + 18, y - 4, f"{cls} line")
                cursor += 24
            elif kind == "ref":
                self.line(cursor, y - 4, cursor + 18, y - 4, "ref")
                cursor += 24
            else:
                self.add(f'<circle cx="{cursor + 5:.1f}" cy="{y - 4:.1f}" r="5" class="{cls}"/>')
                cursor += 14
            self.text(cursor, y, label, cls="ink2", size=12)
            cursor += 7.2 * len(label) + 18

    def render(self) -> str:
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" '
            f'width="{self.width}" height="{self.height}" role="img" aria-labelledby="t d">'
            f'<title id="t">{escape(self.title)}</title><desc id="d">{escape(self.description)}</desc>'
            f"<style>{_STYLE}</style>"
        )
        return head + "".join(self.parts) + "</svg>\n"


def fmt(value: float) -> str:
    """Compact number for labels: one decimal, trailing zeros dropped."""
    return _fmt(value)
