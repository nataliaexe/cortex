/**
 * Cliente HTTP do backend Cortex.
 */

const BASE = '/api';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(BASE + path, init);
  if (!r.ok) {
    const detail = await r.text();
    throw new Error(`${r.status}: ${detail}`);
  }
  if (r.status === 204) return undefined as T;
  return r.json();
}

// ---------- health / providers ----------

export interface ProviderStatus {
  name: string;
  enabled: boolean;
  available: boolean;
  reason: string;
}

export const fetchHealth = () => request<{ status: string; version: string; providers_available: string[] }>('/health');
export const fetchProviders = () => request<ProviderStatus[]>('/providers');

// ---------- sessions / messages ----------

export interface Session {
  id: string;
  created_at: string;
  updated_at: string;
  title: string | null;
  metadata: Record<string, unknown>;
}

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
  metadata: Record<string, unknown>;
}

export const fetchSessions = () => request<Session[]>('/sessions');
export const fetchMessages = (sessionId: string) => request<Message[]>(`/sessions/${sessionId}/messages`);

// ---------- projects ----------

export interface Project {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
}

export const fetchProjects = () => request<Project[]>('/projects');

// ---------- chat ----------

export interface ChatResponse {
  session_id: string;
  text: string;
  provider: string;
  model: string;
  was_multi_intent: boolean;
  tool_calls: ToolCall[];
  dry_runs_pending: DryRun[];
}

export interface ToolCall {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  output: string;
  error: string | null;
}

export interface DryRun {
  tool: string;
  description: string;
  impact: string;
}

export interface ChatRequest {
  message: string;
  session_id?: string;
  project_id?: string;
  mode?: string;
  auto_confirm?: boolean;
  stream?: boolean;
}

export interface StreamCallbacks {
  onSession?: (sessionId: string) => void;
  onPlan?: (steps: PlanStep[]) => void;
  onDecision?: (data: DecisionEvent) => void;
  onToolResult?: (data: ToolCall) => void;
  onToken?: (text: string) => void;
  onDone?: (data: ChatResponse) => void;
  onError?: (message: string) => void;
}

export interface PlanStep {
  description: string;
  tool: string | null;
  done: boolean;
}

export interface DecisionEvent {
  tool?: string;
  decision?: string;
  reason?: string;
  critic_approved?: boolean;
  critic_reason?: string;
}

export function streamChat(payload: ChatRequest, callbacks: StreamCallbacks): () => void {
  const controller = new AbortController();

  (async () => {
    try {
      const r = await fetch(BASE + '/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });

      if (!r.ok) {
        const detail = await r.text();
        callbacks.onError?.(`HTTP ${r.status}: ${detail}`);
        return;
      }

      if (!r.body) {
        callbacks.onError?.('sem corpo na resposta');
        return;
      }

      const reader = r.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let idx: number;
        while ((idx = buffer.indexOf('\n\n')) !== -1) {
          const raw = buffer.slice(0, idx);
          buffer = buffer.slice(idx + 2);
          parseSseEvent(raw, callbacks);
        }
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        callbacks.onError?.((e as Error).message);
      }
    }
  })();

  return () => controller.abort();
}

function parseSseEvent(raw: string, cb: StreamCallbacks) {
  const lines = raw.split('\n');
  let event = '';
  let data = '';
  for (const line of lines) {
    if (line.startsWith('event: ')) event = line.slice(7).trim();
    else if (line.startsWith('data: ')) data += line.slice(6);
  }
  if (!event || !data) return;

  let parsed: any;
  try { parsed = JSON.parse(data); } catch { return; }

  switch (event) {
    case 'session': cb.onSession?.(parsed.session_id); break;
    case 'plan': cb.onPlan?.(parsed.steps || []); break;
    case 'decision': cb.onDecision?.(parsed); break;
    case 'tool_result': cb.onToolResult?.(parsed); break;
    case 'token': cb.onToken?.(parsed.text || ''); break;
    case 'done': cb.onDone?.(parsed); break;
    case 'error': cb.onError?.(parsed.message || 'erro'); break;
  }
}

// ---------- calendar ----------

export interface CalendarEvent {
  id: string;
  title: string;
  description: string | null;
  location: string | null;
  start_at: string;
  end_at: string;
  all_day: boolean;
  source: string;
  recurrence: string;
  recurrence_days: number[] | null;
  recurrence_until: string | null;
  parent_id: string | null;
}

export interface OverlapWarning {
  with_id: string;
  with_title: string;
  with_start: string;
  with_end: string;
}

export interface CreateEventResponse {
  event: CalendarEvent;
  overlaps: OverlapWarning[];
}

