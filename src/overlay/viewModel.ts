import type { AgentCheck, AgentStatus, ConfidenceLevel, SignalResponse, Verification } from '../core/contracts';

/**
 * Turns a SignalResponse into what the overlay shows. Pure and DOM-free so every state can be
 * unit tested and previewed. The raw score is never surfaced; counts come from per-agent verdicts
 * (`sample-N` source ids) on the claim assessments and from the response's verification block.
 * Every sentence in the "Why this confidence?" panel is built from those results.
 */

export type OverlayKind = 'checking' | 'high' | 'medium' | 'low' | 'not-checkable' | 'unavailable';
export type OverlayTone = 'high' | 'medium' | 'low' | 'neutral';
export type SampleVerdict = 'supported' | 'contradicted' | 'not_mentioned';
export type ClaimState = 'agreed' | 'disputed' | 'unverified';

export interface ClaimRow {
  key: string;
  /** Claim text, or "Claim N" when a replayed response carries no text. */
  text: string;
  hasText: boolean;
  state: ClaimState;
  tone: OverlayTone;
  /** One entry per completed check; empty when the method is not sample based. */
  verdicts: SampleVerdict[];
  supported: number;
  contradicted: number;
}

export interface AgentRow {
  key: string;
  /** "Check 1". */
  name: string;
  status: AgentStatus;
  statusLabel: string;
  /** Stance of a completed check, or why it did not complete. */
  detail?: string;
  tone: OverlayTone;
}

export type SectionId = 'verification' | 'agreement' | 'findings' | 'issues' | 'uncertainty' | 'status';

export interface DetailSection {
  id: SectionId;
  title: string;
  lines: string[];
  claims: ClaimRow[];
  agents: AgentRow[];
}

export interface OverlayView {
  kind: OverlayKind;
  tone: OverlayTone;
  label: string;
  /** Short pill reason such as "Verified: 5/5 checks". */
  reason?: string;
  /** The reason as read aloud: "Verified: 5 of 5 checks". */
  spokenReason?: string;
  /** One plain sentence: the overall assessment. */
  sentence?: string;
  claims: ClaimRow[];
  /** Number of independent answers compared, when the method is sample based. */
  sampleCount?: number;
  /** Title of the disclosure under the pill. */
  toggleLabel: string;
  /** The "Why this confidence?" sections; empty for responses without verification details. */
  sections: DetailSection[];
  expandable: boolean;
  dismissible: boolean;
}

export const LEVEL_LABELS: Record<ConfidenceLevel, string> = {
  high: 'High confidence',
  medium: 'Medium confidence',
  low: 'Low confidence',
};

export const CLAIM_STATE_LABELS: Record<ClaimState, string> = {
  agreed: 'Agreed',
  disputed: 'Disputed',
  unverified: 'Unverified',
};

export const AGENT_STATUS_LABELS: Record<AgentStatus, string> = {
  pending: 'Pending',
  running: 'Running',
  completed: 'Completed',
  failed: 'Failed',
  timed_out: 'Timed out',
};

/** [one check, several checks]. */
const STANCE_LABELS: Record<NonNullable<AgentCheck['stance']>, [string, string]> = {
  supports: ['supports the answer', 'support the answer'],
  partially_supports: ['partly supports it (disputes a minor point)', 'partly support it (dispute a minor point)'],
  contradicts: ['disputes a key claim', 'dispute a key claim'],
  no_position: ["didn't address its claims", "didn't address its claims"],
};

const LEVEL_SENTENCES: Record<ConfidenceLevel, string> = {
  high: 'Independent checks agreed with what this answer says, and no significant contradiction was found.',
  medium:
    'Independent checks partly agreed with this answer: some points were disputed or could not be verified, so it may be worth checking further.',
  low: 'Independent checks disagreed with at least one key claim here, so verify it before relying on this answer.',
};

export const WHY_LEVEL = 'Why this confidence?';
export const WHY_NO_LEVEL = 'Why no confidence level?';

