import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react';
import { Compartment, EditorState, type Extension } from '@codemirror/state';
import {
  EditorView,
  keymap,
  lineNumbers,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  drawSelection,
  dropCursor,
  rectangularSelection,
  crosshairCursor,
  placeholder as cmPlaceholder,
} from '@codemirror/view';
import { defaultKeymap, history, historyKeymap, indentWithTab, redo as cmRedo, undo as cmUndo } from '@codemirror/commands';
import { searchKeymap, highlightSelectionMatches, openSearchPanel } from '@codemirror/search';
import { autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap, type Completion, type CompletionContext, type CompletionResult } from '@codemirror/autocomplete';
import { lintKeymap, setDiagnostics, type Diagnostic } from '@codemirror/lint';
import { syntaxHighlighting, HighlightStyle, indentOnInput, bracketMatching, foldGutter, foldKeymap, StreamLanguage, indentUnit } from '@codemirror/language';
import { tags as t } from '@lezer/highlight';
import { python } from '@codemirror/lang-python';
import { javascript } from '@codemirror/lang-javascript';
import { html } from '@codemirror/lang-html';
import { css } from '@codemirror/lang-css';
import { json } from '@codemirror/lang-json';
import { markdown } from '@codemirror/lang-markdown';
import { yaml } from '@codemirror/lang-yaml';
import { sql } from '@codemirror/lang-sql';
import { xml } from '@codemirror/lang-xml';
import { cpp } from '@codemirror/lang-cpp';
import { java } from '@codemirror/lang-java';
import { php } from '@codemirror/lang-php';
import { rust } from '@codemirror/lang-rust';
import { go } from '@codemirror/lang-go';
import { shell } from '@codemirror/legacy-modes/mode/shell';
import { powerShell } from '@codemirror/legacy-modes/mode/powershell';
import { ruby } from '@codemirror/legacy-modes/mode/ruby';
import { lua } from '@codemirror/legacy-modes/mode/lua';
import { toml } from '@codemirror/legacy-modes/mode/toml';
import { dockerFile } from '@codemirror/legacy-modes/mode/dockerfile';

export interface EditorCompletion {
  label: string;
  type?: string;
  detail?: string;
  source?: string;
  boost?: number;
}

