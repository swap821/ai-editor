import { useCallback, useEffect, useState } from 'react';
import { answerFactProposal, fetchPendingFacts } from '../superbrain/lib/aiosAdapter';
import './WaitingSentences.css';

/** What GAGOS may remember about its operator is a whole sentence of theirs. Anything
 *  else it noticed itself is shown with all its parts. */
function sentenceOf({ subject, predicate, object }) {
  return subject.startsWith('operator') ? object : `${subject} ${String(predicate).replace(/_/g, ' ')} ${object}`;
}

/** Who may ever read a sentence about the operator, once they said yes to it. */
const WHERE_IT_GOES = {
  operator: 'May go along when you ask Claude or Codex.',
  'operator-private': 'Never leaves this laptop.',
};

function whyNot({ httpStatus, message }) {
  if (httpStatus === 409) return 'This contradicts something GAGOS already knows about you. The sentence stays here.';
  if (httpStatus === 401) return 'You are signed out. Sign in, then answer again.';
  if (httpStatus === 403) return 'This needs your key. In Sovereign Bond, enter it and choose Rotate session, then answer again.';
  if (httpStatus === 404) return 'This sentence was already answered.';
  return message;
}

/** Every sentence that waits for the operator's yes, in one list: in the conversation
 *  where GAGOS asks for it, and in the card of what it knows about them. */
export function WaitingSentences({ onAnswered = undefined, className = '' }) {
  const [waiting, setWaiting] = useState([]);
  const [busy, setBusy] = useState(null);
  const [notice, setNotice] = useState('');
  const [answered, setAnswered] = useState(false);
  // The oldest first: the backend lists the newest first.
  const load = useCallback(() => fetchPendingFacts().then((list) => setWaiting([...list].sort((a, b) => a.id - b.id))), []);
  useEffect(() => { void load(); }, [load]);

  const answer = async (id, choice) => {
    setBusy(id);
    setNotice('');
    const result = await answerFactProposal(id, choice);
    if (result.status === 'accepted') setAnswered(true);
    else setNotice(whyNot(result));
    await load();
    setBusy(null);
    if (result.status === 'accepted') onAnswered?.();
  };

  if (waiting.length === 0 && !notice) {
    return answered ? <p className="waiting-sentences__notice" role="status">All answered. I remember what you said yes to.</p> : null;
  }
  return (
    <section className={`waiting-sentences ${className}`} aria-label="Sentences waiting for your yes">
      <h3>Waiting for your yes ({waiting.length})</h3>
      {notice ? <p className="waiting-sentences__notice" role="alert">{notice}</p> : null}
      <ul>
        {waiting.map((fact) => (
          <li key={fact.id} className="waiting-sentences__item">
            <span>
              {sentenceOf(fact)}
              {WHERE_IT_GOES[fact.subject] ? <small>{WHERE_IT_GOES[fact.subject]}</small> : null}
            </span>
            <span className="waiting-sentences__answers">
              <button type="button" disabled={busy !== null} aria-label={`Yes: ${sentenceOf(fact)}`} onClick={() => answer(fact.id, 'approve')}>Yes</button>
              <button type="button" disabled={busy !== null} aria-label={`No: ${sentenceOf(fact)}`} onClick={() => answer(fact.id, 'reject')}>No</button>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
