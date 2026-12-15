import { useEffect, useId, useState } from 'react';
import { readRuntimeConfig, type ExtensionRuntimeConfig } from '../../src/core/runtimeConfig';
import {
  NO_RESEARCH_CONSENT,
  RESEARCH_CONSENT_VERSION,
  postResearchConsent,
  readResearchConsent,
  saveResearchConsent,
  type ConsentStorage,
  type ResearchConsent,
} from '../../src/core/researchConsent';

type Storage = ConsentStorage & { get(keys: string | string[]): Promise<Record<string, unknown>> };
type Message = { tone: 'ok' | 'warn' | 'error'; text: string };

export interface ResearchParticipationProps {
  storage: Storage;
  fetchImpl?: typeof fetch;
}

const formatDate = (iso: string) => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(undefined, { dateStyle: 'medium' });
};

/**
 * Settings > Research Participation. Consent is off until the participant ticks the box and saves;
 * opting in takes effect only once the server has recorded it, and withdrawing takes effect on this
 * device at once, even when the server cannot be reached.
 */
export function ResearchParticipation({ storage, fetchImpl = fetch }: ResearchParticipationProps) {
  const [saved, setSaved] = useState<ResearchConsent>(NO_RESEARCH_CONSENT);
  const [agree, setAgree] = useState(false);
  const [deleteCollected, setDeleteCollected] = useState(false);
  const [config, setConfig] = useState<ExtensionRuntimeConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);
  const checkboxId = useId();

  useEffect(() => {
    void readResearchConsent(storage).then((consent) => {
      setSaved(consent);
      setAgree(consent.granted && consent.version === RESEARCH_CONSENT_VERSION);
    });
    void readRuntimeConfig(storage).then(setConfig).catch(() => setConfig(null));
  }, [storage]);

  const participating = saved.granted && saved.version === RESEARCH_CONSENT_VERSION;
  const apiReady = Boolean(config && config.mode === 'api' && config.participantId && config.sessionToken);
  const withdrawing = participating && !agree;
  const canSave = !busy && (agree ? apiReady : true);

  const save = async () => {
    setBusy(true);
    setMessage(null);
    try {
      if (!agree) {
        // Stop on this device first: from here on nothing is sent for research, whatever the server says.
        setSaved(await saveResearchConsent(storage, false));
        if (!apiReady || !config || (!participating && !deleteCollected)) {
          setMessage({
            tone: 'ok',
            text: participating ? 'Consent withdrawn. Research collection has stopped.' : 'Saved. You are not taking part in research.',
          });
          return;
        }
        try {
          const result = await postResearchConsent(config, false, { deleteCollected }, fetchImpl);
          const deleted = deleteCollected ? ` ${result.deletedRecords} research record${result.deletedRecords === 1 ? '' : 's'} deleted.` : '';
          setMessage({ tone: 'ok', text: `Consent withdrawn. Research collection has stopped.${deleted}` });
          setDeleteCollected(false);
        } catch {
          setMessage({
            tone: 'warn',
            text: 'Withdrawn on this device, so nothing more is sent for research. The server could not be reached to record it (or delete records); save again to retry.',
          });
        }
        return;
      }
      if (!apiReady || !config) return;
      try {
        await postResearchConsent(config, true, {}, fetchImpl);
      } catch {
        setMessage({
          tone: 'error',
          text: 'Your consent could not be recorded on the server, so research participation is still off. Check your connection and try again.',
        });
        return;
      }
      setSaved(await saveResearchConsent(storage, true));
      setMessage({ tone: 'ok', text: 'Thank you. You are taking part in the research; you can withdraw here at any time.' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="research">
      <h2>Help us improve AI trust calibration.</h2>
      <p>
        We are conducting research on how people evaluate and trust AI-generated responses. With your permission,
        relevant AI responses and their associated trust-verification results may be used for research to understand how
        users interact with AI assistants and how confidence indicators influence trust.
      </p>

      <p className="research-status" data-participating={participating || undefined}>
        <strong>Current status:</strong>{' '}
        {participating
          ? `Taking part${formatDate(saved.updatedAt) ? ` since ${formatDate(saved.updatedAt)}` : ''}.`
          : 'Not taking part.'}
      </p>

      <section>
        <h3>What may be collected</h3>
        <ul>
          <li>
            For each answer the extension checks: a one-way fingerprint (hash) of the answer, the assistant it came from
            (ChatGPT, Claude or Gemini), and the verification result: the confidence level, how many independent checks
            agreed with each claim, and whether each check completed. Claim text is removed before the result is kept.
          </li>
          <li>
            How you use the confidence indicator: when it is shown, when you open “Why this confidence?”, and when you
            dismiss it.
          </li>
          <li>
            These records are linked to your pseudonymous participant ID. Your name, email address and browsing history are
            not collected, and the text of your questions and answers is not kept for research.
          </li>
        </ul>
      </section>

      <section>
        <h3>How it is used, and why</h3>
        <p>
          The research team analyses these records to learn how people respond to AI answers and to confidence
          indicators: for example, whether people open the explanation more often for low-confidence answers. The aim is
          to design trust signals that help people rely on AI answers when they are right and question them when they may
          be wrong.
        </p>
      </section>

      <section>
        <h3>How it is handled and protected</h3>
        <p>
          Records are sent over an encrypted (HTTPS) connection to the CalibrAI research server and stored there under
          your participant ID. The server refuses research records for anyone who has not opted in, independently of
          this setting. The software does not anonymise records beyond the measures above and sets no fixed retention
          period; ask the research team how long records are kept.
        </p>
      </section>

      <section>
        <h3>Participation is optional</h3>
        <p>
          Taking part is entirely voluntary. The trust signal works exactly the same whether or not you take part:
          checking an answer always sends it to the CalibrAI server and its AI provider to produce the signal, but nothing
          is kept for research unless you opt in here.
        </p>
      </section>

      <section>
        <h3>Withdrawing</h3>
        <p>
          Untick the box below and save, at any time. Research collection stops straight away for every later answer.
          You can also ask for the research records already collected to be deleted. Deleting local extension data also
          stops research collection from this browser.
        </p>
      </section>

      {!apiReady && (
        <p className="research-note">
          Research participation needs Authenticated API mode with a participant ID and session token (see Signal
          settings). In Local mock mode nothing is ever sent.
        </p>
      )}

      <div className="research-choice">
        <input
          id={checkboxId}
          type="checkbox"
          checked={agree}
          onChange={(event) => {
            setAgree(event.target.checked);
            setMessage(null);
          }}
        />
        <label htmlFor={checkboxId}>
          I agree to participate in research related to AI assistant responses and trust calibration.
        </label>
      </div>
      {withdrawing && (
        <div className="research-choice secondary">
          <input
            id={`${checkboxId}-delete`}
            type="checkbox"
            checked={deleteCollected}
            onChange={(event) => setDeleteCollected(event.target.checked)}
          />
          <label htmlFor={`${checkboxId}-delete`}>Also delete the research records already collected.</label>
        </div>
      )}
      <button type="button" className="primary" onClick={() => void save()} disabled={!canSave} aria-busy={busy || undefined}>
        {busy ? 'Saving…' : 'Save research preference'}
      </button>
      {message && (
        <p className={`research-message ${message.tone}`} role={message.tone === 'error' ? 'alert' : 'status'}>
          {message.text}
        </p>
      )}
      <p className="research-version">Consent text version {RESEARCH_CONSENT_VERSION}</p>
    </div>
  );
}
