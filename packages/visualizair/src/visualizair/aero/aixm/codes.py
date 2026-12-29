"""What the codes of AIXM mean here, and the habits of publishers. Data only, with the reasons.

A code that is not in these tables is never an error: the airspace gets the kind "other", and an issue names the code.
"""

from __future__ import annotations

from typing import NamedTuple


class Kind(NamedTuple):
    kind: str
    activity: str | None = None
    military: bool = False


_MILITARY_TRAINING = Kind("mil_training", "military", True)

#: CodeAirspaceType. A type with the ending "_P" is a part of the same kind; "PART" gets its kind from the whole.
TYPES: dict[str, Kind] = {
    "FIR": Kind("fir"),
    "UIR": Kind("uir"),
    "CTA": Kind("cta"),
    "OCA": Kind("cta"),
    "UTA": Kind("uta"),
    "TMA": Kind("tma"),
    "CTR": Kind("ctr"),
    "ATZ": Kind("atz"),
    "AWY": Kind("airway"),
    "CLASS": Kind("class_area"),
    "SECTOR": Kind("sector"),
    "SECTOR_C": Kind("sector"),
    "P": Kind("prohibited"),
    "R": Kind("restricted"),
    "D": Kind("danger"),
    # "Activities of dangerous nature other than a danger area": gas and laser sites, gliding, parachuting.
    "D_OTHER": Kind("activity"),
    "TRA": Kind("tra"),
    "TSA": Kind("tsa"),
    "CBA": Kind("tsa"),
    "A": Kind("alert"),
    "W": Kind("warning"),
    "ADIZ": Kind("adiz"),
    "MTR": Kind("mil_route", "military", True),
    "PROTECT": Kind("protected"),
    # Advisory areas: service without separation.
    "ADV": Kind("info_zone"),
    "UADV": Kind("info_zone"),
    # "Regulated airspace (not otherwise covered)": the local type says what it is.
    "RAS": Kind("other"),
    "NAS": Kind("other"),
    "NO_FIR": Kind("other"),
    "OTA": Kind("other"),
    "RCA": Kind("other"),
    "POLITICAL": Kind("other"),
    "AMA": Kind("other"),
    "ASR": Kind("other"),
    "HTZ": Kind("other"),
    # Germany: areas that civil and military control share (airspace management cell).
    "OTHER:R_AMC": Kind("restricted"),
    "OTHER:D_AMC": Kind("danger"),
    "OTHER:FIZ": Kind("info_zone"),
    "OTHER:TMZ": Kind("tmz"),
    "OTHER:RMZ": Kind("rmz"),
    "OTHER:FRA": Kind("free_route"),
    "OTHER:RVSMTA": Kind("planning"),
}

#: The local type is free text. If it is known, it says more than the type. ``None``: with every type.
LOCAL_TYPES: dict[tuple[str | None, str], Kind] = {
    (None, "TMZ"): Kind("tmz"),
    (None, "RMZ"): Kind("rmz"),
    (None, "ATZ"): Kind("atz"),
    (None, "FRA"): Kind("free_route"),
    # Buffer zones and no planning zones exist only for flight plans, and so do the gates between two centres.
    (None, "FBZ"): Kind("planning"),
    (None, "NPZ"): Kind("planning"),
    (None, "GT"): Kind("planning"),
    (None, "DLG-ATS"): Kind("delegation"),
    (None, "FLIGHT INFORMATION SECTOR"): Kind("fis_sector"),
    ("A", "ACR"): Kind("activity", "aerobatics"),
    ("A", "PJA"): Kind("activity", "parachute"),
    ("A", "GLD"): Kind("activity", "gliding"),
    ("A", "UAV"): Kind("activity", "uav"),
    # Restricted only for drones: around airfields and off the ends of their runways.
    ("R", "FRZ"): Kind("drone_zone", "uav"),
    ("R", "RPZ"): Kind("drone_zone", "uav"),
    (None, "TRA"): Kind("tra", "military", True),
    (None, "TRAG"): Kind("tra", "gliding"),
    (None, "AIAA"): Kind("alert", "military", True),  # area of intense aerial activity
    (None, "ATA"): _MILITARY_TRAINING,
    (None, "MIL LOW FLYING AREA"): _MILITARY_TRAINING,
    (None, "E3 ORBIT AREAS"): _MILITARY_TRAINING,
    (None, "E3 ORBIT LOBE AREAS"): _MILITARY_TRAINING,
    (None, "E7 OPERATING AREA"): _MILITARY_TRAINING,
    (None, "REFUEL"): _MILITARY_TRAINING,
    (None, "MET RESEARCH AREA"): Kind("alert", "other"),
    (None, "ADVISORY RADIO AREAS"): Kind("info_zone"),
    (None, "LFZ"): Kind("other"),  # local flying zone
    (None, "OFF-SHORE SAFETY AREAS"): Kind("other"),
    (None, "FLARES AND ILLUMINANTS"): Kind("activity", "military", True),
}

