import { Api, createViewer, readSession, sessionOf } from '@visualizair/sdk';
import type { Services } from './services';

/** The page as it is used: everything comes from the server that delivered it. */
export async function serverServices(map: HTMLElement): Promise<Services> {
  const api = new Api();
  const [viewer, { imports }] = await Promise.all([createViewer(map, api), api.config()]);
  return {
    viewer,
    datasets: () => api.datasets(),
    imports: {
      settings: imports,
      files: (path) => api.files(path),
      inspect: (request, signal) => api.inspectImport(request, signal),
      start: (request) => api.startImport(request),
      cancel: (job) => api.cancelJob(job),
    },
    sources: {
      list: (signal) => api.sources(signal),
      estimate: (source, request, signal) => api.estimateDownload(source, request, signal),
      start: (source, request) => api.startDownload(source, request),
      jobs: () => api.jobs(),
      cancel: (job) => api.cancelJob(job),
      saveKeys: (keys) => api.saveKeys(keys),
    },
    exports: {
      preview: (dataset, request, signal) => api.previewExport(dataset, request, signal),
      start: (dataset, request) => api.startExport(dataset, request),
      job: (id) => api.job(id),
      cancel: (job) => api.cancelJob(job),
      size: (id) => api.exportSize(id),
      address: (id) => api.exportAddress(id),
    },
    aero: {
      inspect: (request, signal) => api.aeroInspect(request, signal),
      start: (request) => api.aeroImport(request),
      cancel: (job) => api.cancelJob(job),
    },
    downloads: {
      table: (result, table, format) => api.tableAddress(result, table, format),
      chart: (result, index) => api.chartAddress(result, index),
    },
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
    last: {
      opened: (signal) => api.last(signal),
      state: (dataset, signal) => api.lastState(dataset, signal),
      save: (last, keepalive) => api.saveLast(last, keepalive),
    },
  };
}
