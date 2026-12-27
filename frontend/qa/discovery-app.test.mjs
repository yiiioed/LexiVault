import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { domEnv } from './dom-env.mjs';
import { initDiscovery } from '../src/discover/app.js';
import { initialState, STORAGE_KEY } from '../src/discover/model.js';
import { EXAMPLE_PAPERS } from '../src/discover/catalog.js';
import { PAPER_FIXTURES } from './discovery-fixtures.mjs';
EXAMPLE_PAPERS.push(...PAPER_FIXTURES);
const html=await readFile(new URL('../dist/discover.html',import.meta.url),'utf8');

test('clicking the source name and Apply checks it, keeps other sources and uses the visible query', async t => {
 const w=domEnv(html,'http://127.0.0.1:8000/discover.html').window;
 const q=selector=>w.document.querySelector(selector), searches=[];
 let finishInitialRead;
 const initialRead=new Promise(resolve=>{finishInitialRead=resolve;});
 let reads=0;
 w.LexiVaultSpace={available:true,userId:'source-click',async request(path){
   if(path.endsWith('/credential'))return ++reads===1 ? initialRead : {configured:false};
   searches.push(new URL(path,w.location.href));
   return {total:0,items:[]};
 }};
 const app=initDiscovery();t.after(()=>{app.destroy();w.close();});
 const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
 const open=async()=>{q('#source-settings').click();await tick();};
 const apply=()=>q('#source-config-form button[type=submit]').click();
 q('#discovery-query').value='numerical analysis';
 await open();
 q('#provider-tab-crossref').click();
 assert.equal(q('#source-enable-crossref').checked,true);
 assert.equal(q('#source-enable-arxiv').checked,true);
 assert.equal(q('#source-selection-count').textContent,'已选 2 个');
 q('#provider-tab-europepmc').click();
 q('label[for="source-enable-arxiv"] span').click();
 apply();
 assert.equal(q('#source-config-dialog').open,false);
 finishInitialRead({configured:true});await tick();
 assert.equal(w.localStorage.getItem('lexivault.discovery.source.source-click'),'crossref,europepmc');
 assert.deepEqual(searches.map(url=>url.pathname),['/api/discovery/crossref/search','/api/discovery/europepmc/search']);
 assert.ok(searches.every(url=>url.searchParams.get('query')==='numerical analysis'));
 await open();
 q('#provider-tab-arxiv').click();
 q('#source-config-dialog [data-close-dialog]').click();
 await open();
 assert.equal(q('#source-enable-arxiv').checked,false);
 assert.equal(q('#source-enable-europepmc').checked,true);
 assert.equal(q('#source-enable-crossref').checked,true);
});

test('keyless Crossref and Europe PMC work in existing source dialog and acquisition queue', async t => {
 const dom=domEnv(html,'http://127.0.0.1:8000/discover.html'),w=dom.window,d=w.document;
 const q=s=>d.querySelector(s), calls=[];
 const paper=(id,extra={})=>({id,title:'Shared paper',authors:['Author'],year:2024,abstract:'Abstract',tags:[],doi:'10.1234/shared',...extra});
 w.localStorage.setItem('lexivault.discovery.source.researcher','crossref,europepmc,openalex');
 w.LexiVaultSpace={available:true,userId:'researcher',current:{id:'space',name:'Space',layout:'files'},async request(path,options){
  calls.push(path);
  if(path.includes('/credential'))return {configured:false};
  if(path.endsWith('/files'))return {entries:[]};
  if(path.includes('/crossref/search'))return {total:1,items:[paper('10.1234/shared',{source_url:'https://doi.org/10.1234/shared'})]};
  if(path.includes('/europepmc/search'))return {total:1,items:[paper('MED:123',{pdf_available:true,is_oa:true,source_url:'https://europepmc.org/article/MED/123'})]};
  if(path.endsWith('/europepmc/acquire')){
   assert.deepEqual(JSON.parse(options.body),{id:'MED:123',directory:'',separate_version:false});
   return {status:'downloaded',document:{id:'doc',file_available:true,rel_path:'Europe PMC MED 123.pdf'}};
  }
  throw new Error('Unexpected request '+path);
 }};
 const app=initDiscovery();t.after(()=>{app.destroy();w.close();});
 const wait=async f=>{for(let i=0;i<80;i++){if(f())return;await new Promise(r=>setTimeout(r,5));}assert.fail('keyless sources timed out');};
 const submit=sel=>q(sel).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 await wait(()=>q('#source-settings-status').textContent.includes('Europe PMC'));
 assert.doesNotMatch(q('#source-settings-status').textContent,/OpenAlex/);
 q('#source-settings').click();await wait(()=>!q('#source-config-form button[type=submit]').disabled);
 for(const id of ['crossref','europepmc'])assert.equal(q(`[data-source-enable][value="${id}"]`).disabled,false);
 assert.equal(q('#source-mode-crossref').disabled,true);
 assert.equal(q('#source-crossref-key').disabled,true);
 submit('#source-config-form');
 assert.equal(q('#source-config-dialog').open,false);
 q('#discovery-query').value='Shared paper';submit('#discovery-search-form');
 await wait(()=>q('[data-toggle-paper]'));
 assert.equal(d.querySelectorAll('.d-paper').length,1);
 assert.match(q('.d-paper-meta').textContent,/Crossref.*Europe PMC/);
 assert.equal(q('.d-paper details a').href,'https://europepmc.org/article/MED/123');
 q('[data-toggle-paper]').click();q('#confirm-acquisition').click();
 await wait(()=>q('#acquisition-dialog').open);submit('#acquisition-form');
 await wait(()=>q('#discovery-queue a[href^="reader.html"]'));
 assert.ok(calls.some(p=>p.endsWith('/europepmc/acquire')));
 assert.ok(calls.some(p=>p.includes('/crossref/search')));
 assert.match(q('#discovery-queue').textContent,/已入库/);
});

