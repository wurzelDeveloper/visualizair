"""How much the next query asks for. No server, no clock, no files."""

from __future__ import annotations

import random

import pytest
from invented_trino import DAY as THE_DAY

from visualizair_downloads.opensky.pace import (
    AIM_S,
    DAY,
    HOUR,
    MINUTE,
    MOST_BYTES,
    QUARTER,
    SLOW_S,
    Pace,
    Piece,
    first_seconds,
)

GB = 10**9
#: Seconds, and whether a limit has ended the query.
TOO_LONG = (240, True)
#: Somebody has ended it, long before it was over.
KILLED = (3, False)


def cut(pace: Pace, begin: str, end: str) -> list[str]:
    """The pieces of a time such as "09:00" to "1 12:00" (a day later), if their size does not change."""
    moment, last = at(begin), at(end)
    found = []
    while moment < last:
        piece = pace.next(moment, last)
        assert piece.begin == moment < piece.end <= last
        found.append(f"{clock(piece.begin)}-{clock(piece.end)}")
        moment = piece.end
    return found


def at(text: str) -> int:
    *day, time = text.split()
    hours, minutes = map(int, time.split(":"))
    return THE_DAY + int(day[0] if day else 0) * DAY + hours * HOUR + minutes * 60


def clock(moment: int) -> str:
    days, seconds = divmod(moment - THE_DAY, DAY)
    return f"{f'{days} ' if days else ''}{seconds // HOUR:02d}:{seconds % HOUR // 60:02d}"


def piece(seconds: int, begin: int = 0) -> Piece:
    return Piece(THE_DAY + begin, THE_DAY + begin + seconds)


@pytest.mark.parametrize(
    ("square_degrees", "seconds"),
    [(0, DAY), (1.2, DAY), (7, QUARTER), (20, HOUR), (50, 1800), (80, 600), (2000, 300), (float("inf"), 300)],
)
def test_first_piece_by_the_area(square_degrees, seconds):
    assert first_seconds(square_degrees) == seconds


@pytest.mark.parametrize(
    ("size", "begin", "end", "expected"),
    [
        (DAY, "09:00", "10:00", ["09:00-10:00"]),
        (DAY, "08:30", "09:30", ["08:30-09:30"]),
        (DAY, "00:00", "3 00:00", ["00:00-1 00:00", "1 00:00-2 00:00", "2 00:00-3 00:00"]),
        (DAY, "22:15", "1 02:00", ["22:15-1 00:00", "1 00:00-1 02:00"]),  # never in two days
        (HOUR, "08:30", "10:30", ["08:30-09:00", "09:00-10:00", "10:00-10:30"]),
        (2.9 * HOUR, "08:30", "12:00", ["08:30-10:00", "10:00-12:00"]),
        (QUARTER, "00:00", "13:00", ["00:00-05:00", "05:00-09:00", "09:00-13:00"]),  # no sliver of an hour
        (1800, "09:00", "10:10", ["09:00-09:30", "09:30-10:00", "10:00-10:10"]),
        (1500, "09:00", "10:00", ["09:00-09:20", "09:20-09:40", "09:40-10:00"]),
        (90, "09:00", "09:03", ["09:00-09:01", "09:01-09:02", "09:02-09:03"]),
    ],
)
def test_where_pieces_end(size, begin, end, expected):
    assert cut(Pace(size), begin, end) == expected


def test_no_moment_is_left_out_or_asked_for_twice():
    dice = random.Random(3)
    for _ in range(2000):
        begin = THE_DAY + 60 * dice.randrange(1440)
        end = begin + HOUR * dice.randint(1, 60)
        pace, moment = Pace(MINUTE), begin
        while moment < end:
            pace.size = dice.choice([60, 77, 600, 1000, 3599, 3600, 9000, 40_000, DAY]) * dice.uniform(1, 1.3)
            found = pace.next(moment, end)
            assert found.begin == moment < found.end <= end
            assert found.seconds % 60 == 0
            assert found.begin // DAY == (found.end - 1) // DAY
            if found.begin // HOUR != (found.end - 1) // HOUR and found.end != end:
                assert found.end % HOUR == 0
            # Only the first hour can be there in part, so a little more than asked for is possible.
            assert found.seconds <= max(pace.size, 60)
            moment = found.end


