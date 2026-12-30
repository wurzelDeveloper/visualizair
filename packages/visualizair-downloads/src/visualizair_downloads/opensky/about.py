"""What all sources of the OpenSky Network have in common."""

import json

import visualizair as vz

#: For messages: "OpenSky cannot be reached."
NAME = "OpenSky"
URL = "https://opensky-network.org"
#: Here one asks for access to the historical database, and OpenSky's people decide.
ACCESS = f"{URL}/my-opensky/request-data"

#: As in the profiles of the engine that read tables of OpenSky, opensky-state-vectors.toml for example. A test compares them.
LICENCE = vz.Licence(
    name="OpenSky Network terms of use: non-profit research and education only, data must not be passed on",
    attribution="Schäfer et al. (2014), Bringing Up OpenSky: A Large-scale ADS-B Sensor Network for Research, IPSN'14",
    url="https://opensky-network.org/about/terms-of-use",
    redistributable=False,
)

#: The user agrees to this before each download.
TERMS = (
    "OpenSky's data may be used for non-profit research and education only, and it may not be passed on. Any other use needs"
    " OpenSky's written permission. If you publish something that was made with it, cite OpenSky and leave out what identifies"
    " people. The complete terms, which are what counts, are at https://opensky-network.org/about/terms-of-use"
)

# --- The live interface (REST), which opensky-area and opensky-airport use ----------------------------------------------

API_HOST = "opensky-network.org"
LOGIN_HOST = "auth.opensky-network.org"
#: What a normal account has per day, for positions, tracks and lists of flights each.
#: https://openskynetwork.github.io/opensky-api/rest.html
DAILY_CREDITS = 4000
CLIENT_ID, CLIENT_SECRET = "OPENSKY_CLIENT_ID", "OPENSKY_CLIENT_SECRET"
#: Of an ``API client``. The name of an account does not end like this, and it does not work.
CLIENT_ENDING = "-api-client"


class RestSource:
    """What both sources have in common. Every normal account can use them."""

    licence = LICENCE
    url = URL
    terms = TERMS
    hosts = (API_HOST, LOGIN_HOST)
    keys = (
        vz.Key(CLIENT_ID, "Client ID", f"Ends in {CLIENT_ENDING}.", secret=False),
        vz.Key(CLIENT_SECRET, "Client secret", "It is in the file credentials.json, beside the client ID."),
    )
    #: There one makes an API client and gets credentials.json.
    keys_url = f"{URL}/my-opensky/account"

    def keys_from_file(self, text: str) -> dict[str, str]:
        """From ``credentials.json``. Whoever calls this must not show an error of it, which can quote the file."""
        given = json.loads(text)
        return {CLIENT_ID: given["clientId"], CLIENT_SECRET: given["clientSecret"]}