test('live discovery restores applied filters after reload and persists reset', () => {
 let storage = {};
 function visit(check) {
   const w = domEnv(html, 'http://localhost/discover.html').window;
   const q = s => w.document.querySelector(s);
   Object.assign(w.localStorage, storage);
   w.LexiVaultSpace = {available:true, userId:'researcher', request:async()=>({configured:false})};
   const app = initDiscovery();
   try {
     check(q, selector=>q(selector).dispatchEvent(new w.Event('change')));
     storage = {...w.localStorage};
   } finally { app.destroy(); w.close(); }
 }
 visit((q,change)=>{
   q('#discovery-year-from').value='1990'; change('#discovery-year-from');
   q('#filter-open-access').checked=true; change('#filter-open-access');
   q('#filter-has-pdf').checked=true; change('#filter-has-pdf');
   q('#discovery-sort').value='oldest'; change('#discovery-sort');
   q('#discovery-page-size').value='20'; change('#discovery-page-size');
 });
 visit(q=>{
   assert.equal(q('#discovery-year-from').value,'1990');
   assert.equal(q('#discovery-year-slider-from').value,'1990');
   assert.ok(q('#filter-open-access').checked && q('#filter-has-pdf').checked);
   assert.equal(q('#discovery-sort').value,'oldest');
   assert.equal(q('#discovery-page-size').value,'20');
   q('#reset-discovery-filters').click();
 });
 visit(q=>{
   assert.equal(q('#discovery-year-from').value,String(new Date().getFullYear()-5));
   assert.equal(q('#discovery-sort').value,'relevance');
   assert.equal(q('#filter-open-access').checked,false);
   assert.equal(q('#filter-has-pdf').checked,false);
 });
});

test('live arXiv search preserves the selected folder and continues after one paper fails', async t => {
 const dom = domEnv(html, 'http://127.0.0.1:8000/discover.html'), w = dom.window, d = w.document;
 const q = selector => d.querySelector(selector), calls = [], acquisitions = [];
 const paper = id => ({ id, title:'Paper ' + id, authors:['A & B'], year:2026, pdf_available:true, tags:[], abstract:'<img src="x"> Abstract' });
 const first = '2601.01234v1', second = '2601.01235v1';
 w.LexiVaultSpace = {
   available:true, current:{ id:'workspace', name:'我的空间', layout:'files' },
   async request(path, options) {
     calls.push(path);
     if (path.startsWith('/api/discovery/arxiv/search')) return { total:11, items:[paper(path.includes('start=10') ? second : first)] };
     if (path.endsWith('/files')) return { entries:[{kind:'folder',path:'论文/待读'},{kind:'pdf',path:'paper.pdf'}] };
     const data = JSON.parse(options.body);
     acquisitions.push(data);
     if (data.id === first && acquisitions.length === 1) throw new Error('网络超时');
     return { status:'downloaded', document:{id:'document-id',file_available:true,rel_path:'论文/待读/paper.pdf'} };
   },
 };
 const app = initDiscovery();
 t.after(() => { app.destroy(); w.close(); });
 const submit = selector => q(selector).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 async function until(predicate) {
   for (let i = 0; i < 30; i++) {
     if (predicate()) return;
     await new Promise(resolve => setTimeout(resolve, 5));
   }
   assert.fail('Live discovery did not reach the expected state');
 }
 assert.match(q('.d-source-config').textContent, /无需 API Key/);
 assert.equal(q('#discovery-query').value, '');
 q('#discovery-query').value = 'computer networks';
 submit('#discovery-search-form');
 await until(() => q('[data-toggle-paper]'));
 assert.equal(q('.d-paper img'), null);
 q('[data-toggle-paper]').click();
 q('[data-live-page="more"]').click();
 await until(() => q('[data-toggle-paper="'+second+'"]'));
 q('[data-toggle-paper="'+second+'"]').click();
 q('#confirm-acquisition').click();
 await until(() => q('#acquisition-dialog').open);
 const folder = q('#destination-real-folder');
 assert.deepEqual([...folder.options].map(option => option.value), ['', '论文/待读']);
 folder.value = '论文/待读';
 submit('#acquisition-form');
 await until(() => q('#discovery-queue a[href^="reader.html"]'));
 assert.equal(acquisitions.length, 2);
 assert.deepEqual(acquisitions.map(item => item.directory), ['论文/待读','论文/待读']);
 assert.match(q('#discovery-queue').textContent, /获取失败.*网络超时/s);
 assert.match(q('#discovery-queue').textContent, /已入库/);
 assert.ok(calls.some(path => path.includes('query=computer+networks')));
 q('[data-retry-paper]').click();
 await until(() => d.querySelectorAll('#discovery-queue a[href^="reader.html"]').length === 2);
 assert.equal(acquisitions[2].id, first);
});

