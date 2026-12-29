"""Reader for AIXM 5.1, the format of the aeronautical information services.

- ``xml``: one feature at a time, safely, with an account of what has not been read
- ``content``: features as plain data (``notes``, ``times``, ``shapes`` and ``fields`` are its parts)
- ``curves``: arcs, circles, geodesics and pieces of borders on the ellipsoid
- ``procedures``: departures, arrivals, approaches and their legs as plain data
- ``tracks``: procedures made of their legs, and lines without gaps
- ``volumes``: airspaces made of others, and classes by level
- ``codes``: what the codes mean, and the habits of publishers
- ``reader``: files in, records out
"""

from .reader import AixmReader

__all__ = ["AixmReader"]
