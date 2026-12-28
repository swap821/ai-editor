import { useEffect, useRef, useState } from 'react';
import { NERVE_DOCK_MOVED } from '../livingMirror/being/workspaceConnection';
import { answerGoal, takeBack } from './jobs';
import { inOrder, lookAtJobs, rememberJobs, roomSays, useJobs, works } from './jobsNow';
import './JobsRoom.css';

/** The stations on a job's way: done, being done, still to come. */
const WAY = [
  ['council', 'Weighed', 'Weighing', 'Weigh'],
  ['writer', 'Written', 'Writing', 'Write'],
  ['tests', 'Tested', 'Testing', 'Test'],
  ['review', 'Reviewed', 'Reviewing', 'Review'],
  ['delivery', 'On GitHub', 'Delivering', 'Deliver'],
];
const STANDS = {
  waiting: ['later', 'Not begun yet'],
  ready: ['done', 'Done, waits for your merge'],
  merged: ['done', 'Merged'],
  failed: ['yours', "It didn't work"],
  withdrawn: ['later', 'You took it back'],
};
const NOTHING_CHANGES = 'Nothing in me changes before you merge it.';

/** Its first sentence tells what a job is about; the rest waits behind "All of it". As long
 *  as in GAGOS's questions (_ASKED in aios/application/observability/brief.py). */
const AT_MOST = 180;

function inShort(text) {
  const whole = String(text ?? '').trim();
  const sentence = /^[\s\S]*?[.!?](?=\s|$)/.exec(whole)?.[0] ?? whole;
  const first = sentence.length > AT_MOST ? `${sentence.slice(0, AT_MOST - 1).trimEnd()}\u2026` : sentence;
  return { first, whole, more: first !== whole };
}

function where(files = []) {
  const names = files.map((file) => file.split('/').at(-1));
  return names.length === 0 ? '' : names.length > 2 ? `In ${names.length} files.` : `In ${names.join(' and ')}.`;
}

/** What can be done about a job, in one row. All of its words unfold under the row, so that
 *  the button stays under the hand that pressed it. */
function Acts({ about, text = '', files = [], children }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <p className="job__acts">
        {children}
        {text ? <button type="button" className="job__link job__link--quiet" aria-expanded={open} aria-label={`All of it: ${about}`} onClick={() => setOpen(!open)}>All of it</button> : null}
      </p>
      {open ? <p className="job__whole">{text}{files.length > 0 ? <span>{files.join(', ')}</span> : null}</p> : null}
    </>
  );
}

function Way({ station, docks }) {
  const at = WAY.findIndex(([name]) => name === station);
  return (
    <ol className="job__way" aria-label="How far it is" style={{ '--done': at + 1 }}>
      <li>{docks ? <i data-nerve-dock="" aria-hidden="true" /> : null}Asked</li>
      {WAY.map(([name, done, doing, next], index) => (
        <li key={name} data-step={index === at ? 'now' : index > at ? 'next' : undefined} aria-current={index === at ? 'step' : undefined}>
          {index < at ? done : index === at ? doing : next}
        </li>
      ))}
    </ol>
  );
}

function Job({ job, docks, onBack }) {
  const [busy, setBusy] = useState(false);
  const back = async () => { setBusy(true); setBusy(await onBack(job)); };
  const running = works(job);
  const allowed = job.asked === 'me' && job.station === 'waiting';
  const [tone, stands] = running ? ['works', "I'm working on it"] : allowed ? ['later', 'You said yes'] : STANDS[job.station] ?? ['later', 'On its way'];
  const { first, whole, more } = inShort(job.job);
  const ready = job.station === 'ready';
  const early = job.station === 'waiting' || job.station === 'council';
  const says = ready ? `It passed its tests and its review. ${NOTHING_CHANGES}` : job.station === 'withdrawn' ? '' : job.text;
  return (
    <li className="job" data-tone={tone}>
      <p className="job__state">{stands}</p>
      <h3 className="job__title">{first}</h3>
      {running ? <Way station={job.station} docks={docks} /> : null}
      <p className="job__fact">{[where(job.files), says].filter(Boolean).join(' ')}</p>
      {job.pr_url || early || more ? (
        <Acts about={first} text={more ? whole : ''} files={job.files}>
          {job.pr_url ? <a className="job__link" href={job.pr_url} target="_blank" rel="noreferrer" aria-label={`See the change: ${first}`}>See the change</a> : null}
          {early ? <button type="button" className="job__link" disabled={busy} aria-label={`Take it back: ${first}`} onClick={back}>Take it back</button> : null}
        </Acts>
      ) : null}
    </li>
  );
}

