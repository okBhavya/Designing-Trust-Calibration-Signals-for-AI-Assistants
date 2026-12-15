import type { SignalResponse } from './contracts';
import { isSignalResponse } from '../signals/response';

/** The subset of chrome.storage.session used by the cache. */
export interface SignalCacheStorage {
  get(keys: string): Promise<Record<string, unknown>>;
  set(items: Record<string, unknown>): Promise<void>;
}

export function signalCacheKey(participantId: string, answerHash: string): string {
  return `signal:${participantId}:${answerHash}`;
}

export async function getCachedSignal(
  storage: SignalCacheStorage,
  participantId: string,
  answerHash: string,
): Promise<SignalResponse | undefined> {
  const key = signalCacheKey(participantId, answerHash);
  try {
    const value = (await storage.get(key))[key];
    return isSignalResponse(value) && isFinalSignal(value) ? value : undefined;
  } catch {
    return undefined;
  }
}

/**
 * A result worth keeping. "unavailable" arrives with status "signal" too, but a retry may succeed,
 * so it is never cached (a cached failure would make the retry button replay the same failure).
 */
export function isFinalSignal(signal: SignalResponse): boolean {
  return signal.status === 'signal' && signal.assessmentState !== 'unavailable';
}

/** Only final signals are cached; failures are retried on the next capture. */
export async function storeCachedSignal(
  storage: SignalCacheStorage,
  participantId: string,
  answerHash: string,
  signal: SignalResponse,
): Promise<void> {
  if (!isFinalSignal(signal)) return;
  try {
    await storage.set({ [signalCacheKey(participantId, answerHash)]: signal });
  } catch {
    // A cache write failure must never block delivering the signal.
  }
}
