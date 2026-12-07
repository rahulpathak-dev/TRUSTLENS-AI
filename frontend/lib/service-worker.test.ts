import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { describe, expect, it } from 'vitest';

const serviceWorkerSource = readFileSync(new URL('../public/sw.js', import.meta.url), 'utf8');

function registerFetchHandler() {
  const handlers: Record<string, (event: unknown) => void> = {};
  const workerScope = {
    location: { origin: 'https://trustlens.example' },
    addEventListener: (type: string, handler: (event: unknown) => void) => {
      handlers[type] = handler;
    },
  };
  runInNewContext(serviceWorkerSource, { self: workerScope, URL });
  return handlers.fetch;
}

describe('PWA service worker privacy boundary', () => {
  it('does not intercept authenticated API reads or upload requests', () => {
    const handleFetch = registerFetchHandler();
    const apiRead = { request: { method: 'GET', url: 'https://trustlens.example/api/v1/history', mode: 'cors' } };
    const upload = { request: { method: 'POST', url: 'https://trustlens.example/api/v1/images/upload', mode: 'cors' } };
    let intercepted = false;
    handleFetch({ ...apiRead, respondWith: () => { intercepted = true; } });
    handleFetch({ ...upload, respondWith: () => { intercepted = true; } });
    expect(intercepted).toBe(false);
  });

  it('does not intercept requests to the separately hosted API', () => {
    const handleFetch = registerFetchHandler();
    let intercepted = false;
    handleFetch({
      request: { method: 'GET', url: 'https://api.trustlens.example/api/v1/history', mode: 'cors' },
      respondWith: () => { intercepted = true; },
    });
    expect(intercepted).toBe(false);
  });
});
