import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const bundle = await build({ stdin: { resolveDir:root, contents:`import './src/reader/app.js';
    import { EditorView } from '@codemirror/view';
    window.noteView = () => EditorView.findFromDOM(document.querySelector('#reader-note-live .cm-content'));` }, bundle: true, write: false, format: 'iife',
  define: { 'import.meta.url': JSON.stringify('http://localhost/generated/reader.js'),__PDFJS_WORKER_URL__:JSON.stringify('/vendor/pdf.worker.test.js') },
  plugins: [{ name: 'pdf-fixture', setup(builder) {
    builder.onResolve({ filter: /^pdfjs-dist/ }, () => ({ path: 'pdf-fixture', namespace: 'fixture' }));
    builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({ contents: `
      export const GlobalWorkerOptions={};
      export class TextLayer { async render(){} cancel(){} }
      export function getDocument(){ if(globalThis.readerPDFOpenFailures){globalThis.readerPDFOpenFailures--;return {promise:Promise.reject(new Error('Setting up fake worker failed: cached module'))};} return {promise:Promise.resolve({numPages:3,async destroy(){},async getPage(){return {
        getViewport({scale}){return {width:500*scale,height:700*scale}},render(){return {promise:Promise.resolve(),cancel(){}}},async getTextContent(){return {items:[]}}
      }}})} }` }));
  } }] });

async function until(predicate) {
  for (let i = 0; i < 120; i++) { if (predicate()) return; await new Promise(resolve => setTimeout(resolve, 10)); }
  assert.fail('Reader did not reach expected state');
}

async function fixture(t,{nested=false,libraryCollapsed=false,notesCollapsed=false,createFailures=[],trashFailure=false,saveFailure=false,url='http://localhost/reader.html',openFirst=true}={}) {
  const dom = new JSDOM(fs.readFileSync(path.join(root, 'dist/reader.html'), 'utf8'), { url, runScripts: 'outside-only', pretendToBeVisual: true });
  const { window: w } = dom, d = w.document;
  const docs = ['a'.repeat(32), 'b'.repeat(32)].map((id, index) => ({ id, title: `论文${index + 1}`, filename: 'paper.pdf', page_count: 3, last_page: 1, sha256: 'c'.repeat(64), file_available: true, source: 'local' }));
  const notes = new Map(docs.map(doc => [doc.id, { markdown: `${doc.title}原笔记`, revision: 'r1', missing: false, path: `notes/${doc.id}.md` }]));
  const copies = [], saves = [], sockets = [], fileLoads = [], folderCreates = [], imports = [], trashed = [], restored = [];
  w.localStorage.setItem('lexivault.reader.library-collapsed', String(libraryCollapsed));
  w.localStorage.setItem('lexivault.reader.notes-collapsed', String(notesCollapsed));
  const space={id:'workspace',name:'真实工作空间',path:'/local/workspace',...(nested?{layout:'files'}:{})};
  if(nested){docs[0].rel_path='课题/图学习/一.pdf';docs[1].rel_path='课题/综述/二.pdf';}
  const entries=[{kind:'folder',path:'课题',name:'课题'},{kind:'folder',path:'课题/图学习',name:'图学习'},{kind:'folder',path:'课题/综述',name:'综述'},...docs.map(d=>({kind:'pdf',path:d.rel_path,name:d.rel_path?.split('/').pop(),document_id:d.id}))];
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;};
  w.HTMLCanvasElement.prototype.getContext = () => ({});
  w.Range.prototype.getClientRects = () => [];
  w.Range.prototype.getBoundingClientRect = () => new w.DOMRect();
  let resizePDF;
  w.ResizeObserver = class {
    constructor(callback) { this.callback = callback; }
    observe(element) { if (element.id === 'reader-pdf-scroll') resizePDF = this.callback; }
    unobserve() {} disconnect() {}
  };
  w.WebSocket = class { constructor() { sockets.push(this); } close() {} };
  w.confirm = () => true;
  w.setInterval = () => 1;
  w.fetch = async (url, options = {}) => {
    let body, code = 200;
    const id = url.match(/documents\/([a-f0-9]+)/)?.[1];
    const incoming = typeof options.body === 'string' ? JSON.parse(options.body) : null;
    if (url === '/api/session') body = { token: 'test', data_dir: '/local' };
    else if (url === '/api/workspaces') body = [space];
    else if (url === '/api/workspace/current') body=space;
    else if(url.endsWith('/files')) {
      if(options.method==='POST') {
        const relative=[incoming.parent,incoming.name].filter(Boolean).join('/');
        const failure=createFailures.shift();
        if(failure){code=failure;body={message:failure===409?'同名文件或文件夹已存在。':'暂时无法创建文件夹'};if(failure===409)entries.push({kind:'folder',path:relative,name:incoming.name});}
        else if(entries.some(e=>e.path===relative)){code=409;body={message:'同名文件或文件夹已存在。'};}
        else {folderCreates.push(incoming);entries.push({kind:'folder',path:relative,name:incoming.name});body={path:relative};}
      } else body={entries,warnings:[]};
    }
    else if(url.endsWith('/files/delete')) {
      if(trashFailure){code=500;body={message:'无法移动到回收站'};}
      else {
        const removed=entries.filter(e=>e.path===incoming.path||e.path.startsWith(incoming.path+'/'));
        trashed.push({path:incoming.path,entries:removed});
        for(let i=entries.length-1;i>=0;i--)if(removed.includes(entries[i]))entries.splice(i,1);
        for(const e of removed)if(e.kind==='pdf'){const doc=docs.find(d=>d.id===e.document_id);if(doc)doc.trashed=true;}
        body={path:incoming.path,destination:'system_trash'};
      }
    }
    else if(url.endsWith('/imports')) {imports.push({directory:options.body.get('directory'),file:options.body.get('file').name});body={...docs[1],duplicate:true};}
    else if(url.endsWith('/history'))body=[{id:'d'.repeat(64),modified_at:1234567890}];
    else if(url.includes('/history/'))body={markdown:'历史中的正文'};
    else if (url.endsWith('/documents')) body = docs.filter(d=>!d.trashed);
    else if (url.endsWith('/open')) body = {id:'workspace'};
    else if (url.includes('/file?')) { fileLoads.push(url); body = {}; }
    else if (url.endsWith('/position')) body = { saved: true };
    else if (url.endsWith('/conflicts')) { copies.push(incoming.markdown); body = { path: '/local/conflicts/copy.md' }; }
    else if (url.endsWith('/note')) {
      if (options.method === 'PUT') {
        const current = notes.get(id);
        if(saveFailure){code=500;body={message:'笔记保存失败'};}
        else if (current.revision !== incoming.expected_revision) { code = 409; body = { message: '外部文件已修改', current }; }
        else { body = { ...current, markdown: incoming.markdown, revision: `saved-${saves.length}` }; notes.set(id, body); saves.push({ id, text: incoming.markdown }); }
      } else body = notes.get(id);
    } else throw new Error(`Unexpected request: ${url}`);
    return { ok: code === 200, status: code, async json() { return structuredClone(body); }, async arrayBuffer() { return new ArrayBuffer(0); } };
  };
  w.eval(bundle.outputFiles[0].text);
  t.after(() => w.close());
  await until(() => d.querySelectorAll('.reader-document').length === 2);
  if (openFirst) {
    d.querySelector('.reader-document').click();
    await until(() => d.querySelector('#reader-note-live .cm-content') && d.querySelector('#reader-pages').textContent === '/ 3');
  } else await until(() => d.querySelector('#reader-connection').textContent === '本地文件已连接');
  const noteText = () => w.noteView().state.doc.toString();
  const edit = text => w.noteView().dispatch({ changes: { from: 0, to: w.noteView().state.doc.length, insert: text } });
  let externalVersion = 0;
  const external = (text) => { notes.set(docs[0].id, { ...notes.get(docs[0].id), markdown: text, revision: `external-${++externalVersion}` }); sockets.at(-1).onmessage({ data: JSON.stringify({ type: 'workspace_changed' }) }); };
  return { w, d, noteText, notes, docs, copies, saves, edit, external, fileLoads, resizePDF, folderCreates, imports, entries, trashed, restored,
    poll:()=>sockets.at(-1).onmessage({data:JSON.stringify({type:'workspace_changed'})}) };
}

