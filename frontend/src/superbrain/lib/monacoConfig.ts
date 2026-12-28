/// <reference types="vite/client" />
import loader from '@monaco-editor/loader';
import * as monaco from 'monaco-editor';
import EditorHelper from 'monaco-editor/editor/editor.worker?worker';
import CssHelper from 'monaco-editor/languages/features/css/css.worker?worker';
import HtmlHelper from 'monaco-editor/languages/features/html/html.worker?worker';
import JsonHelper from 'monaco-editor/languages/features/json/json.worker?worker';
import TypeScriptHelper from 'monaco-editor/languages/features/typescript/ts.worker?worker';

/** By the name the editor asks for. Every other name is the editor's own helper. */
const HELPERS: Record<string, new () => Worker> = {
  css: CssHelper, scss: CssHelper, less: CssHelper,
  html: HtmlHelper, handlebars: HtmlHelper, razor: HtmlHelper,
  json: JsonHelper,
  typescript: TypeScriptHelper, javascript: TypeScriptHelper,
};

// The editor finds links, equal words and suggestions in helpers beside the page. Left to
// itself it starts the first one from a small file that the build packs into the program as
// text, and the page's own rules refuse to run text: until 28 December 2026 every file
// opened in the finished program threw an error.
globalThis.MonacoEnvironment = { getWorker: (_module, label) => new (HELPERS[label] ?? EditorHelper)() };

loader.config({ monaco });
