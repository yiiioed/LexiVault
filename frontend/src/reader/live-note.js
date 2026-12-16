import { EditorState, Prec, StateEffect, StateField } from '@codemirror/state';
import { Decoration, EditorView, ViewPlugin, WidgetType, keymap, placeholder, scrollPastEnd } from '@codemirror/view';
import { defaultKeymap, history, historyKeymap } from '@codemirror/commands';
import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { syntaxTree } from '@codemirror/language';
import { readingBlocks } from './markdown-blocks.js';
import { WikiLink, wikiCompletion, wikiSyntax } from './wiki.js';

const refreshLinks = StateEffect.define();

const highlightDelimiter = { resolve: 'Highlight', mark: 'HighlightMark' };
const highlightSyntax = {
  defineNodes: ['Highlight', 'HighlightMark'],
  parseInline: [{
    name: 'Highlight',
    parse(context, char, pos) {
      if (char !== 61 || context.char(pos + 1) !== 61) return -1;
      const before = context.char(pos - 1), after = context.char(pos + 2);
      const hasText = code => code > 0 && !/\s/.test(String.fromCharCode(code));
      return context.addDelimiter(highlightDelimiter, pos, pos + 2, hasText(after), hasText(before));
    },
  }],
};

// Track only stars inserted by the editor so typing a closer never consumes user text.
const setCloser = StateEffect.define();
const boldCloser = StateField.define({
  create: () => null,
  update(pair, tr) {
    for (const effect of tr.effects) if (effect.is(setCloser)) return effect.value;
    if (!pair || !tr.docChanged) return pair;
    const from = tr.changes.mapPos(pair.from, 1), to = tr.changes.mapPos(pair.to, -1);
    return to - from === pair.to - pair.from && tr.newDoc.sliceString(from, to) === '*'.repeat(to - from)
      ? { from, to } : null;
  },
});

function emptyBoldPair(state, pos, pair) {
  return pair?.from === pos && pair.to === pos + 2 && state.sliceDoc(Math.max(0, pos - 2), pos) === '**';
}
const pairBold = EditorView.inputHandler.of((view, from, to, text) => {
  const { state } = view;
  if (view.composing || from !== to || state.selection.ranges.length !== 1) return false;
  const pair = state.field(boldCloser);
  if (text === ' ' && emptyBoldPair(state, from, pair)) {
    view.dispatch({ changes: { from, to: pair.to, insert: text }, selection: { anchor: from + 1 },
      effects: setCloser.of(null), userEvent: 'input.type' });
    return true;
  }
  if (text !== '*') return false;
  if (pair?.from === from) {
    if (emptyBoldPair(state, from, pair)) {
      // A third consecutive star can start a horizontal rule or strong emphasis with italics.
      view.dispatch({ changes: { from, to: pair.to, insert: '*' }, selection: { anchor: from + 1 },
        effects: setCloser.of(null), userEvent: 'input.type' });
    } else {
      const next = from + 1;
      view.dispatch({ selection: { anchor: next }, effects: setCloser.of(next < pair.to ? { from: next, to: pair.to } : null) });
    }
    return true;
  }
  const line = state.doc.lineAt(from), prefix = state.sliceDoc(line.from, from);
  if (!prefix.endsWith('*') || prefix.endsWith('**') || /(?:^|[^\\])(?:\\\\)*\\\*$/.test(prefix) ||
      (from < line.to && !/\s/.test(state.sliceDoc(from, from + 1)))) return false;
  for (let node = syntaxTree(state).resolveInner(from, -1); node; node = node.parent) {
    if (['InlineCode', 'FencedCode', 'CodeBlock', 'URL', 'LinkDestination'].includes(node.name)) return false;
  }
  // An existing unclosed opener may be receiving its manually typed closing stars.
  const typed = state.update({ changes: { from, insert: '*' } });
  const token = syntaxTree(typed.state).resolveInner(from + 1, -1);
  if (token.name === 'EmphasisMark' && token.parent?.to === from + 1) return false;
  view.dispatch({ changes: { from, insert: '***' }, selection: { anchor: from + 1 },
    effects: setCloser.of({ from: from + 1, to: from + 3 }), userEvent: 'input.type' });
  return true;
});
const boldPairKeys = keymap.of([
  { key: 'Backspace', run(view) {
    const { state } = view, { head, empty } = state.selection.main, pair = state.field(boldCloser);
    if (!empty || !emptyBoldPair(state, head, pair)) return false;
    view.dispatch({ changes: { from: head - 1, to: pair.to }, selection: { anchor: head - 1 },
      effects: setCloser.of(null), userEvent: 'delete.backward' });
    return true;
  } },
  { key: 'Enter', run(view) {
    const { state } = view, range = state.selection.main, pair = state.field(boldCloser);
    if (range.empty && pair?.from === range.head) {
      if (emptyBoldPair(state, range.head, pair)) {
        view.dispatch({ changes: { from: pair.from, to: pair.to }, effects: setCloser.of(null) });
      } else view.dispatch({ selection: { anchor: pair.to }, effects: setCloser.of(null) });
    }
    return false; // Let the Markdown newline command continue lists and quotes as usual.
  } },
]);

