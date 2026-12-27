import subprocess
import sys

import pytest
from conftest import T0, track, write_points

import visualizair as vz
from visualizair import cli
from visualizair.sources.base import ImportOptions, Question


@pytest.fixture
def file(tmp_path):
    return write_points(tmp_path / "in put" / "a.synthetic", track())


def test_import_and_info(file, tmp_path, capsys):
    out = tmp_path / "out"
    assert cli.main(["import", str(file), "--out", str(out), "--area", "-9,50,11,60", "--gap-s", "300"]) == 0
    printed = capsys.readouterr()
    assert "Flights  1 (flight 1)" in printed.out
    assert "Writing 2026-05-01" in printed.err
    options = vz.open(out).manifest["options"]
    assert (options["gap_s"], options["area"]["west"]) == (300, -9)

    assert cli.main(["info", str(out)]) == 0
    assert capsys.readouterr().out == printed.out


def test_every_import_option_has_a_flag():
    arguments = ["import", "x", "--out", "y", "--column", "altitude=a=b", "--unit", "altitude=ft"]
    values = {"area": "1,2,3,4", "start": T0.isoformat(), "end": "2026-05-02"}
    for name, field in ImportOptions.model_fields.items():
        if name in ("columns", "units"):
            continue
        flag = "--" + name.replace("_", "-")
        arguments += [flag] if field.annotation is bool else [flag, values.get(name, "1")]
    options = cli._options(cli._parser().parse_args(arguments))
    assert set(options) == set(ImportOptions.model_fields)
    assert options["columns"] == {"altitude": "a=b"}
    assert options["units"] == {"altitude": "ft"}


def test_questions_name_the_flag_that_answers_them(tmp_path, capsys):
    file = write_points(tmp_path / "a.synthetic", track(), ask=True)
    out = tmp_path / "out"
    assert cli.main(["inspect", str(file)]) == 0
    assert "--unit altitude=ft or --unit altitude=m" in capsys.readouterr().out
    assert cli.main(["import", str(file), "--out", str(out)]) == 2
    assert "--unit altitude=ft or --unit altitude=m" in capsys.readouterr().err
    assert cli.main(["import", str(file), "--out", str(out), "--unit", "altitude=m"]) == 0


def test_answers_with_spaces_can_be_pasted_into_a_shell():
    question = Question("source_name", None, "Which lab?", ("Lab A", "B"))
    assert cli._answer(question) == "--source-name 'Lab A' or --source-name B"
    assert cli._answer(Question("columns", "time", "Which?", ("my time",))) == "--column 'time=my time'"


def test_warnings_are_notes_for_the_user(file, tmp_path, capsys):
    (tmp_path / ".out.import-abc").mkdir()
    assert cli.main(["import", str(file), "--out", str(tmp_path / "out")]) == 0
    assert "Note: " in (error := capsys.readouterr().err) and "UserWarning" not in error


def test_inspect_shows_evidence(file, capsys):
    assert cli.main(["inspect", str(file)]) == 0
    printed = capsys.readouterr().out
    assert "altitude = altitude_m [m]  (written by the test)" in printed
    assert "about 601" in printed
    assert printed == f"{vz.inspect(file)!r}\n"  # a notebook shows the same


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["info", "{tmp}"], "not a visualizair dataset"),
        (["inspect", "{tmp}/missing"], "does not exist"),
        (["import", "{file}", "--out", "{file}"], "already exists"),
        (["import", "{file}", "--out", "{tmp}/x", "--gap-s", "soon"], "gap_s"),
        (["import", "{file}", "--out", "{tmp}/x", "--reader", "none"], "no reader 'none'"),
    ],
)
def test_user_errors_give_a_message_and_exit_code_2(file, tmp_path, capsys, arguments, message):
    filled = [argument.format(tmp=tmp_path, file=file) for argument in arguments]
    assert cli.main(filled) == 2
    error = capsys.readouterr().err
    assert message in error
    assert "Traceback" not in error


@pytest.mark.parametrize("error", [KeyboardInterrupt(), RuntimeError("Query interrupted")])
def test_cancelling_gives_no_traceback(file, tmp_path, capsys, monkeypatch, error):
    def cancel(*args, **kwargs):
        raise error

    monkeypatch.setattr(vz, "import_tracks", cancel)
    assert cli.main(["import", str(file), "--out", str(tmp_path / "out")]) == 130
    assert "Cancelled" in capsys.readouterr().err


def test_a_malformed_area_is_refused_by_the_parser(file, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["inspect", str(file), "--area", "1,2"])
    assert stop.value.code == 2
    assert "W,S,E,N" in capsys.readouterr().err


def test_the_module_runs_as_a_program():
    result = subprocess.run(
        [sys.executable, "-m", "visualizair.cli", "--version"], capture_output=True, text=True
    )
    assert result.stdout.strip() == vz.__version__
