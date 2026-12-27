import { FIRST, LAST, MISSING_ALTITUDE, MISSING_RATE } from './chunk.ts';
import { ABSOLUTE, OWN_COLOR, SHARES } from './flight-alpha.ts';
import { NO_VALUE } from './markers.ts';

/** Flights per row of the texture with the flight colours. */
export const TEXTURE_WIDTH = 1024;
export const RAMP_COLORS = 256;

/** The variable a ramp follows, as a number for the shader. 0: no ramp. */
export const RAMP_BY = { altitude: 1, speed: 2, vertical_rate: 3, time: 4 } as const;

/** Half the known range: everything below is one of the two "missing" values. */
const HALF_MISSING_ALTITUDE = (MISSING_ALTITUDE / 2).toFixed(1);

// Every block of uniforms has the std140 layout, so four-component values come first. The precision has to be the same
// in both shaders, which would otherwise use different defaults.
const uniformBlock = /* glsl */ `\
layout(std140) uniform trackUniforms {
  highp vec4 ramp;
  highp vec4 missingColor;
  highp vec4 fixedColor;
  highp vec4 markerColor;
  highp vec4 outlineColor;
  highp vec2 timeWindow;
  highp vec2 altitudes;
  highp float timeOrigin;
  highp float width;
  highp float opacity;
  highp float altitudeScale;
  highp float altitudeLimited;
  highp float rampBy;
  highp float markerSize;
  highp float markerOpacity;
  highp float rounded;
} track;
`;

const colorFunctions = /* glsl */ `\
uniform highp sampler2D flightTexture;
uniform highp sampler2D rampTexture;

const float NO_VALUE = ${NO_VALUE.toExponential(1)};

bool track_isKnown(float altitude) { return altitude > ${HALF_MISSING_ALTITUDE}; }

struct FlightLook {
  /** Only valid if \`ownColor\`, otherwise the ramp gives it. */
  vec3 color;
  bool ownColor;
  float lineOpacity;
  /** Lines are faint because there are many of them. An arrow stands alone, so it is only as faint as its flight. */
  float markerOpacity;
};

FlightLook track_flightLook(uint flight) {
  if (track.fixedColor.a == 1.0) return FlightLook(track.fixedColor.rgb, true, track.opacity, track.markerOpacity);
  vec4 texel = texelFetch(flightTexture, ivec2(int(flight % ${TEXTURE_WIDTH}u), int(flight / ${TEXTURE_WIDTH}u)), 0);
  int alpha = int(texel.a * 255.0 + 0.5);
  float root = float(alpha & ${SHARES}) / ${SHARES}.0;
  bool absolute = (alpha & ${ABSOLUTE}) != 0;
  float line = root * root * (absolute ? 1.0 : track.opacity);
  // The root, so that a dimmed arrow can still be seen when its line has almost gone.
  float marker = absolute ? min(line / max(track.opacity, 1.0e-3), 1.0) : root;
  bool ownColor = track.fixedColor.a > 0.0 || (alpha & ${OWN_COLOR}) != 0 || track.rampBy == 0.0;
  vec3 color = track.fixedColor.a > 0.0 ? track.fixedColor.rgb : texel.rgb;
  return FlightLook(color, ownColor, line, marker * track.markerOpacity);
}

vec3 track_rampColor(float value) {
  if (value <= NO_VALUE) return track.missingColor.rgb;
  if (track.ramp.z > 0.5) value = log(max(value, 1.0e-9));
  float place = clamp((value - track.ramp.x) * track.ramp.y, 0.0, 1.0);
  // The first and the last colour are in the middle of the outer texels.
  return textureLod(rampTexture, vec2((place * ${RAMP_COLORS - 1}.0 + 0.5) / ${RAMP_COLORS}.0, 0.5), 0.0).rgb;
}
`;

