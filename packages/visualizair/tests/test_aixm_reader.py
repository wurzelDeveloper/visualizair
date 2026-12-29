"""The AIXM reader: which files it takes, what it says about them, times, navaids and points. All files are made up."""

from __future__ import annotations

import datetime as dt
import zipfile

import pytest
from aixm import builder
from aixm.builder import (
    Read,
    activation,
    airspace,
    box,
    component,
    documents,
    equipment,
    feature,
    layer,
    message,
    note,
    place,
    sheet,
    tag,
    time_slice,
)

from visualizair import aero
from visualizair.aero.aixm import AixmReader
from visualizair.aero.model import AeroError, Document, Issue, Navaid, NoOptions, Point, Probe
from visualizair.aero.times import describe
from visualizair.cli import main

SHAPE = component(box(0, 0, 1, 1))


def detect(folder, *texts: str):
    return AixmReader().detect(Probe(documents(folder, *texts), {}))


# ---------------------------------------------------------------- which files


def test_other_files_are_not_aixm(tmp_path):
    assert detect(tmp_path, '{"type": "FeatureCollection"}', "<gpx/>", "") is None


@pytest.mark.parametrize(("version", "sure"), [("5.1", True), ("5.1.1", True), ("5.2", False)])
def test_versions(tmp_path, version, sure):
    match = detect(tmp_path, message(airspace("a", SHAPE), version=version))
    assert match.title == f"AIXM {version}"
    assert (match.confidence > 0.9) == sure
    assert any("made for AIXM 5.1" in text for text in match.notes) != sure


def test_the_old_format_is_refused_with_advice(tmp_path):
    with pytest.raises(AeroError, match="AIXM 4.5 file. Only AIXM 5.1 can be read"):
        detect(tmp_path, '<?xml version="1.0"?><AIXM-Snapshot version="4.5"/>')


def changed(id: str) -> str:
    return feature(
        "Airspace", id, slices=time_slice("Airspace", tag("name", "NEW NAME"), kind="PERMDELTA", sequence=2)
    )


def test_a_file_with_changes_only_is_refused_with_advice(tmp_path):
    with pytest.raises(AeroError, match="only changes to an earlier edition .* Add the complete file"):
        detect(tmp_path, message(changed("a")))


def test_changes_beside_the_complete_file_are_left_out(tmp_path):
    match, records = builder.read(tmp_path, message(changed("a")), message(airspace("a", SHAPE)))
    assert [document.name for document in match.documents] == ["part2.xml"]
    assert any("part1.xml is left out" in text for text in match.notes)
    assert records[0].name == "A"


def test_changes_inside_the_file_are_reported_and_not_applied(tmp_path):
    slices = time_slice("Airspace", tag("name", "OLD") + tag("type", "CTR") + SHAPE)
    slices += time_slice("Airspace", tag("name", "NEW"), kind="PERMDELTA", sequence=2)
    found = Read(tmp_path, feature("Airspace", "a", slices=slices), changed("b"))
    assert list(found.airspaces) == ["OLD"]
    codes = {issue.code: issue for issue in found.issues}
    assert "1 x PERMDELTA" in codes["changes_not_used"].detail
    assert codes["no_state"].severity == "rejected"


def test_the_state_in_force_is_taken_if_there_are_several(tmp_path):
    slices = "".join(
        time_slice(
            "Airspace", tag("name", name) + tag("type", "CTR") + SHAPE, begin=f"{begin}T00:00:00Z", sequence=n
        )
        for n, (name, begin) in enumerate(
            [("PAST", "2025-01-01"), ("NOW", "2026-02-01"), ("FUTURE", "2026-09-01")], 1
        )
    )
    (document,) = documents(tmp_path, message(feature("Airspace", "a", slices=slices)))
    document.effective_from = dt.date(2026, 5, 1)
    match = AixmReader().detect(Probe([document], {}))
    records = list(AixmReader().read(match.documents, NoOptions()))
    (issue,) = [one for one in records if isinstance(one, Issue)]
    assert issue.code == "several_states" and "valid from 2026-02-01" in issue.detail
    assert [one.name for one in records if not isinstance(one, Issue)] == ["NOW"]


