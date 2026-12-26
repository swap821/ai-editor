import { describe, expect, it } from 'vitest';
import { isStatusQuestion, statusAnswer } from './statusQuestion';

const brief = (parts = {}) => ({
  since: 's', now: 'n', did: [], waiting: [], broke: [], standing: [], quiet: false, ...parts,
});

describe('isStatusQuestion', () => {
  // Most of these are the operator's own messages to his assistants.
  it.each([
    'Update?', 'update', 'any update?', 'whats the update?', 'honest update?', 'status',
    'any good news?', 'any good news', 'running?', 'done?', 'stuck?', 'all done ?',
    'so honestly everything done ?', 'So everything done honestly?', 'Is everything done?',
    'is it running?', 'r u working?', 'Is GAGOS HONESTLY WORKING 24/7?', 'anything running?',
    "what's next?", 'what is left?', "what's waiting for me?", 'what happened?',
    'what did you do last night?', 'plz tell me what happened', 'which PRs are ready to merge?',
    'do you need anything from me?', 'anything left?', 'what is open?', 'what did we decide?',
  ])('answers %s from the records', (text) => {
    expect(isStatusQuestion(text)).toBe(true);
  });

  it.each([
    '', 'done', 'ok done', 'working', 'next', 'update the README', 'update on practice?',
    'write a status page', 'is the login page done?', 'what is the status code for not found',
    'what is new in python 3.14?', 'is it ok to delete this file?', 'all good, now add tests',
    'what should I eat next?', 'run the tests', 'summarise this project',
    'is everything done in the parser module, or should I still add the tests for it?',
  ])('leaves "%s" to a model', (text) => {
    expect(isStatusQuestion(text)).toBe(false);
  });

  it.each([
    'update?', 'any good news?', "what's waiting for me?", 'what can I merge?',
    'what did you do last night?', 'is GAGOS working?', 'gagos what is running',
    'is everything done?', 'So everything done honestly?',
  ])('still answers "%s" in the middle of a conversation', (text) => {
    expect(isStatusQuestion(text, true)).toBe(true);
  });

  it.each([
    'is it working?', 'done?', 'is it done?', 'everything is done', 'what happened?', "what's next?",
    'update', 'ok now update', 'please update', 'status', 'what do you need from me?',
  ])('takes "%s" as about what was just talked about', (text) => {
    expect(isStatusQuestion(text, true)).toBe(false);
  });
});

describe('statusAnswer', () => {
  it('puts what broke first, then what waits on him, then what was done', () => {
    expect(statusAnswer(brief({
      broke: ['The hour failed.'],
      waiting: ['Pull request #956 is ready for your merge: Talking to GAGOS'],
      did: ['Delivered 1 pull request: #951.'],
      standing: ['I last read GitHub 5 minutes ago.', "Master's checks passed."],
    }))).toBe([
      'Broken:',
      '- The hour failed.',
      'Waiting on you:',
      '- Pull request #956 is ready for your merge: Talking to GAGOS',
      'In the last 24 hours:',
      '- Delivered 1 pull request: #951.',
      'Right now:',
      '- I last read GitHub 5 minutes ago.',
      "- Master's checks passed.",
    ].join('\n'));
  });

  it('says plainly when there is nothing to report', () => {
    const standing = ['Pull request #42 has failing checks: backend.'];
    expect(statusAnswer(brief({ quiet: true, standing }))).toBe(
      'Nothing waits on you, and I delivered nothing in the last 24 hours.\nRight now:\n- Pull request #42 has failing checks: backend.',
    );
  });

  it('never passes an unread record off as good news', () => {
    expect(statusAnswer(null)).toMatch(/can't read my own records/);
  });

  it('answers a backend that does not send the standing list yet', () => {
    const old = brief({ did: ['Took 1 goal.'] });
    delete old.standing;
    expect(statusAnswer(old)).toBe('In the last 24 hours:\n- Took 1 goal.');
  });

  const plan = {
    asOf: '2026-12-27',
    open: ['One memory: chat and work know you.', 'A window to the internet, reading only.'],
    waiting: ['Your 12 sentences: approve them in the face.'],
    decided: ['GAGOS writes no code until 8 January.'],
  };

  it.each(['So everything done honestly?', "what's next?", 'what is left?', 'done?'])(
    'answers "%s" with what is open, after what is broken and what waits',
    (text) => {
      const told = brief({ plan, waiting: ['Pull request #975 is ready for your merge.'], did: ['Took 1 goal.'] });
      expect(statusAnswer(told, text)).toBe([
        'As of 27 December, 2 things are open.',
        'Waiting on you:',
        '- Pull request #975 is ready for your merge.',
        '- Your 12 sentences: approve them in the face.',
        'Open, in this order:',
        '- One memory: chat and work know you.',
        '- A window to the internet, reading only.',
      ].join('\n'));
    },
  );

  it('says what was decided when asked for it', () => {
    expect(statusAnswer(brief({ plan }), 'what did we decide?')).toBe(
      'Decided, as of 27 December:\n- GAGOS writes no code until 8 January.',
    );
  });

  it.each(['update?', 'what have you done?'])('counts the plan only in one line for "%s"', (text) => {
    expect(statusAnswer(brief({ plan, quiet: true }), text)).toBe(
      'I delivered nothing in the last 24 hours.\n'
      + 'In the plan, 2 things are open and 1 waits for you. Ask "what is left?" to see the list.',
    );
  });

  it('can say that everything is done', () => {
    const done = { ...plan, open: [], waiting: [] };
    expect(statusAnswer(brief({ plan: done }), 'everything done?')).toBe('As of 27 December, nothing is open.');
    expect(statusAnswer(brief({ plan: done, quiet: true }), 'update?')).toMatch(
      /^Nothing waits on you, .*\nIn the plan, nothing is open and nothing waits for you\./,
    );
  });

  it.each(['update?', 'what is left?'])('leads over to its questions, which stand below ("%s")', (text) => {
    const questions = [{ kind: 'goal', id: 'gt-1', text: 'May I?', detail: '' }];
    expect(statusAnswer(brief({ plan, questions }), text)).toMatch(/\nI have a question for you:$/);
    expect(statusAnswer(brief({ questions: [...questions, ...questions] }), text)).toBe('I have 2 questions for you:');
  });

  it('tells yesterday when asked for yesterday, and only then', () => {
    const told = brief({ did: ['Took 1 goal.'], yesterday: [{ text: 'I delivered #9.', proof: ['gd-1'] }] });
    expect(statusAnswer(told, 'what did you do yesterday?')).toBe('Yesterday:\n- I delivered #9.');
    expect(statusAnswer(told, 'update?')).toBe('In the last 24 hours:\n- Took 1 goal.');
  });
});
