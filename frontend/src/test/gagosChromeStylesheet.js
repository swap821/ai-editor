import { readFileSync } from 'node:fs';

// GagosChrome's stylesheet as the app applies it: both parts, in the order
// GagosChrome.jsx imports them (split on 2026-12-01, frontend plan F3).
export function readGagosChromeStylesheet() {
  return ['src/workbench/GagosChrome.css', 'src/workbench/GagosChrome.conversation.css']
    .map((path) => readFileSync(path, 'utf8'))
    .join('');
}