@pytest.mark.parametrize(
    ("definition", "use"),
    [
        ('<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>', "&b;"),
        ('<!DOCTYPE x [<!ENTITY file SYSTEM "file:///etc/hostname">]>', "&file;"),
        ('<!DOCTYPE x SYSTEM "http://127.0.0.1:9/evil.dtd">', "x"),
        ('<!DOCTYPE x [<!ATTLIST x y CDATA "z">]>', "x"),
    ],
)
def test_files_with_definitions_of_their_own_are_refused(tmp_path, definition, use):
    text = message(airspace("a", SHAPE, name=use))
    first, rest = text.split("\n", 1)
    with pytest.raises(AeroError, match="document type definition"):
        detect(tmp_path, "\n".join([first, definition, rest]))


@pytest.mark.parametrize("keep", [0.5, 0.98])
def test_a_damaged_file_is_refused_as_a_whole(tmp_path, keep):
    """Half of a download must not look like a complete country."""
    text = message(*(airspace(f"a{number}", SHAPE) for number in range(20)))
    with pytest.raises(AeroError, match=r"part1\.xml ends in the middle"):
        detect(tmp_path, text[: int(len(text) * keep)])


def test_xml_that_is_far_too_deep_is_refused(tmp_path):
    with pytest.raises(AeroError, match="damaged or not XML"):
        detect(tmp_path, message(f"{'<aixm:a>' * 1000}{'</aixm:a>' * 1000}"))


def test_an_empty_message_is_refused(tmp_path):
    with pytest.raises(AeroError, match="without any content"):
        detect(tmp_path, message())


def test_the_same_airspace_in_two_files_is_used_once(tmp_path):
    """Germany publishes the same airspaces with and without references to borders."""
    text = message(airspace("a", SHAPE), airspace("b", SHAPE))
    _, records = builder.read(tmp_path, text, text)
    assert [one.name for one in records if not isinstance(one, Issue)] == ["A", "B"]
    (issue,) = [one for one in records if isinstance(one, Issue)]
    assert issue.code == "double"
    assert issue.detail == "2 airspaces are there more than once; the first ones, in part1.xml, are used"


def test_references_work_across_files(tmp_path):
    _, records = builder.read(
        tmp_path,
        message(airspace("whole", component(parts=[builder.part("a")]))),
        message(airspace("a", SHAPE, type="PART")),
    )
    whole = records[0]
    assert whole.incomplete is None and len(whole.volumes) == 1


# ---------------------------------------------------------------- what a file says about itself

ABOUT = """<gmd:MD_Metadata><gmd:identificationInfo><gmd:MD_DataIdentification><gmd:citation><gmd:CI_Citation>
  <gmd:title><gco:CharacterString>Airspace of Nowhere</gco:CharacterString></gmd:title><gmd:citedResponsibleParty>
  <gmd:CI_ResponsibleParty><gmd:organisationName><gco:CharacterString>Nowhere Control</gco:CharacterString></gmd:organisationName>
  </gmd:CI_ResponsibleParty></gmd:citedResponsibleParty></gmd:CI_Citation></gmd:citation>
  <gmd:resourceConstraints><gmd:MD_Constraints><gmd:useLimitation><gco:CharacterString>Ask first.</gco:CharacterString>
  </gmd:useLimitation></gmd:MD_Constraints></gmd:resourceConstraints>
  <gmd:extent><gmd:EX_Extent><gmd:temporalElement><gmd:EX_TemporalExtent><gmd:extent><gml:TimePeriod>
  <gml:beginPosition>2026-02-19</gml:beginPosition><gml:endPosition>2026-03-18</gml:endPosition></gml:TimePeriod></gmd:extent>
  </gmd:EX_TemporalExtent></gmd:temporalElement></gmd:EX_Extent></gmd:extent>
  </gmd:MD_DataIdentification></gmd:identificationInfo></gmd:MD_Metadata>"""


def test_publisher_dates_and_terms_come_from_the_metadata(tmp_path):
    match = detect(tmp_path, message(airspace("a", SHAPE), metadata=ABOUT))
    assert match.fields.title == "Airspace of Nowhere"
    assert match.fields.publisher == match.fields.attribution == "Nowhere Control"
    assert match.fields.effective_from == dt.date(2026, 2, 19)
    assert match.documents[0].effective_to == dt.date(2026, 3, 18)
    assert "Terms of use in the file: Ask first." in match.notes
    assert match.contents == [("airspaces", 1)]