export interface CreateEventPayload {
  title: string;
  start: string;
  end?: string;
  duration_minutes?: number;
  description?: string;
  location?: string;
  recurrence?: string;
  recurrence_days?: number[];
  recurrence_until?: string;
}

export const fetchCalendarEvents = (range: string = 'semana') =>
  request<CalendarEvent[]>(`/calendar/events?range=${encodeURIComponent(range)}`);

export const createCalendarEvent = (payload: CreateEventPayload) =>
  request<CreateEventResponse>('/calendar/events', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

export const deleteCalendarEvent = (id: string) =>
  request<void>(`/calendar/events/${id}`, { method: 'DELETE' });

export const syncCalendar = (daysAhead = 30) =>
  request<{ inserted: number; updated: number; total: number }>(`/calendar/sync?days_ahead=${daysAhead}`, { method: 'POST' });

// ---------- notes ----------

export interface Note {
  id: string;
  title: string | null;
  content: string;
  tags: string | null;
  created_at: string;
  updated_at: string;
  project_id: string | null;
}

export const fetchNotes = (params: { limit?: number; search?: string; tag?: string } = {}) => {
  const qs = new URLSearchParams();
  if (params.limit) qs.set('limit', String(params.limit));
  if (params.search) qs.set('search', params.search);
  if (params.tag) qs.set('tag', params.tag);
  const suffix = qs.toString() ? `?${qs}` : '';
  return request<Note[]>(`/notes${suffix}`);
};

export const createNote = (payload: { content: string; title?: string; tags?: string[] }) =>
  request<Note>('/notes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

export const deleteNote = (id: string) =>
  request<void>(`/notes/${id}`, { method: 'DELETE' });

// ---------- memory ----------

export interface EpisodicEntry {
  id: string;
  session_id: string;
  ts: string;
  summary: string;
  content: string;
  tags: string | null;
  importance: number;
  project_id: string | null;
}

export interface SemanticEntry {
  id: string;
  key: string;
  value: string;
  source: string | null;
  confidence: number;
  updated_at: string;
  project_id: string | null;
}

export interface MemoryStats {
  [key: string]: number;
}

export const fetchEpisodic = (limit = 50, projectId?: string) => {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (projectId) qs.set('project_id', projectId);
  return request<EpisodicEntry[]>(`/memory/episodic?${qs}`);
};

export const fetchSemantic = (limit = 100, projectId?: string) => {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (projectId) qs.set('project_id', projectId);
  return request<SemanticEntry[]>(`/memory/semantic?${qs}`);
};

export const fetchMemoryStats = () => request<MemoryStats>('/memory/stats');

// ---------- audit ----------

export interface AuditEntry {
  id: string;
  ts: string;
  tool: string;
  args: Record<string, unknown>;
  decision: string;
  reason: string | null;
  result: string | null;
  session_id: string | null;
  project_id: string | null;
}

export const fetchAudit = (params: {
  limit?: number;
  decision?: string;
  tool?: string;
} = {}) => {
  const qs = new URLSearchParams();
  if (params.limit) qs.set('limit', String(params.limit));
  if (params.decision) qs.set('decision', params.decision);
  if (params.tool) qs.set('tool', params.tool);
  const suffix = qs.toString() ? `?${qs}` : '';
  return request<AuditEntry[]>(`/audit${suffix}`);
};

// ---------- voice ----------

export interface TranscribeResponse {
  text: string;
  language: string;
  backend: string;
  duration: number;
}

export async function transcribeAudio(
  blob: Blob,
  language: string = 'pt',
): Promise<TranscribeResponse> {
  const form = new FormData();
  // nome de arquivo com extensao
  form.append('audio', blob, 'audio.webm');
  form.append('language', language);

  const r = await fetch('/api/voice/transcribe', {
    method: 'POST',
    body: form,
  });
  if (!r.ok) {
    const detail = await r.text();
    throw new Error(`transcribe ${r.status}: ${detail}`);
  }
  return r.json();
}

export async function synthesizeSpeech(
  text: string,
  voice: string = 'pt-BR-faber',
): Promise<Blob> {
  const r = await fetch('/api/voice/synthesize', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, voice }),
  });
  if (!r.ok) {
    const detail = await r.text();
    throw new Error(`synthesize ${r.status}: ${detail}`);
  }
  return r.blob();
}

// ---------- personal assistant ----------

export interface InboxItem {
  id: string;
  content: string;
  kind: string;
  status: string;
  classification: string | null;
  created_at: string;
}