test('reloading the reader opens the selected paper and its note', async t => {
  const first = await fixture(t);
  first.d.querySelectorAll('.reader-document')[1].click();
  await until(() => first.noteText() === '论文2原笔记');
  const refreshed = await fixture(t, {url: first.w.location.href, openFirst: false});
  assert.equal(refreshed.d.querySelector('#reader-title').textContent, '论文2');
  assert.equal(refreshed.noteText(), '论文2原笔记');
  assert.equal(refreshed.d.querySelector('#reader-pages').textContent, '/ 3');
});

test('reader saves Markdown to the correct document and inserts versioned page references', async t => {
  const f = await fixture(t);
  f.edit('## 我的理解');
  f.d.querySelector('#reader-cite').click();
  f.d.querySelector('#reader-save').click();
  await until(() => f.saves.length === 1);
  assert.match(f.saves[0].text, /paper:\/\/a{32}\?revision=c{64}&page=1/);
  assert.equal(f.saves[0].id, f.docs[0].id);
  assert.equal(f.notes.get(f.docs[1].id).markdown, '论文2原笔记');
});

test('clean notes reload external changes; conflicting drafts stop navigation and survive as a copy', async t => {
  const f = await fixture(t);
  f.external('外部首次更新');
  await until(() => f.noteText() === '外部首次更新');
  f.edit('页面尚未保存的草稿');
  f.external('外部第二次更新');
  await until(() => !f.d.querySelector('#reader-conflict').hidden);
  assert.equal(f.noteText(), '页面尚未保存的草稿');
  f.d.querySelectorAll('.reader-document')[1].click();
  await new Promise(resolve => setTimeout(resolve, 25));
  assert.equal(f.d.querySelector('#reader-title').textContent, '论文1');
  assert.equal(f.saves.length, 0);
  f.d.querySelector('#reader-keep-copy').click();
  await until(() => f.copies.length && f.noteText() === '外部第二次更新');
  assert.deepEqual(f.copies, ['页面尚未保存的草稿']);
});

test('live editing renders Markdown in place and saves the original Markdown from one editor', async t => {
  const f = await fixture(t);
  const q = selector => f.d.querySelector(selector);
  const markdown = '## 方法\n\n**重要** 和 ==待验证==\n\n> 引文\n\n`==原样保留==`';
  f.edit(markdown);
  assert.equal(q('.reader-note-tabs, #reader-note-preview, textarea#reader-note'), null);
  assert.equal(q('#reader-note-live .md-h2').textContent.trim(), '方法');
  assert.equal(q('#reader-note-live .md-bold').textContent, '重要');
  assert.equal(q('#reader-note-live .md-highlight').textContent, '待验证');
  assert.equal(q('#reader-note-live .md-code').textContent, '==原样保留==');
  assert.equal(f.noteText(), markdown);
  f.w.noteView().dispatch({ selection: { anchor: 3, head: 5 } });
  q('[data-note-format="bold"]').click();
  q('#reader-save').click();
  await until(() => f.saves.length);
  assert.equal(f.saves[0].text, markdown.replace('方法', '**方法**'));
});

