import asyncio
import datetime as dt
import gzip
import importlib.util
import json
import shutil
import threading
import time
from pathlib import Path

import pyarrow as pa
import pytest
import visualizair as vz
from conftest import HOST, T0
from visualizair import render, style

from visualizair_server import basemap, events, pages
from visualizair_server.app import PARALLEL_QUERIES, create_api
from visualizair_server.models import DatasetDetail, StyleAnswer

DS = "/api/datasets/small-day-342b42"


def read(answer) -> pa.RecordBatch:
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == "application/vnd.apache.arrow.stream"
    assert "content-encoding" not in answer.headers
    (batch,) = pa.ipc.open_stream(answer.content)
    return batch


def test_datasets(client, data):
    (summary,) = client.get("/api/datasets").json()
    assert (summary["id"], summary["title"], summary["flights"]) == ("small-day-342b42", "small day", 4)
    assert summary["start"] == T0.timestamp()
    assert summary["box"][:2] == pytest.approx([10, 53], abs=1e-4)
    assert summary["sources"] == [
        {"name": "Generated", "licence": "CC0-1.0", "attribution": None, "url": None}
    ]

    detail = client.get(DS).json()
    assert {name: detail[name] for name in summary} == summary
    assert set(detail) == {field.alias or name for name, field in DatasetDetail.model_fields.items()}
    assert detail["points"] == vz.open(data / "small day").manifest["rows"]
    assert detail["extraFlightColumns"] == ["rules"]
    assert [chunk["key"] for chunk in detail["chunks"]] == ["2026-05-01/10", "2026-05-01/11", "2026-05-01/12"]
    assert [(chunk["firstFlight"], chunk["endFlight"]) for chunk in detail["chunks"]] == [
        (0, 2),
        (2, 3),
        (3, 4),
    ]
    assert detail["gaps"] == []
    assert detail["manifest"]["format"] == "visualizair-dataset"


def test_an_export_that_was_imported_again_names_all_its_sources(client, data, settings):
    file = data / "small day" / "manifest.json"
    manifest = json.loads(file.read_text())
    licence = {"name": "ODbL-1.0", "attribution": "By X", "url": "", "redistributable": True}
    manifest["sources"][0]["origins"] = [{"name": "X", "licence": licence}, {"name": None, "licence": None}]
    file.write_text(json.dumps(manifest))
    settings.library.refresh()
    assert client.get(DS).json()["sources"] == [
        {"name": "X", "licence": "ODbL-1.0", "attribution": "By X", "url": None},
        {"name": None, "licence": None, "attribution": None, "url": None},
    ]


def test_a_page_can_load_everything(client, data):
    dataset = vz.open(data / "small day")
    flights = read(client.get(f"{DS}/flights.arrow"))
    assert flights.equals(render.flight_table(dataset))
    airborne = read(client.get(f"{DS}/airborne.arrow"))
    assert airborne.equals(render.airborne(dataset)) and airborne.num_rows == 4
    seen = 0
    for chunk in client.get(DS).json()["chunks"]:
        day, hour = chunk["key"].split("/")
        for level in ("30s", "5s", "raw"):
            batch = read(client.get(f"{DS}/tracks/{day}/{level}/{hour}.arrow"))
            assert batch.equals(render.track_chunk(dataset, dt.date.fromisoformat(day), level, int(hour)))
            assert batch.schema.metadata[b"key"].decode() == chunk["key"]
            assert batch.num_rows <= chunk["points"][level]
        seen += batch.num_rows
    assert seen == read(client.get(f"{DS}/tracks/2026-05-01/raw/all.arrow")).num_rows == 480
    assert read(client.get(f"{DS}/tracks/2026-05-01/5s/03.arrow")).num_rows == 0
    flight_id = int(flights["flight_id"][2].as_py())
    flight = read(client.get(f"{DS}/flights/{flight_id}.arrow"))
    assert flight.num_rows == 120 and set(flight["callsign"].to_pylist()) == {"TEST2"}


def test_unchanged_data_is_not_sent_again(client, settings, data):
    first = client.get(f"{DS}/flights.arrow")
    assert first.headers["cache-control"] == "private, no-cache"
    etag = first.headers["etag"]
    again = client.get(f"{DS}/flights.arrow", headers={"if-none-match": etag})
    assert (again.status_code, again.content) == (304, b"")
    chunk = f"{DS}/tracks/2026-05-01/raw/10.arrow"
    assert client.get(chunk, headers={"if-none-match": etag}).status_code == 200
    (data / "small day" / "manifest.json").touch()
    assert settings.library.refresh()  # the server does this by itself every few seconds
    assert client.get(f"{DS}/flights.arrow", headers={"if-none-match": etag}).status_code == 200


