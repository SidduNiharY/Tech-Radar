/**
 * TypeScript schemas matching FastAPI `/v1/*` contracts (`src/techradar/api/schemas.py`
 * and `src/techradar/api/routes/*.py`).
 */

export type Section =
  | "india"
  | "world"
  | "politics"
  | "economy"
  | "tech"
  | "science"
  | "exams"
  | "daily_life";

export type Goal = "dev" | "gate" | "gov" | "current" | "english";

export const ALL_SECTIONS: readonly Section[] = [
  "india",
  "world",
  "politics",
  "economy",
  "tech",
  "science",
  "exams",
  "daily_life",
] as const;

export const ALL_GOALS: readonly Goal[] = [
  "dev",
  "gate",
  "gov",
  "current",
  "english",
] as const;

// --- Today ---

export interface FourQuestionsOut {
  what_happened: string;
  why: string;
  what_changes: string;
  how_it_affects_me: string;
}

export interface TodayItem {
  cluster_id: string;
  title: string;
  section: Section;
  exam_tags: string[];
  verified_headline: boolean;
  four_questions: FourQuestionsOut;
  note_path: string | null;
}

export interface TodayResponse {
  date: string;
  items: TodayItem[];
  plan_lines: string[];
}

export interface TakeRequest {
  text: string;
  briefing_id?: number;
}

export interface TakeResponse {
  briefing_id: number | null;
  queued: boolean;
}

// --- Ask & Answers ---

export interface AskRequest {
  question: string;
  verified_only?: boolean;
}

export interface AskResponse {
  answer_id: number;
}

export interface CitationOut {
  n: number;
  doc_path: string;
  title: string;
  heading: string;
  verified: boolean | null;
}

export interface AnswerOut {
  id: number;
  question: string;
  text: string;
  citations: CitationOut[];
  status: "answered" | "not_found" | "needs_review";
  used_unverified: boolean;
  created_at: string | null;
}

export interface AnswerStatus {
  status: "pending" | "answered" | "not_found" | "needs_review";
  answer: AnswerOut | null;
}

export interface SaveAnswerResponse {
  queued: boolean;
}

// --- Library & Uploads ---

export interface DocOut {
  id: number;
  title: string;
  kind: string;
  status: string;
  n_chapters: number;
  trust: string;
  flagged: boolean;
  ready_at: string | null;
}

export interface ChapterOut {
  id: number;
  ordinal: number;
  title: string;
  pages: string | null;
  read: boolean;
  has_summary: boolean;
}

export interface UploadResponse {
  name: string;
  size_bytes: number;
  queued: boolean;
}

export interface MarkReadResponse {
  chapter_id: number;
  already_read: boolean;
  queued: boolean;
}

// --- Quarantine & Confirmation Tickets ---

export interface QuarantineOut {
  id: number;
  name: string;
  origin: string;
  reasons: string[];
  expires_at: string;
}

export type ConfirmResult =
  | "ok"
  | "expired"
  | "used"
  | "wrong_session"
  | "tampered"
  | "cancelled"
  | "unknown";

export interface TicketOut {
  id?: number;
  ticket_id?: string;
  token?: string;
  summary?: string;
  prompt?: string;
  expires_at: string;
}

export interface TicketResponse {
  ticket?: TicketOut;
  ticket_id?: string;
  token?: string;
  summary?: string;
  prompt?: string;
  expires_at?: string;
}

export interface ConfirmResponse {
  result: ConfirmResult;
  message: string | null;
}

/** Normalized ticket shape for UI ConfirmDialog. */
export interface NormalizedTicket {
  token: string;
  summary: string;
  expiresAt: string;
}

export function normalizeTicketResponse(raw: TicketResponse): NormalizedTicket | null {
  const inner = raw.ticket ?? raw;
  const token = inner.token ?? inner.ticket_id ?? "";
  const summary = inner.summary ?? inner.prompt ?? "Confirm this action";
  const expiresAt = inner.expires_at ?? "";
  if (!token || !expiresAt) return null;
  return { token, summary, expiresAt };
}

// --- Practice & Quiz ---

export interface CardOut {
  id: number;
  front: string;
}

export interface CardBackResponse {
  back: string;
}

export interface RateCardResponse {
  next_due: string;
}