/** Shown in every explanation: what the checks are, and what they are not. */
export const METHOD_CAVEAT =
  'These checks compare independent AI answers to the same question; they do not consult outside sources, so agreement is not proof.';

const SAMPLE_ID = /^sample-(\d+)$/;
const AGREED = new Set(['consistent', 'supported']);
const DISPUTED = new Set(['partially_consistent', 'inconsistent', 'contradicted']);
const UNVERIFIED = new Set(['not_addressed', 'insufficient_evidence']);

type Assessment = NonNullable<SignalResponse['claimAssessments']>[number];

const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

function sampleIndices(ids: string[] | undefined): number[] {
  return (ids ?? []).flatMap((id) => {
    const match = SAMPLE_ID.exec(id);
    return match ? [Number(match[1])] : [];
  });
}

/** Number of independent answers, from sample ids or "(N samples)" in evidenceStrength. */
function countSamples(assessments: Assessment[]): number | undefined {
  let count = 0;
  for (const item of assessments) {
    for (const index of [...sampleIndices(item.supportingSourceIds), ...sampleIndices(item.contradictingSourceIds)]) {
      count = Math.max(count, index);
    }
    const stated = /(\d+) samples/.exec(item.evidenceStrength ?? '');
    if (stated) count = Math.max(count, Number(stated[1]));
  }
  return count > 0 ? count : undefined;
}

/** The checks whose verdicts the marks show: completed agents when known, else sample-1..N. */
function markedChecks(assessments: Assessment[], verification: Verification | null | undefined): number[] | undefined {
  if (verification && verification.agents.length) {
    const completed = verification.agents
      .filter((agent) => agent.status === 'completed')
      .flatMap((agent) => sampleIndices([agent.agentId]));
    return completed.length ? completed : undefined;
  }
  const count = countSamples(assessments);
  return count ? Array.from({ length: count }, (_, i) => i + 1) : undefined;
}

function claimState(item: Assessment): ClaimState {
  if (UNVERIFIED.has(item.assessment)) return 'unverified';
  if (AGREED.has(item.assessment)) return 'agreed';
  if (DISPUTED.has(item.assessment)) return 'disputed';
  return item.confidence === 'high' ? 'agreed' : 'disputed';
}

function toRow(item: Assessment, index: number, checks: number[] | undefined): ClaimRow {
  const supported = new Set(sampleIndices(item.supportingSourceIds));
  const contradicted = new Set(sampleIndices(item.contradictingSourceIds));
  const verdicts: SampleVerdict[] = (checks ?? []).map((n) =>
    supported.has(n) ? 'supported' : contradicted.has(n) ? 'contradicted' : 'not_mentioned',
  );
  const state = claimState(item);
  const text = item.claim?.trim();
  return {
    key: item.claimId ?? `claim-${index}`,
    text: text || `Claim ${index + 1}`,
    hasText: Boolean(text),
    state,
    tone: state === 'unverified' ? 'neutral' : item.confidence,
    verdicts,
    supported: supported.size,
    contradicted: contradicted.size,
  };
}

const supportRate = (row: ClaimRow) => row.supported / (row.supported + row.contradicted);
const isScored = (row: ClaimRow) => row.state !== 'unverified' && row.supported + row.contradicted > 0;

/**
 * The claim the headline level rests on: the scored claim whose support rate equals the
 * backend score (the backend scores the weakest material claim), else the lowest rate.
 */
function weakestScored(rows: ClaimRow[], score: number | null | undefined): ClaimRow | undefined {
  const scored = rows.filter(isScored);
  if (typeof score === 'number') {
    const match = scored.find((row) => Math.abs(supportRate(row) - score) < 1e-3);
    if (match) return match;
  }
  return scored.reduce<ClaimRow | undefined>(
    (weakest, row) => (!weakest || supportRate(row) < supportRate(weakest) ? row : weakest),
    undefined,
  );
}

/** Weakest first: the headline claim, then scored claims by support, then unverified ones. */
function orderClaims(rows: ClaimRow[], headline: ClaimRow | undefined): ClaimRow[] {
  const rank = (row: ClaimRow) => (row === headline ? -1 : isScored(row) ? supportRate(row) : 2);
  return rows
    .map((row, index) => ({ row, index }))
    .sort((a, b) => rank(a.row) - rank(b.row) || a.index - b.index)
    .map(({ row }) => row);
}

