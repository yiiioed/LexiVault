import { autocompletion, insertCompletionText } from '@codemirror/autocomplete';
import { syntaxTree } from '@codemirror/language';
import { WidgetType } from '@codemirror/view';

const key = value => value.trim().normalize('NFC').toLowerCase();
const stem = value => value.replace(/\.md$/i, '');

export function noteIndex(entries) {
  const byName = new Map(), byPath = new Map(), options = [];
  const add = (map, name, entry) => {
    const k = key(name);
    if (!map.has(k)) map.set(k, []);
    map.get(k).push(entry);
  };
  for (const entry of entries) {
    if (entry.kind !== 'markdown') continue;
    const path = stem(entry.path), title = path.split('/').pop();
    add(byName, title, entry);
    add(byPath, path, entry);
    options.push({ entry, path, title });
  }
  for (const item of options) {
    item.target = byName.get(key(item.title)).length > 1
      ? (item.path.includes('/') ? item.path : './' + item.path) : item.title;
  }
  return {
    options,
    find(target) {
      const path = stem(target.trim());
      return (path.includes('/') ? byPath.get(key(path.replace(/^\.\//, ''))) : byName.get(key(path))) || [];
    },
  };
}

export const wikiSyntax = {
  defineNodes: ['WikiLink'],
  parseInline: [{
    name: 'WikiLink', before: 'Link',
    parse(cx, char, pos) {
      if (char !== 91 || cx.char(pos + 1) !== 91) return -1;
      const match = /^\[\[([^\[\]\n|]+)(?:\|[^\[\]\n]*)?\]\]/.exec(cx.slice(pos, pos + 2048));
      if (!match?.[1].trim()) return -1;
      return cx.addElement(cx.elt('WikiLink', pos, pos + match[0].length));
    },
  }],
};

export class WikiLink extends WidgetType {
  constructor(source, index) {
    super();
    const [target, alias] = source.slice(2, -2).split('|');
    this.target = target.trim();
    this.label = alias?.trim() || this.target;
    const matches = index.find(this.target);
    this.hint = matches.length === 1 ? matches[0].path : matches.length ? '同名笔记，请选择完整路径' : '笔记不存在，点击新建';
    this.unresolved = matches.length !== 1;
  }
  eq(other) {
    return this.label === other.label && this.target === other.target && this.hint === other.hint && this.unresolved === other.unresolved;
  }
  toDOM() {
    const link = document.createElement('a');
    link.href = '#';
    link.dataset.readerWiki = this.target;
    link.title = this.hint;
    link.textContent = this.label;
    link.classList.toggle('is-unresolved', this.unresolved);
    link.addEventListener('mousedown', e => e.preventDefault());
    return link;
  }
}

export function wikiCompletion(index) {
  return autocompletion({
    activateOnTypingDelay: 40, interactionDelay: 0,
    override: [context => {
      const { state, pos } = context;
      const line = state.doc.lineAt(pos);
      const match = /\[\[([^\[\]|]*)$/.exec(state.sliceDoc(line.from, pos));
      if (!match || state.sliceDoc(line.from, line.from + match.index).endsWith('\\')) return null;
      for (let node = syntaxTree(state).resolveInner(pos, -1); node; node = node.parent) {
        if (['FencedCode', 'InlineCode', 'CodeBlock', 'URL'].includes(node.name)) return null;
      }
      const query = key(match[1]);
      const options = index().options.filter(item => key(item.path).includes(query)).map(item => ({
        label: item.title, detail: item.entry.path.split('/').slice(0, -1).join('/') || '根目录',
        apply(view, completion, from, to) {
          const suffix = view.state.sliceDoc(to, view.state.doc.lineAt(to).to);
          const closing = /^([^\[\]|]*)(\|[^\[\]]*)?\]\]|^\]/.exec(suffix);
          const end = to + (closing?.[0].length || 0);
          const alias = closing?.[2] || '';
          view.dispatch(insertCompletionText(view.state, '[[' + item.target + alias + ']]', from, end));
        },
      }));
      return { from: line.from + match.index, options, filter: false };
    }],
  });
}
