"""How an airspace gets its volumes: from its own shape and those of others, its limits, and its classes by level."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace

import shapely
from shapely.geometry import MultiPolygon, Polygon

from .. import geometry
from ..heights import metres, text
from ..model import Issue, Limit, Volume
from . import curves
from .content import AirspaceData, Component, Content, Layer
from .curves import Position

#: What is left over between two shapes that should touch is not an area if it is narrower than this, in degrees: 2 m.
_SLIVER = 2e-5
#: The same for shapes that are put together. Their arcs may be 10 m off on either side.
_SEAM = 2 * curves.MAX_ERROR_M / 111_195

#: Parts of parts of parts. Published data has 4 steps; Python itself ends at about 400.
_MAX_STEPS = 50

#: The corners beside a published coastline are up to 104 m away from it in the UK. More than this is odd.
_LARGE_GAP_M = 500.0


@dataclass
class Library:
    """All files that are read together, and the volumes made so far. An airspace in several files comes from the first."""

    contents: list[Content]
    issues: list[Issue] = field(default_factory=list)
    #: Key of an airspace to those that contain it. What is subtracted or only gives its outline is not a part.
    wholes: dict[str, list[str]] = field(default_factory=dict)
    #: What is missing in the shape of an airspace, in words.
    missing: dict[str, list[str]] = field(default_factory=dict)
    _made: dict[str, list[Volume]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.airspaces: dict[str, AirspaceData] = {}
        self._homes: dict[str, Content] = {}
        self._borders: dict[str, list[Position]] = {}
        for content in self.contents:
            self._borders.update(content.borders)
            for data in content.airspaces:
                if data.key in self.airspaces:
                    continue
                self.airspaces[data.key] = data
                self._homes[data.key] = content
        self.gives_classes = any(data.layers for data in self.airspaces.values())
        for data in self.airspaces.values():
            if any(component.operation in ("SUBTR", "INTERS") for component in data.components):
                # Spain: "TMA SEVILLA_1" minus "TMA SEVILLA_2". These are shapes to calculate with, not parts of a whole.
                continue
            for component in data.components:
                for part in component.contributors:
                    if not part.only_outline:
                        self.wholes.setdefault(self._key(data, part.airspace), []).append(data.key)

    def _key(self, data: AirspaceData, reference: str) -> str:
        return self._homes[data.key].key_of(reference)

    def _issue(self, data: AirspaceData, severity: str, code: str, detail: str) -> None:
        self.issues.append(Issue(severity, code, detail, data.name, data.key, data.document))

    def _lacks(self, data: AirspaceData, what: str) -> None:
        """Said on the airspace itself, so that nobody takes its shape for complete. The core makes the issue."""
        texts = self.missing.setdefault(data.key, [])
        if what not in texts:
            texts.append(what)

    # ------------------------------------------------------------ volumes

    def volumes(self, key: str, users: tuple[str, ...] = ()) -> list[Volume]:
        """The finished volumes of an airspace. Empty if there are none; then there is an issue."""
        if key in self._made:
            return self._made[key]
        data = self.airspaces[key]
        if key in users:
            raise ValueError("an airspace is made of itself")
        if len(users) > _MAX_STEPS:
            raise ValueError(f"it is made of parts of parts, over more than {_MAX_STEPS} steps")
        made: list[Volume] = []
        if data.broken:
            self._issue(data, "rejected", "unreadable_shape", data.broken)
        for number, component in enumerate(sorted(data.components, key=lambda one: one.sequence)):
            operation = component.operation or "UNION"
            try:
                parts = self._component(data, component, (*users, key))
            except (ValueError, KeyError) as error:
                self._lacks(data, f"a part of its shape cannot be used: {str(error).strip(chr(39))}")
                parts = []
            if operation in ("BASE", "UNION") or number == 0:
                made += parts
            elif operation == "SUBTR":
                made = list(self._subtract(data, made, parts))
            elif operation == "INTERS":
                made = list(self._intersect(data, made, parts))
            else:
                self._lacks(data, f'the operation "{operation}" is not known, so a part is left out')
        made = _merge(self._by_class(data, made))
        self._made[key] = made
        return made

    def _component(self, data: AirspaceData, component: Component, users: tuple[str, ...]) -> list[Volume]:
        lower, upper = component.lower, component.upper
        shape = self._own_shape(data, component)
        if shape is not None:
            # If there are contributors too, they say how this shape was made.
            return [Volume(shape, lower, upper)]
        volumes = []
        for part in component.contributors:
            key = self._key(data, part.airspace)
            label = _label(part.title) or key
            if key not in self.airspaces:
                self._lacks(data, f"the part {label} is not in the file")
                continue
            found = self.volumes(key, users)
            source = self.airspaces[key]
            label = source.designator or source.name or label
            for lack in self.missing.get(key, ()):
                self._lacks(data, lack if lack.startswith("the part") else f"{label}: {lack}")
            if not found:
                self._lacks(data, f"the part {label} has no shape")
            elif part.only_outline:
                volumes.append(Volume(_united(found), lower, upper))
            else:
                if _given(lower) or _given(upper):
                    self._issue(
                        data,
                        "info",
                        "limits_of_part_used",
                        f"limits beside the reference to {label} are not used: it brings its own",
                    )
                volumes += [replace(volume) for volume in found]
        if not component.contributors:
            raise ValueError("it has neither a shape nor a reference to one")
        return volumes

    def _own_shape(self, data: AirspaceData, component: Component) -> Polygon | MultiPolygon | None:
        if not component.patches:
            return None
        polygons = []
        for patch in component.patches:
            outside, *holes = [self._ring(data, pieces) for pieces in (patch.outside, *patch.holes)]
            polygons.append(Polygon(outside, holes))
        shape = MultiPolygon(polygons) if len(polygons) > 1 else polygons[0]
        try:
            shape, done = geometry.clean(shape)
        except geometry.ShapeError as error:
            raise ValueError(error.args[1]) from error
        for severity, code, detail in done:
            self._issue(data, severity, code, detail)
        return shape

    def _ring(self, data: AirspaceData, pieces: list[curves.Piece]) -> list[Position]:
        named = [replace(piece, border=piece.border and self._key(data, piece.border)) for piece in pieces]
        for piece in named:
            if piece.border and piece.border not in self._borders:
                raise ValueError(f"the border {piece.border} is not in the file")
        ring = curves.close(named, self._borders)
        if len(set(ring.points)) < 3:
            raise ValueError("a ring has fewer than three corners")
        if ring.gap_m:
            x, y = ring.gap_at
            self._issue(
                data,
                "warning" if ring.gap_m > _LARGE_GAP_M else "info",
                "gap_in_border",
                f"two pieces of its border are {ring.gap_m:,.0f} m apart near {y:.4f}, {x:.4f}; a straight line joins them",
            )
        return ring.points

    # ------------------------------------------------------------ operations

    def _subtract(self, data: AirspaceData, made: list[Volume], holes: list[Volume]) -> Iterator[Volume]:
        """Levels outside of what is subtracted stay whole."""
        for hole in holes:
            low, high = _range(hole)
            if low is None or high is None:
                if any(None not in _range(volume) for volume in made):
                    self._issue(
                        data,
                        "warning",
                        "levels_unknown",
                        "the limits of what is subtracted are not published, so it is cut out at all levels",
                    )
                low, high = -math.inf, math.inf
            made = [part for volume in made for part in _without(volume, hole, low, high)]
        yield from made

    def _intersect(self, data: AirspaceData, made: list[Volume], others: list[Volume]) -> Iterator[Volume]:
        for volume in made:
            for other in others:
                shape = _areas(volume.geometry.intersection(other.geometry))
                clipped = _clip(volume, other.lower, other.upper)
                if shape is not None and clipped is not None:
                    yield replace(clipped, geometry=shape)

    # ------------------------------------------------------------ classes

    def _by_class(self, data: AirspaceData, volumes: list[Volume]) -> list[Volume]:
        """One volume for each class and its levels. Levels without a class stay, as a volume without one."""
        layers = data.layers
        if not layers or not volumes:
            return volumes
        classes = {layer.icao_class for layer in layers}
        with_levels = [layer for layer in layers if _given(layer.lower) or _given(layer.upper)]
        if not with_levels:
            if len(classes) == 1:
                return [
                    replace(volume, icao_class=layers[0].icao_class or volume.icao_class)
                    for volume in volumes
                ]
            # UK: class D while the tower is open, and G at other times.
            what = f"classes {', '.join(sorted(filter(None, classes)))} are given without levels"
            self._issue(data, "warning", "classes_without_levels", f"{what}, so none is shown")
            data.remarks = "; ".join(filter(None, (data.remarks, what)))
            return volumes
        several = len(volumes) > 1
        return [piece for volume in volumes for piece in self._levels(data, volume, layers, several)]

    def _levels(
        self, data: AirspaceData, volume: Volume, layers: list[Layer], several: bool
    ) -> Iterator[Volume]:
        alone = len(layers) == 1
        used: list[tuple[float, float]] = []
        for layer in layers:
            icao_class = layer.icao_class or volume.icao_class
            # A layer that leaves out a limit means that of the volume. Among several, nobody knows where one class ends and
            # the next begins, so the limit says that.
            unknown = None if alone else f"limit of class {icao_class} not published"
            lower, upper = (
                _or_else(limit, other, unknown)
                for limit, other in ((layer.lower, volume.lower), (layer.upper, volume.upper))
            )
            piece = _clip(volume, lower, upper)
            if piece is None:
                self._issue(
                    data,
                    "info" if several else "warning",
                    "class_outside",
                    f"class {icao_class} from {text(lower)} to {text(upper)} is outside of the limits of "
                    f"{'one of its volumes' if several else 'the airspace'} and left out there",
                )
                continue
            piece.icao_class = icao_class
            used.append(_range(piece, unknown=True))
            yield piece
        yield from _rest(volume, layers, used) if used else [volume]


def _without(volume: Volume, hole: Volume, low: float, high: float) -> Iterator[Volume]:
    """The levels below the hole, those beside it, and those above it."""
    bottom, top = _range(volume)
    # A limit that is not published cannot be compared. Then nothing is left over on that side.
    bottom, top = low if bottom is None else bottom, high if top is None else top
    beside = _areas(volume.geometry.difference(hole.geometry))
    if bottom >= high or top <= low or (beside is not None and beside.equals(volume.geometry)):
        yield volume
        return
    if bottom < low:
        yield replace(volume, upper=hole.lower)
    if beside is not None:
        lower = hole.lower if bottom < low else volume.lower
        upper = hole.upper if top > high else volume.upper
        yield replace(volume, geometry=beside, lower=lower, upper=upper)
    if top > high:
        yield replace(volume, lower=hole.upper)


def _given(limit: Limit) -> bool:
    return limit.unlimited or limit.value is not None


def _or_else(limit: Limit, other: Limit, note: str | None = None) -> Limit:
    """The other limit if this one is not given, with what is written beside this one, and ``note``."""
    if _given(limit) or not _given(other):
        return limit
    notes = dict.fromkeys(filter(None, (other.note, note, limit.note)))
    return replace(other, note="; ".join(notes) or None)


def _height(limit: Limit) -> float | None:
    """Metres as they stand, without a correction. Enough to order limits; the real order of 5000 ft MSL and FL 50 depends
    on the weather."""
    return math.inf if limit.unlimited else metres(limit)


def _range(volume: Volume, unknown: bool = False) -> tuple[float | None, float | None]:
    """Heights of the limits. ``unknown``: open ends instead of None."""
    low, high = _height(volume.lower), _height(volume.upper)
    if unknown:
        return -math.inf if low is None else low, math.inf if high is None else high
    return low, high


def _clip(volume: Volume, lower: Limit, upper: Limit) -> Volume | None:
    """The volume between two limits. None if nothing of it is there. A limit that is not known stays so."""
    bottom, top = _range(volume)
    low, high = _height(lower), _height(upper)
    if low is not None and bottom is not None and low < bottom:
        lower, low = volume.lower, bottom
    if high is not None and top is not None and high > top:
        upper, high = volume.upper, top
    below = low if low is not None else bottom
    above = high if high is not None else top
    if below is not None and above is not None and below >= above:
        return None
    return replace(volume, lower=lower, upper=upper)


def _rest(volume: Volume, layers: Iterable[Layer], used: list[tuple[float, float]]) -> Iterator[Volume]:
    """The levels of a volume that no class covers. Where the volume itself has no limit, it ends with its classes."""
    bottom, top = _range(volume)
    limits = {
        _height(limit): limit for layer in layers for limit in (layer.lower, layer.upper) if _given(limit)
    }
    limits |= {bottom: volume.lower, top: volume.upper}
    at = min(low for low, _ in used) if bottom is None else bottom
    end = max(high for _, high in used) if top is None else top
    for low, high in [*sorted(used), (end, end)]:
        if low > at:
            yield replace(volume, lower=limits[at], upper=limits[low], icao_class=volume.icao_class)
        at = max(at, high)


def _label(title: str | None) -> str | None:
    """Germany: "urn:aixm:Airspace(gml:timePosition=…;aixm:designator=EDLV2;aixm:name=NIEDERRHEIN)"."""
    given = dict(re.findall(r"aixm:(\w+)=([^;)]*)", title or ""))
    return " ".join(filter(None, (given.get("designator"), given.get("name")))) or title


# ---------------------------------------------------------------- shapes


def _areas(shape) -> Polygon | MultiPolygon | None:
    """Only what has an area, without slivers along edges that should be the same."""
    parts = [
        part for part in shapely.get_parts(shape) if part.geom_type == "Polygon" and _wide(part, _SLIVER)
    ]
    if not parts:
        return None
    return MultiPolygon(parts) if len(parts) > 1 else parts[0]


def _united(volumes: list[Volume]) -> Polygon | MultiPolygon:
    if len(volumes) == 1:
        return volumes[0].geometry
    shape = shapely.union_all([volume.geometry for volume in volumes])
    # Two parts that share an arc have it with corners at different places, so hair-thin holes stay between them.
    parts = [
        Polygon(part.exterior, [hole for hole in part.interiors if _wide(Polygon(hole), _SEAM)])
        for part in shapely.get_parts(shape)
        if part.geom_type == "Polygon"
    ]
    return MultiPolygon(parts) if len(parts) > 1 else parts[0]


def _wide(shape: Polygon, width: float) -> bool:
    return shape.area > 0 and not shape.buffer(-width / 2).is_empty


def _merge(volumes: list[Volume]) -> list[Volume]:
    """Volumes with the same limits and class become one, so that no walls stand inside an airspace."""
    same: dict[tuple, list[Volume]] = {}
    for volume in volumes:
        limits = (volume.lower, volume.upper)
        key = (
            volume.icao_class,
            *((one.value, one.unit, one.ref, one.note, one.unlimited) for one in limits),
        )
        same.setdefault(key, []).append(volume)
    return [
        found[0] if len(found) == 1 else replace(found[0], geometry=_united(found)) for found in same.values()
    ]