def test_the_terms_in_the_file_are_kept(tmp_path, monkeypatch, capsys):
    """Without a licence they are all that somebody knows about what is allowed."""
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "data"))
    file = tmp_path / "nowhere.xml"
    file.write_text(message(airspace("a", SHAPE), metadata=ABOUT))
    info = aero.add([file]).answer()
    assert (info["licence"], info["noncommercial"], info["terms"]) == (None, None, "Ask first.")
    assert main(["aero", "list"]) == 0
    said = capsys.readouterr().out
    assert "terms of use in the file" in said and "Terms of use: Ask first." in said


def test_without_metadata_the_newest_airspace_gives_the_date_and_a_note_says_so(tmp_path):
    match = detect(tmp_path, message(airspace("a", SHAPE)))
    assert match.fields.title == "part1"
    assert match.fields.publisher is None
    assert match.fields.effective_from == dt.date(2026, 1, 1)
    assert any("do not say when they take effect" in text for text in match.notes)


@pytest.mark.parametrize(
    ("designators", "country"),
    [
        (["EDAA", "EDBB", "ED-R1", "LFXX"], "DE"),
        (["EGD001", "EGVX", "EGTT"], "GB"),
        (["EDAA", "LFXX"], None),
        (["1", "2"], None),
        ([], None),
    ],
)
def test_the_country_comes_from_the_designators(tmp_path, designators, country):
    airspaces = [airspace(f"a{n}", SHAPE, designator=text) for n, text in enumerate(designators)]
    assert detect(tmp_path, message(*airspaces, airspace("z", SHAPE))).fields.country == country


# ---------------------------------------------------------------- airspaces


@pytest.mark.parametrize(
    ("type", "local", "kind", "activity", "military"),
    [
        ("CTR", None, "ctr", None, False),
        ("TMA_P", None, "tma", None, False),
        ("R", None, "restricted", None, False),
        ("R", "FRZ", "drone_zone", "uav", False),
        ("OTHER:TMZ", None, "tmz", None, False),
        ("A", "GLD", "activity", "gliding", False),
        ("RAS", "ATA", "mil_training", "military", True),
        ("D_OTHER", None, "activity", None, False),
        ("PART", None, "other", None, False),
    ],
)
def test_kinds(tmp_path, type, local, kind, activity, military):
    more = {"localType": local} if local else {}
    found = Read(tmp_path, airspace("a", SHAPE, type=type, **more))
    one = found["A"]
    assert (one.kind, one.activity, one.military) == (kind, activity, military)
    assert one.source_type == "/".join(filter(None, (type, local)))
    assert "unknown_type" not in found.codes()


def test_a_control_area_without_a_class_is_the_area_of_a_centre(tmp_path):
    """Only in a file that gives classes: otherwise nothing follows from a missing one."""
    centre = airspace("centre", SHAPE, type="CTA")
    other = airspace("other", SHAPE, layer("C"), type="CTA")
    unclear = airspace("unclear", SHAPE, layer("C"), layer("D"), type="UTA")
    both = Read(tmp_path, centre, other, unclear).airspaces
    assert {name: one.kind for name, one in both.items()} == {
        "CENTRE": "sector",
        "OTHER": "cta",
        "UNCLEAR": "uta",
    }
    assert both["CENTRE"].source_type == "CTA"
    assert Read(tmp_path, centre)["CENTRE"].kind == "cta"


def test_an_unknown_type_is_shown_as_other_and_reported(tmp_path):
    found = Read(tmp_path, airspace("a", SHAPE, type="OTHER:BALLROOM"), airspace("b", SHAPE, type=None))
    assert (found["A"].kind, found["B"].kind) == ("other", "other")
    assert [issue.name for issue in found.issues if issue.code == "unknown_type"] == ["A", "B"]


def test_an_airspace_has_all_its_fields(tmp_path):
    found = Read(
        tmp_path,
        airspace(
            "0F",
            tag("controlType", "MIL"),
            SHAPE,
            activation(activity="SHOOTING", status="AVBL_FOR_ACTIVATION"),
            note("Contact the &lt;b&gt;range&lt;/b&gt; first."),
            name="RANGE ONE",
            designator="XXD1",
            type="D",
        ),
    )
    one = found["RANGE ONE"]
    assert (one.native_id, one.designator, one.kind, one.activity, one.military) == (
        "0f",
        "XXD1",
        "danger",
        "shooting",
        True,
    )
    assert one.remarks == "Contact the range first."
    assert one.activation[0].condition == "available"
    assert one.valid_from == dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    assert one.valid_to is None
    assert one.document.name == "part1.xml"


