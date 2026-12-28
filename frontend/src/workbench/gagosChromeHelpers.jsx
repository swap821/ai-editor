/**
 * GagosChrome's plain helpers: coach cards, redaction chips, chat models.
 *
 * Moved verbatim out of GagosChrome.jsx on 2026-12-01 (frontend plan F3), so
 * the component's file fits GAGOS's 40,000-character bound and GAGOS can work
 * on its own face. Product only, like GagosChrome: not mirrored to the lab.
 */
import { BACKEND_REDACTION_MARKER_RE } from '../superbrain/lib/aiosAdapter';

// Keyboard focus must reveal a whole accessory, not just its clipped centre.
// Scroll this row only; scrollIntoView can move the app/Stop/held decision.
export function revealAccessoryFocus(event) {
  const row = event.currentTarget;
  const target = event.target;
  if (!(target instanceof HTMLElement) || row.clientWidth <= 0 || row.scrollWidth <= row.clientWidth) return;
  const left = row.getBoundingClientRect().left + row.clientLeft;
  const bounds = target.getBoundingClientRect();
  if (bounds.left < left) row.scrollLeft += bounds.left - left;
  else if (bounds.right > left + row.clientWidth) row.scrollLeft += bounds.right - left - row.clientWidth;
}

export const localWorkReadinessAdvice = {
  ready: '',
  transport_unavailable: ' GAGOS could not verify a local Ollama connection.',
  ollama_unreachable: ' GAGOS could not read the model list. Check that Ollama is running.',
  model_unavailable: ' The configured local Work model is unavailable.',
};

export const EXAMPLE_DIRECTIVE = "Try: 'scaffold a FastAPI /health endpoint'";
export const HINT_DISMISSED_KEY = 'gagos-onboarding-hint-dismissed';

export function deriveCoachCards(state, guided = false) {
  if (!state) return [];
  if (!state.firstDirective)
    return [
      guided
        ? 'GAGOS explains first and asks before it acts.'
        : 'GAGOS — a local-first AI that acts only with your approval.',
      'Ask me anything and press Enter. To have it done, press "Make it a job".',
    ];
  if (!state.firstApproval) {
    return [guided
      ? 'I pause before I change files, run commands, or fetch pages.'
      : 'I pause for your approval on writes, commands, and fetches.'];
  }
  if (!state.firstVerify) {
    return [guided
      ? 'I check important work before I call it done.'
      : 'Watch for the green verify badge when a tool passes.'];
  }
  if (!state.firstCloudRoute) {
    return [guided
      ? 'Some work may be handled away from this device when your settings allow it.'
      : 'Some subtasks burst to the cloud factory — see the spine flash.'];
  }
  if (!state.firstAutonomy) {
    return [guided
      ? 'Trusted routines can become quicker after repeated verified success.'
      : 'Earned autonomy lets trusted actions run automatically.'];
  }
  return ["You're fully underway. Keep building."];
}

export function renderWithRedactionChips(text) {
  const value = String(text ?? '');
  // BACKEND_REDACTION_MARKER_RE has no capturing group, so String.split()
  // would silently drop any text after the last match rather than
  // interleaving it -- walk matches explicitly instead. Clone the shared
  // /g regex per aiosAdapter.ts's own documented convention: exec() is
  // stateful via lastIndex, and the module-level constant is reused
  // elsewhere.
  const re = new RegExp(BACKEND_REDACTION_MARKER_RE.source, 'g');
  const out = [];
  let lastIndex = 0;
  let match;
  let key = 0;
  while ((match = re.exec(value)) !== null) {
    if (match.index > lastIndex) out.push(value.slice(lastIndex, match.index));
    out.push(
      <span key={key++} className="gagos-redaction" title="Withheld by privacy policy">
        restricted
      </span>,
    );
    lastIndex = match.index + match[0].length;
  }
  if (out.length === 0) return value;
  if (lastIndex < value.length) out.push(value.slice(lastIndex));
  return out;
}

/** The brain behind "Ask Claude": one question of the operator goes there, on their
 *  own plan, and the chosen chat brain stays what it was. */
export const ASK_CLAUDE = 'plan.claude-sonnet-5-5';
/** The brain behind "Look it up": the same plan as the reader of the internet. GAGOS
 *  searches, opens the pages itself and names them (aios/core/web_reader.py). */
export const LOOK_IT_UP = `${ASK_CLAUDE}+web`;

/**
 * The chat brain the expert toggle cycles through (2026-11-03: the operator's
 * own plans at the counter). Local is the laptop's model; Auto lets GAGOS route
 * by his cloud tasks (reasoning and coding may use his plans); Sonnet and GPT
 * are his plans, chosen outright. Gemini left the cycle: no Gemini key is held.
 */
export const CHAT_MODELS = [
  { id: undefined, label: 'LOCAL', name: 'Local (Ollama)', goes: 'Stays on this laptop.' },
  { id: 'auto', label: 'AUTO', name: 'Auto (your routing rules)', goes: 'Goes where your routing rules send it.' },
  { id: ASK_CLAUDE, label: 'SONNET', name: 'Claude Sonnet (your plan)', goes: 'Goes to Claude Sonnet, on your plan.' },
  { id: 'plan.gpt-6.1-sol', label: 'GPT', name: 'GPT-6.1 sol (your plan)', goes: 'Goes to GPT-6.1 sol, on your plan.' },
];

export function chatModelEntry(id) {
  return CHAT_MODELS.find((m) => m.id === id) || CHAT_MODELS[0];
}