#: CodeAirspaceActivityType. ``None``: it says nothing beyond the kind.
ACTIVITIES: dict[str, str | None] = {
    "AD_TFC": None,
    "ATS": None,
    "GLIDING": "gliding",
    "TOWING": "gliding",
    "PARACHUTE": "parachute",
    "AIR_DROP": "parachute",
    "AEROBATICS": "aerobatics",
    "HANGGLIDING": "hang_gliding",
    "PARAGLIDER": "hang_gliding",
    "ULM": "ultralight",
    "SPORT": "aeroclub",
    "AERIAL_WORK": "aeroclub",
    "UAV": "uav",
    "BALLOON": "balloon",
    "RADIOSONDE": "balloon",
    "SHOOTING": "shooting",
    "ARTILLERY": "shooting",
    "MISSILES": "shooting",
    "AIR_GUN": "shooting",
    "LASER": "laser",
    "GAS": "gas",
    "MILOPS": "military",
    "EXERCISE": "military",
    "REFUEL": "military",
    "NAVAL_EXER": "military",
    "JET_CLIMBING": "military",
}

#: CodeStatusAirspaceType to ``CONDITIONS``. ACTIVE only means that the times beside it are those of activity.
STATUS: dict[str, str] = {"AVBL_FOR_ACTIVATION": "available", "INACTIVE": "inactive"}

#: CodeNavaidServiceType to ``NAVAID_KINDS``.
NAVAIDS: dict[str, str] = {
    "VOR": "vor",
    "VOR_DME": "vor_dme",
    "VORTAC": "vortac",
    "DME": "dme",
    "TACAN": "tacan",
    "NDB": "ndb",
    "NDB_DME": "ndb_dme",
    "NDB_MKR": "ndb",
    "ILS": "ils",
    "ILS_DME": "ils",
    "LOC": "loc",
    "LOC_DME": "loc",
    "MLS": "mls",
    "MLS_DME": "mls",
    "MKR": "marker",
    "DF": "df",
    "SDF": "other",
    "TLS": "other",
}
#: Features that are equipment of navaids, with the kind of one that no navaid refers to. The order says whose frequency
#: and place are taken if several have them: an ILS is tuned by the frequency of its localizer.
EQUIPMENT: dict[str, str] = {
    "VOR": "vor",
    "NDB": "ndb",
    "Localizer": "loc",
    "TACAN": "tacan",
    "DME": "dme",
    "MarkerBeacon": "marker",
    "DirectionFinder": "df",
    "Azimuth": "mls",
    "SDF": "other",
    "Glidepath": "other",
    "Elevation": "other",
}
#: On their own these are no aid to navigation, only a part of one.
ONLY_PARTS = ("Glidepath", "Elevation")

#: CodeDesignatedPointType.
POINTS: dict[str, str] = {
    "ICAO": "ifr",
    "COORD": "ifr",
    "CNF": "ifr",
    "DESIGNED": "ifr",
    "TERMINAL": "ifr",
    "BRG_DIST": "ifr",
    "OTHER:VFR": "vfr",
    "OTHER:VRP": "vfr",
}
#: The UK publishes visual reporting points as type COORD with designators such as VP183.
VFR_DESIGNATOR = r"VP\d{3}"