test('moving the caret into formatted text reveals both delimiters without changing the note', async t => {
  const f = await fixture(t);
  const editor = f.w.noteView(), root = f.d.querySelector('#reader-note-live');
  const source = '## 方法\n\n**标题** 和 ==重点==\n\n结束';
  f.edit(source);
  editor.focus();
  for (const [word, selector, syntax] of [
    ['标题', 'strong', '**标题**'], ['重点', 'mark', '==重点=='], ['方法', '.md-h2', '## 方法'],
  ]) {
    editor.dispatch({ selection: { anchor: source.indexOf(word) + 1 } });
    assert.equal(root.querySelector(selector).textContent, syntax);
    editor.dispatch({ selection: { anchor: source.length } });
    assert.equal(root.querySelector(selector).textContent, word);
  }
  assert.equal(f.noteText(), source);
});

test('empty highlight pairs do not disable headings, quotes or paper links in an existing note', async t => {
  const f = await fixture(t);
  const href = 'paper://' + f.docs[0].id + '?revision=' + f.docs[0].sha256 + '&page=2&selection=10,20,30,40';
  const source = '# 阅读笔记\n\n[1 · 第 2 页](' + href + ')\n\n> 摘录\n\nsdf==dfdf==df\n\n## ====重点====重点====标题';
  f.edit(source);
  const editor = f.w.noteView();
  const root = f.d.querySelector('#reader-note-live');
  editor.focus();
  for (const anchor of [source.length - 3, source.length]) {
    editor.dispatch({ selection: { anchor } });
    assert.equal(root.querySelector('.md-h1').textContent, '阅读笔记');
    assert.equal(root.querySelector('.md-quote').textContent, '摘录');
    assert.equal(root.querySelector('a').getAttribute('href'), href);
    assert.equal(root.querySelector('mark').textContent, 'dfdf');
    assert.equal(f.noteText(), source);
  }
  editor.dispatch({ changes: { from: source.length, insert: '\n\n==新的高亮==' } });
  assert.equal(root.querySelectorAll('mark').length, 2);
});

test('applying highlight again to the same text does not duplicate delimiters', async t => {
  const f = await fixture(t);
  const editor = f.w.noteView();
  f.edit('==重点==');
  for (const [anchor, head] of [[2, 4], [0, 6], [0, 4], [2, 6]]) {
    editor.dispatch({ selection: { anchor, head } });
    f.d.querySelector('[data-note-format="highlight"]').click();
    assert.equal(f.noteText(), '==重点==');
  }
});

test('highlighting part of a long word does not insert breakable widget buffers', async t => {
  const f = await fixture(t);
  const editor = f.w.noteView();
  const source = 's' + 'df'.repeat(67);
  f.edit(source);
  editor.dispatch({ selection: { anchor: 17, head: 27 } });
  f.d.querySelector('[data-note-format="highlight"]').click();
  const line = f.d.querySelector('#reader-note-live .cm-line');
  assert.equal(line.querySelector('mark').textContent, source.slice(17, 27));
  assert.equal(line.querySelectorAll('.md-highlight-delimiter').length, 2);
  assert.equal(line.querySelector('.cm-widgetBuffer'), null);
  assert.equal(editor.state.doc.lines, 1);
  assert.equal(f.noteText(), source.slice(0, 17) + '==' + source.slice(17, 27) + '==' + source.slice(27));
});

test('highlight keeps trailing spaces and line breaks outside inline marks', async t => {
  const f = await fixture(t);
  const editor = f.w.noteView();
  const source = '前文 重点内容  \n第二段\n\n下一段';
  f.edit(source);
  const highlight = f.d.querySelector('[data-note-format="highlight"]');
  editor.dispatch({ selection: { anchor: 2, head: source.indexOf('第二段') } });
  highlight.click();
  assert.equal(f.noteText(), '前文 ==重点内容==  \n第二段\n\n下一段');
  assert.equal(editor.state.selection.main.head, '前文 ==重点内容=='.length);
  assert.equal(f.d.querySelector('.cm-line mark').textContent, '重点内容');
  f.edit(source);
  editor.dispatch({ selection: { anchor: source.length, head: 3 } });
  highlight.click();
  assert.equal(f.noteText(), '前文 ==重点内容==  \n==第二段==\n\n==下一段==');
  assert.equal(editor.state.doc.lines, 4);
  assert.deepEqual([...f.d.querySelectorAll('.cm-line mark')].map(m => m.textContent), ['重点内容', '第二段', '下一段']);
});

test('the single editor shows highlights during typing and renders tables, tasks and code', async t => {
  const f = await fixture(t);
  const editor = f.w.noteView();
  const content = '重点\n\n- [ ] 待核对\n\n| 方法 |\n| --- |\n| ==比较== |\n\n~~~txt\n==原样==\n~~~';
  f.edit(content);
  editor.dispatch({ selection: { anchor: 0, head: 2 } });
  f.d.querySelector('[data-note-format="highlight"]').click();
  const live = f.d.querySelector('#reader-note-live');
  assert.equal(live.querySelector('.cm-line mark').textContent, '重点');
  assert.equal(live.querySelector('tbody mark').textContent, '比较');
  assert.equal(live.querySelector('pre code').textContent.trim(), '==原样==');
  live.querySelector('input[type="checkbox"]').click();
  assert.match(f.noteText(), /- \[x\] 待核对/);
  assert.ok(f.noteText().startsWith('==重点=='));
});

