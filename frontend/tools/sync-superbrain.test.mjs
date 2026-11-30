import { createHash } from 'node:crypto';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, symlinkSync, utimesSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { syncSuperbrain } from './sync-superbrain.mjs';

function fixture() {
  const root = mkdtempSync(join(tmpdir(), 'gagos-port-'));
  const product = join(root, 'frontend/src/superbrain');
  mkdirSync(product, { recursive: true });
  writeFileSync(join(product, 'index.ts'), "import './value';\r\nexport const live = true;\r\n");
  writeFileSync(join(product, 'value.ts'), 'export const value = 1;\r\n');
  writeFileSync(join(product, 'SuperbrainApp.jsx'), 'operator-owned shell');
  return { root, product, lab: join(root, 'GAG demo/gag-orchestrator/src') };
}

test('bootstrap and first port preserve accepted bytes and leave shell outside ownership', () => {
  const f = fixture();
  const before = readFileSync(join(f.product, 'index.ts'));
  syncSuperbrain(f.root, 'bootstrap');
  assert.deepEqual(readFileSync(join(f.lab, 'index.ts')), before);
  assert.equal(syncSuperbrain(f.root, 'port').changed.length, 0);
  assert.equal(readFileSync(join(f.product, 'SuperbrainApp.jsx'), 'utf8'), 'operator-owned shell');
});

test('product drift blocks every write, including an unrelated lab change', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  writeFileSync(join(f.product, 'value.ts'), 'outside writer');
  writeFileSync(join(f.lab, 'index.ts'), 'export const modified = true;');
  assert.throws(() => syncSuperbrain(f.root, 'port'), /Product drift/);
  assert.match(readFileSync(join(f.product, 'index.ts'), 'utf8'), /live = true/);
});

test('missing imports are detected before any product writes', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  writeFileSync(join(f.lab, 'index.ts'), "import './absent';");
  assert.throws(() => syncSuperbrain(f.root, 'port'), /Unresolved import/);
  assert.match(readFileSync(join(f.product, 'index.ts'), 'utf8'), /live = true/);
});

test('dry run is read-only, successful port is reversible from the lab', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  const old = readFileSync(join(f.lab, 'value.ts'));
  writeFileSync(join(f.lab, 'value.ts'), 'export const value = 2;');
  assert.deepEqual(syncSuperbrain(f.root, 'check').changed, ['value.ts']);
  assert.match(readFileSync(join(f.product, 'value.ts'), 'utf8'), /= 1/);
  syncSuperbrain(f.root, 'port');
  assert.match(readFileSync(join(f.product, 'value.ts'), 'utf8'), /= 2/);
  writeFileSync(join(f.lab, 'value.ts'), old);
  syncSuperbrain(f.root, 'port');
  assert.deepEqual(readFileSync(join(f.product, 'value.ts')), old);
});

test('manifest path traversal and attempts to manage assets fail closed', () => {
  for (const path of ['../../outside.ts', 'brain.glb', 'SuperbrainApp.jsx']) {
    const f = fixture();
    syncSuperbrain(f.root, 'bootstrap');
    const manifest = join(f.root, 'frontend/superbrain-source.json');
    const data = JSON.parse(readFileSync(manifest, 'utf8'));
    data.files[path] = 'anything';
    writeFileSync(manifest, JSON.stringify(data));
    assert.throws(() => syncSuperbrain(f.root, 'port'), /Invalid managed path/);
  }
});

test('restore recreates a missing lab from accepted product bytes without changing the manifest', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  const manifestPath = join(f.root, 'frontend/superbrain-source.json');
  const acceptedManifest = readFileSync(manifestPath);
  rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });

  const result = syncSuperbrain(f.root, 'restore');

  assert.equal(result.mode, 'restore');
  assert.deepEqual(result.restored, ['index.ts', 'value.ts']);
  assert.deepEqual(result.unchanged, []);
  assert.deepEqual(readFileSync(join(f.lab, 'index.ts')), Buffer.from("import './value';\r\nexport const live = true;\r\n"));
  assert.deepEqual(readFileSync(join(f.lab, 'value.ts')), Buffer.from('export const value = 1;\r\n'));
  assert.deepEqual(readFileSync(manifestPath), acceptedManifest);
  assert.equal(readFileSync(join(f.product, 'index.ts'), 'utf8'), "import './value';\r\nexport const live = true;\r\n");
});

