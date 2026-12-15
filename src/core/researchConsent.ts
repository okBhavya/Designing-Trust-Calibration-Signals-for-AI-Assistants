import type { ExtensionRuntimeConfig } from './runtimeConfig';
import { resolveApiEndpoint } from './backendSignal';

/**
 * Research participation consent, kept apart from what checking needs.
 *
 * - Off unless the participant ticks the box and saves it in Settings > Research Participation.
 *   Installing, using or changing any other setting never turns it on.
 * - Stored in browser.storage.local, so it survives browser and extension restarts.
 * - While off: overlay interaction events are not sent, and /v1/signal requests carry
 *   research=false, so the server keeps nothing for research. Checking works the same either way.
 * - The server keeps its own record (POST /v1/research-consent) and refuses research data without
 *   it, so the extension's setting alone cannot switch collection on.
 */

/** Version of the consent text shown in Settings; bump it whenever that text changes. */
export const RESEARCH_CONSENT_VERSION = '2026-12-10';
export const RESEARCH_CONSENT_KEY = 'researchConsent';

export interface ResearchConsent {
  granted: boolean;
  version: string;
  /** ISO time of the last saved change. */
  updatedAt: string;
}

/** The subset of browser.storage.local used here. */
export interface ConsentStorage {
  get(keys: string): Promise<Record<string, unknown>>;
  set(items: Record<string, unknown>): Promise<void>;
}

export const NO_RESEARCH_CONSENT: ResearchConsent = { granted: false, version: '', updatedAt: '' };

function isResearchConsent(value: unknown): value is ResearchConsent {
  if (!value || typeof value !== 'object') return false;
  const consent = value as Partial<ResearchConsent>;
  return typeof consent.granted === 'boolean' && typeof consent.version === 'string' && typeof consent.updatedAt === 'string';
}

/** The saved setting. Anything missing, malformed or unreadable counts as not granted. */
export async function readResearchConsent(storage: ConsentStorage): Promise<ResearchConsent> {
  try {
    const value = (await storage.get(RESEARCH_CONSENT_KEY))[RESEARCH_CONSENT_KEY];
    return isResearchConsent(value) ? value : NO_RESEARCH_CONSENT;
  } catch {
    return NO_RESEARCH_CONSENT;
  }
}

/** True only for consent explicitly granted to the current consent text. */
export async function hasResearchConsent(storage: ConsentStorage): Promise<boolean> {
  const consent = await readResearchConsent(storage);
  return consent.granted && consent.version === RESEARCH_CONSENT_VERSION;
}

export async function saveResearchConsent(
  storage: ConsentStorage,
  granted: boolean,
  now: () => Date = () => new Date(),
): Promise<ResearchConsent> {
  const consent: ResearchConsent = { granted, version: RESEARCH_CONSENT_VERSION, updatedAt: now().toISOString() };
  await storage.set({ [RESEARCH_CONSENT_KEY]: consent });
  return consent;
}

export interface ServerConsentResult {
  status: 'not_granted' | 'granted' | 'withdrawn';
  deletedRecords: number;
}

/** Records the choice on the server. Throws on any failure; callers decide what that means. */
export async function postResearchConsent(
  config: ExtensionRuntimeConfig,
  granted: boolean,
  options: { deleteCollected?: boolean } = {},
  fetchImpl: typeof fetch = fetch,
): Promise<ServerConsentResult> {
  const base = resolveApiEndpoint(config);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10_000);
  try {
    const response = await fetchImpl(`${base}/v1/research-consent`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${config.sessionToken}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        participant_id: config.participantId,
        consent_version: RESEARCH_CONSENT_VERSION,
        status: granted ? 'granted' : 'withdrawn',
        delete_collected: !granted && Boolean(options.deleteCollected),
      }),
      signal: controller.signal,
    });
    if (!response.ok) throw new Error(`Backend returned ${response.status}`);
    const body = (await response.json()) as { status?: unknown; deleted_records?: unknown };
    const status = body.status;
    if (status !== 'granted' && status !== 'withdrawn' && status !== 'not_granted') {
      throw new Error('Backend returned an invalid consent status');
    }
    return { status, deletedRecords: typeof body.deleted_records === 'number' ? body.deleted_records : 0 };
  } finally {
    clearTimeout(timeout);
  }
}