test('combined sources filter and deduplicate across batches, retain partial results and retry the failed source', async t => {
 const dom=domEnv(html,'http://127.0.0.1:8000/discover.html'),w=dom.window,d=w.document;
 const q=s=>d.querySelector(s), calls=[];
 let fail=false;
 const paper=(id,title,extra={})=>({id,title,year:2025,abstract:'',authors:['Lee'],tags:[],pdf_available:false,...extra});
 w.LexiVaultSpace={available:true,userId:'both',current:{id:'ws',layout:'files'},async request(path){
   if(path.endsWith('/credential')) return {configured:true};
   const url=new URL(path,'http://localhost');calls.push(url);
   if(path.includes('/arxiv/'))return {total:1,items:[paper('2501.12345','Both sources',{doi:'10.1000/a',pdf_available:true})]};
   if(fail)throw Error('来源超时');
   if(+url.searchParams.get('start')>0)return {total:11,items:[paper('W4','Later',{is_oa:true})]};
   return {total:11,items:[paper('W1','Both sources',{doi:'https://doi.org/10.1000/A'}),paper('W2','Open HTML',{is_oa:true}),paper('W3','Cached PDF',{pdf_available:true})]};
 }};
 const app=initDiscovery();t.after(()=>{app.destroy();w.close();});
 const wait=async f=>{for(let i=0;i<60;i++){if(f())return;await new Promise(r=>setTimeout(r,5));}assert.fail('search timeout');};
 const submit=sel=>q(sel).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 const input=(sel,v)=>{const el=q(sel);el.checked=v;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 await wait(()=>q('#source-settings-status').textContent.includes('OpenAlex'));
 q('#source-settings').click();await wait(()=>!q('#source-config-form button[type=submit]').disabled);
 assert.equal(q('#source-enable-crossref').disabled,false);assert.ok(q('#source-enable-arxiv').checked&&q('#source-enable-openalex').checked);
 submit('#source-config-form');await wait(()=>!q('#source-config-dialog').open);
 q('#discovery-query').value='example';submit('#discovery-search-form');
 await wait(()=>d.querySelectorAll('.d-paper').length===3);
 assert.deepEqual(calls.map(u=>u.pathname).sort(),['/api/discovery/arxiv/search','/api/discovery/openalex/search']);
 assert.match(q('.d-paper').textContent,/arXiv、OpenAlex/);
 input('#filter-open-access',true);assert.equal(d.querySelectorAll('.d-paper').length,2);
 input('#filter-has-pdf',true);assert.equal(d.querySelectorAll('.d-paper').length,1);
 input('#filter-open-access',false);assert.equal(d.querySelectorAll('.d-paper').length,2);
 input('#filter-has-pdf',false);q('[data-live-page="more"]').click();await wait(()=>d.querySelectorAll('.d-paper').length===4);
 assert.equal(calls.at(-1).searchParams.get('start'),'10');
 fail=true;q('#discovery-year-slider-from').value='2024';q('#discovery-year-slider-from').dispatchEvent(new w.Event('change'));
 await wait(()=>q('.d-results-footnote').textContent.includes('来源超时'));
 assert.equal(calls.at(-1).searchParams.get('year_from'),'2024');assert.equal(d.querySelectorAll('.d-paper').length,1);
 fail=false;q('[data-live-page="more"]').click();await wait(()=>d.querySelectorAll('.d-paper').length===3);
 assert.doesNotMatch(q('.d-results-footnote').textContent,/超时/);
});

function setup(t,saved={}){
 const dom=domEnv(html,'https://example.test/discover.html'),w=dom.window,d=w.document,q=s=>d.querySelector(s),click=s=>q(s).click();
 const initial=initialState();initial.queue=['molecular-review','self-supervised-graph'];initial.filters.query='graph neural networks molecular pretraining';
 w.localStorage.setItem(STORAGE_KEY+'.unselected',JSON.stringify(initial));
 for(const [k,v]of Object.entries(saved))w.localStorage.setItem(k.replace(STORAGE_KEY,STORAGE_KEY+'.unselected'),v);
 let requests=0;w.fetch=()=>{requests++;throw Error('Unexpected network request');};w.XMLHttpRequest=function(){requests++;throw Error('Unexpected network request');};
 const api=initDiscovery(),input=(s,value,type='input')=>{q(s).value=value;q(s).dispatchEvent(new w.Event(type,{bubbles:true}));},submit=s=>q(s).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 t.after(()=>{assert.equal(requests,0);api.destroy();w.close();});return {w,d,q,click,input,submit,api};
}

test('live OpenAlex requires an applied Key and uses the same local acquisition queue', async t => {
 const dom = domEnv(html, 'http://127.0.0.1:8000/discover.html'), w = dom.window, d = w.document;
 const q = selector => d.querySelector(selector), calls = [];
 const key = 'openalex-fixture-secret';
 let configured = false;
 w.LexiVaultSpace = {
   available:true, userId:'account-one', current:{id:'workspace', name:'我的空间', layout:'files'},
   async request(path, options = {}) {
     calls.push({path, options});
     if (path.endsWith('/credential')) {
       if (options.method === 'PUT') { assert.equal(JSON.parse(options.body).key, key); configured = true; }
       return {configured};
     }
     if (path.startsWith('/api/discovery/openalex/search')) return {total:1, items:[{
       id:'W123', title:'An OpenAlex paper', authors:['Author'], year:2024, abstract:'Abstract', tags:[],
       pdf_available:true, source_url:'https://example.org/article',
     }]};
     if (path.endsWith('/files')) return {entries:[]};
     return {status:'downloaded', download_source:'cache', document:{id:'openalex-local-doc', file_available:true, rel_path:'paper.pdf'}};
   },
 };
 const app = initDiscovery();
 t.after(() => { app.destroy(); w.close(); });
 const submit = id => q(id).dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 async function until(predicate) {
   for (let i = 0; i < 30; i++) {
     if (predicate()) return;
     await new Promise(resolve => setTimeout(resolve, 5));
   }
   assert.fail('Live OpenAlex did not reach the expected state');
 }
 q('#source-settings').click();
 await until(() => !q('#live-source-form button[type=submit]').disabled);
 const select = q('#live-discovery-source');
 select.value = 'openalex';
 select.dispatchEvent(new w.Event('change'));
 submit('#live-source-form');
 assert.match(q('#live-source-error').textContent, /请输入/);
 assert.equal(calls.filter(c=>!c.path.endsWith('/credential')).length, 0);
 q('#live-openalex-key').value = key;
 submit('#live-source-form');
 await until(() => !q('#source-config-dialog').open);
 assert.equal(q('#live-openalex-key').value, '');
 assert.equal(w.localStorage.getItem('lexivault.discovery.source.account-one'), 'openalex');
 assert.ok(!JSON.stringify(w.localStorage).includes(key));
 assert.match(q('#source-settings-status').textContent, /OpenAlex.*已配置/);
 q('#discovery-query').value = 'research';
 submit('#discovery-search-form');
 await until(() => q('[data-toggle-paper="W123"]'));
 q('[data-toggle-paper="W123"]').click();
 q('#confirm-acquisition').click();
 await until(() => q('#acquisition-dialog').open);
 submit('#acquisition-form');
 await until(() => q('a[href="reader.html?document=openalex-local-doc"]'));
 assert.match(q('#discovery-queue').textContent, /OpenAlex 缓存/);
 assert.equal(calls.filter(item => item.path.endsWith('/credential') && item.options.method==='PUT').length, 1);
 for (const {path, options} of calls) {
   assert.ok(!path.includes(key));
   if (options.method !== 'PUT') assert.ok(!options.body?.includes(key));
   assert.equal(options.headers?.['X-LexiVault-OpenAlex-Key'], undefined);
 }
});

test('a refreshed OpenAlex page restores the saved source through account status only', async t => {
 const dom = domEnv(html, 'http://127.0.0.1:8000/discover.html'), w = dom.window, d = w.document;
 w.localStorage.setItem('lexivault.discovery.source.account-one', 'openalex');
 const calls = [];
 w.LexiVaultSpace = { available:true, userId:'account-one', async request(path, options = {}) {
   calls.push({path, options});
   return path.endsWith('/credential') ? {configured:true} : {total:0, items:[]};
 } };
 const app = initDiscovery();
 t.after(() => { app.destroy(); w.close(); });
 await new Promise(resolve => setTimeout(resolve, 0));
 assert.match(d.querySelector('#source-settings-status').textContent, /OpenAlex/);
 assert.equal(d.querySelector('#live-openalex-key').value, '');
 d.querySelector('#discovery-query').value = 'paper';
 d.querySelector('#discovery-search-form').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 assert.deepEqual(calls.map(call => call.path.split('?')[0]), [
   '/api/discovery/openalex/credential', '/api/discovery/openalex/search',
 ]);
 assert.ok(calls.every(call => !call.options.body && !call.options.headers));
});
test('discovery is real HTML matching the three work areas with a explicitly supplied test results',t=>{
 const u=setup(t);assert.equal(u.d.querySelectorAll('.lv-nav-link').length,5);assert.equal(u.q('.prototype-design'),null);assert.ok(u.q('.d-filters'));assert.ok(u.q('.d-results'));assert.ok(u.q('.d-queue'));assert.equal(u.d.querySelectorAll('[data-source-enable]').length,6);assert.equal(u.d.querySelectorAll('.d-paper').length,5);assert.equal(u.q('.s-topbar'),null);assert.equal(u.q('.d-sourcebar'),null);assert.equal(u.q('.d-demo-notice'),null);assert.ok(u.q('.d-toolbar #nav-open'));assert.ok(u.q('#source-config-dialog [data-source-enable]'));assert.match(u.q('.d-results-footnote').textContent,/检索/);assert.equal(u.q('#acquisition-dialog').open,false);assert.ok(u.q('.d-filters #source-settings'));assert.equal(u.q('#download-settings'),null);assert.equal(u.q('.d-sourcebar #source-settings'),null);assert.equal(u.d.querySelectorAll('#acquisition-fix-path').length,1);assert.doesNotMatch(u.q('.d-filters').textContent,/入库位置\s*$/);
});
test('source tabs support arrow keys, show only appropriate fields and keep cancelled edits out',t=>{
 const u=setup(t);u.click('#source-settings');u.click('#provider-tab-crossref');u.input('#source-mode-crossref','polite','change');
 assert.equal(u.q('[data-field-wrapper="crossref.email"]').hidden,false);assert.equal(u.q('[data-field-wrapper="crossref.key"]').hidden,true);assert.equal(u.q('#source-crossref-email').required,true);
 u.q('#provider-tab-crossref').dispatchEvent(new u.w.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));assert.equal(u.q('#provider-tab-europepmc').getAttribute('aria-selected'),'true');assert.equal(u.q('#provider-panel-europepmc').hidden,false);assert.match(u.q('#provider-panel-europepmc').textContent,/无需填写 Key/);
 u.q('#source-config-dialog').close();u.click('#source-settings');assert.equal(u.q('#source-mode-crossref').value,'public');
});
test('source choices stay in the configuration dialog and apply together without keeping cancelled changes',t=>{
 const u=setup(t);u.click('#source-settings');u.click('#source-enable-openalex');assert.match(u.q('#source-selection-count').textContent,/4/);assert.equal(u.api.snapshot().sources.includes('openalex'),false);
 u.q('#source-config-dialog').close();u.click('#source-settings');assert.equal(u.q('#source-enable-openalex').checked,false);
 u.click('#source-enable-openalex');u.submit('#source-config-form');assert.equal(u.api.snapshot().sources.includes('openalex'),true);assert.equal(u.d.querySelectorAll('.d-paper').length,6);assert.match(u.q('#source-settings-status').textContent,/4/);
});
test('unified filters show year range and separate access switches without prototype counts',t=>{
 const u=setup(t);assert.equal(u.q('#discovery-year-chart,[data-type-count],[data-paper-type]'),null);
 assert.ok(u.q('#filter-open-access'));assert.ok(u.q('#filter-has-pdf'));assert.ok(u.q('#discovery-year-slider'));
});
test('year handles preview immediately, commit on release and clamp instead of crossing',t=>{
 const u=setup(t);u.input('#discovery-year-slider-from','2023');assert.equal(u.q('#discovery-year-label-from').textContent,'2023');assert.equal(u.api.snapshot().filters.from,2021);
 u.input('#discovery-year-slider-from','2023','change');assert.equal(u.api.snapshot().filters.from,2023);assert.equal(u.d.querySelectorAll('.d-paper').length,3);
 u.input('#discovery-year-slider-to','2024','change');assert.equal(u.d.querySelectorAll('.d-paper').length,2);
 u.input('#discovery-year-slider-to','2021','change');assert.deepEqual([u.api.snapshot().filters.from,u.api.snapshot().filters.to],[2023,2023]);assert.equal(u.q('#discovery-year-slider-to').value,'2023');
 u.input('#discovery-year-slider-from','2026','change');assert.equal(u.api.snapshot().filters.from,2023);
 assert.equal(JSON.parse(u.w.localStorage.getItem(STORAGE_KEY+'.unselected')).filters.from,2023);
});
test('clicking and dragging the year rail uses one stable scale and pointer cancellation restores the range',t=>{
 const u=setup(t),slider=u.q('#discovery-year-slider');slider.getBoundingClientRect=()=>({left:100,width:216});
 const pointer=(type,x)=>{const e=new u.w.MouseEvent(type,{bubbles:true,cancelable:true,clientX:x,button:0});Object.defineProperty(e,'pointerId',{value:1});slider.dispatchEvent(e);};
 const x=year=>108+200*(year-1900)/(Number(u.q('#discovery-year-slider-to').max)-1900);
 pointer('pointerdown',x(2023));assert.equal(u.q('#discovery-year-label-from').textContent,'2023');pointer('pointermove',x(2024));pointer('pointerup',x(2024));
 assert.deepEqual([u.api.snapshot().filters.from,u.api.snapshot().filters.to],[2024,2026]);assert.equal(u.q('#discovery-year-slider-from').min,'1900');assert.equal(u.d.querySelectorAll('.d-paper').length,2);
 pointer('pointerdown',x(2025));assert.equal(u.q('#discovery-year-label-to').textContent,'2025');pointer('pointercancel',x(2025));
 assert.equal(u.q('#discovery-year-label-to').textContent,'2026');assert.equal(u.q('#discovery-year-to').value,'2026');assert.equal(u.api.snapshot().filters.to,2026);
});
test('precise year inputs share the full slider range and report invalid values beside the control',t=>{
 const u=setup(t);u.input('#discovery-year-from','2002','change');assert.equal(u.q('#discovery-year-slider-from').min,'1900');
 u.input('#discovery-year-slider-from','2022','change');assert.equal(u.q('#discovery-year-slider-from').min,'1900');assert.equal(u.api.snapshot().filters.from,2022);
 u.input('#discovery-year-from','2027','change');assert.equal(u.q('#discovery-year-error').hidden,false);assert.equal(u.q('#discovery-year-precision').open,true);assert.equal(u.api.snapshot().filters.from,2022);
 u.click('#reset-discovery-filters');assert.equal(u.q('#discovery-year-error').hidden,true);assert.equal(u.q('#discovery-year-slider-from').min,'1900');
});
test('credential mode blocks missing keys and stores only access mode, not secrets or contact email',t=>{
 const u=setup(t);u.click('#source-settings');u.input('#source-mode-semantic','key','change');u.submit('#source-config-form');assert.equal(u.q('#source-config-dialog').open,true);assert.match(u.q('#source-config-error').textContent,/API Key/);
 u.input('#source-semantic-key','TOP-SECRET-S2');u.click('#provider-tab-crossref');u.input('#source-mode-crossref','polite','change');u.input('#source-crossref-email','user@example.edu');u.submit('#source-config-form');
 assert.equal(u.q('#source-config-dialog').open,false);assert.equal(u.api.snapshot().modes.semantic,'key');assert.doesNotMatch(u.w.localStorage.getItem(STORAGE_KEY+'.unselected'),/TOP-SECRET|user@example.edu/);assert.equal(u.q('#source-semantic-key').value,'');
 u.click('#source-settings');assert.equal(u.q('#source-semantic-key').value,'TOP-SECRET-S2');u.click('#provider-tab-semantic');u.click('[data-reveal-key="source-semantic-key"]');assert.equal(u.q('#source-semantic-key').type,'text');u.q('#source-config-dialog').close();assert.equal(u.q('#source-semantic-key').type,'password');assert.equal(u.q('#source-semantic-key').value,'');
});
test('OpenAlex basic access stays optional and cursor access requires its own key',t=>{
 const u=setup(t);u.click('#source-settings');u.click('#source-enable-openalex');u.click('#provider-tab-openalex');assert.equal(u.q('#source-openalex-key').required,false);u.input('#source-mode-openalex','cursor','change');assert.equal(u.q('#source-openalex-key').required,true);u.submit('#source-config-form');assert.match(u.q('#source-config-error').textContent,/OpenAlex/);u.input('#source-openalex-key','MY-OPENALEX-KEY');u.submit('#source-config-form');assert.equal(u.q('#source-config-dialog').open,false);
});
test('download config validates the path and previews directory and filename choices',t=>{
 const u=setup(t);u.click('#confirm-acquisition');u.click('#acquisition-fix-path');u.submit('#download-config-form');assert.match(u.q('#download-config-error').textContent,/路径/);u.input('#download-path','https://somewhere/papers');u.submit('#download-config-form');assert.equal(u.q('#download-config-dialog').open,true);
 u.input('#download-platform','linux','change');u.input('#download-path','/home/me/research');u.input('#download-layout','year','change');assert.match(u.q('#download-preview').textContent,/\/2025\/论文标题_2025.pdf/);u.submit('#download-config-form');assert.equal(u.api.snapshot().download.path,'/home/me/research');assert.equal(u.q('#acquisition-download-path').textContent,'/home/me/research');assert.equal(u.q('#download-config-dialog').open,false);
});
test('search filters actual examples, sorts them and reports an honest empty state',t=>{
 const u=setup(t);u.input('#discovery-query','no-such-paper');u.submit('#discovery-search-form');assert.equal(u.d.querySelectorAll('.d-paper').length,0);assert.match(u.q('#discovery-results').textContent,/检索结果/);u.click('#reset-discovery-filters');assert.equal(u.d.querySelectorAll('.d-paper').length,5);
 u.input('#discovery-sort','oldest','change');assert.equal(u.q('.d-paper').dataset.resultId,'evaluation-graph');u.input('#discovery-year-from','2026','change');u.input('#discovery-year-to','2024','change');assert.equal(u.q('#discovery-year-from').getAttribute('aria-invalid'),'true');assert.match(u.q('#discovery-status').textContent,/结束年份/);
});
test('queue toggles and removals are unique and empty queue disables confirmation',t=>{
 const u=setup(t);u.click('[data-toggle-paper="molecular-contrast"]');assert.equal(u.api.snapshot().queue.length,3);u.click('[data-toggle-paper="molecular-contrast"]');assert.equal(u.api.snapshot().queue.length,2);
 u.click('[data-remove-paper="molecular-review"]');u.click('[data-remove-paper="self-supervised-graph"]');assert.equal(u.q('#confirm-acquisition').disabled,true);assert.match(u.q('#discovery-queue').textContent,/留一个位置/);
});
test('paging retains queued papers and resets to page one after filters or page size changes',t=>{
 const u=setup(t);u.click('#source-settings');u.click('#source-enable-openalex');u.submit('#source-config-form');u.input('#discovery-page-size','5','change');
 assert.equal(u.d.querySelectorAll('.d-paper').length,5);assert.match(u.q('#discovery-page-range').textContent,/1–5 \/ 6/);
 u.q('#discovery-results').scrollTop=170;u.click('.d-page-next');
 assert.equal(u.d.querySelectorAll('.d-paper').length,1);assert.equal(u.q('.d-paper').dataset.resultId,'evaluation-graph');assert.equal(u.q('#discovery-results').scrollTop,0);assert.equal(u.q('.d-page-next').disabled,true);
 u.click('[data-toggle-paper="evaluation-graph"]');assert.ok(u.api.snapshot().queue.includes('evaluation-graph'));assert.equal(u.q('#discovery-pagination [aria-current="page"]').textContent,'2');
 u.click('.d-page-prev');assert.equal(u.q('.d-page-prev').disabled,true);assert.ok(u.api.snapshot().queue.includes('evaluation-graph'));
 u.click('.d-page-next');u.q('#filter-open-access').checked=true;u.q('#filter-open-access').dispatchEvent(new u.w.Event('change',{bubbles:true}));
 assert.equal(u.q('#discovery-pagination [aria-current="page"]').textContent,'1');assert.ok(u.api.snapshot().queue.includes('evaluation-graph'));assert.equal(u.d.querySelectorAll('.d-paper').length,4);
 u.input('#discovery-page-size','20','change');assert.equal(JSON.parse(u.w.localStorage.getItem(STORAGE_KEY+'.unselected')).pageSize,20);
 u.input('#discovery-query','no-result');u.submit('#discovery-search-form');assert.match(u.q('#discovery-page-range').textContent,/0–0 \/ 0/);assert.equal(u.q('.d-page-next').disabled,true);
});
test('adding a paper preserves its expanded abstract and the results scroll position',t=>{
 const u=setup(t);u.q('.d-paper details').open=true;u.q('#discovery-results').scrollTop=120;
 u.click('[data-toggle-paper="molecular-contrast"]');assert.equal(u.q('.d-paper details').open,true);assert.equal(u.q('#discovery-results').scrollTop,120);
});
test('compact work area switches panes and search returns to the results pane',t=>{
 const u=setup(t);u.click('[data-workspace-tab="filters"]');assert.equal(u.q('.d-workspace').dataset.activePanel,'filters');assert.equal(u.q('[data-workspace-tab="filters"]').getAttribute('aria-pressed'),'true');
 u.click('[data-workspace-tab="queue"]');assert.equal(u.q('.d-workspace').dataset.activePanel,'queue');assert.equal(u.q('#queue-tab-count').textContent,u.q('#queue-count').textContent);
 u.submit('#discovery-search-form');assert.equal(u.q('.d-workspace').dataset.activePanel,'results');assert.equal(u.q('[data-workspace-tab="results"]').getAttribute('aria-pressed'),'true');
});
test('confirmation opens the vault picker and preserves a custom destination through path configuration',t=>{
 const u=setup(t);u.click('#confirm-acquisition');assert.equal(u.q('#acquisition-dialog').open,true);u.input('#destination-vault','custom','change');u.input('#destination-name','我的课题');u.click('#destination-custom');u.input('#destination-folder-name','2026/第一轮精读');u.submit('#acquisition-form');assert.match(u.q('#acquisition-error').textContent,/下载路径/);
 u.click('#acquisition-fix-path');assert.equal(u.q('#acquisition-dialog').open,false);u.input('#download-path','D:\\Research\\LexiVault');u.submit('#download-config-form');assert.equal(u.q('#acquisition-dialog').open,true);assert.equal(u.q('#destination-name').value,'我的课题');assert.match(u.q('#destination-preview').textContent,/第一轮精读/);
 u.submit('#acquisition-form');assert.equal(u.q('#acquisition-dialog').open,false);assert.deepEqual(u.api.lastDraft.destination,{vaultName:'我的课题',folder:'2026/第一轮精读'});assert.equal(u.api.lastDraft.execution,'not-connected');assert.equal(u.api.lastDraft.exampleData,true);assert.match(u.q('#discovery-draft-summary').textContent,/未执行下载或入库/);assert.ok(u.w.localStorage.getItem(STORAGE_KEY+'.unselected.draft'));
});
test('refresh restores nonsecret preferences and drafts while correctly asking for expired page-only keys',t=>{
 const first=setup(t);first.click('#source-settings');first.input('#source-mode-semantic','key','change');first.input('#source-semantic-key','DO-NOT-PERSIST');first.submit('#source-config-form');
 const next=setup(t,{[STORAGE_KEY]:first.w.localStorage.getItem(STORAGE_KEY+'.unselected')});assert.equal(next.api.snapshot().modes.semantic,'key');assert.match(next.q('#source-settings').textContent,/待填/);next.click('#source-settings');assert.equal(next.q('#source-semantic-key').value,'');
});
test('a saved acquisition uses selected access modes but its persisted and exported JSON omit all secrets',async t=>{
 const u=setup(t);u.click('#source-settings');u.input('#source-mode-semantic','key','change');u.input('#source-semantic-key','SECRET-S2-123');u.input('#source-mode-crossref','plus','change');u.submit('#source-config-form');assert.match(u.q('#source-config-error').textContent,/Token/);u.input('#source-crossref-key','SECRET-CROSSREF-456');u.submit('#source-config-form');
 u.click('[data-toggle-paper="molecular-contrast"]');u.click('#confirm-acquisition');u.click('#acquisition-fix-path');u.input('#download-path','./downloads');u.submit('#download-config-form');u.submit('#acquisition-form');
 const serialized=u.w.localStorage.getItem(STORAGE_KEY+'.unselected.draft');assert.doesNotMatch(serialized,/SECRET-|api_key|Token/);assert.equal(u.api.lastDraft.sources.find(p=>p.id==='semantic').accessMode,'key');
 let blob;u.w.URL.createObjectURL=value=>{blob=value;return 'blob:example';};u.w.URL.revokeObjectURL=()=>{};u.w.HTMLAnchorElement.prototype.click=function(){};u.click('#export-acquisition-draft');
 const exported=await new Promise((resolve,reject)=>{const reader=new u.w.FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsText(blob);});assert.doesNotMatch(exported,/SECRET-|api_key|Token/);assert.equal(JSON.parse(exported).credentialsIncluded,false);
 const next=setup(t,{[STORAGE_KEY]:u.w.localStorage.getItem(STORAGE_KEY+'.unselected'),[STORAGE_KEY+'.draft']:serialized});assert.deepEqual(next.api.lastDraft.destination,u.api.lastDraft.destination);assert.equal(next.q('#discovery-draft-summary').hidden,false);
});
test('storage failures preserve an editable page and exported drafts are explicitly not executed',t=>{
 const u=setup(t);u.w.Storage.prototype.setItem=function(){throw Error('quota');};u.click('#confirm-acquisition');u.click('#acquisition-fix-path');u.input('#download-path','./downloads');u.submit('#download-config-form');assert.equal(u.api.snapshot().download.path,'./downloads');assert.match(u.q('#suite-toast').textContent,/本页/);
 u.click('#confirm-acquisition');u.submit('#acquisition-form');assert.ok(u.api.lastDraft);assert.match(u.q('#suite-toast').textContent,/未能保存/);
 let blob,filename;u.w.URL.createObjectURL=value=>{blob=value;return 'blob:example';};u.w.URL.revokeObjectURL=()=>{};u.w.HTMLAnchorElement.prototype.click=function(){filename=this.download;};u.click('#export-acquisition-draft');assert.ok(blob);assert.equal(filename,'LexiVault-acquisition-draft.json');
});
