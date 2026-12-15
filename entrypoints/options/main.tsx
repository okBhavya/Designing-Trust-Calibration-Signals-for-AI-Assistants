import { createRoot } from 'react-dom/client';
import { useRef, useState, type KeyboardEvent } from 'react';
import { useEffect } from 'react';
import { defaultRuntimeConfig, type RuntimeMode } from '../../src/core/runtimeConfig';
import { ResearchParticipation } from './ResearchParticipation';
import './style.css';

type Tab = 'signal' | 'research';
const TABS: Array<{ id: Tab; label: string }> = [
  { id: 'signal', label: 'Signal settings' },
  { id: 'research', label: 'Research Participation' },
];

function SignalSettings() {
  const [mode, setMode] = useState<RuntimeMode>(defaultRuntimeConfig.mode);
  const [apiBaseUrl, setApiBaseUrl] = useState(defaultRuntimeConfig.apiBaseUrl);
  const [participantId, setParticipantId] = useState('');
  const [sessionToken, setSessionToken] = useState('');
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    void browser.storage.local.get(Object.keys(defaultRuntimeConfig)).then((stored) => {
      setMode(stored.mode === 'api' ? 'api' : 'mock');
      setApiBaseUrl(typeof stored.apiBaseUrl === 'string' ? stored.apiBaseUrl : defaultRuntimeConfig.apiBaseUrl);
      setParticipantId(typeof stored.participantId === 'string' ? stored.participantId : '');
      setSessionToken(typeof stored.sessionToken === 'string' ? stored.sessionToken : '');
    });
  }, []);

  const deleteLocalData = () => {
    void browser.storage.local.clear().then(() => {
      setMode(defaultRuntimeConfig.mode);
      setApiBaseUrl(defaultRuntimeConfig.apiBaseUrl);
      setParticipantId(defaultRuntimeConfig.participantId);
      setSessionToken(defaultRuntimeConfig.sessionToken);
      setSaved(false);
    });
  };

  const save = () => {
    setSaved(false);
    void browser.storage.local.set({ mode, apiBaseUrl, participantId, sessionToken }).then(() => setSaved(true));
  };

  return (
    <>
      <p>
        Backend consent is required before API mode can transmit conversation data. Local mock mode never sends data to
        the backend. Research participation is a separate, optional choice (see the Research Participation tab).
      </p>
      <label>Signal mode
        <select value={mode} onChange={(event) => setMode(event.target.value as RuntimeMode)}>
          <option value="mock">Local mock</option>
          <option value="api">Authenticated API</option>
        </select>
      </label>
      {mode === 'api' && (
        <>
          <label>API base URL<input value={apiBaseUrl} onChange={(event) => setApiBaseUrl(event.target.value)} /></label>
          <label>Participant ID<input value={participantId} onChange={(event) => setParticipantId(event.target.value)} /></label>
          <label>Session token<input type="password" value={sessionToken} onChange={(event) => setSessionToken(event.target.value)} /></label>
          <p>Tokens are stored in extension storage and are never bundled into source code.</p>
        </>
      )}
      <button type="button" onClick={save}>Save signal settings</button>
      {saved && <p role="status">Settings saved.</p>}
      <button type="button" onClick={deleteLocalData}>Delete local extension data</button>
    </>
  );
}

function Options() {
  const [tab, setTab] = useState<Tab>(location.hash === '#research' ? 'research' : 'signal');
  const tabRefs = useRef<Record<Tab, HTMLButtonElement | null>>({ signal: null, research: null });

  const select = (next: Tab) => {
    setTab(next);
    history.replaceState(null, '', next === 'research' ? '#research' : '#');
  };
  const onTabKey = (event: KeyboardEvent) => {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const index = TABS.findIndex((item) => item.id === tab);
    const next = TABS[(index + (event.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length].id;
    select(next);
    tabRefs.current[next]?.focus();
  };

  return (
    <main>
      <h1>CalibrAI settings</h1>
      <div className="tabs" role="tablist" aria-label="Settings sections" onKeyDown={onTabKey}>
        {TABS.map((item) => (
          <button
            key={item.id}
            ref={(element) => {
              tabRefs.current[item.id] = element;
            }}
            type="button"
            role="tab"
            id={`tab-${item.id}`}
            aria-selected={tab === item.id}
            aria-controls={`panel-${item.id}`}
            tabIndex={tab === item.id ? 0 : -1}
            onClick={() => select(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      <section role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="panel">
        {tab === 'signal' ? <SignalSettings /> : <ResearchParticipation storage={browser.storage.local} />}
      </section>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<Options />);