function levelOf(signal: SignalResponse, isMock: boolean): ConfidenceLevel | 'not-checkable' | 'unavailable' {
  if (!isMock) {
    if (signal.assessmentState === 'unavailable') return 'unavailable';
    if (signal.assessmentState === 'insufficient_evidence' || signal.assessmentState === 'abstained') {
      return 'not-checkable';
    }
  }
  return signal.confidence ?? 'not-checkable';
}

// --- Verification details ------------------------------------------------------------------

function checkName(agent: AgentCheck, index: number): string {
  const match = SAMPLE_ID.exec(agent.agentId);
  return `Check ${match ? match[1] : index + 1}`;
}

function agentRows(verification: Verification): AgentRow[] {
  return verification.agents.map((agent, index) => ({
    key: agent.agentId,
    name: checkName(agent, index),
    status: agent.status,
    statusLabel: AGENT_STATUS_LABELS[agent.status],
    detail:
      agent.status === 'completed' ? (agent.stance ? STANCE_LABELS[agent.stance][0] : undefined) : agent.failureReason ?? undefined,
    tone:
      agent.status === 'completed'
        ? agent.stance === 'contradicts'
          ? 'low'
          : agent.stance === 'partially_supports'
            ? 'medium'
            : 'high'
        : 'neutral',
  }));
}

function section(id: SectionId, title: string, lines: string[], claims: ClaimRow[] = [], agents: AgentRow[] = []): DetailSection {
  return { id, title, lines, claims, agents };
}

/** "5 of 5 checks completed." plus what happened to the others. */
function verificationLines(verification: Verification): string[] {
  const { agentsCompleted: done, agentsTotal: total, minRequired } = verification;
  const lines = [`${done} of ${plural(total, 'independent check')} completed.`];
  const failed = verification.agents.filter((agent) => agent.status === 'failed').length;
  const timedOut = verification.agents.filter((agent) => agent.status === 'timed_out').length;
  const missing = [failed && `${failed} failed`, timedOut && `${timedOut} timed out`].filter(Boolean);
  if (missing.length) lines.push(`${missing.join(' and ')} (see check status below).`);
  if (verification.failureStage === 'claims') {
    lines.push("The answer's claims could not be extracted, so nothing could be compared.");
  } else if (verification.failureStage === 'comparison') {
    lines.push('The checks finished, but comparing them with the answer failed.');
  } else if (verification.failureStage === 'timeout') {
    lines.push('The check ran out of time before it could finish.');
  } else if (done < minRequired) {
    lines.push(`At least ${minRequired} must complete to give a confidence level.`);
  }
  return lines;
}

/** "4 support the answer · 1 partly supports it", from completed agents' stances. */
function agreementLine(verification: Verification): string | undefined {
  const counts = new Map<string, number>();
  for (const agent of verification.agents) {
    if (agent.status === 'completed' && agent.stance) counts.set(agent.stance, (counts.get(agent.stance) ?? 0) + 1);
  }
  const parts = (['supports', 'partially_supports', 'contradicts', 'no_position'] as const)
    .filter((stance) => counts.get(stance))
    .map((stance) => {
      const count = counts.get(stance)!;
      return `${count} ${STANCE_LABELS[stance][count === 1 ? 0 : 1]}`;
    });
  return parts.length ? `${parts.join(' · ')}.` : undefined;
}

function findingsSection(claims: ClaimRow[]): DetailSection {
  const agreed = claims.filter((claim) => claim.state === 'agreed');
  if (!agreed.length) return section('findings', 'Key findings', ['No claim was confirmed by enough checks.']);
  const lines = [`Checks agreed with ${plural(agreed.length, 'claim')} in this answer.`];
  const unanimous = agreed.filter((claim) => claim.verdicts.length > 0 && claim.supported === claim.verdicts.length).length;
  if (unanimous === agreed.length) {
    lines.push(`${agreed.length === 1 ? 'It was' : 'All were'} confirmed by every completed check.`);
  } else if (unanimous) {
    lines.push(`${unanimous} ${unanimous === 1 ? 'was' : 'were'} confirmed by every completed check.`);
  }
  return section('findings', 'Key findings', lines, agreed);
}