# ---------------------------------------------------------------- times


def spoken(folder, *content: str) -> str:
    return describe(Read(folder, airspace("a", SHAPE, *content))["A"].activation) or ""


def test_days_seasons_and_times(tmp_path):
    """Several lines of a timetable, all of them kept."""
    found = Read(
        tmp_path,
        airspace(
            "a",
            SHAPE,
            activation(
                sheet(
                    timeReference="UTC",
                    startDate="27-03",
                    endDate="29-10",
                    day="MON",
                    dayTil="FRI",
                    startTime="06:00",
                    endTime="21:00",
                    daylightSavingAdjust="NO",
                    excluded="NO",
                ),
                sheet(
                    timeReference="UTC",
                    startDate="30-10",
                    endDate="26-03",
                    day="ANY",
                    startTime="07:00",
                    endTime="19:00",
                ),
                sheet(day="HOL", startTime="00:00", endTime="24:00", excluded="YES"),
                status="ACTIVE",
            ),
        ),
    )
    (one,) = found["A"].activation
    first, second, third = one.periods
    assert one.condition is None
    assert (first.day, first.day_til, first.from_date, first.to_date) == ("MON", "FRI", "03-27", "10-29")
    assert (first.start, first.end, first.zone, first.summer_time) == ("06:00", "21:00", "UTC", False)
    assert (second.day, second.day_til, second.from_date, second.to_date) == (None, None, "10-30", "03-26")
    assert (third.day, third.excluded, third.start, third.end) == ("HOL", True, None, None)


def test_summer_time_and_dates_of_one_year(tmp_path):
    (one,) = Read(
        tmp_path,
        airspace(
            "a",
            SHAPE,
            activation(
                sheet(
                    startDate="SDLST",
                    endDate="EDLST",
                    startTime="08:00",
                    endTime="16:00",
                    daylightSavingAdjust="YES",
                ),
                sheet(startDate="01-05-2026", endDate="03-05-2026"),
            ),
        ),
    )["A"].activation
    assert (one.periods[0].from_date, one.periods[0].to_date, one.periods[0].summer_time) == (
        "SDLST",
        "EDLST",
        True,
    )
    assert (one.periods[1].from_date, one.periods[1].to_date) == ("2026-05-01", "2026-05-03")


def test_sunrise_and_sunset(tmp_path):
    fields = {"startEvent": "SR", "endEvent": "SS", "endTime": "20:00", "endEventInterpretation": "EARLIEST"}
    line = sheet(**fields).replace(
        "</aixm:Timesheet>",
        '<aixm:startTimeRelativeEvent uom="MIN">-30</aixm:startTimeRelativeEvent>'
        '<aixm:endTimeRelativeEvent uom="HR">1</aixm:endTimeRelativeEvent></aixm:Timesheet>',
    )
    (one,) = Read(tmp_path, airspace("a", SHAPE, activation(line)))["A"].activation
    (period,) = one.periods
    assert (period.start_event, period.start_offset) == ("SR", -30)
    assert (period.end_event, period.end_offset, period.end, period.end_which) == (
        "SS",
        60,
        "20:00",
        "EARLIEST",
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ([note("H24", "activation")], "always"),
        ([note("NOTAM", "activation")], "by NOTAM"),
        ([note("HX", "activation")], "no fixed hours (HX)"),
        ([note("TIMSH", "activation")], "by a timetable that is not in the file"),
        ([activation(sheet(day="ANY", startTime="00:00", endTime="24:00"))], "always"),
        ([activation(notes=note("Only on request"))], "Only on request"),
        ([], ""),
    ],
)
def test_activation_codes_and_notes(tmp_path, content, expected):
    assert spoken(tmp_path, *content).lower() == expected.lower()


def test_a_contradiction_in_the_file_is_shown(tmp_path):
    text = spoken(
        tmp_path,
        activation(sheet(day="MON", startTime="06:00", endTime="21:00", timeReference="UTC")),
        note("H24", "activation"),
    )
    assert "06:00 to 21:00" in text and "the file also says H24" in text


