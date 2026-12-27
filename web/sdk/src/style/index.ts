/**
 * The style in the browser. Python has read, checked and merged the style file; here it meets the flight table.
 * Pure functions without DOM. The same rules in Python: packages/visualizair/src/visualizair/style/flights.py.
 */
export { categoryColors, packedColor } from './color.ts';
export { cssVariables } from './css.ts';
export { flightColors } from './flights.ts';
export { legend, type LegendEntry, type LegendModel, type LegendTick } from './legend.ts';
export { trackRamp, type TrackRamp } from './ramp.ts';
export { relevantProblems } from './problems.ts';
export { autoOpacity, trackLook } from './look.ts';