class NoteLink extends WidgetType {
  constructor(label, href) { super(); this.label = label; this.href = href; }
  eq(other) { return this.label === other.label && this.href === other.href; }
  toDOM() {
    const link = document.createElement('a');
    link.textContent = this.label;
    link.href = this.href;
    if (!this.href.startsWith('paper:')) { link.target = '_blank'; link.rel = 'noopener noreferrer'; }
    link.addEventListener('mousedown', event => event.preventDefault());
    return link;
  }
}

class TaskBox extends WidgetType {
  constructor(checked) { super(); this.checked = checked; }
  eq(other) { return this.checked === other.checked; }
  toDOM(view) {
    const box = document.createElement('input');
    box.type = 'checkbox'; box.checked = this.checked;
    box.setAttribute('aria-label', '标记待办完成');
    box.addEventListener('change', () => {
      const from = view.posAtDOM(box);
      view.dispatch({ changes: { from, to: from + 3, insert: box.checked ? '[x]' : '[ ]' } });
    });
    return box;
  }
}

function liveStyles(view, paperLabel, index) {
  const { doc, selection } = view.state;
  const tree = syntaxTree(view.state), ranges = [];
  const editing = (from, to) => view.hasFocus && selection.ranges.some(r =>
    r.empty ? r.head >= from && r.head < to : r.from < to && r.to > from);
  const mark = (from, to, name, tagName = 'span') => ranges.push(Decoration.mark({ class: 'md-' + name, tagName }).range(from, to));
  const hide = (from, to) => ranges.push(Decoration.replace({}).range(from, to));
  const styleLine = (from, name) => ranges.push(Decoration.line({ class: 'md-' + name }).range(doc.lineAt(from).from));
  for (const { from, to } of view.visibleRanges) {
    tree.iterate({ from, to, enter({ name, node, from: start, to: end }) {
      const line = doc.lineAt(start);
      if (/^(ATX|Setext)Heading[1-6]$/.test(name)) styleLine(start, 'heading md-h' + name.slice(-1));
      if (name === 'QuoteMark') styleLine(start, 'quote');
      // Hide only Markdown escape prefixes. A literal backslash is encoded as a pair.
      if (name === 'Escape' && node.parent?.parent?.name === 'Blockquote') hide(start, start + 1);
      if (name === 'WikiLink' && !editing(start + 1, end)) {
        const widget = new WikiLink(doc.sliceString(start, end), index());
        ranges.push(Decoration.replace({ widget }).range(start, end));
        return false;
      }
      if (name === 'StrongEmphasis') mark(start, end, 'bold', 'strong');
      if (name === 'Emphasis') mark(start, end, 'italic', 'em');
      if (name === 'Strikethrough') mark(start, end, 'strike', 'del');
      if (name === 'Highlight') {
        // "====" can be parsed as two adjacent delimiters, including while
        // typing. Leave it literal. An empty mark disables the whole view plugin.
        if (end - start <= 4) return false;
        // Replacement widgets add invisible images that browsers treat as word
        // boundaries. Keep both delimiters in the text flow, even when hidden.
        const show = editing(start, end);
        mark(show ? start : start + 2, show ? end : end - 2, 'highlight', 'mark');
        if (!show) {
          mark(start, start + 2, 'highlight-delimiter');
          mark(end - 2, end, 'highlight-delimiter');
        }
      }
      if (name === 'InlineCode' || name === 'CodeText') mark(start, end, 'code');
      if (name === 'TaskMarker' && !editing(start, end)) {
        const widget = new TaskBox(doc.sliceString(start, end).toLowerCase() === '[x]');
        ranges.push(Decoration.replace({ widget }).range(start, end));
      }
      if (name === 'Link' && !editing(start + 1, end) && end <= line.to) {
        const url = node.getChild('URL'), marks = node.getChildren('LinkMark');
        if (!url || marks.length < 2) return;
        const href = doc.sliceString(url.from, url.to);
        if (!/^(https?:\/\/|mailto:|paper:\/\/)/i.test(href)) return;
        const label = doc.sliceString(marks[0].to, marks[1].from);
        const widget = new NoteLink(href.startsWith('paper:') ? paperLabel(label) : label, href);
        ranges.push(Decoration.replace({ widget }).range(start, end));
        return false;
      }
      if (['HeaderMark', 'QuoteMark', 'EmphasisMark', 'CodeMark', 'StrikethroughMark'].includes(name)) {
        const owner = node.parent;
        const show = name === 'QuoteMark' ? editing(line.from, line.to + 1)
          : editing(owner.from, name === 'HeaderMark' ? owner.to + 1 : owner.to);
        if (show) return;
        const space = (name === 'HeaderMark' || name === 'QuoteMark') && doc.sliceString(end, end + 1) === ' ';
        hide(start, space ? end + 1 : end);
      }
      if (!editing(line.from, line.to + 1) && name === 'ListMark' && node.parent?.parent?.name === 'BulletList') {
        mark(start, end, 'bullet');
      }
    } });
  }
  return Decoration.set(ranges, true);
}