function issuesSection(claims: ClaimRow[]): DetailSection {
  const disputed = claims.filter((claim) => claim.state === 'disputed');
  if (!disputed.length) return section('issues', 'Potential issues', ['No significant contradictions identified.']);
  // The claims are listed under the lines with their marks, so the lines give counts, not text again.
  const lines = disputed.map((claim, index) => {
    const mentions = claim.supported + claim.contradicted;
    const subject = disputed.length === 1 ? 'The claim below' : `Claim ${index + 1} below`;
    return `${subject}: ${claim.contradicted} of ${plural(mentions, 'check')} that mentioned it disagreed.`;
  });
  return section('issues', 'Potential issues', lines, disputed);
}

function uncertaintySection(claims: ClaimRow[], verification: Verification): DetailSection {
  const unverified = claims.filter((claim) => claim.state === 'unverified');
  const lines: string[] = [];
  if (verification.levelCap) lines.push(`Capped at medium: ${verification.levelCap}`);
  if (unverified.length) {
    lines.push(
      `${plural(unverified.length, 'claim was', 'claims were')} mentioned by too few checks to verify independently.`,
    );
  } else {
    lines.push('Every extracted claim was addressed by enough checks to compare.');
  }
  lines.push(METHOD_CAVEAT);
  return section('uncertainty', 'Uncertainty', lines, unverified);
}

function levelSections(claims: ClaimRow[], verification: Verification): DetailSection[] {
  const agreement = agreementLine(verification);
  return [
    section('verification', 'Verification summary', verificationLines(verification)),
    ...(agreement ? [section('agreement', 'Agent agreement', [agreement])] : []),
    findingsSection(claims),
    issuesSection(claims),
    uncertaintySection(claims, verification),
    section('status', 'Verification status', [], [], agentRows(verification)),
  ];
}

/** Pill wording for a level backed by a verification block. */
function verifiedReason(verification: Verification): { reason: string; spoken: string } {
  const { agentsCompleted: done, agentsTotal: total } = verification;
  const prefix = done >= total ? 'Verified' : 'Partially verified';
  return { reason: `${prefix}: ${done}/${total} checks`, spoken: `${prefix}: ${done} of ${total} checks` };
}

/** Label and pill reason when no level could be given. */
function unassessedPill(verification: Verification): { label: string; reason: string; spoken: string } {
  const { agentsCompleted: done, agentsTotal: total, failureStage } = verification;
  if (failureStage === 'claims') return { label: 'Verification failed', reason: "couldn't read the claims", spoken: "Couldn't read the answer's claims" };
  if (failureStage === 'comparison') return { label: 'Verification failed', reason: 'comparison failed', spoken: 'The comparison step failed' };
  if (failureStage === 'timeout') return { label: 'Verification failed', reason: 'ran out of time', spoken: 'The check ran out of time' };
  if (done === 0) return { label: 'Verification failed', reason: 'all checks hit errors', spoken: 'All checks encountered errors' };
  return {
    label: 'Unable to assess',
    reason: `${done}/${total} checks completed`,
    spoken: `Only ${done} of ${total} checks completed`,
  };
}

