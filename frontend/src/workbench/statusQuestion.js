/**
 * "Update?", "is everything done?", "any good news?": questions about how GAGOS
 * itself is doing. GAGOS keeps that in its own records, so the answer is read
 * from its brief, not generated: no model, no waiting, nothing guessed.
 *
 * Only a whole short message counts. "Update the README" or "is the login page
 * done?" is about something else and goes to a model as before.
 */

const MAX_LENGTH = 70;

/** Words that carry no meaning here: "so", "plz", "honestly", "gagos". */
const FILLER = new RegExp(
  '\\b(?:so|ok|okay|hey|hi|hello|btw|now|and|then|also|just|please|plz|pls|honest|honestly|brutally|'
  + 'really|gagos|again|currently|right now|today|tell me|give me|show me|can i get|do we have)\\b',
  'g',
);

/** About GAGOS, whatever was being talked about. */
const ALWAYS = [
  // update? / any updates? / status / the latest news / any good news?
  /^(?:any |an |the |a |what is the |what's the |whats the )?(?:latest )?(?:good |bad )?(?:updates?|status|news)$/,
  // what's waiting for me? / anything for me?
  /^(?:what is|what's|whats|what) waiting(?: (?:for|on) me)?$/,
  /^(?:is there )?anything (?:for me|waiting(?: for me)?|to merge)$/,
  // what can I merge? / which PRs are ready?
  /^(?:what|which)(?: prs?| pull requests?)? (?:can i merge|(?:is|are) ready(?: to merge)?|should i merge)$/,
  // what did you do last night? / what happened while I was away?
  /^what (?:(?:did|have|has) (?:you|u|it) (?:do|done|been doing)|(?:has )?happened) (?:last night|yesterday|while i was away)$/,
];

/** About GAGOS only when nothing else is being talked about. */
const ALONE = [
  // is everything done? / are we done? / is it running? / r u working 24/7?
  /^(?:is|are|r) (?:(?:it|we|u|you|everything|all|all of it) )?(?:all )?(?:done|finished|complete|completed|ok|good|fine|working|running|stuck|alive)(?: 24\/7)?$/,
  // what's next? / what is left? / what is broken? / anything running?
  /^(?:what is|what's|whats|what) (?:next|left|remaining|new|broken|happening|going on|running|pending)$/,
  /^(?:is there )?anything (?:new|broken|running)$/,
  // what did you do? / what happened?
  /^what (?:did|have|has) (?:you|u|it) (?:do|done|been doing)(?: so far)?$/,
  /^what(?: has|'s)? happened$/,
  // do you need anything from me? (right after a turn: for what was just asked)
  /^(?:what )?do (?:you|u) need (?:me|anything|something|from me)(?: from me)?$/,
];

/** The same, but "done?" asks and "done" answers: only with a question mark. */
const ALONE_WHEN_ASKED = [
  /^(?:still )?(?:running|working|done|finished|stuck|alive)$/,
  /^(?:it|we|u|you|everything|all|all of it) (?:is |are |all )?(?:done|finished|complete|completed|ok|good|fine|working|running)$/,
];

/**
 * Whether *text*, as a whole, asks how GAGOS is doing. While *talking* (a turn
 * was just taken) "is it working?" is about what was just made, so only a
 * question that can mean nothing else counts, or one that names GAGOS.
 */
export function isStatusQuestion(text, talking = false) {
  const said = String(text ?? '').trim();
  if (!said || said.length > MAX_LENGTH) return false;
  const asked = said.includes('?');
  const alone = !talking || /\bgagos\b/i.test(said);
  if (!alone && !asked) return false;
  const plain = said
    .toLowerCase()
    .replace(/[’‘`]/g, "'")
    .replace(/[?!.,…]+/g, ' ')
    .replace(FILLER, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  const matches = (questions) => questions.some((question) => question.test(plain));
  return matches(ALWAYS) || (alone && (matches(ALONE) || (asked && matches(ALONE_WHEN_ASKED))));
}

/** The answer, as GAGOS says it: its brief of the last day, and how things stand. */
export function statusAnswer(brief) {
  if (!brief) {
    return "I can't read my own records right now. Check that you are signed in and that my backend is running, then ask again.";
  }
  const part = (title, items) => (items.length > 0 ? [title, ...items.map((item) => `- ${item}`)] : []);
  const lines = [
    ...part('Broken:', brief.broke),
    ...part('Waiting on you:', brief.waiting),
    ...part('In the last 24 hours:', brief.did),
    ...part('Right now:', brief.standing ?? []),
  ];
  if (brief.quiet) {
    // Not "nothing is broken": a failing pull request stands under "Right now".
    lines.unshift('Nothing waits on you, and I delivered nothing in the last 24 hours.');
  }
  return lines.join('\n');
}
