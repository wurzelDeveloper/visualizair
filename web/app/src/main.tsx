import { createRoot } from 'react-dom/client';
import { App } from './App';
import { serverServices } from './server';

createRoot(document.getElementById('root')!).render(<App connect={serverServices} />);