export type TrackUniforms = {
  /** Start of the scale, 1 / its length, 1 if logarithmic. Times are counted from the start, which then is 0. */
  ramp: number[];
  missingColor: number[];
  /** Alpha 1: the colour of all flights. 0.5: this colour with the opacity of each flight. 0: not used. */
  fixedColor: number[];
  /** Alpha 0: the colour of the flight. */
  markerColor: number[];
  outlineColor: number[];
  /** Seconds since the epoch of the chunk. */
  timeWindow: number[];
  altitudes: number[];
  /** Where a scale of times starts, in seconds since the epoch of the chunk. */
  timeOrigin: number;
  /** In pixels of the screen, like `markerSize`. */
  width: number;
  opacity: number;
  altitudeScale: number;
  altitudeLimited: number;
  rampBy: number;
  markerSize: number;
  markerOpacity: number;
  /** 1: round ends and joints. */
  rounded: number;
};

export const trackModule = {
  name: 'track',
  vs: uniformBlock + colorFunctions,
  fs: uniformBlock,
  uniformTypes: {
    ramp: 'vec4<f32>',
    missingColor: 'vec4<f32>',
    fixedColor: 'vec4<f32>',
    markerColor: 'vec4<f32>',
    outlineColor: 'vec4<f32>',
    timeWindow: 'vec2<f32>',
    altitudes: 'vec2<f32>',
    timeOrigin: 'f32',
    width: 'f32',
    opacity: 'f32',
    altitudeScale: 'f32',
    altitudeLimited: 'f32',
    rampBy: 'f32',
    markerSize: 'f32',
    markerOpacity: 'f32',
    rounded: 'f32',
  },
} as const;