test('the editor treats unsafe HTML as text and preserves clickable paper citations', async t => {
  const f = await fixture(t);
  f.edit('<script>alert(1)</script><img src="https://example.invalid/tracker"><a href="javascript:alert(1)">bad</a>\n\n[页码](paper://' + f.docs[0].id + '?revision=' + f.docs[0].sha256 + '&page=2)');
  const preview = f.d.querySelector('#reader-note-live');
  assert.equal(preview.querySelectorAll('script,img[src],[href^="javascript:"]').length, 0);
  assert.match(preview.querySelector('a[href^="paper:"]').href, /page=2/);
});

test('a confirmed PDF selection is saved with a numbered link that restores the same text after zoom', async t => {
  const { w, d, saves, docs, external, poll } = await fixture(t, {notesCollapsed:true});
  const scroller = d.querySelector('#reader-pdf-scroll');
  const page = d.querySelector('#reader-pdf-page');
  const canvas = d.querySelector('#reader-canvas');
  const layer = d.querySelector('#reader-text-layer');
  const button = d.querySelector('#reader-add-annotation');
  const editor = w.noteView();
  const markers = d.querySelector('#reader-annotation-highlight');
  Object.defineProperties(scroller, { clientWidth: { value: 500 }, clientHeight: { value: 300 } });
  scroller.getBoundingClientRect = () => new w.DOMRect(100, 30, 500, 300);
  page.getBoundingClientRect = () => new w.DOMRect(100 - scroller.scrollLeft, 30 - scroller.scrollTop, parseFloat(canvas.style.width), parseFloat(canvas.style.height));
  w.Range.prototype.getClientRects = function () {
    const bounds = page.getBoundingClientRect();
    const line = this.startContainer.parentElement.dataset.line === 'second' ? 0.71 : 0.62;
    return [new w.DOMRect(bounds.left + 0.2 * bounds.width, bounds.top + line * bounds.height, 0.08 * bounds.width, 0.02 * bounds.height)];
  };
  d.querySelector('#reader-next').click();
  await until(() => d.querySelector('#reader-page').value === '2');
  scroller.scrollTop = 420;
  layer.innerHTML = '<span>分子</span><span data-line="second">分子</span>';
  const second = layer.lastElementChild.firstChild;
  w.getSelection().setBaseAndExtent(second, 0, second, 1);
  await until(() => !button.hidden);
  assert.equal(editor.state.doc.toString(), '论文1原笔记');
  button.click();
  assert.equal(d.querySelector('#reader-notes').inert, false);
  assert.equal(d.activeElement, d.querySelector('#reader-note-live .cm-content'));
  assert.equal(editor.state.selection.main.head, editor.state.doc.length);
  assert.match(editor.state.doc.toString(), /\[1 · 第 2 页\]\(paper:\/\/a{32}\?revision=c{64}&page=2&selection=2000,7100,2800,7300\)\n\n> 分\n\n$/);
  editor.dispatch(editor.state.replaceSelection('复现实验时核对'));
  await until(() => saves.length === 1);
  const saved = saves[0].text;
  external(saved);
  await until(() => d.querySelector('#reader-note-status').textContent === '已更新外部修改');
  d.querySelector('#reader-prev').click();
  await until(() => d.querySelector('#reader-page').value === '1');
  d.querySelector('#reader-zoom-in').click();
  await until(() => d.querySelector('#reader-zoom').textContent === '115%');
  const editLink = d.querySelector('#reader-note-live a');
  assert.equal(editLink.textContent, '[1] · 第 2 页');
  editLink.click();
  await until(() => markers.childElementCount === 1);
  assert.equal(d.querySelector('#reader-page').value, '2');
  assert.equal(markers.firstElementChild.style.top, '71%');
  assert.ok(scroller.scrollTop > 400);
  const preview = d.querySelector('#reader-note-live');
  assert.equal(preview.querySelector('a').textContent, '[1] · 第 2 页');
  assert.match(preview.textContent, /复现实验时核对/);
  docs[0].sha256 = 'e'.repeat(64);
  poll();
  await new Promise(resolve => setTimeout(resolve, 25));
  preview.querySelector('a').click();
  await until(() => d.querySelector('#reader-alert').textContent.includes('版本或原文位置已不可用'));
  assert.match(preview.textContent, /复现实验时核对/);
});


test('reader starts directly with three panes and keeps workspace controls in shared sidebar',async t=>{
 const f=await fixture(t);assert.equal(f.d.querySelector('.s-topbar'),null);assert.equal(f.d.querySelector('.reader-workspace-bar'),null);assert.equal(f.d.querySelector('#reader-workspace'),null);assert.equal(f.d.querySelector('#reader-create'),null);
 assert.ok(f.d.querySelector('.reader-columns>.reader-library'));assert.ok(f.d.querySelector('.reader-columns>.reader-paper'));assert.ok(f.d.querySelector('.reader-columns>.reader-notes'));
 f.d.querySelector('#reader-note-settings-open').click();assert.ok(f.d.querySelector('#reader-note-settings').open);assert.equal(f.d.querySelector('#reader-note-location').closest('dialog').id,'reader-note-settings');
});