LENGTHS_M: dict[str, float] = {
    # The names of UCUM, which GML asks for, and the ones of AIXM.
    "[nmi_i]": 1852.0,
    "[ft_i]": 0.3048,
    "NM": 1852.0,
    "FT": 0.3048,
    "M": 1.0,
    "m": 1.0,
    "KM": 1000.0,
    "km": 1000.0,
    "MI": 1609.344,
}
FREQUENCIES_KHZ: dict[str, float] = {"HZ": 0.001, "KHZ": 1.0, "MHZ": 1000.0, "GHZ": 1e6}
#: What is possible, in kHz: an NDB is far below everything else, and nothing is above microwave landing systems. Spain has
#: an NDB with 395000 KHZ and a VOR with 111550 MHZ.
NDB_KHZ = (100.0, 3_000.0)
OTHERS_KHZ = (30_000.0, 6_000_000.0)

# ---------------------------------------------------------------- procedures

#: Features that are procedures, with their kind and the word for them in lists.
PROCEDURES: dict[str, tuple[str, str]] = {
    "StandardInstrumentDeparture": ("sid", "departure routes (SID)"),
    "StandardInstrumentArrival": ("star", "arrival routes (STAR)"),
    "InstrumentApproachProcedure": ("approach", "approach procedures"),
}
LEGS = (
    *("DepartureLeg", "ArrivalLeg", "ArrivalFeederLeg"),
    *("InitialLeg", "IntermediateLeg", "FinalLeg", "MissedApproachLeg"),
)
#: CodeProcedurePhaseType to ``PART_ROLES``.
PHASES: dict[str, str] = {
    "RWY": "runway",
    "COMMON": "common",
    "EN_ROUTE": "enroute",
    "APPROACH": "approach",
    "FINAL": "final",
    "MISSED": "missed",
    "ENGINE_OUT": "common",
}
#: The order in which the parts are flown. The standard has one list of phases for all procedures, so any can have each.
PART_ORDER: dict[str, tuple[str, ...]] = {
    "sid": ("runway", "common", "enroute", "approach", "final", "missed"),
    "star": ("enroute", "common", "runway", "approach", "final", "missed"),
    "approach": ("enroute", "approach", "common", "runway", "final", "missed"),
}
#: CodeAltitudeUseType, used for heights and speeds, to ``RULES``.
RULES: dict[str, str] = {
    "ABOVE_LOWER": "at_or_above",
    "BELOW_UPPER": "at_or_below",
    "AT_LOWER": "at",
    "BETWEEN": "between",
}
#: The other codes of it. They bind nobody.
USES: dict[str, str] = {
    "RECOMMENDED": "recommended",
    "EXPECT_LOWER": "to be expected",
    "AS_ASSIGNED": "as assigned by air traffic control",
}
#: CodeCourseType: only these are degrees from true north. A bearing from magnetic north needs a date to be turned into one.
TRUE_COURSES = ("TRUE_TRACK", "TRUE_BRG")
MAGNETIC_COURSES = ("MAG_TRACK", "MAG_BRG")
TURNS: dict[str, str] = {"LEFT": "left", "RIGHT": "right"}
SPEEDS_KT: dict[str, float] = {
    "KT": 1.0,
    "KM_H": 1 / 1.852,
    "M_SEC": 3.6 / 1.852,
    "MPH": 1.609344 / 1.852,
}
MINUTES: dict[str, float] = {"MIN": 1.0, "SEC": 1 / 60, "HR": 60.0}
#: CodeProcedureFixRoleType: what a fix is for.
FIXES: dict[str, str] = {
    "IAF": "initial approach fix",
    "IF": "intermediate fix",
    "IF_IAF": "initial and intermediate approach fix",
    "FAF": "final approach fix",
    "SDF": "step-down fix",
    "MAPT": "missed approach point",
    "MAHF": "missed approach holding fix",
}
#: CodeNavigationSpecificationType, as on the chart. Others only lose their "_".
NAVIGATION: dict[str, str] = {"BASIC_RNP_1": "RNP 1", "RNP_APCH": "RNP APCH", "DME_DME": "DME/DME"}
#: Germany: the note that a procedure is only listed, without legs. ``incomplete`` says it in our words.
ONLY_LISTED = r"No detailed (?:n?or) complete SegmentLeg-Data"
#: Germany: notes for machines: what the conversion from AIXM 4.5 left, and numbers that are already in the line.
MACHINE_PURPOSES = ("OTHER:AIXM45_MAPPING",)
MACHINE_NOTES = r"(?i:\W*|arcRadius:.*|FA[FP](?: for coding)?\.?)"
#: Germany: visual reporting points have no type of their own, only this word in a note.
VRP = r"\bVRP\b"

