import { useEffect, useRef } from 'react';
import { takeBack } from './jobs';
import { lookAtJobs, useJobs } from './jobsNow';
import './GagosJobs.css';

/** A writer has not taken it yet. */
const CAN_BE_TAKEN_BACK = ['waiting', 'council'];

/**
 * The operator's jobs for GAGOS itself, and how far each one is. They run in GAGOS's
 * hour, not in this page: close it and open it again, and they still stand here. On a wide
 * window the door at the right and the room Jobs tell it instead (RoomDoors.css).
 *
 * @param {{ asked: number }} props `asked` changes when there may be news.
 */
export function GagosJobs({ asked }) {
  const { jobs, signedOut } = useJobs();
  const before = useRef(asked);
  useEffect(() => {
    if (before.current !== asked) void lookAtJobs();
    before.current = asked;
  }, [asked]);

  if (jobs.length === 0) return null;
  return (
    <ul className="gagos-jobs" aria-label="Your jobs">
      {signedOut ? <li role="status">Sign in to see how far your jobs are.</li> : jobs.map((job) => (
        <li key={job.id} className="gagos-jobs__job" data-station={job.station}>
          <span className="gagos-jobs__words">{job.job}</span>
          <span className="gagos-jobs__stand" role="status">{job.text}</span>
          {job.pr_url ? (
            <a className="gagos-retry" href={job.pr_url} target="_blank" rel="noreferrer">See the change</a>
          ) : null}
          {CAN_BE_TAKEN_BACK.includes(job.station) ? (
            <button type="button" className="gagos-retry" aria-label={`Take it back: ${job.job}`}
              onClick={async () => { await takeBack(job.id); void lookAtJobs(); }}>Take it back</button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
