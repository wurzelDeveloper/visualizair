"""What is known about a made-up flight besides its track, and what really happened at which runway."""

from __future__ import annotations

from dataclasses import dataclass, field

from .aircraft import Aircraft
from .way import Track

DAY_S = 86_400


@dataclass(frozen=True)
class Event:
    """The truth that analyses can be compared with."""

    kind: str  # take-off, landing or touch-and-go
    airport: str
    runway: str
    time: float  # seconds since midnight: over the threshold, or lift-off


@dataclass
class Flight:
    aircraft: Aircraft
    callsign: str
    track: Track
    operation: str
    rules: str  # IFR or VFR
    squawk: str | None = None
    origin: str | None = None
    destination: str | None = None
    events: list[Event] = field(default_factory=list)

    @property
    def start(self) -> float:
        return self.track.t[0]

    @property
    def end(self) -> float:
        return self.track.t[-1]
