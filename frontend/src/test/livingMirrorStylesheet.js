import { readFileSync } from 'node:fs';

// Read actual CSS: Vitest's css:false deliberately stubs CSS module imports,
// including ?raw. Keep Node I/O in this test utility, out of production code.
export function readLivingMirrorStylesheet() {
  // All its parts, in the order LivingWorkspaceShell imports them (split on
  // 2026-12-01, frontend plan F3; Phase B's working face, its rest face, the
  // conversation beside it, and last open work beside both).
  return ['livingMirror.css', 'livingMirror.phone.css', 'livingMirror.wide.css', 'livingMirror.working.css', 'livingMirror.being.css', 'livingMirror.words.css', 'livingMirror.beside.css']
    .map((name) => readFileSync(`src/livingMirror/${name}`, 'utf8'))
    .join('');
}