export interface Commitment {
  id: string;
  title: string;
  description: string | null;
  due_date: string | null;
  status: string;
  skip_reason: string | null;
}

export interface Idea {
  id: string;
  title: string;
  description: string | null;
  stage: string;
  codex_project_id: string | null;
}

export interface LearningPlan {
  id: string;
  title: string;
  description: string | null;
  objective: string | null;
  current_stage: string;
  total_minutes_planned: number | null;
  minutes_completed: number;
}

export interface FinanceSummary {
  total_income: number;
  total_expense: number;
  by_category: Record<string, number>;
}

export interface PersistentAlarm {
  id: string;
  time: string;
  label: string | null;
  attempts: number;
  max_attempts: number;
  completed_at: string | null;
  skipped_at: string | null;
}

export interface TodaySummary {
  date: string;
  events: Array<{ id: string; title: string; start_at: string; end_at: string; location: string | null }>;
  commitments_due: Commitment[];
  overdue: Commitment[];
  time_blocks: Array<{ id: string; title: string; scheduled_at: string; duration_minutes: number; status: string }>;
  pending_inbox_count: number;
  seed_ideas: Idea[];
  alarms: PersistentAlarm[];
  focus: FocusTask[];
}

export interface FocusTask {
  id: string;
  day: string;
  position: number;
  title: string;
  done_at: string | null;
}

const jsonRequest = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const fetchToday = () => request<TodaySummary>('/personal/today');
export const setFocus = (day: string, tasks: string[]) => request<FocusTask[]>(`/personal/focus/${day}`, jsonRequest('PUT', { tasks }));
export const toggleFocus = (day: string, position: number, done: boolean) => request<FocusTask[]>(`/personal/focus/${day}/${position}`, jsonRequest('POST', { done }));
export const fetchInbox = (status?: string) => request<InboxItem[]>(`/personal/inbox${status ? `?status=${encodeURIComponent(status)}` : ''}`);
export const createInboxItem = (content: string, kind = 'text') => request<InboxItem>('/personal/inbox', jsonRequest('POST', { content, kind }));
export const archiveInboxItem = (id: string) => request<InboxItem>(`/personal/inbox/${id}/archive`, jsonRequest('POST'));

export const fetchCommitments = (status?: string) => request<Commitment[]>(`/personal/commitments${status ? `?status=${encodeURIComponent(status)}` : ''}`);
export const createCommitment = (payload: { title: string; description?: string; due_date?: string }) => request<Commitment>('/personal/commitments', jsonRequest('POST', payload));
export const completeCommitment = (id: string) => request<{ status: string; id: string }>(`/personal/commitments/${id}/complete`, jsonRequest('POST'));
export const skipCommitment = (id: string, reason?: string) => request<{ status: string; id: string }>(`/personal/commitments/${id}/skip`, jsonRequest('POST', { reason }));

export const fetchIdeas = (stage?: string) => request<Idea[]>(`/personal/ideas${stage ? `?stage=${encodeURIComponent(stage)}` : ''}`);
export const createIdea = (payload: { title: string; description?: string; stage?: string }) => request<Idea>('/personal/ideas', jsonRequest('POST', payload));
export const updateIdea = (id: string, payload: { stage?: string; codex_project_id?: string }) => request<Idea>(`/personal/ideas/${id}`, jsonRequest('PATCH', payload));

export const fetchLearningPlans = () => request<LearningPlan[]>('/personal/learning');
export const createLearningPlan = (payload: { title: string; description?: string; objective?: string; total_minutes_planned?: number }) => request<LearningPlan>('/personal/learning', jsonRequest('POST', payload));
export const createLearningMilestone = (id: string, payload: { title: string; description?: string; target_minutes?: number }) => request(`/personal/learning/${id}/milestones`, jsonRequest('POST', payload));
export const addLearningProgress = (id: string, minutes: number) => request<LearningPlan>(`/personal/learning/${id}/progress`, jsonRequest('POST', { minutes }));

export const fetchTransactions = () => request<Array<{ id: string; amount: number; kind: string; description: string | null; category: string | null; occurred_at: string }>>('/personal/finance');
export const createTransaction = (payload: { amount: number; kind: string; description?: string; category?: string }) => request('/personal/finance', jsonRequest('POST', payload));
export const fetchFinanceSummary = (month?: string) => request<FinanceSummary>(`/personal/finance/summary${month ? `?month=${encodeURIComponent(month)}` : ''}`);

