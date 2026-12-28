// GAGOS's jobs and its questions as they stand now. The card above the writing line, the
// door at the right and the room Jobs all tell of them: the page asks once for the three.
import { useSyncExternalStore } from 'react';
import { getSovereignStatus, subscribeSovereignStatus } from '../superbrain/lib/sovereignIdentity';
import { SIGNED_OUT, fetchJobs } from './jobs';

const SOON_MS = 5_000;
const LATER_MS = 60_000;
const NOTHING_YET = { known: false, signedOut: false, jobs: [], questions: [] };

let now = NOTHING_YET;
let timer;
let turn = 0;
let stopWatching = () => {};
const readers = new Set();

/** Whether GAGOS works on this job at this moment. */
export const works = ({ station }) => ['council', 'writer', 'tests', 'review', 'delivery'].includes(station);

/** Whether news may come any moment. A goal that begins only in January has none till then. */
const moves = ({ over, station, asked }) => !over && !(asked === 'me' && station === 'waiting');

/** Look at once: there may be news. */
export async function lookAtJobs() {
  const mine = ++turn;
  clearTimeout(timer);
  const told = await fetchJobs();
  if (mine !== turn) return;
  // GAGOS starts anew, or the line is cut: what was known stays, and the next look comes soon.
  if (told === SIGNED_OUT) now = { ...now, signedOut: true };
  else if (told) now = { ...told, known: true, signedOut: false };
  readers.forEach((changed) => changed());
  const soon = now.jobs.some(moves) || !(now.known || now.signedOut);
  timer = setTimeout(lookAtJobs, soon ? SOON_MS : LATER_MS);
}

function subscribe(changed) {
  readers.add(changed);
  if (readers.size === 1) {
    void lookAtJobs();
    let signedIn = getSovereignStatus().sessionActive;
    stopWatching = subscribeSovereignStatus(({ sessionActive }) => {
      if (sessionActive !== signedIn) void lookAtJobs();
      signedIn = sessionActive;
    });
  }
  return () => {
    readers.delete(changed);
    if (readers.size > 0) return;
    stopWatching();
    clearTimeout(timer);
    turn += 1; // an answer still on its way is for nobody
    now = NOTHING_YET;
  };
}

/** The jobs, newest first, and the questions that wait for the operator's word. */
export const useJobs = () => useSyncExternalStore(subscribe, () => now, () => NOTHING_YET);

const SEEN = 'gagos.jobs.seen';

function seenJobs() {
  try {
    return JSON.parse(localStorage.getItem(SEEN)) ?? {};
  } catch {
    return {};
  }
}

/** The operator has seen in the room how these jobs stand. */
export function rememberJobs(jobs) {
  try {
    localStorage.setItem(SEEN, JSON.stringify(Object.fromEntries(jobs.map(({ id, station }) => [id, station]))));
  } catch {
    // Without a store the door tells it once more. Nothing is lost.
  }
}

const count = (n, one, many) => (n === 1 ? one : many.replace('#', String(n)));

/** The short line under the door: the one thing about the jobs that matters most now. */
export function doorSays({ jobs, questions }) {
  const seen = seenJobs();
  const at = (station) => jobs.filter((job) => job.station === station);
  const news = (station) => at(station).filter(({ id }) => seen[id] !== station).length;
  const merges = at('ready').length;
  if (questions.length) return { tone: 'yours', text: count(questions.length + merges, '1 waits for you', '# wait for you') };
  if (merges) return { tone: 'done', text: count(merges, '1 waits for your merge', '# wait for your merge') };
  const failed = news('failed');
  if (failed) return { tone: 'yours', text: count(failed, "1 didn't work", "# didn't work") };
  const running = jobs.filter(works).length;
  if (running) return { tone: 'works', text: count(running, "I'm working on 1", "I'm working on #") };
  const merged = news('merged');
  if (merged) return { tone: 'done', text: count(merged, '1 is part of me now', '# are part of me now') };
  const later = at('waiting').length;
  return later ? { tone: 'later', text: count(later, '1 begins later', '# begin later') } : null;
}

/** What the room begins with: what waits for the operator, then what GAGOS works on. */
export function roomSays({ jobs, questions }) {
  const merges = jobs.filter(({ station }) => station === 'ready').length;
  const running = jobs.filter(works).length;
  const says = [
    questions.length && count(questions.length, 'One question waits for you.', '# questions wait for you.'),
    merges && count(merges, 'One change waits for your merge.', '# changes wait for your merge.'),
    jobs.length && !questions.length && !merges && 'Nothing waits for you.',
    running && count(running, "I'm working on one job.", "I'm working on # jobs."),
  ].filter(Boolean);
  return says.join(' ') || 'No open jobs.';
}

const RANK = ['delivery', 'review', 'tests', 'writer', 'council', 'ready', 'waiting', 'failed', 'merged', 'withdrawn'];

/** First the job in work, which the being's nerve leads to, then what is done, then the rest. */
export const inOrder = (jobs) => jobs.toSorted((a, b) => RANK.indexOf(a.station) - RANK.indexOf(b.station));