# --- What the last query took ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "seconds", "read", "expected"),
    [
        (HOUR, 10, 2 * GB, 2 * HOUR),  # at most twice as much
        (HOUR, 40, 2 * GB, 1.5 * HOUR),
        (HOUR, AIM_S, 2 * GB, HOUR),
        (HOUR, SLOW_S, 2 * GB, HOUR),  # fewer queries are better than quick ones
        (2 * HOUR, 140, 2 * GB, 2 * HOUR),  # the more so for long ones
        (HOUR, 140, 2 * GB, HOUR),  # less than an hour may read as much
        (HOUR, 200, 2 * GB, 1080),
        (4 * HOUR, 200, 8 * GB, 1.2 * HOUR),
        (DAY, 100, 36 * GB, DAY),  # known to work: one query for a day
        (DAY, 10, 36 * GB, DAY),
        (DAY, 125, 36 * GB, DAY),
        (DAY, 180, 36 * GB, 8 * HOUR),
        (QUARTER, 10, 60 * GB, QUARTER * MOST_BYTES / (60 * GB)),  # the next one stays below 100 GB
        (QUARTER, 10, 0, 2 * QUARTER),  # the server does not say what it reads
        (1200, 100, 0, 1200),
    ],
)
def test_next_size(size, seconds, read, expected):
    pace = Pace(size)
    pace.took(piece(int(size)), seconds, read)
    assert pace.size == pytest.approx(expected)


def test_piece_that_was_cut_says_little():
    """The last hours of a day must not make the next day small, nor larger than what is known."""
    pace = Pace(DAY)
    pace.took(piece(2 * HOUR), 8, 3 * GB)
    assert pace.size == DAY
    pace = Pace(QUARTER)
    pace.took(piece(HOUR), 5, 2 * GB)
    assert pace.size == QUARTER
    pace = Pace(DAY)
    pace.took(piece(1800), 4, GB)  # begun at 23:30
    assert pace.size == DAY
    # But if a whole one would take too long after this, it is smaller.
    pace = Pace(DAY)
    pace.took(piece(2 * HOUR), 40, 3 * GB)
    assert pace.size == 3 * HOUR