test('nested filesystem folders open papers and keep their expansion on file refresh',async t=>{
 const f=await fixture(t,{nested:true});const folder=()=>f.d.querySelector('[data-folder-path="课题/图学习"]');
 assert.equal(folder().parentElement.closest('[data-folder-path]').dataset.folderPath,'课题');assert.equal(folder().querySelector('.reader-document').dataset.paperPath,'课题/图学习/一.pdf');
 assert.ok(folder().open);f.d.querySelector('[data-folder-path="课题/综述"]>summary').click();await new Promise(r=>setTimeout(r,20));
 f.poll();await new Promise(r=>setTimeout(r,30));assert.ok(f.d.querySelector('[data-folder-path="课题/综述"]').open);
 const search=f.d.querySelector('#reader-search');search.value='综述';search.dispatchEvent(new f.w.Event('input'));assert.equal(f.d.querySelectorAll('.reader-document').length,1);f.d.querySelector('.reader-document').click();
 await until(()=>f.d.querySelector('#reader-title').textContent==='论文2');assert.match(f.d.querySelector('#reader-root').textContent,/课题\/综述/);assert.equal(f.d.querySelector('#reader-note-document, .reader-note-context, #reader-excerpt'),null);
});

test('history remains usable after moving note settings out of the reading panes',async t=>{
 const f=await fixture(t);f.d.querySelector('#reader-history').click();await until(()=>f.d.querySelector('#reader-history-dialog').open);assert.equal(f.d.querySelectorAll('.reader-history-item').length,1);
 f.d.querySelector('.reader-history-item').click();await until(()=>!f.d.querySelector('#reader-history-use').disabled);assert.equal(f.d.querySelector('#reader-history-text').value,'历史中的正文');
 f.d.querySelector('#reader-history-use').click();assert.equal(f.noteText(),'历史中的正文');
});

test('paper, directory and note pane controls preserve the current draft',async t=>{
 const f=await fixture(t);f.edit('切换面板仍保留的笔记');
 for(const pane of ['list','paper','note']){f.d.querySelector(`[data-reader-pane="${pane}"]`).click();assert.equal(f.d.querySelector('.reading-workspace').dataset.pane,pane);assert.equal(f.noteText(),'切换面板仍保留的笔记');}
});

test('PDF import options stay in a dialog instead of occupying the paper directory',async t=>{
 const f=await fixture(t);assert.equal(f.d.querySelector('.reader-library input[type=file]'),null);assert.equal(f.d.querySelector('#reader-files').closest('dialog').id,'reader-import-dialog');
 f.d.querySelector('#reader-import-open').click();assert.equal(f.d.querySelector('#reader-import-dialog').open,true);
});

test('directory toggle preserves the paper, page, folder expansion and note draft', async t => {
  const f = await fixture(t, {nested:true});
  const toggle = f.d.querySelector('#reader-library-toggle');
  const library = f.d.querySelector('#reader-library');
  const folder = f.d.querySelector('[data-folder-path="课题/图学习"]');
  const canvas = f.d.querySelector('#reader-canvas');
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(toggle.closest('.reader-paper-heading').firstElementChild, toggle);
  f.d.querySelector('#reader-next').click();
  await until(() => f.d.querySelector('#reader-page').value === '2');
  f.edit('收起目录时保留的草稿');
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.equal(toggle.getAttribute('aria-label'), '展开论文目录');
  assert.equal(library.inert, true);
  assert.equal(f.w.localStorage.getItem('lexivault.reader.library-collapsed'), 'true');
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(library.inert, false);
  assert.equal(f.noteText(), '收起目录时保留的草稿');
  assert.equal(f.d.querySelector('#reader-page').value, '2');
  assert.equal(f.d.querySelector('#reader-canvas'), canvas);
  assert.equal(folder.open, true);
  assert.equal(f.fileLoads.length, 1);
});

test('notes toggle replaces the PDF download and works independently of the directory', async t => {
  const f = await fixture(t);
  const left = f.d.querySelector('#reader-library-toggle');
  const right = f.d.querySelector('#reader-notes-toggle');
  const notes = f.d.querySelector('#reader-notes');
  assert.equal(f.d.querySelector('#reader-download'), null);
  assert.equal(right.closest('.reader-paper-heading').lastElementChild, right);
  f.edit('折叠时的草稿');
  right.click();
  assert.equal(notes.inert, true);
  assert.equal(right.title, '展开阅读笔记');
  assert.equal(left.getAttribute('aria-expanded'), 'true');
  assert.equal(f.w.localStorage.getItem('lexivault.reader.notes-collapsed'), 'true');
  left.click();
  right.click();
  assert.equal(left.getAttribute('aria-expanded'), 'false');
  assert.equal(notes.inert, false);
  assert.equal(f.noteText(), '折叠时的草稿');
  assert.equal(f.fileLoads.length, 1);
});

test('mobile note tab remains accessible with both desktop panels hidden', async t => {
  const f = await fixture(t, {libraryCollapsed:true, notesCollapsed:true});
  const notes = f.d.querySelector('#reader-notes');
  assert.equal(notes.inert, true);
  f.w.innerWidth = 700;
  f.w.dispatchEvent(new f.w.Event('resize'));
  f.d.querySelector('[data-reader-pane="note"]').click();
  assert.equal(notes.inert, false);
  f.w.innerWidth = 1280;
  f.w.dispatchEvent(new f.w.Event('resize'));
  assert.equal(notes.inert, true);
});

