import { afterEach, describe, expect, it, vi } from 'vitest';
import { Api, ApiError } from '../src/api.ts';

const asked: { method: string; path: string; body: unknown }[] = [];
let answer: () => Response;

vi.stubGlobal('fetch', (path: string, init?: RequestInit) => {
  const body: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
  asked.push({ method: init?.method ?? 'GET', path, body });
  return Promise.resolve(answer());
});
afterEach(() => void (asked.length = 0));

const SET = 'openaip/DE/2026-12-28';

describe('Api', () => {
  it('asks for attributes and aeronautical data at the addresses of the server', async () => {
    answer = () => Response.json({});
    const api = new Api('http://server/');
    await api.startAttributes('airports.runways', 'my day');
    await api.aero();
    await api.aeroFetch('openaip', ['DE', 'AT']);
    await api.aeroRemove(SET);
    await api.aeroIssues('added/my file/2026-12-28');
    await api.aeroTable(SET, 'airspaces', 'a b');
    await api.aeroPlaces('runways');
    expect(asked.map(({ method, path }) => `${method} ${path}`)).toEqual([
      'POST http://server/api/attributes/airports/runways',
      'GET http://server/api/aero',
      'POST http://server/api/aero/fetch',
      `DELETE http://server/api/aero/sets/${SET}`,
      'GET http://server/api/aero/sets/added/my%20file/2026-12-28/issues',
      `GET http://server/api/aero/sets/${SET}/airspaces.arrow?v=a%20b`,
      'GET http://server/api/aero/runways.arrow',
    ]);
    expect(asked[0]!.body).toEqual({ dataset: 'my day' });
    expect(asked[2]!.body).toEqual({ source: 'openaip', countries: ['DE', 'AT'] });
  });

  it('searches in an airspace and at recurring times', async () => {
    answer = () => Response.json({ flights: [3, 5] });
    const recurring = { days: [0], from: null, to: null, zone: 'UTC' };
    const area = { airspace: { set: SET, uid: 'x' }, recurring };
    expect(await new Api().search('day', area)).toEqual([3, 5]);
    expect(asked[0]).toEqual({ method: 'POST', path: '/api/datasets/day/flights/search', body: area });
  });

  it('keeps what was open last, and asks for it', async () => {
    answer = () => Response.json(null);
    const api = new Api();
    await api.last();
    expect(await api.lastState('my day')).toBeNull();
    await api.lastState(null);
    answer = () => new Response(null, { status: 204 });
    const last = { dataset: null, general: { theme: 'dark' }, state: {} };
    await api.saveLast(last);
    expect(asked.map(({ method, path }) => `${method} ${path}`)).toEqual([
      ...['GET /api/last', 'GET /api/last/state?dataset=my%20day', 'GET /api/last/state', 'PUT /api/last'],
    ]);
    expect(asked[3]!.body).toEqual(last);
  });

  it('passes on the sentence of the server', async () => {
    answer = () => Response.json({ detail: 'This airspace is gone' }, { status: 404 });
    const error = await new Api().aeroIssues(SET).catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ message: 'This airspace is gone', status: 404 });
  });
});
