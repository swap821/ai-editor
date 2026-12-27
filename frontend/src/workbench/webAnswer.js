/**
 * An answer from the internet: what GAGOS says, and the pages it rests on.
 *
 * The list of pages is written by the backend from what it really opened
 * (aios/core/web_reader.py), behind the answer. What stands in the answer itself stays
 * plain text: only a line of that list becomes a link, and only when it is a web address.
 */

const LIST = '\n\nSources:\n';
const ASKS = /^(?:(?:please|ok|okay|hey|gagos|now|and|can you|could you)[\s,]+)*(?:search|google|look\s+(?:\S+\s+){0,8}?up|find\s+out)\b/i;
const THE_WEB = /\b(?:web|internet|online|google)\b/i;
const HINGLISH = /\b(?:google|internet|web|net)\s+(?:pe|par|me|mein|karo|kar)\b/i;

/** Whether the operator asks for the internet by name: "search the web for ...",
 *  "look up ... online", "google ...", "... internet pe dekho". Nothing else sends a
 *  question there by itself. */
export function asksTheWeb(text) {
  const said = String(text ?? '').trim();
  return (ASKS.test(said) && THE_WEB.test(said)) || HINGLISH.test(said);
}

/** What GAGOS says, without the list of its sources: for the eye and for the voice. */
export function withoutSources(text) {
  const at = text.lastIndexOf(LIST);
  return at < 0 ? text : text.slice(0, at);
}

/** *line* as a web address, or null: only http and https become a link. */
export function address(line) {
  try {
    const url = new URL(line);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url : null;
  } catch {
    return null;
  }
}

/** The pages as links. The name of the site stands first and comes from the address: a
 *  title is what the page calls itself. */
export function sourcesOf(text) {
  const at = text.lastIndexOf(LIST);
  if (at < 0) return [];
  const lines = text.slice(at + LIST.length).split('\n');
  return lines.flatMap((line, i) => {
    const url = address(line);
    if (!url) return [];
    const title = (lines[i - 1] ?? '').replace(/^\d+\.\s+[^\s:]+:\s*/, '');
    return [{ href: url.href, site: url.hostname.replace(/^www\./, ''), title }];
  });
}