test('saved directory preference does not block the mobile directory tab', async t => {
  const f = await fixture(t, {libraryCollapsed:true});
  assert.equal(f.d.querySelector('#reader-library-toggle').getAttribute('aria-expanded'), 'false');
  Object.defineProperty(f.w, 'innerWidth', {value:700, configurable:true});
  f.w.dispatchEvent(new f.w.Event('resize'));
  f.d.querySelector('[data-reader-pane="list"]').click();
  assert.equal(f.d.querySelector('#reader-library').inert, false);
  assert.equal(f.d.querySelector('#reader-library').getAttribute('aria-hidden'), null);
  assert.equal(f.d.querySelector('.reading-workspace').dataset.pane, 'list');
  Object.defineProperty(f.w, 'innerWidth', {value:1280, configurable:true});
  f.w.dispatchEvent(new f.w.Event('resize'));
  assert.equal(f.d.querySelector('#reader-library').inert, true);
  assert.equal(f.d.querySelector('#reader-library-toggle').getAttribute('aria-expanded'), 'false');
});

test('fitting PDF after the directory width changes preserves the reading position', async t => {
  const f = await fixture(t);
  const scroll = f.d.querySelector('#reader-pdf-scroll');
  Object.defineProperty(scroll, 'clientWidth', {value:502, configurable:true});
  f.d.querySelector('#reader-fit').click();
  await until(() => f.d.querySelector('#reader-canvas').style.height === '700px');
  scroll.scrollTop = 210;
  Object.defineProperty(scroll, 'clientWidth', {value:752, configurable:true});
  f.d.querySelector('#reader-library-toggle').click();
  f.resizePDF();
  await until(() => f.d.querySelector('#reader-canvas').style.height === '1050px');
  await until(() => scroll.scrollTop === 315);
  assert.equal(f.d.querySelector('#reader-page').value, '1');
  assert.equal(f.fileLoads.length, 1);
});

test('creating a subfolder selects it for PDF import and preserves the current note', async t => {
  const f = await fixture(t, {nested:true});
  f.edit('创建文件夹时仍保留的笔记');
  f.d.querySelector('#reader-new-folder').click();
  assert.equal(f.d.querySelector('#reader-folder-dialog'), null);
  const inputName=f.d.querySelector('#reader-folder-name');
  assert.equal(inputName.closest('[data-folder-children]').dataset.folderChildren,'课题/图学习');
  assert.equal(inputName.value,'未命名');
  assert.equal(inputName.selectionStart,0);assert.equal(inputName.selectionEnd,3);
  inputName.value = '待读论文';inputName.dispatchEvent(new f.w.Event('input',{bubbles:true}));
  inputName.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  await until(() => !f.d.querySelector('#reader-folder-name'));
  assert.deepEqual(f.folderCreates, [{parent:'课题/图学习',name:'待读论文',kind:'folder'}]);
  const folder = f.d.querySelector('[data-folder-path="课题/图学习/待读论文"]');
  assert.equal(folder.open, true);
  assert.ok(folder.querySelector('summary').classList.contains('is-selected'));
  assert.equal(f.noteText(), '创建文件夹时仍保留的笔记');
  f.d.querySelector('#reader-import-open').click();
  assert.equal(f.d.querySelector('#reader-import-folder').value, '课题/图学习/待读论文');
  const input=f.d.querySelector('#reader-files');
  Object.defineProperty(input,'files',{value:[new f.w.File(['sample PDF'],'论文.pdf',{type:'application/pdf'})],configurable:true});
  input.dispatchEvent(new f.w.Event('change',{bubbles:true}));
  await until(() => f.imports.length===1);
  assert.deepEqual(f.imports, [{directory:'课题/图学习/待读论文',file:'论文.pdf'}]);
});

test('inline folder creation supports root, Escape, and numbered default names', async t => {
  const f = await fixture(t, {nested:true});
  f.d.querySelector('#reader-tree-root').click();
  f.d.querySelector('#reader-new-folder').click();
  assert.equal(f.d.querySelector('.reader-folder-draft').parentElement.id,'reader-documents');
  f.d.querySelector('#reader-folder-name').value = '取消的目录';
  f.d.querySelector('#reader-folder-name').dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  assert.equal(f.d.querySelector('#reader-folder-name'),null);
  assert.equal(f.folderCreates.length,0);
  for(const name of ['未命名','未命名1','未命名2']){
    f.d.querySelector('#reader-tree-root').click();f.d.querySelector('#reader-new-folder').click();
    const input=f.d.querySelector('#reader-folder-name');assert.equal(input.value,name);
    input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
    await until(()=>!f.d.querySelector('#reader-folder-name'));
    assert.equal(f.folderCreates.at(-1).parent,'');assert.equal(f.folderCreates.at(-1).name,name);
  }
});

test('duplicate folder input shows feedback immediately and Enter creates a safe default', async t => {
  const f = await fixture(t, {nested:true});
  f.d.querySelector('#reader-tree-root').click();
  f.d.querySelector('#reader-new-folder').click();
  const input=f.d.querySelector('#reader-folder-name');input.value='课题';input.dispatchEvent(new f.w.Event('input',{bubbles:true}));
  assert.match(f.d.querySelector('#reader-folder-error').textContent,/已经存在同名文件夹/);
  assert.equal(f.d.querySelector('#reader-folder-error').parentElement,f.d.body);
  input.dispatchEvent(new f.w.Event('blur'));
  assert.equal(f.folderCreates.length,0);
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  await until(()=>!f.d.querySelector('#reader-folder-name'));
  assert.deepEqual(f.folderCreates,[{parent:'',name:'未命名',kind:'folder'}]);
  assert.equal(f.entries.filter(e=>e.path==='课题').length,1);
});