export function describeSignal(signal: SignalResponse): OverlayView {
  const base = {
    claims: [] as ClaimRow[],
    sections: [] as DetailSection[],
    toggleLabel: WHY_LEVEL,
    expandable: false,
    dismissible: signal.status !== 'checking',
  };

  if (signal.status === 'checking') {
    return { ...base, kind: 'checking', tone: 'neutral', label: 'Checking response…' };
  }
  if (signal.status === 'error' || signal.status === 'timeout') {
    return {
      ...base,
      kind: 'unavailable',
      tone: 'neutral',
      label: "Couldn't check this answer",
      sentence: "The checking service didn't respond in time.",
    };
  }
  if (signal.status === 'not-applicable') {
    return { ...base, kind: 'not-checkable', tone: 'neutral', label: 'Not checkable' };
  }

  const isMock = signal.modelVersion.startsWith('mock-');
  const level = levelOf(signal, isMock);
  const verification = signal.verification ?? undefined;
  const assessments = signal.claimAssessments ?? [];
  const checks = markedChecks(assessments, verification);
  const sampleCount = checks?.length;
  const rows = assessments.map((item, index) => toRow(item, index, checks));
  const headline = weakestScored(rows, signal.score);
  const claims = orderClaims(rows, headline);
  const explanation = signal.explanation?.trim() || undefined;

  if (level === 'unavailable') {
    if (verification) {
      const pill = unassessedPill(verification);
      return {
        ...base,
        kind: 'unavailable',
        tone: 'neutral',
        label: pill.label,
        reason: pill.reason,
        spokenReason: pill.spoken,
        sentence: 'No confidence level is given, because too few independent checks could be completed. You can try again.',
        toggleLabel: WHY_NO_LEVEL,
        sections: [
          section('verification', 'Verification summary', verificationLines(verification)),
          section('status', 'Verification status', [], [], agentRows(verification)),
        ],
        expandable: verification.agents.length > 0,
      };
    }
    return {
      ...base,
      kind: 'unavailable',
      tone: 'neutral',
      label: "Couldn't check this answer",
      sentence: explanation,
    };
  }

  if (level === 'not-checkable') {
    const insufficient = signal.assessmentState === 'insufficient_evidence';
    const sentence =
      insufficient && sampleCount
        ? "The independent checks rarely mentioned this answer's claims, so they couldn't be compared and no level is given."
        : explanation ?? "This answer didn't contain a claim that could be checked.";
    return {
      ...base,
      kind: 'not-checkable',
      tone: 'neutral',
      label: insufficient ? 'Unable to assess' : 'Not checkable',
      reason: insufficient && verification ? `${verification.agentsCompleted}/${verification.agentsTotal} checks completed` : undefined,
      spokenReason:
        insufficient && verification ? `${verification.agentsCompleted} of ${verification.agentsTotal} checks completed` : undefined,
      sentence,
      claims,
      sampleCount,
      toggleLabel: WHY_NO_LEVEL,
      sections: verification
        ? [
            section('verification', 'Verification summary', verificationLines(verification)),
            uncertaintySection(claims, verification),
            section('status', 'Verification status', [], [], agentRows(verification)),
          ]
        : [],
      expandable: true,
    };
  }

  const counted = headline && sampleCount ? headline : undefined;
  const mentions = counted ? counted.supported + counted.contradicted : 0;
  const verified = verification ? verifiedReason(verification) : undefined;
  return {
    ...base,
    kind: level,
    tone: level,
    label: LEVEL_LABELS[level],
    reason: verified?.reason ?? (counted ? `${counted.supported}/${mentions} checks agree` : isMock ? 'demo signal' : undefined),
    spokenReason:
      verified?.spoken ?? (counted ? `${counted.supported} of ${mentions} checks agree` : isMock ? 'Demo signal' : undefined),
    // Sample-based results get a plain sentence; other methods keep their own explanation.
    sentence: sampleCount ? LEVEL_SENTENCES[level] : explanation ?? LEVEL_SENTENCES[level],
    claims,
    sampleCount,
    sections: verification ? levelSections(claims, verification) : [],
    expandable: true,
  };
}

/** What a screen reader hears when the state changes: "High confidence. Verified: 5 of 5 checks." */
export function statusText(view: OverlayView): string {
  const label = `${view.label.replace(/…$/, '')}.`;
  return view.spokenReason ? `${label} ${view.spokenReason}.` : label;
}

export function verdictSummary(row: ClaimRow): string {
  const missing = row.verdicts.length - row.supported - row.contradicted;
  return `${row.supported} agreed, ${row.contradicted} disagreed, ${missing} didn't mention it`;
}
