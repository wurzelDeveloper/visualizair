"""Keys of the user: where they are found, and that no text shows them."""

import base64
import datetime as dt
import json
import os
import re
import sys
import threading
from urllib.parse import quote, quote_plus

import pytest

import visualizair as vz
from visualizair import keys

KEY = 'S3cret/with+odd&"signs"=ü'
NAME = "MADE_UP_KEY"


@pytest.fixture(autouse=True)
def empty(tmp_path, monkeypatch):
    """No key of another test."""
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "data"))
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.setattr(keys, "_seen", set())
    monkeypatch.setattr(keys, "_variables", set())


def test_a_key_is_kept_until_it_is_forgotten():
    assert keys.find(NAME) is None and keys.where(NAME) is None
    keys.store(NAME, f"  {KEY}\n")
    keys.store("ANOTHER_KEY", "something else")
    assert keys.find(NAME) == KEY and keys.where(NAME) == "file"
    assert keys.stored() == ["ANOTHER_KEY", NAME]
    assert keys.forget(NAME) is True and keys.forget(NAME) is False
    assert keys.find(NAME) is None and keys.find("ANOTHER_KEY") == "something else"


def test_a_token_ends():
    now = dt.datetime.now(dt.UTC)
    keys.store(NAME, "a-lasting-key")
    keys.store("EXAMPLE_TOKEN", "a-token-for-an-hour", now + dt.timedelta(hours=1))
    assert keys.find("EXAMPLE_TOKEN") == "a-token-for-an-hour"
    assert abs(keys.expires("EXAMPLE_TOKEN") - now - dt.timedelta(hours=1)) < dt.timedelta(seconds=1)
    assert keys.expires(NAME) is None

    keys.store("EXAMPLE_TOKEN", "a-token-from-before", now - dt.timedelta(seconds=1))
    assert keys.find("EXAMPLE_TOKEN") is keys.where("EXAMPLE_TOKEN") is keys.expires("EXAMPLE_TOKEN") is None
    assert keys.stored() == [NAME] and keys.find(NAME) == "a-lasting-key"
    assert not keys.forget("EXAMPLE_TOKEN")
    assert keys.mask("a-token-for-an-hour a-token-from-before") == "*** ***"


def test_a_token_that_ran_out_since_is_not_used_but_masked():
    keys.store(NAME, "a-lasting-key")
    past = {"value": "an-old-token", "expires": 1.0}
    keys.file().write_text(json.dumps({**json.loads(keys.file().read_text()), "EXAMPLE_TOKEN": past}))
    assert keys.where("EXAMPLE_TOKEN") is None
    assert keys.mask("an-old-token") == "***"
    keys.store("ANOTHER_KEY", "something")
    assert "EXAMPLE_TOKEN" not in keys.file().read_text()


def test_the_environment_goes_first(monkeypatch):
    keys.store(NAME, "from the file")
    monkeypatch.setenv(NAME, " from the environment ")
    assert keys.find(NAME) == "from the environment" and keys.where(NAME) == "environment"
    monkeypatch.setenv(NAME, "")  # what Compose makes of a variable that nobody has set
    assert keys.find(NAME) == "from the file" and keys.where(NAME) == "file"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps the folder of a user private by itself")
def test_only_the_user_can_read_the_file():
    before = os.umask(0)
    try:
        keys.store(NAME, KEY)
        keys.store(NAME, KEY + "2")
    finally:
        os.umask(before)
    assert keys.file().stat().st_mode & 0o777 == 0o600
    assert keys.file().parent.stat().st_mode & 0o777 == 0o700
    assert [file.name for file in keys.file().parent.iterdir()] == ["keys.json"]


@pytest.mark.parametrize("value", ["", "  ", "x" * 4097, "secret\nline", "secret\0", None, 5])
def test_what_is_no_key_is_refused_without_showing_it(value):
    with pytest.raises(keys.KeyProblem, match="Nothing was saved") as caught:
        keys.store(NAME, value)
    assert "secret" not in str(caught.value) and "xxx" not in str(caught.value)
    assert not keys.file().exists()


@pytest.mark.parametrize("name", ["", "lower", "A-B", "../X", "1A", None])
def test_names_that_no_variable_has(name):
    for use in (keys.find, keys.where, keys.forget, lambda name: keys.store(name, KEY)):
        with pytest.raises(vz.ReaderError, match="capital letters"):
            use(name)


@pytest.mark.parametrize("content", ["{", "[]", '{"MADE_UP_KEY": 5}', "[" * 100_000, "\xff"])
def test_a_damaged_file(content):
    keys.store(NAME, KEY)
    keys.file().write_text(content, encoding="latin-1")
    with pytest.raises(vz.ReaderError, match="is damaged. Delete it and set the keys again"):
        keys.find(NAME)
    assert keys.mask(f"still {KEY}") == "still ***"  # and it does not fail
    keys.store(NAME, KEY)
    assert keys.find(NAME) == KEY