export const fetchPersistentAlarms = () => request<{ alarms: PersistentAlarm[] }>('/alarms/persistent/');
export const fetchPendingAlarms = () => request<{ alarms: PersistentAlarm[] }>('/alarms/persistent/pending');
export const createPersistentAlarm = (time: string, label?: string) => request<PersistentAlarm>(`/alarms/persistent/?time=${encodeURIComponent(time)}${label ? `&label=${encodeURIComponent(label)}` : ''}`, jsonRequest('POST'));
export const completePersistentAlarm = (id: string) => request<{ status: string }>(`/alarms/persistent/${id}/complete`, jsonRequest('POST'));

// ---------- studio: contatos, radar, candidaturas, diario, flashcards, arquivos ----------

export interface Contact {
  id: string;
  name: string;
  organization: string | null;
  context: string | null;
  notes: string | null;
  email: string | null;
  next_step: string | null;
  next_step_due: string | null;
  awaiting_reply_since: string | null;
  last_contact_at: string | null;
  followup_reasons: string[];
}
export interface Interaction { id: string; occurred_at: string; direction: string; channel: string | null; summary: string }
export interface Opportunity {
  id: string; title: string; organization: string | null; deadline: string | null; url: string | null;
  offer: string | null; requirements: string | null; notes: string | null; status: string; source: string | null;
}
export interface Watch { id: string; name: string; url: string; last_checked_at: string | null; last_changed_at: string | null; last_error: string | null }
export interface Snippet { id: string; title: string; category: string | null; language: string; content: string; updated_at: string }
export interface Draft { id: string; program: string; question: string; answer: string; created_at: string }
export interface LabEntry { id: string; project: string; tested: string; result: string | null; next_step: string | null; created_at: string }
export interface Flashcard { id: string; deck: string; front: string; back: string; due_date: string; repetitions: number; lapses: number }
export interface Deck { deck: string; total: number; due: number; new: number; lapses: number }
export interface GeneratedFile { path: string; kind: string; size: number; modified: number }

export const fetchContacts = () => request<{ contacts: Contact[]; followups: number }>('/studio/contacts');
export const createContact = (payload: Partial<Contact> & { name: string }) => request<Contact>('/studio/contacts', jsonRequest('POST', payload));
export const fetchInteractions = (id: string) => request<Interaction[]>(`/studio/contacts/${id}/interactions`);
export const logContact = (id: string, payload: { summary: string; direction: string; channel?: string }) => request<Contact>(`/studio/contacts/${id}/log`, jsonRequest('POST', payload));

export const fetchOpportunities = (status = 'open') => request<Opportunity[]>(`/studio/opportunities?status=${status}`);
export const createOpportunity = (payload: Partial<Opportunity> & { title: string }) => request<Opportunity>('/studio/opportunities', jsonRequest('POST', payload));
export const patchOpportunity = (id: string, payload: { status?: string; deadline?: string }) => request<Opportunity>(`/studio/opportunities/${id}`, jsonRequest('PATCH', payload));
export const fetchWatches = () => request<Watch[]>('/studio/watches');
export const createWatch = (payload: { name: string; url: string }) => request<Watch>('/studio/watches', jsonRequest('POST', payload));
export const deleteWatch = (id: string) => request<{ ok: boolean }>(`/studio/watches/${id}`, { method: 'DELETE' });

export const fetchAnswers = () => request<{ snippets: Snippet[]; drafts: Draft[] }>('/studio/answers');
export const saveAnswer = (payload: { title: string; content: string; category?: string; language?: string }) => request<Snippet>('/studio/answers', jsonRequest('PUT', payload));
export const deleteAnswer = (title: string) => request<{ ok: boolean }>(`/studio/answers/${encodeURIComponent(title)}`, { method: 'DELETE' });

export const fetchLab = () => request<{ entries: LabEntry[]; projects: string[] }>('/studio/lab');
export const createLabEntry = (payload: { project: string; tested: string; result?: string; next_step?: string }) => request<LabEntry>('/studio/lab', jsonRequest('POST', payload));

export const fetchDecks = () => request<Deck[]>('/studio/flashcards/decks');
export const fetchDueCards = (deck?: string) => request<Flashcard[]>(`/studio/flashcards/due${deck ? `?deck=${encodeURIComponent(deck)}` : ''}`);
export const createCard = (payload: { deck: string; front: string; back: string }) => request<Flashcard>('/studio/flashcards', jsonRequest('POST', payload));
export const reviewCard = (id: string, grade: number) => request<Flashcard>(`/studio/flashcards/${id}/review`, jsonRequest('POST', { grade }));

export const fetchFiles = () => request<GeneratedFile[]>('/studio/files');
export const fileUrl = (path: string) => `/api/studio/files/${path.split('/').map(encodeURIComponent).join('/')}`;
