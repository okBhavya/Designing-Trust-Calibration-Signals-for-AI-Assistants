import type { CaptureResponse, SignalResponse } from '../core/contracts';

function isSentenceFlag(value: unknown): boolean {
  if (!value || typeof value !== 'object') return false;
  const flag = value as Record<string, unknown>;
  return (
    Number.isInteger(flag.sentenceIndex) &&
    (flag.sentenceIndex as number) >= 0 &&
    typeof flag.label === 'string' &&
    (flag.explanation === undefined || flag.explanation === null || typeof flag.explanation === 'string') &&
    (flag.claimIds === undefined || (Array.isArray(flag.claimIds) && flag.claimIds.every((id) => typeof id === 'string')))
  );
}

const AGENT_STATUSES = ['pending', 'running', 'completed', 'failed', 'timed_out'];
const AGENT_STANCES = ['supports', 'partially_supports', 'contradicts', 'no_position'];
const VERIFICATION_STATUSES = ['verified', 'partially_verified', 'insufficient', 'failed'];
const FAILURE_STAGES = ['claims', 'comparison', 'timeout'];

const isCount = (value: unknown) => Number.isInteger(value) && (value as number) >= 0;
const isOptional = (value: unknown, check: (value: unknown) => boolean) =>
  value === undefined || value === null || check(value);
const isString = (value: unknown) => typeof value === 'string';

function isAgentCheck(value: unknown): boolean {
  if (!value || typeof value !== 'object') return false;
  const agent = value as Record<string, unknown>;
  return (
    typeof agent.agentId === 'string' &&
    AGENT_STATUSES.includes(agent.status as string) &&
    isOptional(agent.stance, (stance) => AGENT_STANCES.includes(stance as string)) &&
    isOptional(agent.failureReason, isString) &&
    (agent.attempts === undefined || isCount(agent.attempts)) &&
    isOptional(agent.latencyMs, isCount)
  );
}

/**
 * A verification block must be internally consistent, or the whole response is rejected: the
 * overlay never shows a verification summary it cannot trust.
 */
export function isVerification(value: unknown): boolean {
  if (!value || typeof value !== 'object') return false;
  const verification = value as Record<string, unknown>;
  if (
    !VERIFICATION_STATUSES.includes(verification.status as string) ||
    !isCount(verification.agentsTotal) ||
    !isCount(verification.agentsCompleted) ||
    !isCount(verification.minRequired) ||
    !Array.isArray(verification.agents) ||
    !verification.agents.every(isAgentCheck) ||
    !isOptional(verification.failureStage, (stage) => FAILURE_STAGES.includes(stage as string)) ||
    !isOptional(verification.levelCap, isString)
  ) {
    return false;
  }
  const agents = verification.agents as Array<{ status: string }>;
  const completed = agents.filter((agent) => agent.status === 'completed').length;
  return (
    (verification.agentsCompleted as number) <= (verification.agentsTotal as number) &&
    (agents.length === 0 ||
      (agents.length === verification.agentsTotal && completed === verification.agentsCompleted))
  );
}

export function isSignalResponse(value: unknown): value is SignalResponse {
  if (!value || typeof value !== 'object') return false;
  const response = value as Partial<SignalResponse>;
  const assessmentStateValid =
    response.assessmentState === undefined ||
    ['high', 'medium', 'low', 'insufficient_evidence', 'unavailable', 'abstained'].includes(response.assessmentState);
  const confidenceValid =
    response.confidence === undefined ||
    response.confidence === null ||
    ['high', 'medium', 'low'].includes(response.confidence);
  const scoreValid =
    response.score === undefined ||
    response.score === null ||
    (typeof response.score === 'number' && response.score >= 0 && response.score <= 1);
  const sentenceFlagsValid =
    response.sentenceFlags === undefined ||
    (Array.isArray(response.sentenceFlags) && response.sentenceFlags.every(isSentenceFlag));
  return (
    typeof response.modelVersion === 'string' &&
    assessmentStateValid &&
    typeof response.status === 'string' &&
    ['checking', 'signal', 'error', 'timeout', 'not-applicable'].includes(response.status) &&
    confidenceValid &&
    scoreValid &&
    sentenceFlagsValid &&
    isOptional(response.verification, isVerification)
  );
}

export function isCaptureResponse(value: unknown): value is CaptureResponse {
  if (!value || typeof value !== 'object' || !('type' in value)) return false;
  const response = value as Partial<CaptureResponse>;
  return response.type === 'capture-result' && isSignalResponse(response.signal);
}
