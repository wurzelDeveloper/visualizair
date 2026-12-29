import pytest
from github import GitHub

from visualizair_testdata import download


@pytest.fixture
def github(monkeypatch):
    """Nothing in these tests may reach the internet, so every address leads to this server."""
    server = GitHub()
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", server.address)
    monkeypatch.setattr(download, "PAUSES_S", (0.01, 0.01))
    yield server
    server.shutdown()
    server.server_close()
