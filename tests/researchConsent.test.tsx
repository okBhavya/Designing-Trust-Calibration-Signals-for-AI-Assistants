import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  hasResearchConsent,
  postResearchConsent,
  readResearchConsent,
  RESEARCH_CONSENT_KEY,
  RESEARCH_CONSENT_VERSION,
  saveResearchConsent,
} from '../src/core/researchConsent';
import { ResearchParticipation } from '../entrypoints/options/ResearchParticipation';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

/** An in-memory browser.storage.local; sharing `items` between instances simulates a restart. */
function memoryStorage(items: Record<string, unknown> = {}) {
  return {
    items,
    get: vi.fn(async (keys: string | string[]) =>
      Object.fromEntries((Array.isArray(keys) ? keys : [keys]).filter((key) => key in items).map((key) => [key, items[key]])),
    ),
    set: vi.fn(async (values: Record<string, unknown>) => void Object.assign(items, values)),
    clear: vi.fn(async () => {
      for (const key of Object.keys(items)) delete items[key];
    }),
  };
}

const apiConfig = {
  mode: 'api',
  apiBaseUrl: 'http://127.0.0.1:8000',
  participantId: '00000000-0000-0000-0000-000000000001',
  sessionToken: 'token',
};

const ok = (body: object) => new Response(JSON.stringify(body), { status: 200 });

describe('research consent storage', () => {
  it('is off on a fresh install, and for anything malformed or for older consent text', async () => {
    expect(await hasResearchConsent(memoryStorage())).toBe(false);
    expect(await hasResearchConsent(memoryStorage({ [RESEARCH_CONSENT_KEY]: true }))).toBe(false);
    expect(await hasResearchConsent(memoryStorage({ [RESEARCH_CONSENT_KEY]: { granted: 'yes' } }))).toBe(false);
    const older = { granted: true, version: '2020-01-01', updatedAt: '2020-01-01T00:00:00Z' };
    expect(await hasResearchConsent(memoryStorage({ [RESEARCH_CONSENT_KEY]: older }))).toBe(false);
    const broken = { get: () => Promise.reject(new Error('storage unavailable')), set: async () => undefined };
    expect(await hasResearchConsent(broken)).toBe(false);
  });

  it('persists across restarts and can be withdrawn', async () => {
    const items = {};
    await saveResearchConsent(memoryStorage(items), true, () => new Date('2026-12-10T10:00:00Z'));
    const afterRestart = memoryStorage(items);
    expect(await hasResearchConsent(afterRestart)).toBe(true);
    expect(await readResearchConsent(afterRestart)).toEqual({
      granted: true,
      version: RESEARCH_CONSENT_VERSION,
      updatedAt: '2026-12-10T10:00:00.000Z',
    });
    await saveResearchConsent(afterRestart, false);
    expect(await hasResearchConsent(memoryStorage(items))).toBe(false);
  });

  it('records the choice on the server and throws when it cannot', async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(ok({ status: 'withdrawn', deleted_records: 4 }));
    const result = await postResearchConsent(apiConfig as never, false, { deleteCollected: true }, fetchImpl);
    expect(result).toEqual({ status: 'withdrawn', deletedRecords: 4 });
    expect(fetchImpl.mock.calls[0][0]).toBe('http://127.0.0.1:8000/v1/research-consent');
    expect(JSON.parse(fetchImpl.mock.calls[0][1]!.body as string)).toEqual({
      participant_id: apiConfig.participantId,
      consent_version: RESEARCH_CONSENT_VERSION,
      status: 'withdrawn',
      delete_collected: true,
    });
    const down = vi.fn<typeof fetch>().mockResolvedValue(new Response('', { status: 503 }));
    await expect(postResearchConsent(apiConfig as never, true, {}, down)).rejects.toThrow('503');
  });
});

