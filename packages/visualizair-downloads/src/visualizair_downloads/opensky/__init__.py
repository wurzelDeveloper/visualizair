"""OpenSky Network: https://opensky-network.org"""

from .airport import OpenskyAirport
from .area import OpenskyArea
from .history import OpenskyHistory

#: Classes like ``vz.TrajectorySource``, in the order in which the user sees them.
SOURCES: tuple[type, ...] = (OpenskyHistory, OpenskyArea, OpenskyAirport)
