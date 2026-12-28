import type { Box } from '../state.ts';
import type { Camera } from '../types.ts';

/** Half the size of the region in pixels, and how far the camera may go from its middle: the rest is for wide screens. */
const HALF = 2300;
const LEAVE = 900;

/**
 * The part of the world for which names and symbols are chosen. It is larger than the screen, so that they stay as they
 * are while the map is moved a little.
 */
export class Region {
  readonly box: Box;
  /** The zoom level that names have room for. Closer views up to the next step use the same names. */
  readonly zoom: number;
  private readonly longitude: number;
  private readonly latitude: number;
  private readonly degreesPerPixel: number;

  constructor({ longitude, latitude, zoom }: Camera) {
    this.zoom = Region.step(zoom);
    this.longitude = longitude;
    this.latitude = latitude;
    this.degreesPerPixel = 360 / (512 * 2 ** this.zoom);
    const across = HALF * this.degreesPerPixel;
    const along = across * Math.cos((latitude * Math.PI) / 180);
    this.box = [longitude - across, latitude - along, longitude + across, latitude + along];
  }

  static step(zoom: number): number {
    return Math.floor(2 * zoom) / 2;
  }

  /** False if another region is needed for this camera. */
  fits({ longitude, latitude, zoom }: Camera): boolean {
    if (Region.step(zoom) !== this.zoom) return false;
    const across = Math.abs(turned(longitude - this.longitude));
    const along = Math.abs(latitude - this.latitude) / Math.cos((this.latitude * Math.PI) / 180);
    return Math.max(across, along) < LEAVE * this.degreesPerPixel;
  }

  /** The box goes on beyond 180 degrees, places do not. */
  contains(longitude: number, latitude: number): boolean {
    const [west, south, , north] = this.box;
    const across = HALF * this.degreesPerPixel;
    if (across >= 180) return latitude >= south && latitude <= north;
    return latitude >= south && latitude <= north && Math.abs(turned(longitude - west - across)) <= across;
  }
}

/** The short way round the earth. */
const turned = (degrees: number): number => ((((degrees + 180) % 360) + 360) % 360) - 180;