def test_an_event_without_a_name_is_said(tmp_path):
    text = spoken(tmp_path, activation(sheet(startTime="06:00", endTime="21:00", endEvent="OTHER")))
    assert "end also depends on an event that the file does not name" in text


# ---------------------------------------------------------------- navaids and points


def navaid(id: str, type: str, *parts: str, ident: str = "ABC", at: str = "") -> str:
    return feature(
        "Navaid", id, tag("type", type), tag("designator", ident), tag("name", "ALPHA"), at, *parts
    )


def device(name: str, id: str, position: str = "", **more: str) -> str:
    simple = "".join(tag(key, value) for key, value in more.items())
    return feature(name, id, tag("designator", "ABC"), simple, position)


def tuned(name: str, id: str, value: object, unit: str, position: str = "", element="frequency") -> str:
    return feature(name, id, tag("designator", "ABC"), tag(element, value, uom=unit), position)


def navaids(found: Read) -> list[Navaid]:
    return [record for record in found.records if isinstance(record, Navaid)]


def test_position_and_frequency_come_from_the_equipment(tmp_path):
    """UK: many navaids have no place of their own, and none has a frequency."""
    found = Read(
        tmp_path,
        navaid("n", "VOR_DME", equipment("d"), equipment("v", first=True)),
        tuned("VOR", "v", 113.65, "MHZ", place(10, 50)),
        device("DME", "d", place(10.001, 50), channel="83Y"),
    )
    (one,) = navaids(found)
    assert (one.name, one.ident, one.kind, one.source_type) == ("ALPHA", "ABC", "vor_dme", "VOR_DME")
    assert (one.longitude, one.latitude) == (10, 50)
    assert (one.frequency_khz, one.channel) == (113650, "83Y")


def test_an_ils_has_the_frequency_of_its_localizer(tmp_path):
    found = Read(
        tmp_path,
        tuned("Glidepath", "g", 332.0, "MHZ", place(10, 50)),
        tuned("Localizer", "l", 109.5, "MHZ", place(10.03, 50)),
        navaid("n", "ILS", equipment("g"), equipment("l"), at=place(10.02, 50)),
    )
    (one,) = navaids(found)
    assert (one.kind, one.frequency_khz, one.longitude) == ("ils", 109_500, 10.02)


def test_a_dme_alone_is_tuned_by_the_frequency_that_goes_with_its_channel(tmp_path):
    found = Read(tmp_path, tuned("DME", "d", 115.6, "MHZ", place(10, 50), element="ghostFrequency"))
    (one,) = navaids(found)
    assert (one.kind, one.frequency_khz) == ("dme", 115_600)


@pytest.mark.parametrize(
    ("name", "value", "unit", "khz"),
    [
        ("NDB", 395, "KHZ", 395),
        ("NDB", 0.395, "MHZ", 395),
        ("NDB", 395000, "KHZ", None),
        ("VOR", 111550, "MHZ", None),
        ("VOR", 111550, "KHZ", 111_550),
        ("VOR", 111.55, "KHZ", None),
        ("VOR", 111.55, "MILES", None),
        ("VOR", "often", "MHZ", None),
    ],
)
def test_frequencies(tmp_path, name, value, unit, khz):
    """A mistake in the unit is not corrected but reported, and the navaid stays."""
    found = Read(tmp_path, tuned(name, "v", value, unit, place(10, 50)))
    assert [one.frequency_khz for one in navaids(found)] == [khz]
    assert ("unknown_frequency" in found.codes()) == (khz is None)


def test_equipment_that_no_navaid_mentions_is_a_navaid_but_not_a_mere_part(tmp_path):
    found = Read(
        tmp_path,
        device("MarkerBeacon", "m", place(1, 1)),
        device("Glidepath", "g", place(2, 2)),
        device("TACAN", "t", place(3, 3), channel="57X"),
    )
    assert sorted((one.kind, one.channel) for one in navaids(found)) == [("marker", None), ("tacan", "57X")]


@pytest.mark.parametrize(
    ("parts", "why"),
    [
        ([navaid("n", "VOR", equipment("gone"))], "its equipment is not in the file"),
        ([navaid("n", "VOR", equipment("v")), device("VOR", "v")], "neither it nor its equipment"),
        ([navaid("n", "VOR")], "neither it nor its equipment"),
    ],
)
def test_a_navaid_without_a_position_is_rejected(tmp_path, parts, why):
    found = Read(tmp_path, *parts)
    assert not navaids(found)
    (issue,) = [issue for issue in found.issues if issue.code == "no_position"]
    assert issue.severity == "rejected" and why in issue.detail