export function createLiveNote(parent, value, onChange, paperLabel, index) {
  const decorations = ViewPlugin.fromClass(class {
    constructor(view) { this.decorations = liveStyles(view, paperLabel, index); }
    update(update) {
      if (update.docChanged || update.selectionSet || update.viewportChanged || update.focusChanged ||
          syntaxTree(update.startState) !== syntaxTree(update.state) ||
          update.transactions.some(tr => tr.effects.some(effect => effect.is(refreshLinks)))) {
        this.decorations = liveStyles(update.view, paperLabel, index);
      }
    }
  }, { decorations: plugin => plugin.decorations });
  const extensions = [
    Prec.highest(wikiCompletion(index)), boldCloser, pairBold, Prec.highest(boldPairKeys),
    markdown({ base: markdownLanguage, extensions: [highlightSyntax, wikiSyntax] }), history(), keymap.of([...historyKeymap, ...defaultKeymap]), EditorView.lineWrapping,
    scrollPastEnd(), placeholder('写下此刻的想法…'), decorations, readingBlocks(paperLabel),
    EditorView.contentAttributes.of({ 'aria-label': '实时编辑 Markdown 阅读笔记', spellcheck: 'false' }),
    EditorView.updateListener.of(update => {
      if (update.docChanged) onChange(update.state.doc.toString());
    }),
  ];
  const stateFor = doc => EditorState.create({ doc, extensions });
  const view = new EditorView({ parent, state: stateFor(value) });
  return {
    refreshLinks() { view.dispatch({ effects: refreshLinks.of(null) }); },
    sync(text) { if (view.state.doc.toString() !== text) view.setState(stateFor(text)); },
    get selection() { return view.state.selection.main; },
    highlightSelection() {
      const { from, to } = view.state.selection.main;
      // A line selection can include its newline. Keep whitespace outside the
      // delimiters so the parser recognizes each highlight and hides both marks.
      const changes = [];
      for (const match of view.state.sliceDoc(from, to).matchAll(/\S(?:[^\n]*\S)?/g)) {
        const start = from + match.index;
        const end = start + match[0].length;
        // Selecting rendered text may include either or both hidden delimiters.
        let node = syntaxTree(view.state).resolveInner(start, 1);
        while (node && node.name !== 'Highlight') node = node.parent;
        if (node && end <= node.to) continue;
        changes.push({ from: start, to: end, insert: '==' + match[0] + '==' });
      }
      if (changes.length) {
        const last = changes[changes.length - 1];
        view.dispatch({ changes, selection: { anchor: last.to + 4 * changes.length }, scrollIntoView: true });
      }
      view.focus();
    },
    insert(text, append) {
      const { from, to } = append ? { from: view.state.doc.length, to: view.state.doc.length } : view.state.selection.main;
      view.dispatch({ changes: { from, to, insert: text }, selection: { anchor: from + text.length }, scrollIntoView: true });
      view.focus();
    },
    destroy() { view.destroy(); },
  };
}