function makeCompletionSource(getItems: () => EditorCompletion[]) {
  return (context: CompletionContext): CompletionResult | null => {
    const word = context.matchBefore(/[\w$#@.-]+/);
    if (!word || (word.from === word.to && !context.explicit)) return null;
    const prefix = word.text.toLowerCase();
    const items = getItems();
    if (!items.length) return null;
    const seen = new Set<string>();
    const options: Completion[] = [];
    for (const item of items) {
      const label = String(item.label || '');
      if (!label) continue;
      const low = label.toLowerCase();
      if (prefix && !low.startsWith(prefix) && !low.includes(prefix)) continue;
      const key = `${label}|${item.type || ''}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const matchBoost = prefix && low.startsWith(prefix) ? 20 : 0;
      options.push({ label, type: item.type || 'text', detail: item.detail || item.source || '', boost: Number(item.boost || 0) + matchBoost });
      if (options.length >= 160) break;
    }
    if (!options.length) return null;
    return { from: word.from, options, validFor: /^[\w$#@.-]*$/ };
  };
}

export interface EditorProblem {
  line: number;
  col: number;
  end_col?: number;
  severity?: string;
  message: string;
  source?: string;
}

export type CodeEditorHandle = {
  focus: () => void;
  undo: () => void;
  redo: () => void;
  openSearch: () => void;
  getSelection: () => string;
  getCursor: () => { line: number; col: number; selection: number };
  jumpToLine: (line: number, col?: number) => void;
  insertText: (text: string) => void;
};

const studioHighlight = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.moduleKeyword, t.operatorKeyword], color: 'var(--cm-keyword, #c792ea)' },
  { tag: [t.string, t.special(t.string), t.regexp], color: 'var(--cm-string, #a5d6a7)' },
  { tag: [t.number, t.bool, t.null, t.atom], color: 'var(--cm-number, #f78c6c)' },
  { tag: [t.comment, t.lineComment, t.blockComment, t.docComment], color: 'var(--cm-comment, #7f8c98)', fontStyle: 'italic' },
  { tag: [t.function(t.variableName), t.function(t.propertyName), t.labelName], color: 'var(--cm-function, #82aaff)' },
  { tag: [t.typeName, t.className, t.namespace], color: 'var(--cm-type, #ffcb6b)' },
  { tag: [t.propertyName, t.attributeName], color: 'var(--cm-property, #80cbc4)' },
  { tag: [t.operator, t.punctuation, t.bracket], color: 'var(--cm-punct, #89ddff)' },
  { tag: [t.tagName], color: 'var(--cm-tag, #f07178)' },
  { tag: [t.heading], color: 'var(--cm-heading, #82aaff)', fontWeight: '700' },
  { tag: [t.link, t.url], color: 'var(--cm-link, #80cbc4)', textDecoration: 'underline' },
  { tag: [t.invalid], color: '#ff5370' },
]);

const baseTheme = EditorView.theme({
  '&': { height: '100%', fontSize: '13px', backgroundColor: 'var(--nf-code-bg, #0b1020)', color: 'var(--nf-code-fg, #dbe4f3)' },
  '.cm-scroller': { fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace', lineHeight: '1.55', overflow: 'auto' },
  '.cm-gutters': { backgroundColor: 'var(--nf-code-gutter, #0a0f1c)', color: '#5b6b84', border: 'none', borderRight: '1px solid rgba(148,163,184,.14)' },
  '.cm-activeLine': { backgroundColor: 'rgba(99, 179, 237, 0.07)' },
  '.cm-activeLineGutter': { backgroundColor: 'rgba(99, 179, 237, 0.10)', color: '#b6c6dd' },
  '.cm-content': { caretColor: '#7dd3fc' },
  '.cm-cursor, .cm-dropCursor': { borderLeftColor: '#7dd3fc' },
  '&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection': { backgroundColor: 'rgba(56, 139, 253, 0.35)' },
  '.cm-searchMatch': { backgroundColor: 'rgba(250, 204, 21, .25)', outline: '1px solid rgba(250, 204, 21, .45)' },
  '.cm-searchMatch.cm-searchMatch-selected': { backgroundColor: 'rgba(250, 204, 21, .5)' },
  '.cm-selectionMatch': { backgroundColor: 'rgba(94, 234, 212, .18)' },
  '.cm-matchingBracket': { backgroundColor: 'rgba(94, 234, 212, .22)', outline: '1px solid rgba(94, 234, 212, .4)' },
  '.cm-tooltip': { backgroundColor: '#111a2e', color: '#dbe4f3', border: '1px solid rgba(148,163,184,.25)', borderRadius: '8px' },
  '.cm-tooltip-autocomplete > ul > li[aria-selected]': { backgroundColor: 'rgba(56, 139, 253, .35)', color: '#fff' },
  '.cm-panels': { backgroundColor: '#0e1629', color: '#dbe4f3', borderTop: '1px solid rgba(148,163,184,.2)' },
  '.cm-panel input, .cm-panel button': { fontSize: '12px' },
  '.cm-foldGutter span': { cursor: 'pointer' },
});

function languageFor(lang: string, path: string): Extension {
  const l = (lang || '').toLowerCase();
  const ext = (path.split('.').pop() || '').toLowerCase();
  if (l === 'python' || ext === 'py') return python();
  if (l === 'typescript' || ext === 'ts') return javascript({ typescript: true });
  if (l === 'tsx' || ext === 'tsx') return javascript({ typescript: true, jsx: true });
  if (l === 'javascript' || ext === 'js' || ext === 'mjs' || ext === 'cjs') return javascript();
  if (l === 'jsx' || ext === 'jsx') return javascript({ jsx: true });
  if (l === 'html' || ext === 'html' || ext === 'htm' || l === 'vue' || l === 'svelte') return html();
  if (l === 'css' || l === 'scss' || l === 'less' || ['css', 'scss', 'less'].includes(ext)) return css();
  if (l === 'json' || ext === 'json' || ext === 'jsonc') return json();
  if (l === 'markdown' || ext === 'md' || ext === 'mdx') return markdown();
  if (l === 'yaml' || l === 'yml' || ext === 'yaml' || ext === 'yml') return yaml();
  if (l === 'sql' || ext === 'sql') return sql();
  if (l === 'xml' || ext === 'xml' || ext === 'svg' || ext === 'plist' || ext === 'csproj') return xml();
  if (l === 'cpp' || l === 'c' || ['cpp', 'cc', 'cxx', 'c', 'h', 'hpp'].includes(ext)) return cpp();
  if (l === 'java' || ext === 'java' || ext === 'kt' || ext === 'kts') return java();
  if (l === 'php' || ext === 'php') return php();
  if (l === 'rust' || ext === 'rs') return rust();
  if (l === 'go' || ext === 'go') return go();
  if (l === 'shell' || l === 'bash' || l === 'sh' || ['sh', 'bash', 'zsh'].includes(ext)) return StreamLanguage.define(shell);
  if (l === 'powershell' || l === 'ps1' || ['ps1', 'psm1', 'psd1'].includes(ext)) return StreamLanguage.define(powerShell);
  if (l === 'ruby' || ext === 'rb') return StreamLanguage.define(ruby);
  if (l === 'lua' || ext === 'lua') return StreamLanguage.define(lua);
  if (l === 'toml' || ext === 'toml') return StreamLanguage.define(toml);
  if (l === 'dockerfile' || ext === 'dockerfile' || path.toLowerCase().endsWith('dockerfile')) return StreamLanguage.define(dockerFile);
  if (ext === 'ini' || ext === 'cfg' || ext === 'conf' || ext === 'env' || ext === 'properties') return StreamLanguage.define(toml);
  return [];
}

export const CodeEditor = forwardRef<CodeEditorHandle, {
  value: string;
  language?: string;
  path?: string;
  readOnly?: boolean;
  placeholder?: string;
  onChange?: (value: string) => void;
  onSave?: () => void;
  onCursor?: (info: { line: number; col: number; selection: number }) => void;
  problems?: EditorProblem[];
  completions?: EditorCompletion[];
}>(function CodeEditor({ value, language = 'text', path = '', readOnly = false, placeholder, onChange, onSave, onCursor, problems, completions = [] }, ref) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<EditorView | null>(null);
  const langCompartment = useRef(new Compartment());
  const readOnlyCompartment = useRef(new Compartment());
  const callbacks = useRef({ onChange, onSave, onCursor });
  callbacks.current = { onChange, onSave, onCursor };
  const completionsRef = useRef<EditorCompletion[]>(completions);
  completionsRef.current = completions;
  const langKey = `${language}|${path}`;

  useEffect(() => {
    if (!hostRef.current) return undefined;
    const state = EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightSpecialChars(),
        history(),
        foldGutter(),
        drawSelection(),
        dropCursor(),
        EditorState.allowMultipleSelections.of(true),
        indentOnInput(),
        indentUnit.of('    '),
        syntaxHighlighting(studioHighlight),
        bracketMatching(),
        closeBrackets(),
        autocompletion({ activateOnTyping: true, override: [makeCompletionSource(() => completionsRef.current)] }),
        rectangularSelection(),
        crosshairCursor(),
        highlightActiveLine(),
        highlightSelectionMatches(),
        keymap.of([
          ...closeBracketsKeymap,
          ...defaultKeymap,
          ...searchKeymap,
          ...historyKeymap,
          ...foldKeymap,
          ...completionKeymap,
          ...lintKeymap,
          indentWithTab,
          { key: 'Mod-s', preventDefault: true, run: () => { callbacks.current.onSave?.(); return true; } },
        ]),
        EditorView.theme({}, { dark: true }),
        baseTheme,
        langCompartment.current.of(languageFor(language, path)),
        readOnlyCompartment.current.of([EditorState.readOnly.of(readOnly), EditorView.editable.of(!readOnly)]),
        cmPlaceholder(placeholder || ''),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) callbacks.current.onChange?.(update.state.doc.toString());
          if (update.selectionSet || update.docChanged) {
            const head = update.state.selection.main.head;
            const line = update.state.doc.lineAt(head);
            callbacks.current.onCursor?.({ line: line.number, col: head - line.from + 1, selection: update.state.selection.ranges.reduce((sum, r) => sum + (r.to - r.from), 0) });
          }
        }),
      ],
    });
    const view = new EditorView({ state, parent: hostRef.current });
    viewRef.current = view;
    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // The editor is keyed by file/tab on the page; value changes are synced below without recreating state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Reconfigure language without recreating the editor.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({ effects: langCompartment.current.reconfigure(languageFor(language, path)) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [langKey]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({ effects: readOnlyCompartment.current.reconfigure([EditorState.readOnly.of(readOnly), EditorView.editable.of(!readOnly)]) });
  }, [readOnly]);

  // Sync external value changes (e.g. format, apply AI edit, undo of saved state) without losing cursor for identical text.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    const normalized = value.replace(/\r\n/g, '\n');
    if (normalized !== current) {
      view.dispatch({ changes: { from: 0, to: current.length, insert: normalized } });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  // Push backend diagnostics into the editor.
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const doc = view.state.doc;
    const diags: Diagnostic[] = [];
    for (const item of problems || []) {
      const lineNo = Math.max(1, Math.min(doc.lines, Number(item.line) || 1));
      const line = doc.line(lineNo);
      const from = Math.min(line.to, line.from + Math.max(0, (Number(item.col) || 1) - 1));
      const to = Math.min(line.to, line.from + Math.max(1, (Number(item.end_col) || Number(item.col) || 1) - 1));
      diags.push({
        from,
        to: Math.max(from, to),
        severity: item.severity === 'warning' ? 'warning' : item.severity === 'info' ? 'info' : 'error',
        message: item.message || 'Problem',
        source: item.source || 'diagnostics',
      });
    }
    view.dispatch(setDiagnostics(view.state, diags));
  }, [problems]);

  useImperativeHandle(
    ref,
    () => ({
      focus: () => viewRef.current?.focus(),
      undo: () => { if (viewRef.current) cmUndo(viewRef.current); },
      redo: () => { if (viewRef.current) cmRedo(viewRef.current); },
      openSearch: () => { if (viewRef.current) openSearchPanel(viewRef.current); },
      getSelection: () => {
        const view = viewRef.current;
        if (!view) return '';
        const sel = view.state.selection.main;
        return view.state.sliceDoc(sel.from, sel.to);
      },
      getCursor: () => {
        const view = viewRef.current;
        if (!view) return { line: 1, col: 1, selection: 0 };
        const head = view.state.selection.main.head;
        const line = view.state.doc.lineAt(head);
        return { line: line.number, col: head - line.from + 1, selection: view.state.selection.ranges.reduce((sum, r) => sum + (r.to - r.from), 0) };
      },
      jumpToLine: (lineNo: number, col = 1) => {
        const view = viewRef.current;
        if (!view) return;
        const doc = view.state.doc;
        const clamped = Math.max(1, Math.min(doc.lines, lineNo));
        const line = doc.line(clamped);
        const pos = Math.min(line.to, line.from + Math.max(0, col - 1));
        view.dispatch({ selection: { anchor: pos }, effects: EditorView.scrollIntoView(pos, { y: 'center' }) });
        view.focus();
      },
      insertText: (text: string) => {
        const view = viewRef.current;
        if (!view) return;
        const sel = view.state.selection.main;
        view.dispatch({ changes: { from: sel.from, to: sel.to, insert: text }, selection: { anchor: sel.from + text.length } });
        view.focus();
      },
    }),
    [],
  );

  return <div className="nf-code-editor" ref={hostRef} data-testid="code-editor" data-language={language} data-path={path} />;
});