describe('Settings > Research Participation', () => {
  let root: Root | undefined;
  let container: HTMLElement | undefined;

  afterEach(() => {
    act(() => root?.unmount());
    container?.remove();
    root = container = undefined;
  });

  async function render(storage: ReturnType<typeof memoryStorage>, fetchImpl: typeof fetch = vi.fn()) {
    act(() => root?.unmount());
    container?.remove();
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    await act(async () => root!.render(<ResearchParticipation storage={storage} fetchImpl={fetchImpl} />));
    return container;
  }
  const checkbox = (view: HTMLElement) => view.querySelector<HTMLInputElement>('input[type=checkbox]')!;
  const saveButton = (view: HTMLElement) =>
    Array.from(view.querySelectorAll('button')).find((button) => button.textContent === 'Save research preference')!;
  const click = (element: HTMLElement) => act(async () => element.click());

  it('explains the research and starts unticked', async () => {
    const view = await render(memoryStorage({ ...apiConfig }));
    expect(view.querySelector('h2')!.textContent).toBe('Help us improve AI trust calibration.');
    const headings = Array.from(view.querySelectorAll('h3'), (heading) => heading.textContent);
    expect(headings).toEqual([
      'What may be collected',
      'How it is used, and why',
      'How it is handled and protected',
      'Participation is optional',
      'Withdrawing',
    ]);
    expect(checkbox(view).checked).toBe(false);
    expect(view.querySelector('label')!.textContent).toBe(
      'I agree to participate in research related to AI assistant responses and trust calibration.',
    );
    expect(view.textContent).toContain('Not taking part.');
  });

  it('opting in records consent on the server, then keeps it across restarts', async () => {
    const items: Record<string, unknown> = { ...apiConfig };
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(ok({ status: 'granted' }));
    const view = await render(memoryStorage(items), fetchImpl);
    await click(checkbox(view));
    await click(saveButton(view));
    expect(JSON.parse(fetchImpl.mock.calls[0][1]!.body as string).status).toBe('granted');
    expect(await hasResearchConsent(memoryStorage(items))).toBe(true);
    expect(view.querySelector('[role=status].research-message')!.textContent).toContain('Thank you');

    const reopened = await render(memoryStorage(items));
    expect(checkbox(reopened).checked).toBe(true);
    expect(reopened.textContent).toContain('Taking part since');
  });

  it('stays off when the server cannot record the consent', async () => {
    const items: Record<string, unknown> = { ...apiConfig };
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(new TypeError('offline'));
    const view = await render(memoryStorage(items), fetchImpl);
    await click(checkbox(view));
    await click(saveButton(view));
    expect(await hasResearchConsent(memoryStorage(items))).toBe(false);
    expect(view.querySelector('[role=alert]')!.textContent).toContain('still off');
  });

  it('cannot opt in without API credentials: nothing would ever be sent', async () => {
    const view = await render(memoryStorage({ mode: 'mock' }));
    await click(checkbox(view));
    expect(saveButton(view).disabled).toBe(true);
    expect(view.textContent).toContain('In Local mock mode nothing is ever sent.');
  });

  it('withdrawing stops collection on this device even if the server is unreachable', async () => {
    const items: Record<string, unknown> = { ...apiConfig };
    await saveResearchConsent(memoryStorage(items), true);
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(new TypeError('offline'));
    const view = await render(memoryStorage(items), fetchImpl);
    expect(checkbox(view).checked).toBe(true);
    await click(checkbox(view));
    const deleteBox = view.querySelectorAll<HTMLInputElement>('input[type=checkbox]')[1];
    await click(deleteBox);
    await click(saveButton(view));
    expect(await hasResearchConsent(memoryStorage(items))).toBe(false);
    expect(JSON.parse(fetchImpl.mock.calls[0][1]!.body as string)).toMatchObject({
      status: 'withdrawn',
      delete_collected: true,
    });
    expect(view.textContent).toContain('Withdrawn on this device');
  });
});

describe('background worker: research data only with consent; checking either way', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  async function startBackground(items: Record<string, unknown>) {
    let listener!: (message: unknown) => Promise<unknown>;
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(async (url) =>
      String(url).endsWith('/v1/signal')
        ? ok({ status: 'signal', confidence: 'high', assessmentState: 'high', score: 1, modelVersion: 'selfconsistency-v3:x' })
        : ok({ id: 'e', accepted: true }),
    );
    vi.stubGlobal('fetch', fetchImpl);
    vi.stubGlobal('defineBackground', (main: () => void) => main());
    vi.stubGlobal('browser', {
      runtime: { onMessage: { addListener: (fn: typeof listener) => (listener = fn) } },
      storage: { local: memoryStorage(items), session: memoryStorage() },
    });
    await import('../entrypoints/background');
    return { send: (message: unknown) => listener(message), fetchImpl };
  }

  const capture = {
    type: 'capture-answer',
    platform: 'claude',
    prompt: 'Q',
    answer: 'A',
    answerHash: 'c'.repeat(64),
  };
  const overlayEvent = {
    type: 'overlay-event',
    eventType: 'signal_shown',
    platform: 'claude',
    answerHash: 'c'.repeat(64),
    modelVersion: 'selfconsistency-v3:x',
  };
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
  const urls = (fetchImpl: ReturnType<typeof vi.fn>) => fetchImpl.mock.calls.map((call) => String(call[0]));

  it('declined: the answer is still checked, with research=false, and no event is sent', async () => {
    const { send, fetchImpl } = await startBackground({ ...apiConfig });
    const result = (await send(capture)) as { signal: { status: string } };
    expect(result.signal.status).toBe('signal');
    expect(JSON.parse(fetchImpl.mock.calls[0][1]!.body as string).research).toBe(false);
    await send(overlayEvent);
    await flush();
    expect(urls(fetchImpl)).toEqual(['http://127.0.0.1:8000/v1/signal']);
  });

  it('opted in: research=true and events are sent; withdrawn: both stop', async () => {
    const items: Record<string, unknown> = { ...apiConfig };
    await saveResearchConsent(memoryStorage(items), true);
    const { send, fetchImpl } = await startBackground(items);
    await send(capture);
    await send(overlayEvent);
    await flush();
    expect(urls(fetchImpl)).toEqual(['http://127.0.0.1:8000/v1/signal', 'http://127.0.0.1:8000/v1/events']);
    expect(JSON.parse(fetchImpl.mock.calls[0][1]!.body as string).research).toBe(true);

    await saveResearchConsent(memoryStorage(items), false);
    await send({ ...capture, answerHash: 'd'.repeat(64) });
    await send(overlayEvent);
    await flush();
    expect(urls(fetchImpl)).toHaveLength(3);
    expect(JSON.parse(fetchImpl.mock.calls[2][1]!.body as string).research).toBe(false);
  });
});
