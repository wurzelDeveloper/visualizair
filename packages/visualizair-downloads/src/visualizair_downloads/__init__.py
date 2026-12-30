"""Sources from which visualizAIR can download recordings.

    visualizair download                                      # what there is
    visualizair download adsblol-day --set date=2023-07-23 --area 5.5,47,15.5,55.5

Nothing is downloaded unless somebody asks for it. ``plugin`` is what visualizAIR finds, ``transport`` does the requests, and
each source has a module of its own in ``adsblol`` and ``opensky``.
"""

__version__ = "0.1.0"