export interface QuizQuestion {
  mcq_id: number;
  question: string;
  options: string[];
}

export interface AnswerOutcome {
  correct: boolean;
  correct_index: number;
  explanation: string;
  already_answered: boolean;
}

// --- Progress & Planner ---

export interface SleepPattern {
  text: string;
  days_low: number;
  days_high: number;
  diff_points: number;
}

export interface WeekProgress {
  minutes_by_goal: Record<string, number>;
  targets: Record<string, number>;
  streak_days: number;
  quiz_accuracy: number | null;
  cards_reviewed: number;
  pattern: SleepPattern | null;
}

export interface CheckinPayload {
  sleep_band?: number;
  energy?: number;
  mood?: number;
  sleep?: number;
}

export interface StudySessionOut {
  id: number;
  goal: Goal | string;
  topic: string;
  started_at: string;
  ended_at?: string | null;
  minutes?: number | null;
}

// --- World Economy ---

export interface SeriesOut {
  series: string;
  label: string;
  unit: string;
  kind: "official_fact" | "manual" | "worldbank";
  points: [string, number][];
  change: string;
}

// --- Exams ---

export interface CoverageCell {
  subject: string;
  topic: string;
  studied_minutes: number;
  revisions_done: number;
  covered: boolean;
  n_sources: number;
  has_source: boolean;
}

export interface PyqOut {
  id: number;
  exam: string;
  year: number;
  paper: string;
  number: number;
  text: string;
  options: string[] | null;
  qtype: string;
  marks: number;
  topic: string | null;
  tag_status: "none" | "suggested" | "confirmed";
}

export interface DrillOut {
  n: number;
  kind: string;
  question: string;
  options: string[];
  answered: boolean;
}

export interface TypingPassage {
  passage: string;
  keys: number;
}

export interface SectionOut {
  name: string;
  score: number;
  max_score: number | null;
}

export interface MockOut {
  id: number;
  exam: string;
  taken_on: string;
  total: number;
  max_total: number | null;
  sections: SectionOut[];
  source: string;
}

export interface CutoffOut {
  exam: string;
  year: number;
  tier: string;
  category: string;
  score: number;
}

export interface MocksResponse {
  mocks: MockOut[];
  cutoffs: CutoffOut[];
}

export interface WeightOut {
  subject: string;
  topic: string;
  weight: number;
  share: number;
  source: string;
  unverified: boolean;
}

export interface CountdownOut {
  exam: string;
  date: string;
  days_left: number;
  final_30: boolean;
}

export interface SourceOut {
  id: number;
  topic: string;
  subject: string;
  kind: string;
  label: string;
  status: "suggested" | "confirmed" | "dismissed";
}

// --- Voice ---

export interface VoiceSessionOut {
  id: number;
  source: string;
  created_at: string;
  duration_s: number;
  status: string;
  kept: boolean;
  words_per_min: number | null;
  fillers_per_min: number | null;
  avg_pronunciation: number | null;
}

export interface VoiceMetricsOut {
  words_per_min: number;
  filler_count: number;
  fillers_per_min: number;
  filler_breakdown: Record<string, number>;
  long_pauses: number;
  avg_sentence_words: number;
  type_token_ratio: number;
  overused: [string, number][];
}

export interface FixOut {
  kind: "grammar" | "pronunciation" | "filler" | "pace" | "vocabulary";
  detail: string;
  example: string;
}

export interface WordScore {
  word: string;
  start_s: number;
  end_s: number;
  score: number;
  flagged: boolean;
}

export interface VoiceReport {
  id: number;
  status: string;
  metrics: VoiceMetricsOut | null;
  fixes: FixOut[];
  words: WordScore[];
  peaks: number[];
  duration_s: number;
  kept: boolean;
  has_audio: boolean;
}

// --- Models ---

export type ModelRole = "worker" | "checker" | "night" | "embed" | "vision";

export interface LoadedModel {
  name: string;
  size_bytes: number;
  size_vram_bytes: number;
}

export interface ModelsStatus {
  roles: Record<string, string>;
  loaded: LoadedModel[];
  ram_total_bytes: number;
  ram_available_bytes: number;
}

export interface GpuStats {
  name: string;
  mem_total: number;
  mem_used: number;
  temp_c: number;
  util_pct: number;
}

