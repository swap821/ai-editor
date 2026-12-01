import { readFileSync } from 'node:fs';

// Read actual CSS: Vitest's css:false deliberately stubs CSS module imports,
// including ?raw. Keep Node I/O in this test utility, out of production code.
export function readLivingMirrorStylesheet() {
  // All its parts, in the order LivingWorkspaceShell imports them (split on
  // 2026-12-01, frontend plan F3).
  return ['livingMirror.css', 'livingMirror.phone.css', 'livingMirror.wide.css']
    .map((name) => readFileSync(`src/livingMirror/${name}`, 'utf8'))
    .join('');
}
