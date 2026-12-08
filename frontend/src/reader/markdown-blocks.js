import { StateField, StateEffect } from '@codemirror/state';
import { EditorView, Decoration, WidgetType } from '@codemirror/view';
import { syntaxTree } from '@codemirror/language';
import { marked } from 'marked';
import DOMPurify from 'dompurify';

// Complex blocks use reading layout until the user places the caret inside.
class ReadingBlock extends WidgetType {
  constructor(source, paperLabel) { super(); this.source = source; this.paperLabel = paperLabel; }
  eq(other) { return other.source === this.source; }
  toDOM(view) {
    const box = document.createElement('div');
    box.className = 'md-reading-block';
    box.append(DOMPurify.sanitize(marked.parse(this.source, { async: false }), {
      RETURN_DOM_FRAGMENT: true,
      ALLOWED_TAGS: ['table', 'thead', 'tbody', 'tr', 'td', 'th', 'pre', 'code', 'hr', 'em', 'strong', 'del', 'a', 'br', 'mark'],
      ALLOWED_ATTR: ['href', 'align'], ALLOWED_URI_REGEXP: /^(?:(?:https?|mailto|paper):|#)/i,
    }));
    for (const link of box.querySelectorAll('a[href]')) {
      if (link.getAttribute('href').startsWith('paper:')) link.textContent = this.paperLabel(link.textContent);
      else { link.target = '_blank'; link.rel = 'noopener noreferrer'; }
    }
    const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    const texts = [];
    while (walker.nextNode()) if (walker.currentNode.parentElement.closest('td, th') && !walker.currentNode.parentElement.closest('code')) texts.push(walker.currentNode);
    for (const text of texts) {
      const parts = text.data.split(/==([^=\n]+)==/g);
      if (parts.length > 1) text.replaceWith(...parts.map((part, index) => {
        if (index % 2 === 0) return part;
        const mark = document.createElement('mark'); mark.textContent = part; return mark;
      }));
    }
    box.addEventListener('mousedown', event => {
      if (event.button === 0 && !event.target.closest('a[href]')) event.preventDefault();
    });
    box.addEventListener('click', event => {
      if (event.button !== 0 || event.target.closest('a[href]')) return;
      event.preventDefault();
      const start = view.state.doc.lineAt(view.posAtDOM(box));
      const row = event.target.closest('tr');
      const offset = row ? row.rowIndex + (row.rowIndex > 0 ? 1 : 0) : 0;
      const line = view.state.doc.line(start.number + offset);
      const cell = event.target.closest('td,th');
      const column = cell ? Math.max(0, line.text.indexOf(cell.textContent)) : 0;
      view.focus();
      view.dispatch({ selection: { anchor: line.from + column }, effects: focusEffect.of(true), scrollIntoView: true });
    });
    return box;
  }
}

const focusEffect = StateEffect.define();
export function readingBlocks(paperLabel) {
  function layout(state, focused) {
    const ranges = [];
    syntaxTree(state).iterate({ enter({ name, from, to }) {
      if (!['Table', 'FencedCode', 'CodeBlock', 'HorizontalRule'].includes(name)) return;
      if (!focused || !state.selection.ranges.some(r => r.from <= to && r.to >= from)) {
        const widget = new ReadingBlock(state.sliceDoc(from, to), paperLabel);
        ranges.push(Decoration.replace({ block: true, widget }).range(from, to));
      }
      return false;
    } });
    return { focused, decorations: Decoration.set(ranges, true) };
  }
  const field = StateField.define({
    create: state => layout(state, false),
    update(value, tr) {
      const focused = tr.effects.find(effect => effect.is(focusEffect))?.value ??
        (value.focused || tr.isUserEvent('input') || tr.isUserEvent('select'));
      if (tr.docChanged || tr.selection || focused !== value.focused || syntaxTree(tr.startState) !== syntaxTree(tr.state))
        return layout(tr.state, focused);
      return value;
    },
    provide: field => EditorView.decorations.from(field, state => state.decorations),
  });
  return [field, EditorView.focusChangeEffect.of((state, focused) => focusEffect.of(focused))];
}