export interface RoleAssignment {
  role: string;
  tag: string;
  family: string;
}

export interface ApprovedModel {
  tag: string;
  family: string;
  roles: string[];
  note: string;
  installed: boolean;
}

export interface ModelRegistryOut {
  roles: RoleAssignment[];
  installed: string[] | null;
  approved: ApprovedModel[];
}

export interface ModelChangeOut {
  id: number;
  role: string;
  old_tag: string;
  new_tag: string;
  actor: string;
  reason: string;
  at: string;
  rolled_back: boolean;
}

export interface PendingChange {
  pending_id: number;
  token: string;
  expires_at: string;
  summary: string;
  confirm_text: string;
  test: { id: number; passed: boolean } | null;
}

export interface ChangeOutcome {
  ok: boolean;
  message: string;
  change_id: number | null;
}

export interface PullRequestOut {
  request_id: number;
  message: string;
}

// --- Profile, Settings, Feedback ---

export interface RuleOut {
  id: number;
  mode: string | null;
  field: string;
  value: string;
  status: "proposed" | "active";
  origin: "setup" | "report" | "automatic";
  proposed_at: string;
  approved_at: string | null;
}

export interface MasteryOut {
  topic: string;
  level: string;
  quiz_accuracy: number | null;
  stability_days: number | null;
  reviews: number;
}

export interface WeightOut2 {
  kind: string;
  key: string;
  value: number;
  floor: number | null;
}

export interface LikedExampleOut {
  id: number;
  mode: string;
  question: string;
  answer: string;
}

export interface ChangeOut {
  id: number;
  kind: string;
  key: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  automatic: boolean;
  at: string;
  undone: boolean;
}

export interface ReportOut {
  id: number;
  week_start: string;
  text: string;
  sent_at: string | null;
}

export interface ProfileResponse {
  rules: RuleOut[];
  mastery: MasteryOut[];
  weights: WeightOut2[];
  liked_examples: LikedExampleOut[];
  changes: ChangeOut[];
  reports: ReportOut[];
}

export interface UserSettings {
  briefing_time: string;
  sections: Section[];
  verified_only_default: boolean;
  exam_priority: Goal[];
  exam_dates: Record<string, string>;
  weekly_targets_min: Record<string, number>;
}

export type FeedbackTargetKind =
  | "digest_item"
  | "answer"
  | "summary"
  | "chapter_summary"
  | "card"
  | "mcq"
  | "voice";

export type FeedbackSignal =
  | "up"
  | "down"
  | "wrong"
  | "wrong_source"
  | "too_long"
  | "too_shallow"
  | "not_relevant"
  | "more_like_this"
  | "too_easy"
  | "too_hard"
  | "off_syllabus"
  | "bad_card"
  | "wrong_key"
  | "not_a_mistake"
  | "simpler"
  | "give_example";

export interface FeedbackRequest {
  kind: FeedbackTargetKind;
  target_id: number;
  signal: FeedbackSignal;
}

export interface FeedbackResponse {
  result: "recorded" | "duplicate" | "ignored" | "rate_limited";
}

// --- Security ---

export interface AlertOut {
  level: "critical" | "warning" | "info";
  source: string;
  rule: string;
  service: string | null;
  summary: string;
  at: string;
}

export interface HeartbeatOut {
  last_sent: string | null;
  critical_24h: number;
  warnings_24h: number;
}

// --- Jarvis ---

export type JarvisDevice = "mac" | "phone" | "server";

export interface JarvisSessionOut {
  session_id: number;
}

export interface JarvisTurnReply {
  turn_id: number;
  say: string;
  slow?: boolean;
  ticket_id?: number | null;
  ticket_token?: string | null;
  action?: string | null;
  awaiting_tap?: boolean;
  transcript?: string | null;
  audio_b64?: string | null;
  audio_mime?: string | null;
}

export interface JarvisConfirmOut {
  outcome: string;
  say: string | null;
}

export interface JarvisGreetingOut {
  greeting: Record<string, unknown>;
  text: string;
  speak: boolean;
}

export interface JarvisWriteOut {
  write_id: number;
  summary: string;
  status: string;
  at: string;
  tap_by: string | null;
  can_undo: boolean;
}
