import { createYearFilter } from './year-range.js';
import { mergeResults, samePaper } from './merged-results.js';
import { icon } from '../suite.js';

const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;',
})[character]);
const providers = { arxiv: 'arXiv', openalex: 'OpenAlex', crossref: 'Crossref', europepmc: 'Europe PMC' };
const credentialURL = '/api/discovery/openalex/credential';
function sourceLink(paper) {
  if (paper.provider !== 'arxiv') {
    try {
      const url = new URL(paper.source_url);
      if (url.protocol === 'https:' && !url.username && !url.password) return url.href;
    } catch { /* use the canonical record */ }
    if (paper.provider === 'crossref') return 'https://doi.org/' + paper.id.split('/').map(encodeURIComponent).join('/');
    if (paper.provider === 'europepmc') return 'https://europepmc.org/article/' + paper.id.split(':').map(encodeURIComponent).join('/');
    return 'https://openalex.org/' + encodeURIComponent(paper.id);
  }
  return 'https://arxiv.org/abs/' + paper.id.split('/').map(encodeURIComponent).join('/');
}
const readerLink = document => 'reader.html?document=' + encodeURIComponent(document.id);
const labels = {
  pending: '待获取', downloading: '正在获取…', downloaded: '已入库',
  already_available: '已在工作空间', metadata_only: '已保存题录 · 可重试或手动补充 PDF',
  version_available: '已有其他版本', failed: '获取失败',
};