test('restore fills missing files, preserves identical destinations, and is idempotent', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  const manifestPath = join(f.root, 'frontend/superbrain-source.json');
  const acceptedManifest = readFileSync(manifestPath);
  const retainedPath = join(f.lab, 'value.ts');
  const retainedTime = new Date('2001-01-01T00:00:00.000Z');
  utimesSync(retainedPath, retainedTime, retainedTime);
  const retainedMtime = statSync(retainedPath).mtimeMs;
  rmSync(join(f.lab, 'index.ts'));

  const first = syncSuperbrain(f.root, 'restore');
  const second = syncSuperbrain(f.root, 'restore');

  assert.deepEqual(first.restored, ['index.ts']);
  assert.deepEqual(first.unchanged, ['value.ts']);
  assert.deepEqual(second.restored, []);
  assert.deepEqual(second.unchanged, ['index.ts', 'value.ts']);
  assert.equal(statSync(retainedPath).mtimeMs, retainedMtime);
  assert.deepEqual(readFileSync(manifestPath), acceptedManifest);
});

test('a differing destination aborts restore before any missing file is written', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  const manifestPath = join(f.root, 'frontend/superbrain-source.json');
  const acceptedManifest = readFileSync(manifestPath);
  rmSync(join(f.lab, 'index.ts'));
  writeFileSync(join(f.lab, 'value.ts'), 'operator bytes must survive');

  assert.throws(() => syncSuperbrain(f.root, 'restore'), /Lab source conflict: value\.ts/);
  assert.equal(existsSync(join(f.lab, 'index.ts')), false);
  assert.equal(readFileSync(join(f.lab, 'value.ts'), 'utf8'), 'operator bytes must survive');
  assert.deepEqual(readFileSync(manifestPath), acceptedManifest);
});

test('product drift blocks restore before creating any lab destination', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });
  writeFileSync(join(f.product, 'value.ts'), 'outside writer changed accepted bytes');

  assert.throws(() => syncSuperbrain(f.root, 'restore'), /Product drift: value\.ts/);
  assert.equal(existsSync(join(f.root, 'GAG demo')), false);
});

test('invalid manifest paths and digests block restore before any destination is created', () => {
  for (const [path, digest, expected] of [
    ['../../outside.ts', 'a'.repeat(64), /Invalid managed path/],
    ['sub/./value.ts', 'a'.repeat(64), /Invalid managed path/],
    ['sub/CON.ts', 'a'.repeat(64), /Invalid managed path/],
    ['sub/trailing .ts ', 'a'.repeat(64), /Invalid managed path/],
    ['value.ts', 'not-a-sha256', /Invalid SHA-256 digest/],
  ]) {
    const f = fixture();
    syncSuperbrain(f.root, 'bootstrap');
    rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });
    const manifestPath = join(f.root, 'frontend/superbrain-source.json');
    const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
    manifest.files[path] = digest;
    writeFileSync(manifestPath, JSON.stringify(manifest));

    assert.throws(() => syncSuperbrain(f.root, 'restore'), expected);
    assert.equal(existsSync(join(f.root, 'GAG demo')), false);
  }
});

test('restore rejects case-folded duplicates and file/directory manifest collisions', () => {
  for (const [extraPath, expected] of [
    ['Value.ts', /Case-insensitive manifest path collision/],
    ['value.ts/child.ts', /Manifest file\/directory path collision/],
  ]) {
    const f = fixture();
    syncSuperbrain(f.root, 'bootstrap');
    rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });
    const manifestPath = join(f.root, 'frontend/superbrain-source.json');
    const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
    manifest.files[extraPath] = 'a'.repeat(64);
    writeFileSync(manifestPath, JSON.stringify(manifest));

    assert.throws(() => syncSuperbrain(f.root, 'restore'), expected);
    assert.equal(existsSync(join(f.root, 'GAG demo')), false);
  }
});

test('restore rejects symlink and junctions in every existing lab destination prefix', () => {
  const prefixes = [
    ['GAG demo'],
    ['GAG demo', 'gag-orchestrator'],
    ['GAG demo', 'gag-orchestrator', 'src'],
    ['GAG demo', 'gag-orchestrator', 'src', 'index.ts'],
  ];
  for (const segments of prefixes) {
    const f = fixture();
    syncSuperbrain(f.root, 'bootstrap');
    rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });
    const outside = join(f.root, 'outside');
    mkdirSync(outside);
    const marker = join(outside, 'marker.ts');
    writeFileSync(marker, 'outside bytes stay untouched');
    const link = join(f.root, ...segments);
    mkdirSync(join(link, '..'), { recursive: true });
    symlinkSync(outside, link, process.platform === 'win32' ? 'junction' : 'dir');

    assert.throws(() => syncSuperbrain(f.root, 'restore'), /symlink or junction/);
    assert.equal(readFileSync(marker, 'utf8'), 'outside bytes stay untouched');
  }
});