/** One instance per point: the line from it to the next point, as a rectangle of four corners. */
export const lineVertexShader = /* glsl */ `#version 300 es
#define SHADER_NAME track-layer-line-vertex
precision highp float;
precision highp int;

// The values of this point, then those of the next one.
in vec4 positions;
in vec2 altitudes;
in vec2 times;
in vec4 rates;
in uint meta;

out vec4 vColor;
/** Distance from the line and along it from its start, then its length, in pixels. */
out vec3 vPlace;

float rampValue(float altitude, float time, vec2 speeds) {
  if (track.rampBy == ${RAMP_BY.time}.0) return time - track.timeOrigin;
  if (track.rampBy == ${RAMP_BY.altitude}.0) return track_isKnown(altitude) ? altitude : NO_VALUE;
  if (track.rampBy == ${RAMP_BY.speed}.0) return speeds.x == ${MISSING_RATE}.0 ? NO_VALUE : speeds.x * 0.1;
  return speeds.y == ${MISSING_RATE}.0 ? NO_VALUE : speeds.y * 0.01;
}

/** The part of the line on which a value going from \`a\` to \`b\` is inside the limits. */
void clipTo(float a, float b, vec2 limits, inout float from, inout float to) {
  float change = b - a;
  if (change == 0.0) {
    if (a < limits.x || a > limits.y) to = -1.0;
    return;
  }
  vec2 crossing = (limits - a) / change;
  from = max(from, min(crossing.x, crossing.y));
  to = min(to, max(crossing.x, crossing.y));
}

void main(void) {
  gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // outside the view: nothing is drawn
  vColor = vec4(0.0);
  vPlace = vec3(0.0);

  bool first = (meta & ${FIRST}u) != 0u;
  bool single = (meta & ${FIRST | LAST}u) == ${FIRST | LAST}u;
  if ((meta & ${LAST}u) != 0u && !single) return;

  uint flight = meta >> 2u;
  FlightLook look = track_flightLook(flight);
  if (look.lineOpacity == 0.0) return;

  vec2 start = positions.xy;
  vec2 end = single ? start : positions.zw;
  float altitude0 = altitudes.x;
  float altitude1 = single ? altitude0 : altitudes.y;
  float time0 = times.x;
  float time1 = single ? time0 : times.y;

  float from = 0.0;
  float to = 1.0;
  clipTo(time0, time1, track.timeWindow, from, to);
  bool known0 = track_isKnown(altitude0);
  bool known1 = track_isKnown(altitude1);
  if (track.altitudeLimited > 0.0) {
    if (!known0 || !known1) return;
    clipTo(altitude0, altitude1, track.altitudes, from, to);
  }
  if (from >= to) return;

  // The short way round the earth, not across the whole map.
  float east = end.x - start.x;
  if (abs(east) > 180.0) end.x -= sign(east) * 360.0;

  // Next to a point without altitude the line keeps the altitude it has instead of falling to the ground.
  vec3 a = vec3(start, known0 ? altitude0 : known1 ? altitude1 : 0.0);
  vec3 b = vec3(end, known1 ? altitude1 : known0 ? altitude0 : 0.0);
  vec3 way = b - a;
  if (to < 1.0) b = a + way * to;
  if (from > 0.0) a += way * from;

  geometry.worldPosition = a;
  geometry.worldPositionAlt = b;
  vec4 clipA = project_position_to_clipspace(vec3(a.xy, a.z * track.altitudeScale), vec3(0.0), vec3(0.0));
  vec4 clipB = project_position_to_clipspace(vec3(b.xy, b.z * track.altitudeScale), vec3(0.0), vec3(0.0));

  // Behind the camera, positions on the screen are upside down.
  float nearest = 0.01 * project.focalDistance;
  if (clipA.w < nearest && clipB.w < nearest) return;
  if (clipA.w < nearest) clipA = mix(clipA, clipB, (nearest - clipA.w) / (clipB.w - clipA.w));
  if (clipB.w < nearest) clipB = mix(clipB, clipA, (nearest - clipB.w) / (clipA.w - clipB.w));

  // From here on in pixels of the screen.
  vec2 halfScreen = project.viewportSize * 0.5;
  vec2 along = (clipB.xy / clipB.w - clipA.xy / clipA.w) * halfScreen;
  float reach = length(along);
  along = reach > 1.0e-4 ? along / reach : vec2(1.0, 0.0);

  bool atEnd = gl_VertexID > 1;
  float side = (gl_VertexID & 1) == 0 ? -1.0 : 1.0;
  float halfWidth = track.width * 0.5 + 0.5; // half a pixel more for the smooth edge
  vec2 offset = vec2(-along.y, along.x) * side * halfWidth;
  float beyond = 0.0;
  if (track.rounded > 0.0) {
    beyond = halfWidth;
  } else if (single) {
    beyond = 0.5 * max(track.width, 1.5);
  } else if (!atEnd && (first || from > 0.0)) {
    // Where a line starts it covers at least one pixel, so that no flight disappears. It grows backwards, because on
    // the other side the next line would cover the same pixels again.
    beyond = max(max(track.width, 1.5) - reach, 0.0);
  }
  offset += along * (atEnd ? beyond : -beyond);
  vPlace = vec3(side * halfWidth, atEnd ? reach + beyond : -beyond, reach);
  vec4 clip = atEnd ? clipB : clipA;
  DECKGL_FILTER_GL_POSITION(clip, geometry);
  gl_Position = clip + vec4(offset / halfScreen * clip.w, 0.0, 0.0);

  if (!look.ownColor) {
    float value0 = rampValue(altitude0, time0, rates.xy);
    float value1 = single ? value0 : rampValue(altitude1, time1, rates.zw);
    bool known = value0 != NO_VALUE && value1 != NO_VALUE;
    look.color = track_rampColor(known ? mix(value0, value1, atEnd ? to : from) : NO_VALUE);
  }
  vColor = vec4(look.color, look.lineOpacity);
  if (picking.isActive > 0.5 || picking.isHighlightActive > 0.5) {
    geometry.pickingColor = picking_getPickingColorFromIndex(flight);
  }
  DECKGL_FILTER_COLOR(vColor, geometry);
}`;

export const lineFragmentShader = /* glsl */ `#version 300 es
#define SHADER_NAME track-layer-line-fragment
precision highp float;

in vec4 vColor;
in vec3 vPlace;
out vec4 fragColor;

void main(void) {
  float distanceToLine = abs(vPlace.x);
  if (track.rounded > 0.0) distanceToLine = length(vec2(vPlace.x, max(max(-vPlace.y, vPlace.y - vPlace.z), 0.0)));
  // The part of the pixel that the line covers.
  float covered = clamp(track.width * 0.5 + 0.5 - distanceToLine, 0.0, min(1.0, track.width));
  fragColor = vec4(vColor.rgb, vColor.a * covered);
  DECKGL_FILTER_COLOR(fragColor, geometry);
}`;

