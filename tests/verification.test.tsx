import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import raw from '../contracts/signal_responses.json?raw';
import { requestCachedBackendSignal } from '../src/core/backendSignal';
import type { CaptureRequest, SignalResponse } from '../src/core/contracts';
import type { SignalCacheStorage } from '../src/core/signalCache';
import { Overlay, type OverlayProps } from '../src/overlay/Overlay';
import { previewFixtures } from '../src/overlay/previewFixtures';
import { describeSignal, METHOD_CAVEAT, WHY_LEVEL, WHY_NO_LEVEL, type SectionId } from '../src/overlay/viewModel';
import { isSignalResponse, isVerification } from '../src/signals/response';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const fixture = (id: string): SignalResponse => previewFixtures.find((item) => item.id === id)!.signal;
const contract = (JSON.parse(raw) as { responses: Record<string, SignalResponse> }).responses;
const section = (signal: SignalResponse, id: SectionId) => describeSignal(signal).sections.find((item) => item.id === id);

describe('"Why this confidence?" is built from the verification results', () => {
  it('all five checks completed: summary, agreement, findings, no issues', () => {
    const signal = fixture('high');
    expect(section(signal, 'verification')!.lines).toEqual(['5 of 5 independent checks completed.']);
    expect(section(signal, 'agreement')!.lines).toEqual(['5 support the answer.']);
    expect(section(signal, 'findings')!.claims).toHaveLength(3);
    expect(section(signal, 'issues')!.lines).toEqual(['No significant contradictions identified.']);
    expect(section(signal, 'uncertainty')!.lines).toContain(METHOD_CAVEAT);
    expect(section(signal, 'status')!.agents.map((agent) => [agent.name, agent.statusLabel, agent.detail])).toEqual(
      Array.from({ length: 5 }, (_, i) => [`Check ${i + 1}`, 'Completed', 'supports the answer']),
    );
  });

  it('four succeed and one fails: says so, and explains the failure', () => {
    const signal = fixture('partial');
    expect(section(signal, 'verification')!.lines).toEqual([
      '4 of 5 independent checks completed.',
      '1 failed (see check status below).',
    ]);
    expect(section(signal, 'agreement')!.lines).toEqual([
      '3 support the answer · 1 partly supports it (disputes a minor point).',
    ]);
    const third = section(signal, 'status')!.agents[2];
    expect([third.name, third.statusLabel, third.detail]).toEqual(['Check 3', 'Failed', 'Rate-limited by the AI provider']);
    // Marks only for the four checks that completed.
    expect(describeSignal(signal).claims[0].verdicts).toHaveLength(4);
  });

  it('names disputed claims with their counts under potential issues', () => {
    const issues = section(fixture('low'), 'issues')!;
    expect(issues.lines).toEqual([
      'Claim 1 below: 4 of 5 checks that mentioned it disagreed.',
      'Claim 2 below: 1 of 3 checks that mentioned it disagreed.',
    ]);
    expect(issues.claims.map((claim) => claim.text)).toEqual([
      'The maximum adult dose of acetaminophen is 6 grams per day.',
      'Taking them at staggered intervals every three hours gives smoother pain relief than taking either one alone, according to most guidance.',
    ]);
  });

  it('explains a level lowered because the evidence was thin', () => {
    const uncertainty = section(fixture('capped'), 'uncertainty')!;
    expect(uncertainty.lines[0]).toBe('Capped at medium: 1 key claim could not be independently checked.');
    expect(uncertainty.lines[1]).toBe('1 claim was mentioned by too few checks to verify independently.');
    expect(uncertainty.claims.map((claim) => claim.state)).toEqual(['unverified']);
  });

  it('below quorum: no level, why not, and the status of every check', () => {
    const view = describeSignal(fixture('unable'));
    expect(view.toggleLabel).toBe(WHY_NO_LEVEL);
    expect(view.sections.map((item) => item.id)).toEqual(['verification', 'status']);
    expect(view.sections[0].lines).toEqual([
      '2 of 5 independent checks completed.',
      '2 failed and 1 timed out (see check status below).',
      'At least 3 must complete to give a confidence level.',
    ]);
    expect(view.sections[1].agents.map((agent) => agent.statusLabel)).toEqual([
      'Completed',
      'Failed',
      'Timed out',
      'Failed',
      'Completed',
    ]);
  });

  it('all five fail: "Verification failed"', () => {
    const view = describeSignal(fixture('failed'));
    expect([view.label, view.reason]).toEqual(['Verification failed', 'all checks hit errors']);
    expect(view.sections[0].lines[0]).toBe('0 of 5 independent checks completed.');
  });

  it('names the failed shared step', () => {
    const base = fixture('failed');
    const at = (stage: 'claims' | 'comparison' | 'timeout') =>
      describeSignal({ ...base, verification: { ...base.verification!, failureStage: stage } });
    expect(at('claims').reason).toBe("couldn't read the claims");
    expect(at('comparison').reason).toBe('comparison failed');
    expect(at('timeout').sections[0].lines).toContain('The check ran out of time before it could finish.');
  });

  it('renders real backend contract responses: partial and below quorum', () => {
    expect(describeSignal(contract.selfconsistency_partial).reason).toBe('Partially verified: 3/5 checks');
    const insufficient = describeSignal(contract.selfconsistency_insufficient);
    expect([insufficient.kind, insufficient.label, insufficient.reason]).toEqual([
      'unavailable',
      'Unable to assess',
      '2/5 checks completed',
    ]);
  });

  it('never presents the level as a probability', () => {
    for (const { signal } of previewFixtures) {
      expect(JSON.stringify(describeSignal(signal))).not.toMatch(/\d+\s?%|probability of/i);
    }
  });
});

