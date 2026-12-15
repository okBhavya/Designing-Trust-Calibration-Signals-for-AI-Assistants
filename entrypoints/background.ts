import type { CaptureRequest, CaptureResponse } from '../src/core/contracts';
import { readRuntimeConfig } from '../src/core/runtimeConfig';
import { getMockSignal } from '../src/signals/mockProvider';
import { diagnostic } from '../src/core/diagnostics';
import { requestCachedBackendSignal } from '../src/core/backendSignal';
import { isOverlayEventMessage, postBackendEvent, type OverlayEventMessage } from '../src/core/events';
import { hasResearchConsent } from '../src/core/researchConsent';

export default defineBackground(() => {
  browser.runtime.onMessage.addListener(async (message: unknown): Promise<CaptureResponse | undefined> => {
    if (isOverlayEventMessage(message)) {
      void forwardOverlayEvent(message);
      return undefined;
    }
    if (!isCaptureRequest(message)) return undefined;
    diagnostic('capture-received', { platform: message.platform });
    try {
      const config = await readRuntimeConfig(browser.storage.local);
      const signal = config.mode === 'mock'
        ? await getMockSignal(message.answer, message.platform)
        : await requestCachedBackendSignal(message, config, browser.storage.session, fetch, {
            research: await hasResearchConsent(browser.storage.local),
          });
      diagnostic('signal-request-succeeded', { platform: message.platform, status: signal.status });
      return { type: 'capture-result', signal };
    } catch (error) {
      console.error('CalibrAI signal request failed', error);
      diagnostic('signal-request-failed', { platform: message.platform, status: 'error' });
      return {
        type: 'capture-result',
        signal: { status: 'error', modelVersion: 'unavailable' },
      };
    }
  });
});

/**
 * Overlay events are research data: sent in API mode only, and only while research consent is on.
 * They never affect the overlay.
 */
async function forwardOverlayEvent(event: OverlayEventMessage): Promise<void> {
  try {
    if (!(await hasResearchConsent(browser.storage.local))) return;
    await postBackendEvent(event, await readRuntimeConfig(browser.storage.local));
  } catch {
    diagnostic('event-send-failed', { platform: event.platform });
  }
}

function isCaptureRequest(message: unknown): message is CaptureRequest {
  if (!message || typeof message !== 'object') return false;
  const request = message as Partial<CaptureRequest>;
  return (
    request.type === 'capture-answer' &&
    (request.platform === 'chatgpt' || request.platform === 'claude' || request.platform === 'gemini') &&
    typeof request.prompt === 'string' &&
    typeof request.answer === 'string' &&
    typeof request.answerHash === 'string'
  );
}
