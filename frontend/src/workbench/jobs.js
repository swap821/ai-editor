// "Make it a job" for GAGOS itself (plan step 18, 2026-12-27): the words go to GAGOS's
// scout, and what they mean goes through its own stations to a pull request. Until then
// they went to a model in a copy of GAGOS from October, and what it changed led nowhere.
import { API_BASE } from '../config';
import { sendGuardedCommand } from '../livingMirror/commands';

/** The scout reads the list of GAGOS's files and looks into the code up to three times. */
const SCOUT_MS = 300_000;
const NO_JOB = 'I could not find out whether your job began. If it did, it stands among your jobs.';

/**
 * What becomes of the operator's words. `null`: they are not about GAGOS itself.
 *
 * @param {string} words
 * @returns {Promise<{ kind: string, text: string, id?: string, extra?: Record<string, unknown> } | null>}
 */
export async function askForJob(words) {
  const { status, httpStatus, data, message } = await sendGuardedCommand('/api/gagos/jobs', { words }, SCOUT_MS);
  if (status === 'accepted') return data.kind === 'outside' ? null : { kind: data.kind, text: data.text, id: data.id };
  if (httpStatus === 401) {
    return { kind: 'failed', text: 'You are signed out, so I did not begin.', extra: { operatorSessionRequired: true } };
  }
  if (httpStatus === 403) {
    return { kind: 'failed', text: 'This needs your key first, so I did not begin.', extra: { reauthenticationRequired: true } };
  }
  return { kind: 'failed', text: typeof data?.detail === 'string' ? data.detail : status === 'rejected' ? message : NO_JOB };
}

/** Why an answer did not count, in words that say what to do. */
export function whyNot({ httpStatus, message }) {
  if (httpStatus === 404 || httpStatus === 409) return 'This was already answered.';
  if (httpStatus === 401) return 'You are signed out. Sign in, then answer again.';
  if (httpStatus === 403) return 'This needs your key. In Sovereign Bond, enter it and choose Rotate session, then answer again.';
  return message;
}

/**
 * The operator's word on a goal GAGOS asked about.
 *
 * @param {string} id
 * @param {'let' | 'cancel'} choice
 * @returns {Promise<{ said?: string, refused?: string }>}
 */
export async function answerGoal(id, choice) {
  const result = await sendGuardedCommand(`/api/gagos/tasks/${encodeURIComponent(id)}/${choice}`, {});
  if (result.status !== 'accepted') return { refused: whyNot(result) };
  // GAGOS says itself when it begins: until 8 January its own work rests.
  return { said: choice === 'let' ? ['You said yes.', result.data?.says].filter(Boolean).join(' ') : 'You said no. I leave it.' };
}

/** A job no writer has taken yet can be taken back. Whether it was. */
export async function takeBack(id) {
  const { status } = await sendGuardedCommand(`/api/gagos/tasks/${encodeURIComponent(id)}/cancel`, {});
  return status === 'accepted';
}

/** Nobody is signed in, so nothing is told of the jobs. */
export const SIGNED_OUT = 'signed out';

/** What waits for the operator's word, and how far each job is, the newest first; null
 *  when GAGOS cannot be asked now. */
export async function fetchJobs() {
  try {
    const response = await fetch(`${API_BASE}/api/gagos/jobs`, { credentials: 'include' });
    if (response.status === 401 || response.status === 403) return SIGNED_OUT;
    const { jobs, questions = [] } = response.ok ? await response.json() : {};
    return Array.isArray(jobs) ? { jobs, questions } : null;
  } catch {
    return null;
  }
}

/** The answer to a question about a job, with what it answers: the scout has no memory. */
export function withTheQuestion({ words, question }, answer) {
  return `${words}\n(You asked: ${question}\nMy answer: ${answer})`;
}
