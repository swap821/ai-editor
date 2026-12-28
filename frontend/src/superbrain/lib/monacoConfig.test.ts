import { expect, it, vi } from 'vitest';

const loader = vi.hoisted(() => ({ config: vi.fn() }));
const helper = vi.hoisted(() => (kind: string) => ({ default: class { kind = kind; } }));
vi.mock('@monaco-editor/loader', () => ({ default: loader }));
vi.mock('monaco-editor', () => ({ editor: {} }));
vi.mock('monaco-editor/editor/editor.worker?worker', () => helper('the editor'));
vi.mock('monaco-editor/languages/features/css/css.worker?worker', () => helper('css'));
vi.mock('monaco-editor/languages/features/html/html.worker?worker', () => helper('html'));
vi.mock('monaco-editor/languages/features/json/json.worker?worker', () => helper('json'));
vi.mock('monaco-editor/languages/features/typescript/ts.worker?worker', () => helper('typescript'));

it('gives the editor helpers that are files of their own', async () => {
  await import('./monacoConfig');
  const asked = (label: string) => (globalThis.MonacoEnvironment!.getWorker!('workerMain.js', label) as unknown as { kind: string }).kind;
  expect(asked('editorWorkerService')).toBe('the editor');
  expect(['css', 'scss', 'less'].map(asked)).toEqual(['css', 'css', 'css']);
  expect(['html', 'handlebars', 'razor'].map(asked)).toEqual(['html', 'html', 'html']);
  expect(asked('json')).toBe('json');
  expect(['typescript', 'javascript'].map(asked)).toEqual(['typescript', 'typescript']);
  expect(loader.config).toHaveBeenCalledExactlyOnceWith({ monaco: expect.objectContaining({ editor: {} }) });
});