def test_two_at_once():
    names = [f"KEY_{number}" for number in range(20)]
    threads = [threading.Thread(target=keys.store, args=(name, "a value")) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert keys.stored() == sorted(names)


FORMS = {
    "plain": lambda key: key,
    "in an address": lambda key: f"https://x.example.org/?a=1&key={quote(key, safe='')}&b=2",
    "in a form": quote_plus,
    "in small letters": lambda key: re.sub("%..", lambda found: found[0].lower(), quote(key, safe="")),
    "json": lambda key: json.dumps({"key": key}),
    "json with all letters": lambda key: json.dumps({"key": key}, ensure_ascii=False),
    "python": lambda key: repr({"key": key}),
    "base64": lambda key: base64.b64encode(key.encode()).decode(),
    "base64 in an e-mail": lambda key: base64.encodebytes(f"{'somebody' * 6}:{key}".encode()).decode(),
    "base64 as Python shows it": lambda key: repr(base64.encodebytes(f"{'somebody' * 6}:{key}".encode())),
    "bytes": lambda key: repr(key.encode()),
    "hexadecimal": lambda key: f"{key.encode().hex()} {key.encode().hex().upper()}",
    "base64 for addresses": lambda key: base64.urlsafe_b64encode(key.encode()).decode(),
}


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("where", ["environment", "file"])
def test_masked_in_every_form(monkeypatch, form, where):
    if where == "file":
        keys.store(NAME, KEY)
    else:
        monkeypatch.setenv(NAME, KEY)
        assert keys.where(NAME) == "environment"  # from now on it is known as the variable of a key
    monkeypatch.setattr(keys, "_seen", set())
    written = FORMS[form](KEY)
    masked = keys.mask(f"before {written} after")
    assert masked.startswith("before ") and masked.endswith(" after") and "***" in masked
    for piece in ("S3cret", "signs", quote("ü"), base64.b64encode(KEY.encode()).decode()[4:16], r"\xc3"):
        assert piece not in masked
    assert KEY.encode().hex()[4:12] not in masked.lower()
    left = b"".join(base64.b64decode(part + "=" * (-len(part) % 4)) for part in re.findall(r"[\w+/]+", masked)
                    if len(part) % 4 != 1)  # fmt: skip
    assert b"S3c" not in left and b"igns" not in left


@pytest.mark.parametrize("before", ["", "i", "id", "me:", "client-7:"])
def test_masked_as_a_password_in_a_header(before):
    """Base64 looks different after every other neighbour."""
    keys.store(NAME, KEY)
    header = f"Authorization: Basic {base64.b64encode(f'{before}{KEY}:end'.encode()).decode()}"
    rest = keys.mask(header).removeprefix("Authorization: Basic ")
    shown = b"".join(
        base64.b64decode(part + "=" * (-len(part) % 4)) for part in rest.split("***") if len(part) % 4 != 1
    )
    assert "***" in rest and b"cret" not in shown and b"signs" not in shown


def test_a_long_key_is_masked_as_a_whole_if_a_short_one_is_a_part_of_it():
    keys.store("SHORT_KEY", "abcdef")
    keys.store(NAME, "abcdefghij")
    assert keys.mask("abcdefghij abcdef") == "*** ***"


def test_short_ones_stay_because_they_are_in_every_word():
    keys.store(NAME, "after")
    assert keys.mask("afterwards") == "afterwards"


def test_a_key_that_was_replaced_is_masked_too():
    keys.store(NAME, "the first one")
    keys.find(NAME)
    keys.store(NAME, "the second one")
    keys.forget(NAME)
    keys.hide("a token for it")
    assert keys.mask("the first one, the second one, a token for it") == "***, ***, ***"


def test_masked_in_nested_answers():
    keys.store(NAME, "secret-1")
    given = {"notes": ["a secret-1", ("b", 5, None)], "secret-1": True}
    assert keys.mask_all(given) == {"notes": ["a ***", ["b", 5, None]], "***": True}


def test_a_key_that_is_printed_in_pieces(capsys):
    keys.store(NAME, "secret-1")
    with keys.masked_output():
        print("GET ", end="")
        for letter in "secret-1":
            print(letter, end="")
        assert capsys.readouterr().out == ""  # the end of the line is still to come
        print()
        sys.stdout.write("one\ntwo sec")
        assert capsys.readouterr().out == "GET ***\none\n"
        print("ret-1", end="", flush=True)
        assert capsys.readouterr().out == "two ***"
        print("the rest: secret-1", end="")
    assert capsys.readouterr().out == "the rest: ***"


def test_an_endless_line_is_not_collected(monkeypatch, capsys):
    monkeypatch.setattr(keys, "_LONGEST_LINE", 100)
    with keys.masked_output():
        for _ in range(60):
            print("..", end="")
        assert len(capsys.readouterr().out) == 102


def test_a_program_without_a_window_has_no_output(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    with keys.masked_output():
        print("nobody sees this")
    assert sys.stdout is None


def test_somebody_else_is_told_of_what_is_hidden():
    told = []
    with keys.telling(told.append):
        keys.hide("a-token")
        keys.store(NAME, "a-lasting-key")
    keys.hide("another")
    assert told == ["a-token", "a-lasting-key"]


def test_a_traceback_is_masked_before_it_is_cut():
    """The cut could go through the key, and nobody recognises half of it."""
    keys.store(NAME, "s3cret-of-forty-letters-0123456789abcdef")
    for before in range(9_940, 10_000, 7):
        problem = vz.plugins.problem_of(
            ValueError("x" * before + "s3cret-of-forty-letters-0123456789abcdef" + "y" * 20_000), None, "p"
        )
        assert "[...]" in problem.detail
        assert "s3cret" not in problem.detail and "abcdef" not in problem.detail


def test_what_is_printed_is_masked(capsys):
    keys.store(NAME, "secret-1")
    with keys.masked_output():
        print("out secret-1")
        print("err secret-1", file=sys.stderr)
        sys.stdout.writelines(["x secret-1\n"])
        assert sys.stdout.isatty() is False
    print("secret-1")
    assert capsys.readouterr() == ("out ***\nx ***\nsecret-1\n", "err ***\n")
