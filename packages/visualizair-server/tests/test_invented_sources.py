"""The invented sources of ``download_plugins``, on which the tests of server and page rely."""

import json
from pathlib import Path

import pytest
import visualizair as vz
from visualizair import keys, plugins
from visualizair.plugins.check import check_plugin

FOLDER = Path(__file__).parent / "download_plugins"


@pytest.fixture
def invented(tmp_path, monkeypatch):
    """The folder in which the sources look for what they shall do. No key of another test is known."""
    monkeypatch.setenv("INVENTED_DOWNLOADS", str(tmp_path))
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    monkeypatch.setattr(keys, "_seen", set())
    plugins.load([FOLDER])
    yield tmp_path
    plugins.load()


def asked(folder: Path) -> list[dict]:
    return [json.loads(line) for line in (folder / "asked.jsonl").read_text().splitlines()]


def test_the_plugin_is_right():
    assert [finding.text for finding in check_plugin(FOLDER / "invented") if not finding.ok] == []


def test_without_a_key(invented):
    (invented / "behaviour.txt").write_text("break")
    with pytest.raises(vz.DownloadError, match="broke. What was downloaded is kept"):
        vz.download("invented-days", invented / "day")
    (invented / "behaviour.txt").write_text("")
    dataset = vz.download("invented-days", invented / "day")
    assert dataset.manifest["counts"]["flights"]["total"] == 4
    assert dataset.manifest["download"]["notes"] == ["The invented hour 03:00 is missing."]
    assert [line["continued"] for line in asked(invented)] == [False, True]


def test_with_keys_and_terms(invented):
    given = {"area": (9, 53, 11, 54), "accept_terms": True}
    with pytest.raises(vz.DownloadError, match="needs your own key"):
        vz.download("invented-live", invented / "day", **given)
    keys.store("INVENTED_USER", "somebody")
    keys.store("INVENTED_KEY", "the wrong key")
    with pytest.raises(vz.DownloadError, match="does not accept your key"):
        vz.download("invented-live", invented / "day", **given)
    keys.store("INVENTED_KEY", "the right key")
    (source,) = vz.download("invented-live", invented / "day", **given).manifest["sources"]
    assert source["licence"]["attribution"].startswith("Invented et al.")
    assert "right key" not in (invented / "asked.jsonl").read_text()


def test_a_sign_in(invented, capsys):
    (invented / "behaviour.txt").write_text("sign in done")

    def progress(fraction, text):
        if "sign-in" in text:
            (invented / "done").touch()

    dataset = vz.download("invented-days", invented / "day", progress=progress)
    assert (
        "Invented asks you to sign in.\nhttps://invented.example.org/sign-in/one-time-"
        in capsys.readouterr().out
    )
    assert dataset.manifest["download"]["notes"] == ["Signed in at ***"]


@pytest.mark.parametrize("how", ["message", "traceback", "print", "progress", "note"])
def test_what_it_shows_of_a_key(invented, capsys, how):
    """These have to be real leaks, else the tests with them would prove nothing."""
    from visualizair.sources.download import DownloadContext

    keys.store("INVENTED_USER", "somebody")
    keys.store("INVENTED_KEY", "the-secret-key")
    (invented / "behaviour.txt").write_text(f"leak {how}")
    source = plugins.trajectory_sources()["invented-live"]
    folder, said = invented / "work", []
    folder.mkdir()
    ctx = DownloadContext(folder, variables=["INVENTED_USER", "INVENTED_KEY"])
    ctx.progress = lambda fraction, text="": said.append(text)
    try:
        said += source.fetch(ctx, source.Options()).notes
    except Exception as error:
        said += [str(error), str(error.__cause__)]
    assert "the-secret-key" in "".join([*said, *capsys.readouterr()])