def test_search(client):
    ids = [int(i) for i in read(client.get(f"{DS}/flights.arrow"))["flight_id"].to_pylist()]
    polygon = [[9.95, 53.1], [10.15, 53.1], [10.15, 53.2], [9.95, 53.2]]

    def found(**limits):
        answer = client.post(f"{DS}/flights/search", json={"polygon": polygon} | limits)
        assert answer.status_code == 200, answer.text
        return answer.json()["flights"]

    assert found() == ids[:2]
    assert found(altitudeMin=1200) == [ids[1]]
    assert found(altitudeMax=1200, start=None) == [ids[0]]
    assert found(start=T0.timestamp() + 1200) == [ids[1]]
    assert found(end=T0.timestamp() + 1200.5) == [ids[0]]
    assert found(end=T0.timestamp()) == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({}, "polygon"),
        ({"polygon": [[1, 2], [3, 4]]}, "at least three corners"),
        ({"polygon": [[1, 2], [3, 400], [5, 6]]}, "polygon.1.1"),
        ({"polygon": [[1, 2, 3], [3, 4], [5, 6]]}, "polygon.0"),
        ({"polygon": [[i / 10, i % 2] for i in range(201)]}, "at most 200 items"),
        ({"polygon": [[1, 2], [3, 4], [5, 6]], "start": 1e300}, "start"),
        ({"polygon": [[1, 2], [3, 4], [5, 6]], "area": 1}, "area"),
    ],
)
def test_wrong_searches_are_explained(client, body, message):
    answer = client.post(f"{DS}/flights/search", json=body)
    assert answer.status_code == 422
    assert isinstance(answer.json()["detail"], str) and message in answer.json()["detail"]


@pytest.mark.parametrize("text", ['{"polygon":[[NaN,1],[2,3],[4,5]]}', "[[[", "", "null"])
def test_broken_json_is_refused(client, text):
    answer = client.post(f"{DS}/flights/search", content=text, headers={"content-type": "application/json"})
    assert answer.status_code == 422 and isinstance(answer.json()["detail"], str)


@pytest.mark.parametrize(
    "path",
    [
        "/api/datasets/none",
        "/api/datasets/small day",  # the folder, not the id
        "/api/datasets/none/flights.arrow",
        f"{DS}/flights/5.arrow",
        "/api/nothing",
        "/api/basemap.json",
        "/nothing.js",
        "/basemap/nothing",
    ],
)
def test_unknown_things_are_404_with_a_sentence(client, path):
    answer = client.get(path)
    assert answer.status_code == 404 and isinstance(answer.json()["detail"], str)


def test_the_style_and_its_mistakes(client, settings):
    answer = client.get("/api/style")
    assert answer.json() == style.load(settings.style).answer()
    settings.style.write_text("version = 1\n[tracks]\nwidht = 3\n")
    problem = client.get("/api/style").json()["problems"][0]
    assert (problem["line"], problem["severity"]) == (3, "error")
    settings.style.write_text("""version = 1
[tracks]
width = 3
color = { by = "rules", values = { VFR = "orange" }, other = "grey" }
[[tracks.rules]]
when = { callsign = "DLH*", altitude_max_m = { max = 3000 } }
color = "#ffd400"
[[tracks.rules]]
when = { rules = ["VFR", "IFR"], unknown_column = 3 }
show = false
""")
    styled = client.get("/api/style").json()
    assert styled["dark"]["tracks"]["width"] == 3 and len(styled["dark"]["tracks"]["rules"]) == 2
    # The answer is sent as the engine wrote it, so here it is compared with the description of the interface.
    parsed = StyleAnswer.model_validate_json(json.dumps(styled), strict=True)
    assert parsed.model_dump(mode="json", exclude_unset=True) == styled


def test_saved_views(client, data):
    path = "/api/sessions/small-day-342b42/"
    views = "/api/sessions?dataset=small-day-342b42"
    assert client.get(views).json() == []
    state = {"camera": {"zoom": 7.5}, "filter": {"text": "Ä"}, "selection": [1, 2]}
    saved = client.put(path + "Anflug Süd 05%", json=state)
    assert saved.status_code == 200
    client.put(path + "zweite", json={})
    listed = client.get(views).json()
    assert [view["name"] for view in listed] == ["Anflug Süd 05%", "zweite"]
    assert listed[0] == saved.json()
    age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(listed[0]["modified"])
    assert abs(age) < dt.timedelta(minutes=1)
    assert client.get(path + "Anflug Süd 05%").json() == state
    client.put(path + "zweite", json={"a": 1})
    assert client.get(path + "zweite").json() == {"a": 1}
    assert client.delete(path + "zweite").status_code == 204
    assert client.delete(path + "zweite").status_code == 404
    assert client.get(path + "zweite").status_code == 404
    assert client.put("/api/sessions/none/x", json={}).status_code == 404
    assert client.get("/api/sessions?dataset=none").status_code == 404
    assert client.put(path + "list", json=[1]).status_code == 422