test('restore accepts Git CRLF/LF checkout conversion for version 2 but still rejects source drift', () => {
  const f = fixture();
  writeFileSync(join(f.product, 'index.ts'), "import './value';\nexport const live = true;\n");
  writeFileSync(join(f.product, 'value.ts'), 'export const value = 1;\n');
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });

  const checkedOutBytes = new Map(['index.ts', 'value.ts'].map((path) => {
    const source = readFileSync(join(f.product, path), 'utf8');
    const converted = Buffer.from(source.replace(/\n/g, '\r\n'));
    writeFileSync(join(f.product, path), converted);
    return [path, converted];
  }));

  const restored = syncSuperbrain(f.root, 'restore');
  assert.deepEqual(restored.restored, ['index.ts', 'value.ts']);
  for (const [path, bytes] of checkedOutBytes) assert.deepEqual(readFileSync(join(f.lab, path)), bytes);
  assert.deepEqual(syncSuperbrain(f.root, 'check').changed, []);

  writeFileSync(join(f.product, 'value.ts'), 'export const value = 2;\r\n');
  assert.throws(() => syncSuperbrain(f.root, 'restore'), /Product drift/);
});

test('version 1 exact-byte manifests remain readable and are not newline-normalized', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  const manifestPath = join(f.root, 'frontend/superbrain-source.json');
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  manifest.version = 1;
  for (const path of Object.keys(manifest.files)) {
    manifest.files[path] = createHash('sha256').update(readFileSync(join(f.product, path))).digest('hex');
  }
  writeFileSync(manifestPath, JSON.stringify(manifest));
  rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });

  assert.deepEqual(syncSuperbrain(f.root, 'restore').restored, ['index.ts', 'value.ts']);
  assert.deepEqual(syncSuperbrain(f.root, 'check').changed, []);
  writeFileSync(join(f.product, 'value.ts'), 'export const value = 1;\n');
  assert.throws(() => syncSuperbrain(f.root, 'restore'), /Product drift/);
});

test('restore rejects an escaping symlink in a manifest-owned nested destination path', (t) => {
  const f = fixture();
  mkdirSync(join(f.product, 'nested'));
  writeFileSync(join(f.product, 'nested/extra.ts'), 'export const nested = true;');
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });
  mkdirSync(f.lab, { recursive: true });
  const outside = join(f.root, 'outside-nested');
  mkdirSync(outside);
  try {
    symlinkSync(outside, join(f.lab, 'nested'), 'junction');
  } catch (error) {
    if (['EPERM', 'EACCES', 'ENOTSUP'].includes(error.code)) {
      t.skip('directory symlinks are unavailable: ' + error.code);
      return;
    }
    throw error;
  }

  assert.throws(() => syncSuperbrain(f.root, 'restore'), /symlink or junction/);
  assert.deepEqual(readdirSync(outside), []);
});

test('restore refuses a final-destination junction without changing its outside target', (t) => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.root, 'GAG demo'), { recursive: true, force: true });
  mkdirSync(f.lab, { recursive: true });
  const outsideDirectory = join(f.root, 'outside-directory');
  mkdirSync(outsideDirectory);
  const outside = join(outsideDirectory, 'outside.ts');
  const original = Buffer.from('outside data');
  writeFileSync(outside, original);
  try {
    symlinkSync(outsideDirectory, join(f.lab, 'index.ts'), 'junction');
  } catch (error) {
    if (['EPERM', 'EACCES', 'ENOTSUP'].includes(error.code)) {
      t.skip('directory junctions are unavailable: ' + error.code);
      return;
    }
    throw error;
  }

  assert.throws(() => syncSuperbrain(f.root, 'restore'), /symlink or junction/);
  assert.deepEqual(readFileSync(outside), original);
  assert.equal(existsSync(join(f.lab, 'value.ts')), false);
});

// -- the lab's last sync (2026-11-29) ------------------------------------------
//
// GAGOS delivers product changes directly and updates the manifest, so a lab
// file can be behind the product. A port used to push the stale lab copy over
// GAGOS's change; it now pulls it, and refuses when both sides moved.

function deliver(f, path, text) {
  // What GAGOS's delivery does: the product file and its manifest digest together.
  writeFileSync(join(f.product, path), text);
  const manifestPath = join(f.root, 'frontend/superbrain-source.json');
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  manifest.files[path] = createHash('sha256').update(text.replace(/\r\n/g, '\n')).digest('hex');
  writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
}

