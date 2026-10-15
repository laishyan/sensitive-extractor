"""Տվյալների մոդել։"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class SensitiveSpan:
    """Տեքստում գտնված պոտենցիալ կոնֆիդենցիալ հատված։

    ``start``/``end``-ը character offsets են բնօրինակ տեքստի մեջ, այսինքն
    կարելի է ուղղակիորեն ``text[start:end]`` անել՝ առանց տեքստը փոփոխելու։
    """

    start: int
    end: int
    text: str
    label: str
    source: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def __str__(self) -> str:  # pragma: no cover - հարմար տպելու համար
        return (
            f"{self.text!r:<45} {self.label:<22} "
            f"{self.confidence:.2f} [{self.source}]"
        )
