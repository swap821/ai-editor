/**
 * What a work answer's text holds: its code, and the file name it is for. Pure
 * functions, moved word for word out of useWorkMaterialization.js on 2026-12-27.
 */

const LANG_EXT = {
  python: 'py', py: 'py', javascript: 'js', js: 'js', jsx: 'jsx', typescript: 'ts',
  ts: 'ts', tsx: 'tsx', bash: 'sh', sh: 'sh', shell: 'sh', json: 'json',
  html: 'html', css: 'css', sql: 'sql', go: 'go', rust: 'rs', c: 'c', cpp: 'cpp', text: 'txt',
};

export function stripAlignmentPreamble(answer) {
  return String(answer ?? '')
    .replace(
      /^(?:\s*(?:Unverified assumptions before proceeding:[^\n]*|Unresolved but treated as non-blocking:[^\n]*)\s*\n?)+/gi,
      '',
    )
    .replace(/^\s+/, '');
}

export function extractWork(answer) {
  const raw = stripAlignmentPreamble(answer);
  const fence = raw.match(/```(\w+)?\s*\n([\s\S]*?)```/);
  if (fence) {
    return { code: fence[2].replace(/\s+$/, ''), language: (fence[1] || 'text').toLowerCase(), hasCode: true };
  }
  return { code: '', language: 'text', hasCode: false };
}

const LANG_FROM_WORD = {
  python: 'python', py: 'python', javascript: 'javascript', js: 'javascript',
  typescript: 'typescript', ts: 'typescript', bash: 'bash', shell: 'bash', sh: 'bash',
  sql: 'sql', go: 'go', rust: 'rust', html: 'html', css: 'css', json: 'json', c: 'c', cpp: 'cpp',
};
const FILEPATH_FILLER = new Set([
  'a', 'an', 'the', 'please', 'can', 'you', 'me', 'my', 'for', 'to', 'that', 'which', 'with',
  'and', 'of', 'in', 'on', 'file', 'script', 'program', 'code', 'function', 'func', 'def', 'class',
  'method', 'component', 'simple', 'new', 'create', 'write', 'build', 'make', 'implement', 'generate',
  'add', 'fix', 'prints', 'print', 'returns', 'return', 'using', 'use', 'it', 'its', 'named', 'called',
  'do', 'thing', 'some', 'something',
  // A question made into a job: "Do this: how could I keep my contacts?"
  'this', 'how', 'what', 'could', 'would', 'should', 'is', 'are', 'i', 'we', 'u', 'plz', 'pls', 'want', 'need',
]);

export function workFilepath(text, language) {
  const raw = String(text || '');
  const explicit = raw.match(/\b([\w-]+\.(?:py|js|jsx|ts|tsx|sh|json|html|css|sql|go|rs|c|cpp|txt|md))\b/i);
  if (explicit) return explicit[1].toLowerCase();
  let lang = language;
  if (!lang) {
    const lw = raw.toLowerCase();
    for (const word of Object.keys(LANG_FROM_WORD)) {
      if (new RegExp(`\\b${word}\\b`).test(lw)) { lang = LANG_FROM_WORD[word]; break; }
    }
  }
  const idMatch = raw.match(/\b(?:function|func|def|class|method|component)\s+([a-z_][\w]*)/i)
    || raw.match(/\b([a-z_][a-z0-9_]{2,})\s*\(/i);
  let slug;
  if (idMatch && !FILEPATH_FILLER.has(idMatch[1].toLowerCase())) {
    slug = idMatch[1].replace(/_/g, '-').toLowerCase();
  } else {
    slug = raw
      .replace(/[^a-z0-9\s]+/gi, ' ')
      .toLowerCase()
      .split(/\s+/)
      .filter((w) => w && !FILEPATH_FILLER.has(w) && !LANG_FROM_WORD[w])
      .slice(0, 3)
      .join('-') || 'work';
  }
  return `${slug}.${LANG_EXT[lang] || 'txt'}`;
}

export function extractStreamingCode(text) {
  const open = /```([\w+-]*)\n?/.exec(String(text || ''));
  if (!open) return { code: '', language: 'text' };
  const after = String(text).slice(open.index + open[0].length);
  const close = after.indexOf('```');
  const code = close >= 0 ? after.slice(0, close) : after;
  return { code, language: open[1] || 'text' };
}

export function cleanText(input, maxLen = Infinity) {
  return String(input ?? '').slice(0, maxLen);
}