test('a product change delivered by GAGOS is pulled into the lab, never overwritten', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  deliver(f, 'value.ts', 'export const value = 2;\n');

  const checked = syncSuperbrain(f.root, 'check');
  assert.deepEqual(checked.behind, ['value.ts']);
  assert.deepEqual(checked.changed, []);

  const ported = syncSuperbrain(f.root, 'port');
  assert.deepEqual(ported.changed, []);
  assert.equal(readFileSync(join(f.product, 'value.ts'), 'utf8'), 'export const value = 2;\n');
  assert.equal(readFileSync(join(f.lab, 'value.ts'), 'utf8'), 'export const value = 2;\n');
  assert.deepEqual(syncSuperbrain(f.root, 'check').behind, []);
});

test('a lab edit still ports while another file is pulled', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  deliver(f, 'value.ts', 'export const value = 2;\n');
  writeFileSync(join(f.lab, 'index.ts'), "import './value';\nexport const live = false;\n");

  const ported = syncSuperbrain(f.root, 'port');
  assert.deepEqual(ported.changed, ['index.ts']);
  assert.deepEqual(ported.behind, ['value.ts']);
  assert.match(readFileSync(join(f.product, 'index.ts'), 'utf8'), /live = false/);
  assert.equal(readFileSync(join(f.product, 'value.ts'), 'utf8'), 'export const value = 2;\n');
});

test('a file both sides changed since the last sync is refused before any write', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  deliver(f, 'value.ts', 'export const value = 2;\n');
  writeFileSync(join(f.lab, 'value.ts'), 'export const value = 3;\n');
  const manifestBefore = readFileSync(join(f.root, 'frontend/superbrain-source.json'));

  assert.throws(() => syncSuperbrain(f.root, 'port'), /both changed: value\.ts/);
  assert.equal(readFileSync(join(f.product, 'value.ts'), 'utf8'), 'export const value = 2;\n');
  assert.deepEqual(readFileSync(join(f.root, 'frontend/superbrain-source.json')), manifestBefore);
});

test('a file GAGOS added to the product reaches the lab', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  deliver(f, 'added.ts', 'export const added = true;\n');

  assert.deepEqual(syncSuperbrain(f.root, 'check').behind, ['added.ts']);
  syncSuperbrain(f.root, 'port');
  assert.equal(readFileSync(join(f.lab, 'added.ts'), 'utf8'), 'export const added = true;\n');
});

test('restore brings a behind file up to date but refuses a file edited in the lab', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  deliver(f, 'value.ts', 'export const value = 2;\n');
  assert.deepEqual(syncSuperbrain(f.root, 'restore').updated, ['value.ts']);
  assert.equal(readFileSync(join(f.lab, 'value.ts'), 'utf8'), 'export const value = 2;\n');

  writeFileSync(join(f.lab, 'value.ts'), 'export const value = 9;\n');
  deliver(f, 'value.ts', 'export const value = 4;\n');
  assert.throws(() => syncSuperbrain(f.root, 'restore'), /Lab source conflict: value\.ts/);
  assert.equal(readFileSync(join(f.lab, 'value.ts'), 'utf8'), 'export const value = 9;\n');
});

test('a lab with no record of its last sync fails closed on a differing file', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.root, 'GAG demo/gag-orchestrator/.port-state.json'));
  writeFileSync(join(f.lab, 'value.ts'), 'export const value = 5;\n');
  assert.throws(() => syncSuperbrain(f.root, 'port'), /No record of the last sync for value\.ts/);
  assert.equal(readFileSync(join(f.product, 'value.ts'), 'utf8'), 'export const value = 1;\r\n');
});

// Deletions, three ways (2026-11-30, plan F2). A deletion used to be refused
// outright ("requires explicit migration"), and a file deleted in the product
// stayed in the lab, where the next port would have written it back.

function dropFromProduct(f, path) {
  // What a reviewed product-side deletion does: the file and its manifest entry together.
  rmSync(join(f.product, path));
  const manifestPath = join(f.root, 'frontend/superbrain-source.json');
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  delete manifest.files[path];
  writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
}

