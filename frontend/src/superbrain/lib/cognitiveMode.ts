/** The being's cognitive mode: which lens the scene renders its activity through.
 *
 * Moved here from `components/ui/SuperbrainHUD.tsx` (2026-11-30, frontend plan
 * F2). That HUD was never rendered; this type was the only thing still imported
 * from it. */
export type CognitiveMode = 'observe' | 'synthesize' | 'orchestrate';