test('polling and IME do not interrupt inline folder input or accidentally create it', async t => {
  const f=await fixture(t,{nested:true});
  f.d.querySelector('#reader-new-folder').click();const input=f.d.querySelector('#reader-folder-name');
  input.dispatchEvent(new f.w.CompositionEvent('compositionstart'));input.value='中文输入';input.setSelectionRange(2,2);
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}));
  f.entries.push({kind:'folder',path:'课题/图学习/外部文件夹',name:'外部文件夹'});f.poll();
  await until(()=>[...f.d.querySelector('#reader-import-folder').options].some(o=>o.text.includes('外部文件夹')));
  assert.equal(f.d.querySelector('#reader-folder-name'),input);assert.equal(f.d.activeElement,input);assert.equal(input.selectionStart,2);
  assert.equal(f.folderCreates.length,0);
  input.dispatchEvent(new f.w.CompositionEvent('compositionend'));input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  await until(()=>!f.d.querySelector('#reader-folder-name'));
  assert.equal(f.folderCreates[0].name,'中文输入');
});

test('external name collisions retry with an unused default without overwriting anything', async t => {
  const f=await fixture(t,{nested:true,createFailures:[409,409]});
  f.d.querySelector('#reader-tree-root').click();f.d.querySelector('#reader-new-folder').click();
  const input=f.d.querySelector('#reader-folder-name');
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  await until(()=>!f.d.querySelector('#reader-folder-name'));
  assert.deepEqual(f.folderCreates,[{parent:'',name:'未命名2',kind:'folder'}]);
  assert.ok(f.entries.some(e=>e.path==='未命名'));assert.ok(f.entries.some(e=>e.path==='未命名1'));
});

test('invalid names and request failures preserve an editable draft; blur saves valid input', async t => {
  const f=await fixture(t,{nested:true,createFailures:[500]});
  f.d.querySelector('#reader-new-folder').click();const input=f.d.querySelector('#reader-folder-name');
  input.value='../外部目录';input.dispatchEvent(new f.w.Event('input',{bubbles:true}));
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  assert.equal(f.folderCreates.length,0);assert.equal(input.getAttribute('aria-invalid'),'true');
  input.value='可重试的新目录';input.dispatchEvent(new f.w.Event('input',{bubbles:true}));
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  await until(()=>f.d.querySelector('#reader-folder-error').textContent.includes('暂时无法'));
  assert.equal(input.readOnly,false);assert.equal(input.value,'可重试的新目录');
  input.dispatchEvent(new f.w.Event('blur'));
  await until(()=>!f.d.querySelector('#reader-folder-name'));
  assert.equal(f.folderCreates.length,1);
});

test('folder deletion uses the system bin, preserves notes and recognizes externally restored files', async t => {
  const f=await fixture(t,{nested:true});
  const folder=()=>f.d.querySelector('[data-folder-path="课题/图学习"]>summary');
  f.edit('删除目录前保存的笔记');
  folder().dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Delete',bubbles:true}));
  assert.equal(f.d.querySelector('#reader-delete-dialog').open,true);
  assert.match(f.d.querySelector('#reader-delete-description').textContent,/所有文件/);
  assert.equal(f.trashed.length,0);
  f.d.querySelector('#reader-delete-dialog [data-reader-close]').click();
  assert.equal(f.trashed.length,0);
  folder().dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Delete',bubbles:true}));
  f.d.querySelector('#reader-delete-confirm').click();
  await until(()=>f.trashed.length===1&&!f.d.querySelector('#reader-delete-dialog').open);
  await until(()=>!folder());
  assert.equal(f.saves[0].text,'删除目录前保存的笔记');
  assert.equal(f.trashed[0].path,'课题/图学习');
  assert.equal(f.d.querySelector('#reader-title').textContent,'选择一篇论文');
  assert.equal(f.d.querySelector('#reader-note-live .cm-content'),null);
  assert.equal(f.d.querySelector('#reader-undo-trash'),null);
  assert.equal(f.d.querySelector('#reader-trash-feedback'),null);
  assert.match(f.d.querySelector('#reader-delete-status').textContent,/电脑系统回收站/);
  assert.equal(f.d.querySelector('#reader-import-folder').value,'课题');
  f.entries.push(...f.trashed[0].entries);f.docs[0].trashed=false;f.poll();
  await until(()=>!!folder());
  assert.ok(f.entries.some(e=>e.path==='课题/图学习/一.pdf'));
  assert.equal(f.notes.get(f.docs[0].id).markdown,'删除目录前保存的笔记');
});

test('a PDF trash button deletes only that PDF and does not open it or close a different paper', async t => {
  const f=await fixture(t,{nested:true});
  const button=[...f.d.querySelectorAll('.reader-entry-delete')].find(b=>b.dataset.paperPath==='课题/综述/二.pdf');
  assert.equal(button.getAttribute('aria-label'),'删除 二.pdf');
  button.click();assert.equal(f.d.querySelector('#reader-delete-dialog').open,true);
  assert.equal(f.d.querySelector('#reader-title').textContent,'论文1');
  f.d.querySelector('#reader-delete-confirm').click();
  await until(()=>f.trashed.length===1&&!f.d.querySelector('#reader-delete-dialog').open);
  assert.equal(f.trashed[0].path,'课题/综述/二.pdf');
  assert.equal(f.d.querySelector('#reader-title').textContent,'论文1');
  assert.equal(f.noteText(),'论文1原笔记');
  assert.equal(f.fileLoads.length,1);
});