/** One instance per aircraft: a square around it that holds the arrow. */
export const markerVertexShader = /* glsl */ `#version 300 es
#define SHADER_NAME track-layer-marker-vertex
precision highp float;
precision highp int;

in vec2 position;
in float altitude;
in float heading;
in float value;
in uint flight;

out vec4 vColor;
out vec2 vPlace;

void main(void) {
  FlightLook look = track_flightLook(flight);
  vec3 color = look.ownColor ? look.color : track_rampColor(value);
  if (track.markerColor.a > 0.0) color = track.markerColor.rgb;
  vColor = vec4(color, look.markerOpacity);

  // The map keeps angles, so the heading is right in it at every place. The step ahead is ten pixels long.
  vec3 ahead = vec3(sin(heading), cos(heading), 0.0) * project_pixel_size(10.0);
  vec3 place = vec3(position, altitude * track.altitudeScale);
  geometry.worldPosition = place;
  geometry.pickingColor = picking_getPickingColorFromIndex(flight);
  vec4 clip = project_position_to_clipspace(place, vec3(0.0), vec3(0.0));
  vec4 clipAhead = project_position_to_clipspace(place, vec3(0.0), ahead);
  vec2 halfScreen = project.viewportSize * 0.5;
  vec2 up = (clipAhead.xy / clipAhead.w - clip.xy / clip.w) * halfScreen;
  up = length(up) > 1.0e-3 ? normalize(up) : vec2(0.0, 1.0);

  // One pixel more on each side for the smooth edge.
  vec2 corner = vec2(gl_VertexID > 1 ? 1.0 : -1.0, (gl_VertexID & 1) == 0 ? -1.0 : 1.0);
  vPlace = corner * (track.markerSize * 0.5 + 1.0);
  DECKGL_FILTER_GL_POSITION(clip, geometry);
  gl_Position = clip + vec4((vPlace.x * vec2(up.y, -up.x) + vPlace.y * up) / halfScreen * clip.w, 0.0, 0.0);
  DECKGL_FILTER_COLOR(vColor, geometry);
}`;

export const markerFragmentShader = /* glsl */ `#version 300 es
#define SHADER_NAME track-layer-marker-fragment
precision highp float;

in vec4 vColor;
in vec2 vPlace;
out vec4 fragColor;

float distanceToEdge(vec2 place, vec2 from, vec2 to) {
  vec2 edge = to - from;
  vec2 offset = place - from;
  return length(offset - edge * clamp(dot(offset, edge) / dot(edge, edge), 0.0, 1.0));
}

void main(void) {
  // Half of an arrow with a notch at the back; the other half mirrors it. In units of half its size.
  float radius = track.markerSize * 0.5;
  vec2 place = vec2(abs(vPlace.x), vPlace.y);
  vec2 tip = vec2(0.0, 1.0) * radius;
  vec2 wing = vec2(0.72, -0.9) * radius;
  vec2 notch = vec2(0.0, -0.5) * radius;
  float outside = min(distanceToEdge(place, tip, wing), distanceToEdge(place, wing, notch));
  vec2 side = wing - tip;
  vec2 back = wing - notch;
  bool inside = side.x * (place.y - tip.y) - side.y * (place.x - tip.x) < 0.0
    && back.x * (place.y - notch.y) - back.y * (place.x - notch.x) > 0.0;
  if (inside) outside = -outside;

  float outline = max(1.0, radius * 0.14);
  float body = clamp(0.5 - outside - outline, 0.0, 1.0);
  fragColor = vec4(mix(track.outlineColor.rgb, vColor.rgb, body), vColor.a * clamp(0.5 - outside, 0.0, 1.0));
  if (fragColor.a == 0.0) discard;
  DECKGL_FILTER_COLOR(fragColor, geometry);
}`;
