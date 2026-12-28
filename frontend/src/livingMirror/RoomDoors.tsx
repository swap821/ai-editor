import { doorSays, useJobs } from '../workbench/jobsNow';
import { useBesideViewport } from './beingRest';
import './RoomDoors.css';

/** The rooms that stand in front (plan of 28 December 2026). About you, Proof, Health and the
 *  Workshop come here when they are built; until then Expert's Workspaces menu has them. */
const ROOMS = [['jobs', 'Jobs'], ['files', 'Files']] as const;

/**
 * The closed rooms at the right of the resting page: a point and a name for each on one faint
 * nerve, and under Jobs the one thing that matters there now. Without a door nobody in Guided
 * could open a room at all. A window too narrow for work beside the conversation has none.
 */
export function RoomDoors({ onOpen }: { onOpen: (id: string, title: string, trigger: HTMLElement) => void }) {
  const roomForWork = useBesideViewport();
  const jobs = useJobs();
  if (!roomForWork) return null;
  const says = doorSays(jobs);
  return <nav className="lm-doors" aria-label="Rooms">
    {ROOMS.map(([id, title]) => {
      const line = id === 'jobs' ? says : null;
      return <button key={id} type="button" className="lm-door" data-tone={line?.tone}
        onClick={(event) => onOpen(id, title, event.currentTarget)}>
        <span className="lm-door__name">{title}</span>
        {line ? <span className="lm-door__says">{line.text}</span> : null}
      </button>;
    })}
  </nav>;
}