#: Features that say something about airspaces, navaids or points but are not read, and names for frequent ones.
FEATURES: dict[str, str] = {
    "Route": "routes",
    "RouteSegment": "route segments",
    "AirportHeliport": "airports",
    "Runway": "runways",
    "RunwayDirection": "runway directions",
    "SignificantPointInAirspace": "points on the edges of airspaces",
    "HoldingPattern": "holding patterns that no procedure uses",
    "SafeAltitudeArea": "minimum sector altitudes",
    "VerticalStructure": "obstacles",
}

# ---------------------------------------------------------------- habits of publishers

#: A limit whose number is this flight level is unlimited. AIXM has the word UNL, but everybody seen so far writes 999.
UNLIMITED_FL = (999, 9999)

#: References that are not in AIXM, with what they mean and what to say about it.
REFERENCES: dict[str, tuple[str, str]] = {
    # Spain: above ground, and over the sea above mean sea level. Over water both are the same.
    "OTHER:AGL_AMSL": ("SFC", "over the sea: AMSL"),
    "OTHER:AGL": ("SFC", ""),
    "OTHER:AMSL": ("MSL", ""),
}

#: Notes on a volume, on a layer of classes or on an airspace that belong to its limits, by the property they name.
#: "lowerLimit" is AIXM. The others are Spanish and name fields of the database there: "distvert" is the limit in words if
#: it has no number ("lower limit of the TMA"), "notas" are remarks on it.
LIMIT_NOTES: dict[str, str] = {
    "lowerlimit": "lower",
    "lowerval": "lower",
    "distvertlower": "lower",
    "notaslower": "lower",
    "upperlimit": "upper",
    "upperval": "upper",
    "distvertupper": "upper",
    "notasupper": "upper",
}

#: Types that are controlled airspace, which always has a class. Germany also uses them for the areas of its four centres
#: ("LANGEN CTA"), which cover the whole country, and gives those no class. In a file that gives classes elsewhere, one
#: without is such an area.
CONTROLLED_TYPES = ("CTA", "UTA")
CENTRE = Kind("sector")

#: Notes that only repeat the name and the designator, with accents. Spain.
REPEATED_NOTES = ("name", "ident")

#: Germany: a note on the property "activation" whose text is one of the codes of the printed AIP.
ACTIVATION_CODES: dict[str, str] = {
    "H24": "h24",
    "NOTAM": "notam",
    "HX": "no fixed hours (HX)",
    "TIMSH": "",  # "see the timetable"
}
#: UK: what the conversion from AIXM 4.5 left where it knew nothing.
EMPTY_NOTES = ("OTHER",)

#: Elements that are read by nobody, on purpose. They are left out of the list of what has not been read.
NOT_NEEDED = (
    "identifier",
    "boundedBy",
    "featureLifetime",
    "interpretation",
    "horizontalAccuracy",
    "verticalAccuracy",
    "geoidUndulation",
    "verticalDatum",
    "extension",
    # They only matter if a feature has several states.
    "sequenceNumber",
    "correctionNumber",
    "validTime",
    # The code NO: the designator is not in the ICAO list of location indicators.
    "designatorICAO",
    # Equipment: how it is built, not where it is or how to tune it.
    "elevation",
    "magneticVariation",
    "magneticVariationAccuracy",
    "dateMagneticVariation",
    "declination",
    "zeroBearingDirection",
    "displace",
    "emissionClass",
    "authority",
    # Legs of procedures: how they are flown and checked, not where. Their two letters say more than "legPath".
    "bankAngle",
    "courseDirection",
    "endConditionDesignator",
    "indicatorFACF",
    "leadDME",
    "leadRadial",
    "legPath",
    "procedureTurnRequired",
    "reportingATC",
    "waypoint",
    "arcCentre",
    "holdingUse",
    "designCriteria",
    "approachType",
)