def test_points(tmp_path):
    found = Read(
        tmp_path,
        feature("DesignatedPoint", "a", tag("designator", "ABCDE"), tag("type", "ICAO"), place(10, 50)),
        feature(
            "DesignatedPoint",
            "b",
            tag("designator", "VP101"),
            tag("type", "COORD"),
            tag("name", "OLD MILL"),
            place(11, 51),
        ),
        feature("DesignatedPoint", "c", tag("designator", "NOPLACE"), tag("type", "ICAO")),
    )
    points = [record for record in found.records if isinstance(record, Point)]
    assert [(one.name, one.kind, one.longitude, one.latitude) for one in points] == [
        ("ABCDE", "ifr", 10, 50),
        ("OLD MILL", "vfr", 11, 51),
    ]
    assert ("no_position", "NOPLACE") in [(issue.code, issue.name) for issue in found.issues]


# ---------------------------------------------------------------- nothing is lost silently


def test_what_nobody_reads_is_listed(tmp_path):
    found = Read(
        tmp_path,
        airspace("a", SHAPE, tag("upperLowerSeparation", 1000, uom="FT"), layer("C")),
        airspace("b", SHAPE, tag("upperLowerSeparation", 2000, uom="FT")),
        feature("Route", "r", tag("name", "A1")),
        feature("Unicorn", "u", tag("name", "HORN")),
    )
    issues = {(issue.code, issue.detail) for issue in found.issues}
    assert ("element_not_read", "2 x Airspace/upperLowerSeparation") in issues
    assert ("not_read_yet", "1 routes") in issues
    assert ("not_read_yet", "1 Unicorn") in issues
    assert {issue.severity for issue in found.issues} == {"info"}


@pytest.mark.parametrize(
    "beside",
    [
        "<gml:boundedBy><gml:Envelope><gml:lowerCorner>50 10</gml:lowerCorner></gml:Envelope></gml:boundedBy>",
        "<gml:description>Around the airport</gml:description>",
        "<gml:name>Zone</gml:name>",
    ],
)
def test_what_gml_allows_beside_the_time_slices_is_no_content(tmp_path, beside):
    zone = airspace("a", SHAPE).replace("</gml:identifier>", f"</gml:identifier>{beside}")
    found = Read(tmp_path, zone)
    assert found["A"].kind == "ctr"
    assert not found.issues


def test_empty_elements_are_nothing(tmp_path):
    nil = '<aixm:localType xsi:nil="true" nilReason="unknown"/><aixm:protectedRoute xsi:nil="true"/>'
    found = Read(tmp_path, airspace("a", nil, SHAPE))
    assert found["A"].source_type == "CTR"
    assert not found.issues


def test_the_reader_keeps_nothing_of_a_file_it_has_read(tmp_path):
    match, _ = builder.read(tmp_path, message(airspace("a", SHAPE)))
    assert "aixm" not in match.documents[0].cache


def test_the_whole_way_into_the_store(tmp_path):
    from visualizair import aero

    text = message(airspace("a", SHAPE, designator="EDAA"), metadata=ABOUT)
    added = aero.add([document.path for document in documents(tmp_path, text)])
    assert added.id.endswith("/2026-02-19")
    assert added.answer()["publisher"] == "Nowhere Control"
    table = aero.page_table(added, "airspaces")
    assert table.num_rows == 1
    assert aero.issues(added.id) == []


def test_read_without_detect(tmp_path):
    path = tmp_path / "one.xml"
    path.write_text(message(airspace("a", SHAPE)), encoding="utf-8")
    (record,) = AixmReader().read([Document(path, path.name)], NoOptions())
    assert record.name == "A"


def test_nothing_of_a_refused_archive_is_left_behind(tmp_path, monkeypatch):
    """Windows deletes no file that is still open."""
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "data"))
    first, rest = message(airspace("a", SHAPE)).split("\n", 1)
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as packed:
        packed.writestr("a.xml", "\n".join([first, "<!DOCTYPE x>", rest]))
    with pytest.raises(AeroError, match="document type definition"):
        aero.add([tmp_path / "a.zip"])
    assert not list((tmp_path / "data").rglob(".new-*"))