test('Delete while editing a name leaves files alone and failures preserve notes and the directory', async t => {
  const f=await fixture(t,{nested:true,trashFailure:true});
  f.d.querySelector('#reader-new-folder').click();const input=f.d.querySelector('#reader-folder-name');
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Delete',bubbles:true}));
  assert.equal(f.d.querySelector('#reader-delete-dialog').open,false);assert.equal(f.trashed.length,0);
  input.dispatchEvent(new f.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  f.d.querySelector('[data-folder-path="课题/图学习"] .reader-entry-delete').click();
  f.d.querySelector('#reader-delete-confirm').click();
  await until(()=>!f.d.querySelector('#reader-delete-error').hidden);
  assert.equal(f.trashed.length,0);assert.equal(f.d.querySelector('#reader-title').textContent,'论文1');
  assert.ok(f.d.querySelector('[data-folder-path="课题/图学习"]'));
});

test('a failed note save blocks deleting the active paper or its directory', async t => {
  const f=await fixture(t,{nested:true,saveFailure:true});f.edit('不能丢失的未保存笔记');
  f.d.querySelector('[data-folder-path="课题/图学习"] .reader-entry-delete').click();
  f.d.querySelector('#reader-delete-confirm').click();
  await until(()=>!f.d.querySelector('#reader-delete-confirm').disabled);
  assert.equal(f.trashed.length,0);assert.equal(f.noteText(),'不能丢失的未保存笔记');
  assert.ok(f.d.querySelector('[data-folder-path="课题/图学习"]'));
});

test('clicking the same paper after a worker failure retries loading and saves the note draft',async t=>{
  const f=await fixture(t);f.w.readerPDFOpenFailures=1;
  f.d.querySelectorAll('.reader-document')[1].click();
  await until(()=>f.d.querySelector('#reader-pdf-status').textContent.includes('cached module'));
  assert.equal(f.d.querySelector('#reader-pages').textContent,'/ 0');
  f.edit('加载失败后仍需保留的笔记');
  f.d.querySelectorAll('.reader-document')[1].click();
  await until(()=>f.d.querySelector('#reader-pages').textContent==='/ 3');
  assert.equal(f.fileLoads.length,3);assert.equal(f.d.querySelector('#reader-title').textContent,'论文2');
  assert.equal(f.notes.get(f.docs[1].id).markdown,'加载失败后仍需保留的笔记');
});

test('PDF excerpts display literal punctuation and preserve escaped source and real backslashes', async t => {
  const f = await fixture(t);
  const { annotationQuote } = await import('../src/reader/annotations.js');
  const text = 'Graph-based (2026). [3] \\alpha *x* ==y== [[原文]] & a_b <b>';
  const source = annotationQuote(text);
  f.edit(source);
  const el = f.d.querySelector('#reader-note-live .md-quote');
  assert.equal(el.textContent, text);
  assert.equal(el.querySelector('a, mark, em'), null);
  assert.equal(f.noteText(), source);
});

test('wiki links distinguish matching names and route to the associated PDF after saving', async t => {
  const f = await fixture(t, { nested: true });
  f.entries.push({kind:'markdown',path:'甲.md'}, {kind:'markdown',path:'课题/甲.md',reading_document_id:f.docs[1].id});
  f.poll();
  f.edit('[[甲]] [[课题/甲|第二篇]] [[不存在]] '+String.fromCharCode(96)+'[[代码]]'+String.fromCharCode(96));
  const links = () => f.d.querySelectorAll('[data-reader-wiki]');
  await until(() => links().length === 3 && !links()[1].classList.contains('is-unresolved'));
  assert.equal(links()[1].textContent, '第二篇');
  assert.ok(links()[0].classList.contains('is-unresolved'));
  assert.ok(links()[2].classList.contains('is-unresolved'));
  links()[1].click();
  await until(() => f.noteText() === '论文2原笔记');
  assert.match(f.saves[0].text, /\[\[课题\/甲\|第二篇\]\]/);
});

test('wiki autocomplete includes the root and nested notes and replaces closing brackets', async t => {
  const f = await fixture(t, { nested: true });
  f.entries.push({kind:'markdown',path:'目标.md'}, {kind:'markdown',path:'课题/目标.md'}, {kind:'markdown',path:'其它.md'});
  f.poll();
  await until(() => f.d.querySelectorAll('#reader-existing-note option').length === 4);
  const view = f.w.noteView();
  const type = text => view.dispatch({ ...view.state.replaceSelection(text), userEvent:'input.type' });
  const press = key => view.contentDOM.dispatchEvent(new f.w.KeyboardEvent('keydown', {key,bubbles:true,cancelable:true}));
  f.edit(']]');
  view.focus();
  view.dispatch({selection:{anchor:0}});
  type('[[');
  const items = () => f.d.querySelectorAll('.cm-tooltip-autocomplete li');
  await until(() => items().length === 3);
  type('目');
  await until(() => items().length === 2);
  press('ArrowDown');
  press('Enter');
  assert.equal(f.noteText(),'[[课题/目标]]');
  view.dispatch({selection:{anchor:3}});
  assert.equal(view.contentDOM.querySelector('[data-reader-wiki]'), null);
  type('新');
  await until(() => !items().length);
});

test('wiki navigation stays in the reader when a draft fails to save', async t => {
  const f = await fixture(t, {nested:true,saveFailure:true});
  f.edit('[[新建笔记]]');
  f.d.querySelector('[data-reader-wiki]').click();
  await until(() => f.d.querySelector('#reader-alert').textContent.includes('保存失败'));
  assert.equal(f.folderCreates.length,0);
  assert.equal(f.noteText(),'[[新建笔记]]');
});
