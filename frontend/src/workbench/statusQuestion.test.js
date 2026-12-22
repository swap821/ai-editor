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
    'do you need anything from me?',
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
  ])('still answers "%s" in the middle of a conversation', (text) => {
    expect(isStatusQuestion(text, true)).toBe(true);
  });

  it.each([
    'is it working?', 'done?', 'is everything done?', 'what happened?', "what's next?",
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
});
