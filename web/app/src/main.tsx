import { createRoot } from 'react-dom/client';
import { App } from './App';
import { serverServices } from './server';
import { Welcome } from './status/Welcome';

// Without these, for example in Safari 16, the page would appear and then fail at the first key or menu.
const isCurrent = 'popover' in HTMLElement.prototype && 'any' in AbortSignal;

createRoot(document.getElementById('root')!).render(
  isCurrent ? (
    <App connect={serverServices} />
  ) : (
    <Welcome title="This browser is too old for the map">
      <p>It needs Chrome or Edge 116, Firefox 125, Safari 17.4, or a newer version of them.</p>
    </Welcome>
  ),
);