function Question({ question, docks, onSaid }) {
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState('');
  const answer = async (choice) => {
    setBusy(true);
    setRefused('');
    const { said, refused: why } = await answerGoal(question.id, choice);
    // It counts. The buttons stay shut until the question is gone: a second press would
    // say the opposite, and GAGOS would believe it.
    if (said) { onSaid(said); return; }
    setBusy(false);
    setRefused(why);
  };
  return (
    <li className="job" data-tone="yours">
      {docks ? <i data-nerve-dock="" aria-hidden="true" /> : null}
      <p className="job__state">Waits for your yes</p>
      <h3 className="job__title">{question.text}</h3>
      <p className="job__fact">{NOTHING_CHANGES}</p>
      <Acts about={question.text} text={question.text.endsWith(question.detail) ? '' : question.detail}>
        <button type="button" className="job__say" disabled={busy} aria-label={`Yes, do it: ${question.text}`} onClick={() => answer('let')}>Yes, do it</button>
        <button type="button" className="job__say" disabled={busy} aria-label={`No, leave it: ${question.text}`} onClick={() => answer('cancel')}>No, leave it</button>
      </Acts>
      {refused ? <p role="alert">{refused}</p> : null}
    </li>
  );
}

/**
 * What waits for the operator's word, what GAGOS works on and what is done: one point on
 * the room's nerve for each. The being's nerve runs on into the job it works on.
 */
export default function JobsRoom() {
  const now = useJobs();
  const [said, setSaid] = useState(null);
  const saidLine = useRef(null);
  const page = useRef(null);
  const { jobs, questions, known, signedOut } = now;

  useEffect(() => { if (known) rememberJobs(jobs); }, [known, jobs]);
  // The button they pressed is gone with the question. What GAGOS says to it takes the keyboard.
  useEffect(() => { if (said) saidLine.current?.focus(); }, [said]);
  // Where the job stands that the being's nerve leads to: anew with the jobs and with every new height.
  useEffect(() => { window.dispatchEvent(new Event(NERVE_DOCK_MOVED)); }, [now]);
  useEffect(() => {
    const observer = typeof ResizeObserver === 'function'
      ? new ResizeObserver(() => window.dispatchEvent(new Event(NERVE_DOCK_MOVED))) : null;
    observer?.observe(page.current);
    return () => observer?.disconnect();
  }, []);

  const tell = (words) => { setSaid({ words }); void lookAtJobs(); }; // anew each time, the same words too
  const back = async (job) => {
    const taken = await takeBack(job.id);
    tell(taken ? 'I leave it.' : 'I have begun on it already, or I could not be reached. This is how it stands:');
    return taken;
  };
  const list = inOrder(jobs);
  const working = list.find(works);
  const empty = known && !signedOut && list.length === 0 && questions.length === 0;

  return (
    <div className="jobs-room" ref={page}>
      <p className="jobs-room__now" role="status">
        {signedOut ? 'Sign in, and I show you your jobs.' : known ? roomSays(now) : "I'm looking at my jobs."}
      </p>
      <p className="jobs-room__said" role="status" tabIndex={-1} ref={saidLine}>{said?.words}</p>
      {signedOut ? null : (
        <ol className="jobs-room__list" aria-label="Jobs">
          {questions.map((question, index) => (
            <Question key={question.id} question={question} docks={!working && index === 0} onSaid={tell} />
          ))}
          {list.map((job) => <Job key={job.id} job={job} docks={job === working} onBack={back} />)}
        </ol>
      )}
      {known && !signedOut ? (
        <div className="jobs-room__new">
          {empty ? <p>Tell me what you want changed in me, in your own words. Then choose &ldquo;Make it a job&rdquo;.</p> : null}
          <button type="button" onClick={() => document.querySelector('[aria-label="Talk to GAGOS"]')?.focus()}>Give me a job</button>
        </div>
      ) : null}
    </div>
  );
}
