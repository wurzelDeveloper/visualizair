import { Api, createViewer, readSession, sessionOf } from '@visualizair/sdk';
import type { Services } from './services';

/** The page as it is used: everything comes from the server that delivered it. */
export async function serverServices(map: HTMLElement): Promise<Services> {
  const api = new Api();
  const viewer = await createViewer(map, api);
  return {
    viewer,
    datasets: () => api.datasets(),
    views: {
      list: (dataset) => api.sessions(dataset),
      load: async (dataset, name) => readSession(await api.session(dataset, name)),
      save: (dataset, name) => api.saveSession(dataset, name, sessionOf(viewer.store.get())),
      async remove(dataset, name) {
        const content = await api.session(dataset, name).catch(() => null);
        await api.deleteSession(dataset, name);
        return typeof content === 'object' && content !== null
          ? () => api.saveSession(dataset, name, content)
          : null;
      },
    },
  };
}
