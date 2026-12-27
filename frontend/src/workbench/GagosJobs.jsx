import { useEffect, useRef, useState } from 'react';
import { fetchJobs, takeBack } from './jobs';
import './GagosJobs.css';

const WHILE_ONE_RUNS_MS = 5_000;
const OTHERWISE_MS = 60_000;
/** A writer has not taken it yet. */
const CAN_BE_TAKEN_BACK = ['waiting', 'council'];

/**
 * The operator's jobs for GAGOS itself, and how far each one is. They run in GAGOS's
 * hour, not in this page: close it and open it again, and they still stand here.
 *
 * @param {{ asked: number }} props `asked` changes when there may be news.
 */
export function GagosJobs({ asked }) {
  const [jobs, setJobs] = useState([]);
  const [looks, setLooks] = useState(0);
  const running = useRef(false);

  useEffect(() => {
    let timer = null;
    let gone = false;
    const look = async () => {
      const told = await fetchJobs();
      if (gone) return;
      if (told) {
        running.current = told.some((job) => !job.over);
        setJobs(told);
      }
      timer = setTimeout(look, running.current ? WHILE_ONE_RUNS_MS : OTHERWISE_MS);
    };
    void look();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [asked, looks]);

  if (jobs.length === 0) return null;
  return (
    <ul className="gagos-jobs" aria-label="Your jobs">
      {jobs.map((job) => (
        <li key={job.id} className="gagos-jobs__job" data-station={job.station}>
          <span className="gagos-jobs__words">{job.job}</span>
          <span className="gagos-jobs__stand" role="status">{job.text}</span>
          {job.pr_url ? (
            <a className="gagos-retry" href={job.pr_url} target="_blank" rel="noreferrer">See the change</a>
          ) : null}
          {CAN_BE_TAKEN_BACK.includes(job.station) ? (
            <button type="button" className="gagos-retry" aria-label={`Take it back: ${job.job}`}
              onClick={async () => { await takeBack(job.id); setLooks((n) => n + 1); }}>Take it back</button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
