import { useEffect, useState } from 'react';
import { cssVariables, type StyleAnswer } from '@visualizair/sdk';
import { useServices } from '../hooks';

export interface Look {
  count: number;
  answer: StyleAnswer | null;
}

/** Puts the colours of the style file on the page. `count` grows with every change. */
export function useLook(): Look {
  const { viewer } = useServices();
  const [look, setLook] = useState({ count: 0, answer: viewer.style });
  useEffect(() => {
    const apply = () => {
      const { style, mode } = viewer;
      const root = document.documentElement;
      root.dataset.mode = mode;
      if (style)
        for (const [name, value] of Object.entries(cssVariables(style[mode])))
          root.style.setProperty(name, value);
      setLook(({ count }) => ({ count: count + 1, answer: style }));
    };
    apply();
    // The viewer also tells of a change between dark and light, by the user or by the system.
    return viewer.on('style', apply);
  }, [viewer]);
  return look;
}
