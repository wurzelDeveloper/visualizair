import pytest
from github import GitHub
from invented_opensky import CLIENT, SECRET, InventedOpenSky
from invented_trino import InventedTrino

from visualizair_downloads import transport


@pytest.fixture(autouse=True)
def nothing_of_the_user(tmp_path_factory, monkeypatch):
    """Keys, plugins and folders of whoever runs the tests are not touched, and no request leaves this computer."""
    home = tmp_path_factory.mktemp("home")
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(home / name.lower()))
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    # Nobody listens there. A test with a server of its own puts another address in its place.
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", "http://127.0.0.1:1")
    monkeypatch.setattr(transport, "PAUSES_S", (0.01, 0.01))


@pytest.fixture
def github(monkeypatch):
    """Every address leads to this server."""
    server = GitHub()
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", server.address)
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def trino(monkeypatch):
    """OpenSky's historical database. The invented user signs in after a moment."""
    from visualizair_downloads.opensky import history
    from visualizair_downloads.opensky import trino as client

    server = InventedTrino()
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", server.address)
    monkeypatch.setattr(client, "_tokens", {})
    monkeypatch.setattr(client, "PAUSES_S", (0.01, 0.01, 0.01))
    monkeypatch.setattr(client, "BUSY_PAUSES_S", (0.01, 0.01, 0.01))
    monkeypatch.setattr(client, "ASK_AGAIN_S", 0.01)
    monkeypatch.setattr(client, "ONCE_MORE_S", 0.01)
    monkeypatch.setattr(history, "PAUSE_S", (0.0, 0.0))
    yield server
    server.go_on.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def opensky(monkeypatch):
    """OpenSky's live interface. The invented user has saved the right keys, and nobody waits a second between questions."""
    from visualizair_downloads.opensky import rest

    server = InventedOpenSky()
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", server.address)
    monkeypatch.setenv("OPENSKY_CLIENT_ID", CLIENT)
    monkeypatch.setenv("OPENSKY_CLIENT_SECRET", SECRET)
    monkeypatch.setattr(rest, "PACE_S", 0.0)
    yield server
    server.shutdown()
    server.server_close()