@pytest.mark.parametrize("reads_less", [True, False])
def test_finds_out_whether_shorter_pieces_read_less(reads_less):
    """Germany, 10 minutes and then 20, in the same hour."""
    pace = Pace(600)
    pace.took(piece(600), 15, GB // 6 if reads_less else GB)
    assert (pace.size, pace.reads_less) == (1200, None)
    pace.took(piece(1200, 600), 25, GB // 3 if reads_less else GB)
    assert pace.reads_less is reads_less
    # 5 seconds whatever the length, and one more for each minute. Reads it no less, then a whole hour at once.
    assert pace.size == (2400 if reads_less else 3600)
    if not reads_less:
        assert pace.fixed == pytest.approx(5)


def test_as_few_as_possible_if_shorter_pieces_read_no_less():
    """Europe: an hour in one query would take 7 minutes, and that is known before it is tried."""
    pace = Pace(300)
    pace.took(piece(300), 40, GB)
    assert pace.size == 600
    pace.took(piece(600, 300), 75, GB)
    assert pace.reads_less is False
    # 5 seconds and 7 for each minute, 150 at most.
    assert pace.size == pytest.approx(145 / 7 * 60, rel=0.01)


def test_same_hour_is_not_read_again_and_again():
    """Europe on a day on which everything is ten times as slow."""
    pace = Pace(300)
    assert pace.ended(piece(300), 5, *TOO_LONG)
    pace.took(piece(120), 200, GB)
    assert pace.is_worth_it  # nobody knows yet
    pace.took(piece(60, 120), 120, GB)
    assert pace.reads_less is False
    assert not pace.is_worth_it
    # Without an end before, pieces of five minutes are allowed.
    pace = Pace(300)
    pace.took(piece(300), 130, GB)
    pace.took(piece(150, 300), 70, GB)
    assert pace.is_worth_it
    assert pace.size == pytest.approx(350, abs=10)


def test_slow_first_piece_is_compared_with_half_of_it():
    pace = Pace(600)
    pace.took(piece(600), 90, GB)
    assert pace.size == 300
    pace.took(piece(300, 600), 47, GB)
    assert pace.reads_less is False


def test_hours_that_are_far_apart_are_not_compared():
    pace = Pace(600)
    pace.took(piece(600), 15, GB)
    pace.took(piece(1200, 5 * HOUR), 25, 3 * GB)
    assert pace.reads_less is None


# --- Queries that were ended ------------------------------------------------------------------------------------------


def test_smaller_after_each_end():
    """A day, a quarter, an hour, and then halves."""
    pace, lengths = Pace(DAY), []
    while True:
        asked = pace.next(THE_DAY, THE_DAY + DAY)
        lengths.append(asked.seconds)
        if not pace.ended(asked, 10, *TOO_LONG):
            break
    assert lengths == [DAY, QUARTER, HOUR, HOUR // 2]


def test_success_between_two_ends():
    pace = Pace(DAY)
    for _ in range(3):
        assert pace.ended(piece(DAY), 0, *TOO_LONG)
    pace.took(piece(HOUR), 100, GB)
    assert pace.ended(piece(HOUR), 0, *TOO_LONG)


def test_what_was_ended_is_not_tried_again():
    pace = Pace(HOUR)
    pace.ended(piece(HOUR), 10, *TOO_LONG)
    for begin in range(0, 5 * HOUR, 1800):
        pace.took(piece(1800, begin), 80, GB // 2)
        assert pace.size <= 1800


def test_larger_size_is_tried_once_more_and_not_twice():
    """A day was ended, but three quarters of another day say that it would take 108 seconds."""
    pace, sizes = Pace(DAY), []
    for _ in range(2):
        pace.ended(piece(DAY), 0, *TOO_LONG)
        for part in range(12):
            pace.took(piece(QUARTER, part * QUARTER), 27, 7 * GB)
            sizes.append(pace.size / HOUR)
    assert sizes == [6, 6, 12, *[24] * 9, 6, 6, *[12] * 10]


def test_size_does_not_grow_into_the_limit():
    """Three times as slow as usual: what a quarter takes says that a day does not fit."""
    pace = Pace(DAY)
    pace.ended(piece(DAY), 0, *TOO_LONG)
    for part in range(20):
        pace.took(piece(QUARTER, part * QUARTER), 78, 7 * GB)
        assert pace.size == QUARTER
    # Nor into the 100 GB that one query may read.
    pace = Pace(DAY)
    pace.ended(piece(DAY), 0, *TOO_LONG)
    for part in range(20):
        pace.took(piece(QUARTER, part * QUARTER), 30, 40 * GB)
        assert pace.size <= QUARTER * 70 / 40 + 1


@pytest.mark.parametrize("reads_less", [True, False, None])
@pytest.mark.parametrize("length", [HOUR, DAY])
def test_ended_by_chance(length, reads_less):
    """In two halves, and then as before. Whatever the reason was, it was not the size."""
    pace = Pace(length)
    pace.reads_less = reads_less
    pace.took(piece(length), 46, GB)
    lost = piece(length, DAY)
    assert pace.ended(lost, 0, *KILLED)
    half = pace.next(lost.begin, lost.begin + 3 * DAY)
    assert half.seconds == length // 2
    pace.took(half, 25, GB)
    assert pace.next(half.end, lost.begin + 3 * DAY).end == lost.end
    pace.took(half, 25, GB)
    assert pace.next(lost.end, lost.begin + 3 * DAY).seconds >= length
    assert pace.most == DAY


def test_ended_by_chance_only_once():
    """If it happens again and again, the size counts."""
    pace = Pace(DAY)
    pace.took(piece(DAY), 100, GB)
    assert pace.ended(piece(DAY, DAY), 0, *KILLED)
    pace.took(piece(DAY // 2, DAY), 50, GB)
    pace.took(piece(DAY // 2, DAY + DAY // 2), 50, GB)
    assert pace.ended(piece(DAY, 2 * DAY), 0, *KILLED)
    assert pace.most == QUARTER
    # Ended in a row, whatever the reason: that is no chance either.
    pace, tries = Pace(DAY), 1
    while pace.ended(pace.next(THE_DAY, THE_DAY + DAY), 0, *KILLED):
        tries += 1
    assert tries == 4


def test_somebody_ends_a_query_that_runs_for_long():
    pace = Pace(DAY)
    pace.took(piece(DAY), 100, GB)
    pace.ended(piece(DAY, DAY), 0, 200, False)
    assert pace.size == pace.most == QUARTER


def test_a_minute_that_was_ended_by_chance():
    """It cannot be divided, so it is the only one that is asked for once more."""
    pace = Pace(MINUTE)
    assert pace.ended(piece(MINUTE), 0, *KILLED)
    assert pace.next(THE_DAY, THE_DAY + HOUR).seconds == MINUTE
    assert not pace.ended(piece(MINUTE), 0, *KILLED)


def test_size_grows_again_if_the_size_was_not_the_reason():
    """Somebody has ended a query that would have been quick."""
    pace = Pace(DAY)
    pace.ended(piece(DAY), 0, *TOO_LONG)
    pace.took(piece(QUARTER), 5, GB)
    assert pace.size == 2 * QUARTER
    pace.took(piece(2 * QUARTER, QUARTER), 9, GB)
    assert pace.size == DAY


def test_half_an_hour_is_of_no_use_if_the_reading_takes_the_time():
    pace = Pace(HOUR)
    pace.reads_less = False
    assert pace.ended(piece(HOUR), 0, *TOO_LONG)  # once can be bad luck
    assert not pace.ended(piece(HOUR // 2), 0, *TOO_LONG)
    pace = Pace(HOUR)
    pace.reads_less = False
    assert pace.ended(piece(HOUR), 5, *TOO_LONG)
    # The answer was already on its way, and half of it is shorter.
    assert pace.ended(piece(HOUR // 2), 5, *TOO_LONG)


def test_never_less_than_a_minute():
    pace = Pace(100)
    assert not pace.ended(piece(100), 5, *TOO_LONG)
    assert pace.to_keep()["most"] == MINUTE


def test_guess_of_the_server():
    pace = Pace(DAY)
    pace.guessed(piece(DAY), 120 * GB)  # not packed, so this says nothing against what is known to work
    assert pace.size == DAY
    pace.guessed(piece(DAY), 3000 * GB)
    assert pace.size == 4 * HOUR
    pace.guessed(piece(4 * HOUR), 10**18)
    assert pace.size == HOUR


# --- Between two starts, and before the first -------------------------------------------------------------------------


def test_goes_on_with_what_is_known():
    pace = Pace(DAY)
    pace.ended(piece(DAY), 0, *TOO_LONG)
    again = Pace(DAY)
    again.go_on_with(pace.to_keep())
    assert again.to_keep() == pace.to_keep()
    assert again.size == QUARTER


def test_a_new_start_has_a_try_in_any_case():
    """Whoever starts a download that has failed again must not get the same answer without a question."""
    pace = Pace(DAY)
    pace.go_on_with({"size": 120, "most": 150, "fixed": 40, "reads_less": False})
    assert pace.is_worth_it
    assert pace.size == 300
    assert pace.ended(piece(300), 0, *TOO_LONG)
    assert not pace.ended(piece(150), 0, *TOO_LONG)
    # If OpenSky is quick now, whole hours follow soon.
    pace.go_on_with({"size": 120, "most": 150, "fixed": 40, "reads_less": False})
    lengths = []
    while len(lengths) < 6:
        asked = pace.next(THE_DAY, THE_DAY + DAY)
        lengths.append(asked.seconds)
        pace.took(asked, 5 + asked.seconds / 60, GB)
    assert lengths == [300, 600, 1200, 1800, 3600, 3600]


@pytest.mark.parametrize(
    "kept",
    [
        None,
        [],
        {},
        {"size": 5, "most": DAY, "fixed": 0, "reads_less": None},
        {"size": 7200, "most": 3600, "fixed": 0, "reads_less": None},
        {"size": "3600", "most": DAY, "fixed": 0, "reads_less": None},
        {"size": float("nan"), "most": DAY, "fixed": 0, "reads_less": None},
        {"size": True, "most": DAY, "fixed": 0, "reads_less": None},
        {"size": 3600, "most": DAY, "fixed": 0, "reads_less": "no"},
    ],
)
def test_nonsense_is_passed_over(kept):
    pace = Pace(DAY)
    pace.go_on_with(kept)
    assert pace.to_keep() == Pace(DAY).to_keep()


def test_number_of_queries():
    month = THE_DAY + 31 * DAY
    assert Pace(DAY).queries(THE_DAY, month) == (31, 31)
    assert Pace(DAY).queries(at("09:00"), at("10:00")) == (1, 1)
    assert Pace(HOUR).queries(THE_DAY, THE_DAY + DAY) == (5, 24)
    fewest, most = Pace(600).queries(at("09:00"), at("12:00"))
    assert (fewest, most) == (5, 18)
    assert Pace(300).queries(at("09:00"), at("10:00"))[1] == 12