def test_a_damaged_file_among_the_views_harms_no_other(client, settings, data):
    path = "/api/sessions/small-day-342b42/"
    deep: dict = {}
    for _ in range(400):
        deep = {"a": deep}
    assert client.put(path + "deep", json=deep).status_code == 200
    assert client.get(path + "deep").json() == deep
    folder = next(settings.sessions._folder.iterdir())
    (folder / "damaged.json").write_text("[" * 100_000)
    assert [view["name"] for view in client.get("/api/sessions?dataset=small-day-342b42").json()] == ["deep"]
    settings.sessions._file(data / "small day", "deep").write_text("[" * 100_000)
    assert client.get(path + "deep").status_code == 404


def test_config(client):
    config = client.get("/api/config").json()
    assert config["basemap"] == {"style": None} and config["version"]


def test_the_bundled_map(client):
    for name in ("countries", "urban", "lakes", "rivers", "admin1", "roads", "borders", "places"):
        answer = client.get(f"/basemap/{name}.geojson", headers={"accept-encoding": "gzip"})
        assert answer.headers["content-encoding"] == "gzip"
        assert answer.headers["content-type"] == "application/geo+json"
        features = answer.json()["features"]
        assert len(features) > 200, name
    assert {"Hamburg", "Frankfurt"} <= {feature["properties"]["name"] for feature in features}
    plain = client.get("/basemap/places.geojson", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json()["features"] == features
    again = client.get("/basemap/places.geojson", headers={"if-none-match": plain.headers["etag"]})
    assert again.status_code == 304


def test_the_bundled_font_has_every_character_of_the_map(client):
    names = "".join(
        feature["properties"]["name"] for feature in client.get("/basemap/places.geojson").json()["features"]
    )
    for block in {ord(character) // 256 * 256 for character in names} | {768, 1024}:
        answer = client.get(f"/basemap/glyphs/Noto Sans Regular/{block}-{block + 255}.pbf")
        assert answer.status_code == 200 and f"{block}-{block + 255}".encode() in answer.content


def test_the_bundled_map_is_small():
    assert sum(file.stat().st_size for file in basemap.FOLDER.rglob("*.gz")) < 7e6
    for file in basemap.FOLDER.rglob("*.geojson.gz"):
        json.loads(gzip.decompress(file.read_bytes()))


@pytest.fixture
def built(tmp_path, monkeypatch):
    folder = tmp_path / "static"
    monkeypatch.setattr(pages.Page.__init__, "__defaults__", (folder,))
    return folder


def test_the_page_may_be_built_later(built, client):
    missing = client.get("/")
    assert missing.status_code == 200 and "npm run build" in missing.text
    (built / "assets").mkdir(parents=True)
    (built / "index.html").write_text("<title>the page</title>")
    (built / "assets" / "main-abc.js").write_text("console.log(1)" * 200)
    index = client.get("/")
    assert "the page" in index.text and index.headers["cache-control"] == "no-cache"
    script = client.get("/assets/main-abc.js", headers={"accept-encoding": "gzip"})
    assert "immutable" in script.headers["cache-control"]
    assert script.headers["content-encoding"] == "gzip"


def test_nothing_on_the_computer_changes_the_types_of_files(built, client, monkeypatch):
    """The registry of Windows can call scripts a text, and then the page would stay empty."""
    monkeypatch.setattr("starlette.responses.guess_type", lambda *_: ("text/plain", None))
    monkeypatch.setattr("mimetypes.guess_type", lambda *_: ("text/plain", None))
    kinds = {"a.js": "text/javascript; charset=utf-8", "a.css": "text/css; charset=utf-8"}
    kinds |= {"a.svg": "image/svg+xml", "a.json": "application/json", "a.woff2": "font/woff2"}
    kinds |= {"a.txt": "text/plain; charset=utf-8", "a.strange": "application/octet-stream"}
    built.mkdir()
    for name in ("index.html", *kinds):
        (built / name).write_text("x")
    assert client.get("/").headers["content-type"] == "text/html; charset=utf-8"
    for name, kind in kinds.items():
        answer = client.get(f"/{name}")
        assert answer.headers["content-type"] == kind
        again = client.get(f"/{name}", headers={"if-none-match": answer.headers["etag"]})
        assert again.status_code == 304 and "content-type" not in again.headers


def test_pages_hear_about_changes_on_the_disk(settings, client, data):
    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        settings.style.write_text("version = 1\n")
        assert socket.receive_json() == {"type": "style"}
        (data / "small day").rename(data / "renamed")
        assert socket.receive_json() == {"type": "datasets"}
    assert [entry["id"] for entry in client.get("/api/datasets").json()] == ["renamed"]


def test_the_watch_goes_on_after_a_damaged_dataset(settings, client, data, monkeypatch, capsys):
    """Neither a broken dataset nor a mistake of the program may end it, or take the other watch with it."""
    monkeypatch.setattr(events, "DATASET_INTERVAL", 0.1)
    monkeypatch.setattr(events, "STYLE_INTERVAL", 0.1)
    working, calls = settings.library.refresh, []

    def refresh():
        calls.append(1)
        if len(calls) in (2, 3):
            raise RuntimeError("a mistake")
        return working()

    monkeypatch.setattr(settings.library, "refresh", refresh)
    with client.websocket_connect(f"ws://{HOST}/api/events") as socket:
        shutil.copytree(data / "small day", data.parent / "damaged")
        (data.parent / "damaged" / "flights.parquet").write_bytes(b"PAR1")
        (data.parent / "damaged").rename(data / "damaged")
        while len(calls) < 6:
            time.sleep(0.05)
        # In one step: an empty file on the way would be one change more.
        saved = data.parent / "style.toml.new"
        saved.write_text("version = 1\n")
        saved.replace(settings.style)
        assert socket.receive_json() == {"type": "style"}
        shutil.copytree(data / "small day", data / "good")
        assert socket.receive_json() == {"type": "datasets"}
    assert client.get("/api/datasets/good").status_code == 200
    error = capsys.readouterr().err
    assert error.count("damaged cannot be shown") == 1 and error.count("RuntimeError: a mistake") == 1


def test_nobody_waits_for_a_query_that_was_given_up(settings, monkeypatch):
    """With all places taken, requests that are cancelled while they wait do not run at all."""
    running, started = threading.Event(), []

    def slow(*arguments):
        started.append(arguments)
        running.wait(10)
        return pa.RecordBatch.from_pydict({"a": [1]})

    monkeypatch.setattr(render, "track_chunk", slow)
    api = create_api(settings)

    async def ask(hour: int, gone: asyncio.Event) -> int:
        sent = []
        body = [{"type": "http.request", "body": b"", "more_body": False}]

        async def receive():
            if gone.is_set():
                return {"type": "http.disconnect"}
            if body:
                return body.pop()
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        path = f"{DS}/tracks/2026-05-01/raw/{hour:02}.arrow"
        scope = {"type": "http", "method": "GET", "path": path, "raw_path": path.encode(), "headers": []}
        await api({**scope, "query_string": b"", "http_version": "1.1", "scheme": "http"}, receive, send)
        return sent[0]["status"]

    async def crowd() -> list[int]:
        stays, gone = asyncio.Event(), asyncio.Event()
        first = [asyncio.create_task(ask(hour, stays)) for hour in range(PARALLEL_QUERIES)]
        await asyncio.sleep(0.2)
        late = [asyncio.create_task(ask(hour, gone)) for hour in range(10, 20)]
        await asyncio.sleep(0.2)
        gone.set()
        running.set()
        return await asyncio.gather(*first, *late)

    assert asyncio.run(crowd()) == [200] * PARALLEL_QUERIES + [499] * 10
    assert len(started) == PARALLEL_QUERIES


def test_a_dataset_that_vanishes_gives_a_sentence(client, data):
    client.get(DS)
    (data / "small day" / "points" / "day=2026-05-01" / "raw.parquet").unlink()
    answer = client.get(f"{DS}/tracks/2026-05-01/raw/10.arrow")
    assert answer.status_code == 500 and "reload the page" in answer.json()["detail"]


def test_the_typescript_types_are_current():
    script = Path(__file__).parents[1] / "scripts" / "api_types.py"
    spec = importlib.util.spec_from_file_location("api_types", script)
    api_types = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api_types)
    assert api_types.is_current(api_types.description()), "run scripts/api_types.py"
    # Python 3.13 has renamed some states of HTTP.
    other = api_types.description().replace("Unprocessable Entity", "X").replace("Unprocessable Content", "X")
    assert api_types.checksum(other) == api_types.checksum(api_types.description())
