import { useCallback, useEffect, useState } from 'react';
import { User } from 'lucide-react';
import { answerFactProposal, fetchOperatorModel, fetchPendingFacts } from '../superbrain/lib/aiosAdapter';
import './OperatorProfileCard.css';

const EMPTY_MODEL = { preferences: [], attributes: {}, projectContext: [] };

function titleCase(value) {
  return String(value || '').replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase());
}

/** What GAGOS may remember about its operator is a whole sentence of theirs. Anything
 *  else it noticed itself is shown with all its parts. */
function sentenceOf({ subject, predicate, object }) {
  return subject.startsWith('operator') ? object : `${subject} ${titleCase(predicate).toLowerCase()} ${object}`;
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

/** Every sentence that waits for the operator's yes, in one list. */
function WaitingSentences({ onAnswered }) {
  const [waiting, setWaiting] = useState([]);
  const [busy, setBusy] = useState(null);
  const [notice, setNotice] = useState('');
  const load = useCallback(() => fetchPendingFacts().then(setWaiting), []);
  useEffect(() => { void load(); }, [load]);

  const answer = async (id, choice) => {
    setBusy(id);
    setNotice('');
    const result = await answerFactProposal(id, choice);
    if (result.status !== 'accepted') setNotice(whyNot(result));
    await load();
    setBusy(null);
    if (result.status === 'accepted') onAnswered();
  };

  if (waiting.length === 0 && !notice) return null;
  return (
    <section className="operator-profile-card__section" aria-label="Sentences waiting for your yes">
      <h3>Waiting for your yes ({waiting.length})</h3>
      {notice ? <p className="operator-profile-card__notice" role="alert">{notice}</p> : null}
      <ul>
        {waiting.map((fact) => (
          <li key={fact.id} className="operator-profile-card__waiting">
            <span>
              {sentenceOf(fact)}
              {WHERE_IT_GOES[fact.subject] ? <small>{WHERE_IT_GOES[fact.subject]}</small> : null}
            </span>
            <span className="operator-profile-card__answers">
              <button type="button" disabled={busy !== null} aria-label={`Yes: ${sentenceOf(fact)}`} onClick={() => answer(fact.id, 'approve')}>Yes</button>
              <button type="button" disabled={busy !== null} aria-label={`No: ${sentenceOf(fact)}`} onClick={() => answer(fact.id, 'reject')}>No</button>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function OperatorProfileCard() {
  const [model, setModel] = useState(EMPTY_MODEL);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    // loading already starts true (useState(true) above) and this effect
    // only ever runs once ([] deps), so re-asserting it here was a no-op the
    // linter correctly flagged as pointless setState-in-effect.
    let alive = true;
    fetchOperatorModel().then((data) => {
      if (alive) setModel(data);
    }).catch((reason) => {
      if (alive) setError(reason instanceof Error ? reason.message : 'Operator records are unavailable.');
    }).finally(() => {
      if (alive) setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, []);

  const preferences = model.preferences || [];
  const attributeEntries = Object.entries(model.attributes || {}).sort(([a], [b]) => a.localeCompare(b));
  const projectContext = model.projectContext || [];
  const isEmpty = !loading
    && preferences.length === 0
    && attributeEntries.length === 0
    && projectContext.length === 0;

  return (
    <aside className="operator-profile-card" aria-label="Operator profile">
      <div className="operator-profile-card__header">
        <User size={14} aria-hidden="true" />
        <h2>Operator</h2>
      </div>

      <WaitingSentences onAnswered={() => { void fetchOperatorModel().then(setModel).catch(() => {}); }} />
      {error ? (
        <div className="operator-profile-card__empty" role="alert">{error}</div>
      ) : isEmpty ? (
        <div className="operator-profile-card__empty">No operator model yet</div>
      ) : (
        <div className="operator-profile-card__body">
          {preferences.length > 0 ? (
            <section className="operator-profile-card__section">
              <h3>Preferences</h3>
              <ul>
                {preferences.map((fact, i) => (
                  <li key={`${fact.predicate}-${fact.object}-${i}`}>
                    <span className="operator-profile-card__predicate">{titleCase(fact.predicate)}</span>
                    <span className="operator-profile-card__object">{fact.object}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {attributeEntries.length > 0 ? (
            <section className="operator-profile-card__section">
              <h3>About You</h3>
              <ul>
                {attributeEntries.map(([name, value]) => (
                  <li key={name}>
                    {/* "01-language" is a sentence's place in the order, not its name. */}
                    {/^\d/.test(name) ? null : <span className="operator-profile-card__predicate">{titleCase(name)}</span>}
                    <span className="operator-profile-card__object">{value}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {projectContext.length > 0 ? (
            <section className="operator-profile-card__section">
              <h3>Project</h3>
              <ul>
                {projectContext.map((fact, i) => (
                  <li key={`${fact.predicate}-${fact.object}-${i}`}>
                    <span className="operator-profile-card__predicate">{titleCase(fact.predicate)}</span>
                    <span className="operator-profile-card__object">{fact.object}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      )}
    </aside>
  );
}
