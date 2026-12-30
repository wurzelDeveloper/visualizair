"""adsb.lol: https://www.adsb.lol, with its public recordings on GitHub."""

from .day import AdsblolDay
from .hours import AdsblolHours

#: Classes like ``vz.TrajectorySource``, in the order in which the user sees them.
SOURCES: tuple[type, ...] = (AdsblolHours, AdsblolDay)
