"""Recordings to try visualizAIR with.

import visualizair_testdata as testdata

ds = testdata.example("example-day")                                        # made up, without the internet
ds = testdata.adsblol("2023-07-23", "germany", area=(5.5, 47, 15.5, 55.5))  # real, 1.2 GB to download
"""

__version__ = "0.1.0"

from .adsblol_days import adsblol
from .example_day import example

__all__ = ["adsblol", "example"]