test('a file deleted in the lab is deleted from the product and the manifest', () => {
  const f = fixture();
  writeFileSync(join(f.product, 'unused.ts'), 'export const unused = 0;\n');
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.lab, 'unused.ts'));

  assert.deepEqual(syncSuperbrain(f.root, 'check').deletedInLab, ['unused.ts']);
  assert.ok(existsSync(join(f.product, 'unused.ts')), 'check writes nothing');
  assert.deepEqual(syncSuperbrain(f.root, 'port').deletedInLab, ['unused.ts']);
  assert.ok(!existsSync(join(f.product, 'unused.ts')));
  const manifest = JSON.parse(readFileSync(join(f.root, 'frontend/superbrain-source.json'), 'utf8'));
  assert.ok(!('unused.ts' in manifest.files));
  assert.deepEqual(syncSuperbrain(f.root, 'check').deletedInLab, []);
});

test('a lab deletion of a file the product changed since the last sync is refused before any write', () => {
  const f = fixture();
  writeFileSync(join(f.product, 'unused.ts'), 'export const unused = 0;\n');
  syncSuperbrain(f.root, 'bootstrap');
  deliver(f, 'unused.ts', 'export const unused = 1;\n');
  rmSync(join(f.lab, 'unused.ts'));
  assert.throws(() => syncSuperbrain(f.root, 'port'), /Lab deleted unused\.ts but the product changed it/);
  assert.equal(readFileSync(join(f.product, 'unused.ts'), 'utf8'), 'export const unused = 1;\n');
});

test('a lab deletion that leaves an import dangling is refused before any write', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  rmSync(join(f.lab, 'value.ts'));
  assert.throws(() => syncSuperbrain(f.root, 'port'), /Unresolved import: index\.ts -> \.\/value/);
  assert.ok(existsSync(join(f.product, 'value.ts')));
});

test('a file deleted in the product leaves the lab on port, and is never written back', () => {
  const f = fixture();
  writeFileSync(join(f.product, 'unused.ts'), 'export const unused = 0;\n');
  syncSuperbrain(f.root, 'bootstrap');
  dropFromProduct(f, 'unused.ts');

  assert.deepEqual(syncSuperbrain(f.root, 'check').deletedInProduct, ['unused.ts']);
  assert.ok(existsSync(join(f.lab, 'unused.ts')), 'check writes nothing');
  const ported = syncSuperbrain(f.root, 'port');
  assert.deepEqual(ported.deletedInProduct, ['unused.ts']);
  assert.deepEqual(ported.changed, []);
  assert.ok(!existsSync(join(f.lab, 'unused.ts')));
  assert.ok(!existsSync(join(f.product, 'unused.ts')));
});

test('restore removes a file the product deleted, but refuses one the lab edited', () => {
  const f = fixture();
  writeFileSync(join(f.product, 'unused.ts'), 'export const unused = 0;\n');
  writeFileSync(join(f.product, 'kept.ts'), 'export const kept = 0;\n');
  syncSuperbrain(f.root, 'bootstrap');
  dropFromProduct(f, 'unused.ts');
  assert.deepEqual(syncSuperbrain(f.root, 'restore').removed, ['unused.ts']);
  assert.ok(!existsSync(join(f.lab, 'unused.ts')));

  writeFileSync(join(f.lab, 'kept.ts'), 'export const kept = 9;\n');
  dropFromProduct(f, 'kept.ts');
  assert.throws(() => syncSuperbrain(f.root, 'restore'), /kept\.ts was deleted in the product but edited in the lab/);
  assert.equal(readFileSync(join(f.lab, 'kept.ts'), 'utf8'), 'export const kept = 9;\n');
  assert.throws(() => syncSuperbrain(f.root, 'port'), /Product deleted kept\.ts but the lab changed it/);
});

test('a rename in the lab ports as the new file, and the old name goes', () => {
  const f = fixture();
  syncSuperbrain(f.root, 'bootstrap');
  writeFileSync(join(f.lab, 'renamed.ts'), readFileSync(join(f.lab, 'value.ts')));
  rmSync(join(f.lab, 'value.ts'));
  writeFileSync(join(f.lab, 'index.ts'), "import './renamed';\nexport const live = true;\n");

  const ported = syncSuperbrain(f.root, 'port');
  assert.deepEqual(ported.deletedInLab, ['value.ts']);
  assert.deepEqual(ported.changed.sort(), ['index.ts', 'renamed.ts']);
  assert.ok(!existsSync(join(f.product, 'value.ts')));
  assert.equal(readFileSync(join(f.product, 'renamed.ts'), 'utf8'), 'export const value = 1;\r\n');
  const manifest = JSON.parse(readFileSync(join(f.root, 'frontend/superbrain-source.json'), 'utf8'));
  assert.deepEqual(Object.keys(manifest.files).sort(), ['index.ts', 'renamed.ts']);
});
