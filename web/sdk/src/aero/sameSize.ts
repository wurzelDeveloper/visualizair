import { type Layer, LayerExtension } from '@deck.gl/core';

/**
 * Names and symbols of the same size in the whole picture. Without it, those near the camera would be large in 3D, and
 * those far away too small to read.
 */
export class SameSize extends LayerExtension {
  static override extensionName = 'SameSize';

  override getShaders(this: Layer, _extension: this) {
    return {
      inject: {
        'vs:#decl': 'float sameSize_distance = 1.0;',
        'vs:DECKGL_FILTER_GL_POSITION': 'sameSize_distance = position.w / project.focalDistance;',
        'vs:DECKGL_FILTER_SIZE': 'size *= sameSize_distance;',
      },
    };
  }
}

export const SAME_SIZE = [new SameSize()];