describe('overlay rendering of verification states', () => {
  let root: Root | undefined;
  let container: HTMLElement | undefined;

  afterEach(() => {
    act(() => root?.unmount());
    container?.remove();
    root = container = undefined;
  });

  async function render(props: OverlayProps) {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    await act(async () => root!.render(<Overlay {...props} />));
    return container;
  }

  it('shows the level prominently and keeps the explanation collapsed by default', async () => {
    const view = await render({ signal: fixture('partial') });
    expect(view.querySelector('.calibrai-label')!.textContent).toBe('High confidence');
    expect(view.querySelector('.calibrai-reason')!.textContent).toBe('Partially verified: 4/5 checks');
    const why = view.querySelector<HTMLButtonElement>('button.calibrai-why')!;
    expect(why.textContent).toBe(WHY_LEVEL);
    expect(why.getAttribute('aria-expanded')).toBe('false');
    expect(view.querySelector('.calibrai-panel')).toBeNull();

    await act(async () => why.click());
    const status = view.querySelectorAll('.calibrai-agent');
    expect(status).toHaveLength(5);
    expect(status[2].getAttribute('data-status')).toBe('failed');
    expect(status[2].textContent).toContain('Rate-limited by the AI provider');
  });

  it.each(['unable', 'failed'])('offers retry and an explanation when unable to assess (%s)', async (id) => {
    const onRetry = vi.fn();
    const view = await render({ signal: fixture(id), onRetry });
    const retry = view.querySelector<HTMLButtonElement>('button[aria-label="Try checking this answer again"]')!;
    await act(async () => retry.click());
    expect(onRetry).toHaveBeenCalledOnce();
    expect(view.querySelector('button.calibrai-why')!.textContent).toBe(WHY_NO_LEVEL);
  });
});

describe('verification validation', () => {
  const valid = fixture('partial').verification!;

  it('accepts well-formed blocks and every contract sample', () => {
    expect(isVerification(valid)).toBe(true);
    for (const response of Object.values(contract)) expect(isSignalResponse(response)).toBe(true);
  });

  it.each([
    ['an unknown agent status', { ...valid, agents: valid.agents.map((a, i) => (i ? a : { ...a, status: 'done' })) }],
    ['a completed count that does not match the agents', { ...valid, agentsCompleted: 5 }],
    ['more completed than total', { ...valid, agentsCompleted: 6, agentsTotal: 5, agents: [] }],
    ['an unknown stance', { ...valid, agents: valid.agents.map((a) => ({ ...a, stance: 'great' })) }],
    ['a missing agent list', { ...valid, agents: undefined }],
    ['a non-string failure reason', { ...valid, agents: valid.agents.map((a) => ({ ...a, failureReason: 3 })) }],
  ])('rejects a response whose verification has %s', (_name, verification) => {
    expect(isSignalResponse({ ...fixture('partial'), verification })).toBe(false);
  });
});

describe('failed checks are never cached, so retry asks the server again', () => {
  const request: CaptureRequest = {
    type: 'capture-answer',
    platform: 'claude',
    prompt: 'Q',
    answer: 'A',
    answerHash: 'b'.repeat(64),
  };
  const config = {
    mode: 'api' as const,
    apiBaseUrl: 'http://127.0.0.1:8000',
    participantId: '00000000-0000-0000-0000-000000000001',
    sessionToken: 'token',
  };
  const storage = (): SignalCacheStorage & { items: Record<string, unknown> } => {
    const items: Record<string, unknown> = {};
    return {
      items,
      get: async (key) => (key in items ? { [key]: items[key] } : {}),
      set: async (values) => void Object.assign(items, values),
    };
  };

  it('re-requests after "unable to assess", then caches the successful result', async () => {
    const cache = storage();
    const responses = [contract.selfconsistency_insufficient, contract.selfconsistency_partial];
    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockImplementation(async () => new Response(JSON.stringify(responses.shift()), { status: 200 }));

    const first = await requestCachedBackendSignal(request, config, cache, fetchImpl);
    expect(first.assessmentState).toBe('unavailable');
    expect(Object.keys(cache.items)).toHaveLength(0);

    const retried = await requestCachedBackendSignal(request, config, cache, fetchImpl);
    expect(retried.assessmentState).toBe('medium');
    expect(fetchImpl).toHaveBeenCalledTimes(2);
    await requestCachedBackendSignal(request, config, cache, fetchImpl);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it('a previously cached "unavailable" entry is ignored', async () => {
    const cache = storage();
    cache.items[`signal:${config.participantId}:${request.answerHash}`] = contract.selfconsistency_insufficient;
    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(JSON.stringify(contract.selfconsistency_partial), { status: 200 }));
    await requestCachedBackendSignal(request, config, cache, fetchImpl);
    expect(fetchImpl).toHaveBeenCalledOnce();
  });

  it('sends the research flag only when asked to', async () => {
    const fetchImpl = vi
      .fn<typeof fetch>()
      .mockImplementation(async () => new Response(JSON.stringify(contract.mock), { status: 200 }));
    await requestCachedBackendSignal(request, config, storage(), fetchImpl);
    await requestCachedBackendSignal(request, config, storage(), fetchImpl, { research: true });
    const bodies = fetchImpl.mock.calls.map((call) => JSON.parse(call[1]!.body as string));
    expect(bodies.map((body) => body.research)).toEqual([false, true]);
  });
});
