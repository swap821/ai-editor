import { useState } from 'react';
import { sendGuardedCommand } from '../livingMirror/commands';
import { WaitingSentences } from './WaitingSentences';
import './GagosQuestions.css';

const JUDGED = {
  yes: 'Thank you.',
  no: 'Thank you for saying so. What was missing? Write it to me here.',
};

const SAID = {
  let: 'Yes. I do it in one of my next working hours, and you see it before it becomes part of me.',
  cancel: 'No. I leave it.',
};

function whyNot({ httpStatus, message }) {
  if (httpStatus === 404 || httpStatus === 409) return 'This was already answered.';
  if (httpStatus === 401) return 'You are signed out. Sign in, then answer again.';
  if (httpStatus === 403) return 'This needs your key. In Sovereign Bond, enter it and choose Rotate session, then answer again.';
  return message;
}

function Goal({ question }) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [notice, setNotice] = useState('');

  const answer = async (choice) => {
    setBusy(true);
    setNotice('');
    const result = await sendGuardedCommand(`/api/gagos/tasks/${encodeURIComponent(question.id)}/${choice}`, {});
    if (result.status === 'accepted') setSaid(SAID[choice]);
    else setNotice(whyNot(result));
    setBusy(false);
  };

  return (
    <li className="gagos-questions__item">
      <span>{question.text}</span>
      {question.detail && !question.text.endsWith(question.detail) ? (
        <details className="gagos-questions__detail">
          <summary>All of it</summary>
          <p>{question.detail}</p>
        </details>
      ) : null}
      {said ? <span role="status">{said}</span> : (
        <span className="gagos-next">
          <button type="button" className="gagos-retry" disabled={busy} aria-label={`Yes: ${question.text}`} onClick={() => answer('let')}>Yes</button>
          <button type="button" className="gagos-retry" disabled={busy} aria-label={`No: ${question.text}`} onClick={() => answer('cancel')}>No</button>
        </span>
      )}
      {notice ? <span role="alert">{notice}</span> : null}
    </li>
  );
}

function Sentences({ question }) {
  const [shown, setShown] = useState(false);
  return (
    <li className="gagos-questions__item">
      <span>{question.text}</span>
      {shown ? <WaitingSentences /> : (
        <span className="gagos-next">
          <button type="button" className="gagos-retry" onClick={() => setShown(true)}>Show them</button>
        </span>
      )}
    </li>
  );
}

/** Whether a day with GAGOS was useful is the operator's word alone: it counts toward
 *  their thirty days (aios/application/observability/thirty_days.py). */
function Useful({ question }) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [notice, setNotice] = useState('');

  const answer = async (word) => {
    setBusy(true);
    setNotice('');
    const result = await sendGuardedCommand('/api/gagos/useful-day', { day: question.id, useful: word === 'yes' });
    if (result.status === 'accepted') setSaid([JUDGED[word], result.data?.line].filter(Boolean).join(' '));
    else setNotice(whyNot(result));
    setBusy(false);
  };

  return (
    <li className="gagos-questions__item">
      <span>{question.text}</span>
      {said ? <span role="status">{said}</span> : (
        <span className="gagos-next">
          <button type="button" className="gagos-retry" disabled={busy} aria-label={`Yes: ${question.text}`} onClick={() => answer('yes')}>Yes</button>
          <button type="button" className="gagos-retry" disabled={busy} aria-label={`No: ${question.text}`} onClick={() => answer('no')}>No</button>
        </span>
      )}
      {notice ? <span role="alert">{notice}</span> : null}
    </li>
  );
}

const KINDS = { useful: Useful, goal: Goal, sentences: Sentences };

/** What GAGOS asks its operator, answered where it is asked. Until 2026-12-27 a goal
 *  that needed their word could only be answered in a terminal. */
export function GagosQuestions({ questions }) {
  return (
    <ul className="gagos-questions" aria-label="Questions from GAGOS">
      {questions.map((question) => {
        const Kind = KINDS[question.kind];
        return Kind
          ? <Kind key={question.id} question={question} />
          : <li key={question.id} className="gagos-questions__item"><span>{question.text}</span></li>;
      })}
    </ul>
  );
}
