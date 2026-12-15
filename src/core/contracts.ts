export type ConfidenceLevel = 'high' | 'medium' | 'low';
export type AssessmentState =
  | ConfidenceLevel
  | 'insufficient_evidence'
  | 'unavailable'
  | 'abstained';
export type SignalStatus =
  | 'checking'
  | 'signal'
  | 'error'
  | 'timeout'
  | 'not-applicable';

export interface DetectedAnswer {
  answer: string;
  prompt: string;
  container: HTMLElement;
  answerNodes: Text[];
  isStreaming: boolean;
  platform: PlatformId;
  answerHash?: string;
}

export type PlatformId = 'chatgpt' | 'claude' | 'gemini';

export type AgentStatus = 'pending' | 'running' | 'completed' | 'failed' | 'timed_out';
/** What one agent's independent answer says about the checked answer. */
export type AgentStance = 'supports' | 'partially_supports' | 'contradicts' | 'no_position';
export type VerificationStatus = 'verified' | 'partially_verified' | 'insufficient' | 'failed';
export type FailureStage = 'claims' | 'comparison' | 'timeout';

export interface AgentCheck {
  /** "sample-N", matching the claim assessments' source ids. */
  agentId: string;
  status: AgentStatus;
  stance?: AgentStance | null;
  failureReason?: string | null;
  attempts?: number;
  latencyMs?: number | null;
}

/** How the independent verification agents fared. Carries no claim or answer text. */
export interface Verification {
  status: VerificationStatus;
  agentsTotal: number;
  agentsCompleted: number;
  minRequired: number;
  agents: AgentCheck[];
  failureStage?: FailureStage | null;
  /** Why the level is lower than the agreement score alone would give. */
  levelCap?: string | null;
}

export interface SignalResponse {
  status: SignalStatus;
  /** null when the backend gives no confidence (insufficient evidence, unavailable, abstained). */
  confidence?: ConfidenceLevel | null;
  assessmentState?: AssessmentState;
  /** null when no score is meaningful (insufficient evidence, unavailable). */
  score?: number | null;
  sentenceFlags?: Array<{
    sentenceIndex: number;
    label: string;
    explanation?: string;
    claimIds?: string[];
  }>;
  claimAssessments?: Array<{
    claimId?: string;
    /** Omitted when the backend replays a stored response. */
    claim?: string;
    assessment: string;
    confidence: ConfidenceLevel;
    evidenceStrength?: string;
    uncertainty?: number;
    supportingSourceIds?: string[];
    contradictingSourceIds?: string[];
  }>;
  explanation?: string;
  modelVersion: string;
  processingLatencyMs?: number;
  /** Per-agent outcome; absent for mock, fixture and older stored responses. */
  verification?: Verification | null;
}

export interface SiteAdapter {
  readonly platform: PlatformId;
  matchesPage(url: URL): boolean;
  findAnswers(root: ParentNode): DetectedAnswer[];
  isStreaming(container: HTMLElement): boolean;
  getMountTarget(container: HTMLElement): HTMLElement;
}

export interface CaptureRequest {
  type: 'capture-answer';
  platform: PlatformId;
  prompt: string;
  answer: string;
  answerHash: string;
}

export interface CaptureResponse {
  type: 'capture-result';
  signal: SignalResponse;
}