export function initLiveDiscovery(space) {
  const q = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const lifecycle = new window.AbortController();
  const on = (target, type, handler) => target.addEventListener(type, handler, { signal: lifecycle.signal });
  const results = q('#discovery-results'), pagination = q('#discovery-pagination');
  const list = q('#discovery-queue'), confirm = q('#confirm-acquisition');
  const searchInput = q('#discovery-query'), sort = q('#discovery-sort'), pageSize = q('#discovery-page-size');
  const yearFrom = q('#discovery-year-from'), yearTo = q('#discovery-year-to');
  const dialog = q('#acquisition-dialog'), queue = new Map();
  const workspace = space.current?.layout === 'files' ? space.current : null;
  let papers = [], total = 0, page = 1, query = '', request, acquiring = false, loadingFolders = false, toastTimer;
  let selectedSources = ['arxiv'], openAlexConfigured = false, keyRequest, selectionApplied = false;
  const sourcePreference = space.userId ? 'lexivault.discovery.source.' + space.userId : null;
  const filterKey = 'lexivault.discovery.filters.' + (space.userId || 'guest');
  const oa = q('#filter-open-access'), pdf = q('#filter-has-pdf');

  const sourceNames = () => selectedSources.map(id=>providers[id]).join('、');
  const currentYear = new Date().getFullYear(), defaultFrom = currentYear - 5;
  let years = {from:defaultFrom,to:currentYear}, batches = new Map(), merged = [], failures = [];
  const yearFilter = createYearFilter({document,getState:()=>({filters:years}),onCommit:()=>void search(),signal:lifecycle.signal});
  function validYears(from, to) {
    return Number.isInteger(from) && Number.isInteger(to) && from >= 1900 && from <= to && to <= 2100;
  }
  function rememberFilters() {
    const filters = {...years, oa:oa.checked, pdf:pdf.checked, sort:sort.value, pageSize:pageSize.value};
    try { window.localStorage.setItem(filterKey, JSON.stringify(filters)); } catch { /* Browser storage is optional. */ }
  }
  function restoreFilters() {
    let saved;
    try { saved = JSON.parse(window.localStorage.getItem(filterKey)); } catch { /* Use defaults. */ }
    if (saved) {
      if (validYears(saved.from, saved.to)) years = {from:saved.from, to:saved.to};
      oa.checked = saved.oa === true;
      pdf.checked = saved.pdf === true;
      for (const [field,value] of [[sort,saved.sort],[pageSize,saved.pageSize]]) {
        if ([...field.options].some(option => option.value === value)) field.value = value;
      }
    }
    yearFrom.value = years.from;
    yearTo.value = years.to;
    yearFilter.render();
  }
  function status(message) { q('#discovery-status').textContent = message; }
  function notify(message) {
    status(message);
    const toast = q('#suite-toast');
    toast.hidden = false; toast.textContent = message;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, 4200);
  }
  function panel(name) {
    q('.d-workspace').dataset.activePanel = name;
    for (const button of all('[data-workspace-tab]')) {
      const active = button.dataset.workspaceTab === name;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    }
  }
  function resultMessage(heading, detail = '') {
    results.innerHTML = `<div class="d-empty">${icon('search')}<strong>${escape(heading)}</strong><p>${escape(detail)}</p></div>`;
  }
  function renderResults() {
    const expanded = new Set(all('.d-paper details[open]').map(el => el.closest('[data-result-id]').dataset.resultId));
    const scroll = results.scrollTop;
    if (!papers.length) {
      resultMessage(query ? '没有找到符合条件的论文' : `搜索 ${sourceNames()} 论文`,
        query ? ([...batches.values()].some(b=>b.more) ? '已载入的结果中没有匹配项。可以继续加载，或放宽筛选条件。' : '试试其他关键词，或放宽筛选条件。') : searchInput.placeholder);
      return;
    }
    results.innerHTML = papers.map(paper => {
      const selected = [...queue.values()].some(row=>samePaper(row.paper,paper)), title = escape(paper.title), id = escape(paper.id);
      const authors = paper.authors.length > 4 ? `${paper.authors.slice(0, 4).join('、')} 等` : paper.authors.join('、');
      const doi = /^10\.\d{4,9}\/\S+$/i.test(paper.doi ?? '') ? paper.doi.split('/').map(encodeURIComponent).join('/') : '';
      return `<article class="d-paper" data-result-id="${id}"><h4>${title}</h4>
        <div class="d-paper-meta"><span>${escape(authors)}${paper.year ? ' · ' + escape(paper.year) : ''} · ${paper.sources.map(id=>providers[id]).join('、')} · ${id}</span>
        <span class="d-paper-access${paper.pdf_available ? ' is-open' : ''}">${paper.pdf_available ? (paper.provider === 'openalex' ? '可能有 PDF' : '公开 PDF') : (paper.is_oa ? '开放全文' : '题录')}</span></div>
        <p class="d-paper-summary">${escape(paper.abstract.slice(0, 340))}${paper.abstract.length > 340 ? '…' : ''}</p>
        <div class="d-paper-bottom"><div class="d-paper-tags">${paper.tags.map(tag => `<span>${escape(tag)}</span>`).join('')}</div></div>
        <details${expanded.has(paper.id) ? ' open' : ''}><summary>摘要与来源</summary><p>${escape(paper.abstract)}</p>
        <p><a href="${escape(sourceLink(paper))}" target="_blank" rel="noopener noreferrer">打开来源页 ↗</a>${doi ? ` · <a href="https://doi.org/${escape(doi)}" target="_blank" rel="noopener noreferrer">查看出版版本 ↗</a>` : ''}</p></details>
        <button type="button" class="d-add-paper" data-toggle-paper="${id}" aria-pressed="${selected}" aria-label="${selected ? '移出' : '加入'}获取队列：${title}"${acquiring ? ' disabled' : ''}>${icon(selected ? 'task' : 'plus')}</button></article>`;
    }).join('');
    results.scrollTop = scroll;
  }
  function renderPagination() {
    const size=Number(pageSize.value), pages=Math.max(1,Math.ceil(total/size));
    q('#discovery-result-count').textContent=query ? sourceNames()+' · 已载入 '+total+' 篇' : sourceNames();
    q('#discovery-page-range').textContent=papers.length ? ((page-1)*size+1)+'–'+((page-1)*size+papers.length)+' / '+total+' 篇' : '';
    pagination.replaceChildren();
    function button(label,n,disabled=false) {
      const el=document.createElement('button');el.type='button';el.textContent=label;el.dataset.livePage=n;el.disabled=disabled;pagination.append(el);
    }
    if(pages>1){button('上一页',page-1,page===1);button('下一页',page+1,page===pages);}
    if([...batches.values()].some(b=>b.more)) button('继续加载','more');
    q('.d-results-footnote').textContent=[...failures,...(query?['已载入的结果合并去重后统一筛选、排序。每个来源最多浏览前 1,000 条。']:[])].join(' ');
  }
  function showPage(n=1) {
    const size=Number(pageSize.value);
    total=merged.length;page=Math.min(Math.max(1,n),Math.max(1,Math.ceil(total/size)));
    papers=merged.slice((page-1)*size,page*size);results.scrollTop=0;renderResults();renderPagination();
  }
  function filterLoaded(n=1) {
    merged=mergeResults([...batches.values()].map(b=>b.items),{...years,oa:q('#filter-open-access').checked,pdf:q('#filter-has-pdf').checked,sort:sort.value});
    showPage(n);
  }
  async function search(more=false) {
    request?.abort();request=null;results.removeAttribute('aria-busy');
    const from=Number(yearFrom.value),to=Number(yearTo.value);
    const valid=validYears(from,to);
    q('#discovery-year-error').hidden=valid;q('#discovery-year-error').textContent=valid?'':'请输入 1900—2100 的有效年份范围。';
    if(!valid){panel('filters');return;}
    years={from,to};yearFilter.render();rememberFilters();
    if(!more){batches=new Map(selectedSources.map(id=>[id,{items:[],start:0,more:true,limit:Math.min(50,Number(pageSize.value)),error:''}]));merged=[];failures=[];page=1;}
    if(!query){batches.clear();showPage();return;}
    const pending=new window.AbortController();request=pending;
    results.setAttribute('aria-busy','true');resultMessage('正在检索 '+sourceNames()+'…');pagination.replaceChildren();
    await Promise.all([...batches].filter(([,b])=>b.more).map(async ([id,b])=>{
      const params=new URLSearchParams({query,year_from:from,year_to:to,sort:sort.value==='title'?'relevance':sort.value,start:b.start,limit:b.limit});
      try {
        const data=await space.request('/api/discovery/'+id+'/search?'+params,{signal:pending.signal});
        if(request!==pending || pending.signal.aborted)return;
        b.items.push(...data.items.map(p=>({...p,provider:id})));
        b.start+=b.limit;b.more=b.start<Math.min(1000,data.total);b.error='';
      }catch(e){
        if(request!==pending)return;
        const outdated=e.status===422 && (id==='crossref'||id==='europepmc') && e.message==='工作空间操作失败。';
        b.error=providers[id]+'：'+(outdated?'当前服务可能尚未加载新来源，请重启 LexiVault 后端并刷新页面。':e.message);
      }
    }));
    if(request!==pending || pending.signal.aborted)return;
    failures=[...batches.values()].map(b=>b.error).filter(Boolean);
    request=null;results.removeAttribute('aria-busy');filterLoaded(more?page:1);
    if(failures.length===selectedSources.length&&!merged.length)resultMessage('检索未完成',failures.join(' '));
    status([...failures,'已载入 '+total+' 篇。'].join(' '));
  }
  function pendingRows() { return [...queue.values()].filter(row => row.status === 'pending'); }
  function renderQueue() {
    q('#queue-count').textContent = q('#queue-tab-count').textContent = queue.size;
    q('.d-queue-badge').textContent = acquiring ? '获取中' : queue.size ? '获取状态' : '待确认';
    confirm.disabled = acquiring || loadingFolders || !pendingRows().length;
    list.innerHTML = queue.size ? [...queue.values()].map(row => {
      const paper = row.paper, id = escape(paper.id), title = escape(paper.title);
      const available = row.document?.id && row.document.file_available;
      const retry = ['failed', 'metadata_only', 'version_available'].includes(row.status);
      const open = row.document?.id ? `<a href="${escape(readerLink(row.document))}">${available ? (row.status === 'version_available' ? '打开已有版本' : '打开阅读') : '查看题录'} ↗</a>` : '';
      return `<div class="d-queue-row">${icon('plan')}<div class="d-queue-copy"><h4 title="${title}">${title}</h4>
        <p>${providers[paper.provider]} · ${id}</p><p>${labels[row.status]}${row.existing_version ? ` · ${escape(row.existing_version)}` : ''}
        ${row.status === 'downloaded' && paper.provider === 'openalex' ? (row.download_source === 'cache' ? ' · OpenAlex 缓存' : ' · 公开来源') : ''}</p>
        ${row.message ? `<p>${escape(row.message)}</p>` : ''}
        ${available && row.document.rel_path ? `<p title="${escape(row.document.rel_path)}">${escape(row.document.rel_path)}</p>` : ''}
        ${open || retry ? `<div class="d-official-links">${open}${retry ? `<a href="${escape(sourceLink(paper))}" target="_blank" rel="noopener noreferrer">来源页 ↗</a><button class="d-link-button" type="button" data-retry-paper="${id}"${acquiring ? ' disabled' : ''}>${row.status === 'version_available' ? '另存此版本' : '重试'}</button>` : ''}</div>` : ''}</div>
        <button type="button" class="d-remove-paper" data-remove-paper="${id}" aria-label="移除 ${title}"${acquiring ? ' disabled' : ''}>${icon('close')}</button></div>`;
    }).join('') : `<div class="d-empty">${icon('plan')}<strong>获取队列为空</strong><p>点击论文旁的加号加入队列。</p></div>`;
  }
  function refreshSelection() {
    if (!results.hasAttribute('aria-busy') && papers.length) renderResults();
    renderQueue();
  }
  function toggle(id) {
    if (acquiring) return;
    if (queue.has(id)) queue.delete(id);
    else {
      const paper = papers.find(item => item.id === id);
      if (paper) {
        const match=[...queue.entries()].find(([,row])=>samePaper(row.paper,paper));
        if(match) queue.delete(match[0]); else queue.set(id,{paper,status:'pending'});
      }
    }
    refreshSelection();
  }

  const folder = document.createElement('select');
  folder.id = 'destination-real-folder';
  const folderLabel = document.createElement('label');
  folderLabel.htmlFor = folder.id; folderLabel.textContent = '工作空间目录';
  const folderOptions = q('.d-folder-options');
  folderOptions.replaceChildren();
  const folderLegend = document.createElement('legend');
  folderLegend.textContent = '目标目录';
  folderOptions.append(folderLegend, folderLabel, folder);
  folderOptions.hidden = false;
  q('#destination-vault').replaceChildren(new window.Option(workspace?.name ?? '选择工作空间', 'current'));
  q('#destination-vault').disabled = true;
  q('.d-acquisition-path').hidden = false;
  q('.d-destination-actions > div').hidden = false;
  q('#acquisition-fix-path').hidden = true;
  q('#acquisition-form button[type=submit]').textContent = '开始获取';
  q('#acquisition-form > .d-field-help').textContent = '公开 PDF 会保存到所选目录。全文暂不可用时，保留题录和来源。';
  const workspaceURL = workspace ? `/api/workspaces/${encodeURIComponent(workspace.id)}` : '';
  function previewDestination() {
    q('#destination-preview').textContent = `${workspace.name} / ${folder.value || '根目录'}`;
  }
  async function openDestination() {
    if (!workspace) { notify('请先从侧栏打开一个本地工作空间。'); return; }
    if (loadingFolders || acquiring) return;
    loadingFolders = true; renderQueue();
    try {
      const tree = await space.request(`${workspaceURL}/files`);
      const previous = folder.value || space.directory || '';
      folder.replaceChildren(new window.Option('工作空间根目录', ''),
        ...tree.entries.filter(entry => entry.kind === 'folder').map(entry => new window.Option(entry.path, entry.path)));
      folder.value = previous;
      if (folder.selectedIndex < 0) folder.value = '';
      q('#acquisition-count').textContent = `本次选择 ${pendingRows().length} 篇`;
      previewDestination(); dialog.showModal(); folder.focus();
    } catch (error) { notify(error.message); }
    finally { loadingFolders = false; renderQueue(); }
  }
  async function startAcquisition(rows, directory, separateVersion = false) {
    if (!workspace || acquiring || !rows.length) return;
    acquiring = true; panel('queue'); refreshSelection();
    try {
      for (const row of rows) {
        if (lifecycle.signal.aborted) break;
        Object.assign(row, { directory, separateVersion, status: 'downloading', message: '', existing_version: null, document: null, download_source: null });
        renderQueue();
        try {
          const rowProvider = row.paper.provider;
          const answer = await space.request(`${workspaceURL}/discovery/${rowProvider}/acquire`, {
            method: 'POST', body: JSON.stringify({ id: row.paper.id, directory, separate_version: separateVersion }),
          });
          Object.assign(row, answer);
        } catch (error) { row.status = 'failed'; row.message = error.message; }
        status(`${row.paper.title} · ${labels[row.status]}`);
      }
    } finally { acquiring = false; refreshSelection(); }
  }

  on(q('#discovery-search-form'), 'submit', event => {
    event.preventDefault(); query = searchInput.value.trim(); panel('results'); void search();
  });
  on(pagination, 'click', event => {
    const button = event.target.closest('[data-live-page]');
    if (button && !button.disabled) (button.dataset.livePage==='more' ? void search(true) : showPage(Number(button.dataset.livePage)));
  });
  for (const field of [oa,pdf,pageSize]) on(field,'change',()=>{rememberFilters();filterLoaded();});
  for (const field of [yearFrom, yearTo, sort]) on(field, 'change', () => void search());
  on(q('#reset-discovery-filters'), 'click', () => {
    yearFilter.resetDomain(); yearFrom.value=defaultFrom; yearTo.value=currentYear; q('#filter-open-access').checked=q('#filter-has-pdf').checked=false; sort.value = 'relevance'; void search();
  });
  for (const button of all('[data-workspace-tab]')) on(button, 'click', () => panel(button.dataset.workspaceTab));
  on(results, 'click', event => {
    const button = event.target.closest('[data-toggle-paper]');
    if (button) {
      const id = button.dataset.togglePaper;
      toggle(id);
      all('[data-toggle-paper]').find(item => item.dataset.togglePaper === id)?.focus();
    }
  });
  on(list, 'click', event => {
    const remove = event.target.closest('[data-remove-paper]'), retry = event.target.closest('[data-retry-paper]');
    if (remove) toggle(remove.dataset.removePaper);
    if (retry) {
      const row = queue.get(retry.dataset.retryPaper);
      if (row) void startAcquisition([row], row.directory, row.status === 'version_available' || row.separateVersion);
    }
  });
  on(confirm, 'click', openDestination);
  on(folder, 'change', previewDestination);
  on(dialog, 'close', () => confirm.focus());
  for (const button of dialog.querySelectorAll('[data-close-dialog]')) on(button, 'click', () => dialog.close());
  on(q('#acquisition-form'), 'submit', event => {
    event.preventDefault(); dialog.close();
    void startAcquisition(pendingRows(), folder.value);
  });
  const unregister = space.addSwitchGuard?.(() => !acquiring);

  searchInput.placeholder = '输入关键词、标题或 arXiv 编号…';
  restoreFilters();
  q('#discovery-year-precision').open=true;
  const sourceButton = q('#source-settings');
  const sourceDialog = q('#source-config-dialog');
  const sourceForm = q('#source-config-form');
  const sourceError = q('#source-config-error');
  const keyInput = q('#source-openalex-key');
  const applySource = q('#source-config-form button[type=submit]');
  const sourceMemoryStatus = q('#source-config-memory-status');
  q('#source-config-dialog .d-dialog-intro').textContent='点击左侧来源即可加入检索，也可以在上方勾选或取消。点击“应用来源”后生效。';
  sourceMemoryStatus.parentElement.replaceChildren('浏览器会记住当前账号选中的来源。OpenAlex 的 Key 经验证后加密保存在本机。',sourceMemoryStatus);
  const clearInput = q('#clear-source-credentials');
  clearInput.textContent = '清空输入';
  on(clearInput,'click',()=>{
    for(const input of all('#source-config-form [data-credential-source]'))input.value='';
    sourceMemoryStatus.textContent=' 已清空输入，已保存的 Key 仍然有效。';
  });
  const alexMode=q('#source-mode-openalex');
  alexMode.replaceChildren(new window.Option('使用个人 API Key','key'));
  alexMode.disabled=true;
  q('#source-help-openalex-key').textContent='首次使用 OpenAlex 需填写 Key。已绑定时留空即可沿用。';
  q('#provider-panel-openalex .d-provider-description').textContent='检索跨学科论文、作者与机构。本项目使用个人 API Key 访问 OpenAlex。';
  // The connected Crossref adapter uses its keyless public API only.
  const crossrefMode = q('#source-mode-crossref');
  crossrefMode.value = 'public'; crossrefMode.disabled = true;
  for (const field of all('[data-field-wrapper^="crossref."]')) {
    field.hidden = true;
    for (const input of field.querySelectorAll('input')) input.disabled = true;
  }
  q('#provider-panel-crossref .d-provider-note').textContent = '已接入无需 Key 的公共接口，可检索并保存题录。当前不使用 Polite 邮箱或 Plus Token，也不自动下载出版商全文。';
  const compatibility = document.createElement('form');
  compatibility.id = 'live-source-form'; compatibility.hidden = true;
  compatibility.innerHTML = '<select id="live-discovery-source">'+Object.entries(providers).map(([id,name])=>`<option value="${id}">${name}</option>`).join('')+'</select><input id="live-openalex-key" type="password"><button type="submit">应用来源</button><p id="live-source-error"></p>';
  sourceDialog.append(compatibility);
  const sourceChoice = q('#live-discovery-source'), compatibilityKey = q('#live-openalex-key');
  const compatibilityApply = q('#live-source-form button[type=submit]');
  const removeKey = document.createElement('button');
  removeKey.id = 'live-remove-openalex-key'; removeKey.type = 'button'; removeKey.className = 'd-link-button';
  removeKey.textContent = '移除已保存的 Key'; removeKey.hidden = true;
  q('#provider-panel-openalex .d-official-links')?.append(removeKey);
  function selectSourceTab(id) {
    for (const button of all('[data-provider-tab]')) {
      const selected = button.dataset.providerTab === id;
      button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
    }
    for (const panel of all('[data-discovery-provider-panel],.d-provider-panel')) panel.hidden = panel.id !== `provider-panel-${id}`;
  }
  function checkedSources() { return all('[data-source-enable]:checked').map(input => input.value); }
  function setProviderSelection(ids) {
    if(!Array.isArray(ids))ids=[ids];
    for(const input of all('[data-source-enable]')){
      input.disabled=!Object.hasOwn(providers,input.value);
      input.checked=ids.includes(input.value);
      if(input.disabled){input.parentElement.title='该来源尚未接入真实检索';input.nextElementSibling.textContent=input.nextElementSibling.textContent.replace('（未接入）','')+'（未接入）';}
    }
    sourceChoice.value=ids[0];selectSourceTab(ids[0]);
  }
  function updateDraft() {
    sourceError.hidden=true;
    sourceMemoryStatus.textContent='';
    q('#source-selection-count').textContent = `已选 ${checkedSources().length} 个`;
  }
  for (const button of all('[data-provider-tab]')) {
    const id=button.dataset.providerTab;
    const input=q('#source-enable-'+id);
    button.disabled=!Object.hasOwn(providers,id);
    if(button.disabled)button.querySelector('small').textContent='尚未接入';
    on(button, 'click', () => {
      selectSourceTab(id);
      input.checked=true;
      updateDraft();
    });
  }
  for (const input of all('[data-source-enable]')) on(input, 'change', () => {
    if(input.checked)selectSourceTab(input.value);
    updateDraft();
  });
  function renderSource() {
    q('#source-settings-status').textContent=selectedSources.map(id=>id==='openalex'?'OpenAlex · '+(openAlexConfigured?'Key 已配置':'请绑定 Key'):providers[id]+' · 无需 API Key').join('、');
    q('#source-selection-count').textContent='已选 '+checkedSources().length+' 个';
    searchInput.placeholder='输入关键词、论文标题或编号…';
  }
  function sourceFields() {
    compatibilityKey.placeholder = openAlexConfigured ? '已绑定。填入新 Key 可替换' : '粘贴 OpenAlex API Key';
    keyInput.placeholder = compatibilityKey.placeholder;
    removeKey.hidden = !openAlexConfigured;
    sourceError.hidden = true; q('#live-source-error').textContent = '';
  }
  function sourceProblem(message) {
    sourceError.textContent = message; sourceError.hidden = false;
    q('#live-source-error').textContent = message;
  }
  function useProvider(ids) {
    selectedSources=Array.isArray(ids)?ids:[ids];renderSource();void search();
    try{if(sourcePreference)window.localStorage.setItem(sourcePreference,selectedSources.join(','));}catch{return false;}
    return Boolean(sourcePreference);
  }
  async function credentialRequest(options, busyText) {
    if (keyRequest) return null;
    keyRequest = new window.AbortController();
    const { signal } = keyRequest;
    applySource.disabled = true; compatibilityApply.disabled = true; removeKey.disabled = true; sourceChoice.disabled = true;
    applySource.textContent = busyText;
    compatibilityApply.textContent = busyText;
    try {
      const state = await space.request(credentialURL, { ...options, signal });
      if (signal.aborted) return null;
      openAlexConfigured = state.configured === true;
      renderSource(); sourceFields();
      return state;
    } catch (error) {
      if (!signal.aborted && sourceDialog.open) sourceProblem(error.message);
      return null;
    } finally {
      keyRequest = null; applySource.disabled = false; compatibilityApply.disabled = false; removeKey.disabled = false; sourceChoice.disabled = false;
      applySource.textContent = '应用来源';
      compatibilityApply.textContent = '应用来源';
    }
  }
  on(sourceButton, 'click', () => {
    setProviderSelection(selectedSources); compatibilityKey.value = ''; keyInput.value = '';
    updateDraft();
    sourceFields(); sourceDialog.showModal(); q(`#provider-tab-${selectedSources[0]}`)?.focus();
    void credentialRequest({}, '正在读取配置…');
  });
  on(sourceChoice, 'change', () => { setProviderSelection(sourceChoice.value); sourceFields(); });
  on(sourceDialog, 'close', () => { keyRequest?.abort(); keyInput.value = ''; compatibilityKey.value = ''; sourceButton.focus(); });
  on(sourceDialog.querySelector('[data-close-dialog]'), 'click', () => sourceDialog.close());
  async function applyProvider(nextProvider, entered) {
    nextProvider=Array.isArray(nextProvider)?nextProvider:[nextProvider];
    if (!nextProvider.length) { sourceProblem('请至少选择一个已接入的来源。'); return; }
    if (nextProvider.some(id=>!Object.hasOwn(providers,id))) { sourceProblem('该来源尚未接入真实检索，请选择已接入的来源。'); return; }
    if (nextProvider.includes('openalex') && !entered && !openAlexConfigured) {
      selectSourceTab('openalex');
      sourceProblem('请输入 OpenAlex API Key，或在上方取消勾选 OpenAlex 后应用其他来源。'); keyInput.focus(); return;
    }
    if (nextProvider.includes('openalex') && entered) {
      keyInput.value = ''; compatibilityKey.value = ''; sourceError.hidden = true;
      const saved = await credentialRequest({ method: 'PUT', body: JSON.stringify({ key: entered }) }, '正在验证并保存…');
      if (!saved?.configured || !sourceDialog.open) return;
    }
    selectionApplied=true;
    query=searchInput.value.trim();
    setProviderSelection(nextProvider);
    const persisted=useProvider(nextProvider);
    sourceDialog.close();
    notify(`已选择 ${sourceNames()}。`+(persisted?'':'仅本页生效。')+(query?'':'请输入关键词检索。'));
  }
  on(q('#live-source-form'), 'submit', async event => {
    event.preventDefault();
    if (applySource.disabled) return;
    await applyProvider(sourceChoice.value, compatibilityKey.value.trim());
  });
  on(sourceForm, 'submit', async event => {
    event.preventDefault();
    if (applySource.disabled) return;
    await applyProvider(checkedSources(),keyInput.value.trim());
  });
  on(removeKey, 'click', async () => {
    const removed = await credentialRequest({ method: 'DELETE' }, '正在移除…');
    if (!removed || removed.configured) return;
    const remaining=selectedSources.filter(id=>id!=='openalex');
    const ids=remaining.length?remaining:['arxiv'];
    selectionApplied=true;
    setProviderSelection(ids); useProvider(ids); keyInput.value = ''; compatibilityKey.value = ''; sourceFields();
    q('#provider-tab-'+ids[0])?.focus(); notify('已移除当前账号保存的 OpenAlex Key。');
  });
  on(q('#acquisition-fix-sources'), 'click', () => { dialog.close(); sourceButton.click(); });
  on(window, 'lexivault:account-ended', () => {
    openAlexConfigured = false; keyInput.value = ''; keyRequest?.abort(); request?.abort();
  });
  renderSource();
  q('.d-queue-bottom > p').textContent = '选择当前工作空间中的文件夹，保存 PDF 并打开阅读。';
  q('#acquisition-download-path').textContent = workspace?.name || '当前工作空间';
  q('#acquisition-config-status').textContent = 'PDF 将保存到所选目录';
  renderResults(); renderPagination(); renderQueue();
  let previousSource;
  try { if (sourcePreference) previousSource = window.localStorage.getItem(sourcePreference); } catch {}
  const preferred=(previousSource||'arxiv,openalex').split(',').filter(id=>Object.hasOwn(providers,id));
  if(previousSource && preferred.length)selectedSources=preferred;
  setProviderSelection(selectedSources);renderSource();renderResults();renderPagination();
  if(space.userId&&preferred.includes('openalex')){
    void space.request(credentialURL,{signal:lifecycle.signal}).then(state=>{
      if(lifecycle.signal.aborted||sourceDialog.open||selectionApplied)return;
      openAlexConfigured=state.configured===true;
      const ready=preferred.filter(id=>id!=='openalex'||openAlexConfigured);
      const ids=ready.length?ready:['arxiv'];
      if(ids.join(',')!==selectedSources.join(',')){setProviderSelection(ids);useProvider(ids);}else renderSource();
    }).catch(()=>{});
  }
  return { destroy() { lifecycle.abort(); request?.abort(); keyRequest?.abort(); unregister?.(); clearTimeout(toastTimer); openAlexConfigured = false; keyInput.value = ''; } };
}
