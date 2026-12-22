import { bounds, layoutGraph, backbone, route, intersects } from './layout.js';
'use strict';

export function startGraph() {
const $=id=>document.getElementById(id), NS='http://www.w3.org/2000/svg';
const icons={plus:'<path d="M12 5v14M5 12h14"/>',chat:'<path d="M21 11a9 9 0 0 1-9 9 10 10 0 0 1-4-.9L3 21l1.8-5A9 9 0 1 1 21 11Z"/>',search:'<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',database:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',file:'<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6"/>',network:'<circle cx="12" cy="5" r="3"/><circle cx="5" cy="19" r="3"/><circle cx="19" cy="19" r="3"/><path d="m10.5 7.5-4 8.8m7-8.8 4 8.8M8 19h8"/>',folder:'<path d="M3 5h7l2 3h9v12H3z"/>',settings:'<circle cx="12" cy="12" r="3"/><path d="m10 3-1 3-3 1-3 1v4l3 1 1 3-1 3 3 2 3-2 3 1 3-2-1-3 1-3 3-1V8l-3-1-1-3-4-1-2 2z"/>',sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',moon:'<path d="M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z"/>',refresh:'<path d="M20 8V3l-4 4a8 8 0 1 0 4 10"/>',archive:'<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v12h14V9m-10 4h6"/>',contrast:'<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 0 0 18z" fill="currentColor"/>',fit:'<rect x="4" y="4" width="16" height="16" rx="1"/><circle cx="12" cy="12" r="1" fill="currentColor"/>',info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>'};
document.querySelectorAll('[data-icon]').forEach(e=>e.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true">${icons[e.dataset.icon]}</svg>`);
const api=window.GraphAPI, {data,links}=api;const real=()=>api.mode==='local_pdf';const wsMode=()=>api.mode==='workspace_pdf';const byId=new Map();
function refreshIndex(){byId.clear();data.forEach(n=>byId.set(n.id,{...n}));}
refreshIndex();
const centers=new Set(),expanded=new Set();
let mode='keyword',selection=null,selectedEdge=null,center=null,visible=[],activeEdges=[],scale=1,tx=0,ty=0,toastTimer,drag=null;
let W=970,H=765;const graph=$('graph'),vp=$('viewport');let shiftHeld=false;const multiHover=new Map();const resetFocus=()=>{clearMulti();focusEdges(null,false);};graph.addEventListener('pointerleave',resetFocus);window.addEventListener('blur',resetFocus);document.addEventListener('mouseleave',resetFocus);window.addEventListener('pointerdown',e=>{if(!e.target.closest('#graph'))resetFocus();},true);window.addEventListener('keydown',e=>{if(e.key==='Shift')shiftHeld=true;});window.addEventListener('keyup',e=>{if(e.key==='Shift'){shiftHeld=false;clearMulti();}});graph.setAttribute('viewBox',`0 0 ${W} ${H}`);
const sources={auto:'自动摘要匹配',manual:'手动原文标记',dual:'自动 + 手动（双来源）'};
const el=(tag,attrs={},text)=>{let e=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e};
let relCacheRev=-1,relCache=null;function relatedMap(){const rev=api.revision;if(rev!==relCacheRev||!relCache){relCache=new Map();for(const e of api.active()){if(!byId.has(e.paper)||!byId.has(e.keyword))continue;for(const key of [e.paper,e.keyword]){const list=relCache.get(key);if(list)list.push(e);else relCache.set(key,[e]);}}relCacheRev=rev;}return relCache;}const related=id=>relatedMap().get(id)||[];const other=(e,id)=>byId.get(e.paper===id?e.keyword:e.paper);
function toast(msg){const t=$('toast');if(!t)return;if($('modal')?.open){$('modal').append(t);}else{document.body.append(t);}t.textContent=msg;t.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,3400)}
function theme(name){document.documentElement.dataset.theme=name;$('light')&&$('light').classList.toggle('selected',name==='light');$('dark')&&$('dark').classList.toggle('selected',name==='dark');$('light')&&$('light').setAttribute('aria-pressed',name==='light');$('dark')&&$('dark').setAttribute('aria-pressed',name==='dark');try{localStorage.setItem('lexivault.theme',name)}catch{}}
let saved='light';try{saved=localStorage.getItem('lexivault.theme')||document.documentElement.dataset.theme||'light'}catch{}theme(saved==='dark'?'dark':'light');$('light')&&($('light').onclick=()=>theme('light'));$('dark')&&($('dark').onclick=()=>theme('dark'));
document.querySelectorAll('.host').forEach(b=>b.onclick=()=>toast(`${b.dataset.host}：独立模块尚未接入宿主。`));
let fitScale=1;
const nodeElements=new Map(),edgeElements=new Map();
const context=document.createElement('canvas').getContext('2d');
function sizeNodes(){
  const count=new Map(),family=getComputedStyle(graph).fontFamily;
  for(const e of activeEdges) count.set(e.keyword,(count.get(e.keyword)||0)+1);
  for(const n of visible){
    const paper=n.type==='paper';
    const degree=count.get(n.id)||0;
    n.font=paper?13:14+Math.min(2,Math.floor(degree/4));
    context.font=(paper?'500 ':'600 ')+n.font+'px '+family;
    const chars=Array.from(n.name.trim().replace(/\s+/g,' '));
    let label=chars.slice(0,32).join('');
    const limit=paper?129:146;
    if(chars.length>32||context.measureText(label).width>limit){
      const part=chars.slice(0,32);
      while(part.length&&context.measureText(part.join('')+'…').width>limit)part.pop();
      label=part.join('')+'…';
    }
    n.label=label;
    n.textWidth=Math.ceil(context.measureText(label).width);
    n.w=n.textWidth+(paper?42:34);
    n.h=paper?34:40+(n.font-14)*3;
  }
}
function updateTransform(){
  vp.setAttribute('transform',`translate(${tx} ${ty}) scale(${scale})`);
  $('zoomStatus').textContent=Math.round(scale*100)+'%';
}
function zoom(f,x=W/2,y=H/2){
  const next=Math.max(Math.min(.35,fitScale*.7),Math.min(5,scale*f));
  tx=x-(x-tx)*next/scale;ty=y-(y-ty)*next/scale;scale=next;updateTransform();
}
function fit(){
  const b=bounds(visible);
  fitScale=visible.length?Math.min(1.35,Math.max(1,W-82)/b.w,Math.max(1,H-100)/b.h):1;
  scale=fitScale;
  tx=W/2-b.x*scale;ty=H/2-b.y*scale;updateTransform();
}
function resizeGraph(){
  const {width,height}=graph.getBoundingClientRect();
  if(width<1||height<1)return;
  W=Math.round(width);H=Math.round(height);
  graph.setAttribute('viewBox',`0 0 ${W} ${H}`);
  fit();
}
resizeGraph();
if(window.ResizeObserver)new ResizeObserver(resizeGraph).observe(graph);
function layout(){
  sizeNodes();
  layoutGraph(visible,activeEdges,Math.min(2.4,Math.max(.6,W/H)));
}
function svgPoint(x,y){const p=graph.createSVGPoint();p.x=x;p.y=y;return p.matrixTransform(graph.getScreenCTM().inverse())}
$('zoomIn').onclick=()=>zoom(1.2);$('zoomOut').onclick=()=>zoom(1/1.2);$('fit').onclick=fit;
graph.addEventListener('wheel',e=>{e.preventDefault();const p=svgPoint(e.clientX,e.clientY);zoom(e.deltaY<0?1.12:1/1.12,p.x,p.y)},{passive:false});
function scope(){
  refreshIndex();
  const allEdges=api.active().filter(e=>byId.has(e.paper)&&byId.has(e.keyword));
  const allIds=new Set([...api.papers().map(n=>n.id),...allEdges.flatMap(e=>[e.paper,e.keyword])]);
  for(const id of centers)if(!allIds.has(id))centers.delete(id);
  for(const id of expanded)if(!allIds.has(id))expanded.delete(id);
  if(center&&!allIds.has(center))center=[...centers][0]||null;
  if(selection&&!allIds.has(selection))selection=null;
  if(selectedEdge&&!links.some(e=>e.id===selectedEdge&&allIds.has(e.paper)&&!byId.get(e.keyword)?.deleted))selectedEdge=null;
  const seeds=new Set([...centers,...expanded]);
  if(center)seeds.add(center);
  activeEdges=seeds.size?allEdges.filter(e=>seeds.has(e.paper)||seeds.has(e.keyword)):allEdges;
  const ids=seeds.size?new Set([...seeds,...activeEdges.flatMap(e=>[e.paper,e.keyword])]):allIds;
  visible=[...byId.values()].filter(n=>ids.has(n.id)&&allIds.has(n.id));
  layout();fit();renderGraph();renderList();renderDetail();
  $('graphTitle').textContent=centers.size>1?`${centers.size} 个中心 · 关联图谱`:center?`${byId.get(center).name} · 关联图谱`:'全部主题关系';
  renderStatus();
}
let focusTimer,tree=new Set();
function updateStats(){
  if($('stats'))$('stats').textContent=`${visible.filter(n=>n.type==='paper').length} 篇论文 · ${visible.filter(n=>n.type==='keyword').length} 个主题 · ${activeEdges.length} 条关系`;
}
function focusEdges(id,on){
  clearTimeout(focusTimer);
  focusTimer=setTimeout(()=>{
    graph.classList.toggle('focus-mode',on);
    const near=new Set([id]);
    for(const e of activeEdges){
      const lit=on&&(e.paper===id||e.keyword===id);
      if(lit){near.add(e.paper);near.add(e.keyword);}
      edgeElements.get(e.id)?.classList.toggle('is-lit',lit);
    }
    for(const [key,g] of nodeElements)g.classList.toggle('is-lit',on&&near.has(key));
  },on?60:100);
}

function focusEdgeSingle(id,on){
  clearTimeout(focusTimer);
  focusTimer=setTimeout(()=>{
    graph.classList.toggle('focus-mode',on);
    const near=new Set();
    if(on){const e=api.active().find(x=>x.id===id);if(e){near.add(e.paper);near.add(e.keyword);}}
    for(const e of activeEdges)edgeElements.get(e.id)?.classList.toggle('is-lit',on&&e.id===id);
    for(const [key,g] of nodeElements)g.classList.toggle('is-lit',on&&near.has(key));
  },on?60:100);
}
function renderMultiDetail(){
  const d=$('detail');d.replaceChildren();
  const keys=[...multiHover.keys()];
  addText(d,'div',`Shift 多选 · ${keys.length} 项（Shift 点击节点可加入/移除聚焦中心；划过节点或连线可一起查看）`,'hint');
  addText(d,'h3','同时查看');
  for(const key of keys){
    const id=key.slice(2),box=document.createElement('div');box.className='multi-item';
    if(key.startsWith('n:')){
      const n=byId.get(id);if(!n)continue;
      addText(box,'strong',n.name);
      addText(box,'p',`${n.type==='paper'?'论文':'主题'} · ${related(id).length} 条关联`,'muted');
      detailButton(box,'单独查看',()=>{clearMulti();focus(id)},'wide');
    }else{
      const e=links.find(x=>x.id===id)||api.active().find(x=>x.id===id);if(!e)continue;
      const a=byId.get(e.paper),b=byId.get(e.keyword);
      addText(box,'strong',`${a?.name||'?'} — ${b?.name||'?'}`);
      addText(box,'p',sources[e.source]||e.source,'muted');
      const ev=e.evidence?.[0];if(ev)addText(box,'p','证据：'+ev.text.slice(0,90),'muted');
      detailButton(box,'查看关系证据',()=>{clearMulti();chooseEdge(id)},'wide');
    }
    d.append(box);
  }
}
function applyMulti(){
  clearTimeout(focusTimer);
  const on=multiHover.size>0,near=new Set();
  for(const key of multiHover.keys()){
    const id=key.slice(2);
    if(key.startsWith('n:'))near.add(id);
    else{const e=api.active().find(x=>x.id===id);if(e){near.add(e.paper);near.add(e.keyword);}}
  }
  graph.classList.toggle('focus-mode',on);
  for(const [id,g] of edgeElements)g.classList.toggle('is-lit',multiHover.has('e:'+id));
  for(const [id,g] of nodeElements)g.classList.toggle('is-lit',near.has(id));
  renderMultiDetail();
}
function hoverMulti(kind,id,shift){
  if(!shift&&!shiftHeld){multiHover.clear();return;}
  multiHover.set(kind+':'+id,true);applyMulti();
}
function clearMulti(){
  if(!multiHover.size)return;
  multiHover.clear();
  graph.classList.remove('focus-mode');
  for(const g of edgeElements.values())g.classList.remove('is-lit');
  for(const g of nodeElements.values())g.classList.remove('is-lit');
  renderDetail();
}

function drawRoute(e,quick=false){
  const g=edgeElements.get(e.id);
  const r=route(byId.get(e.paper),byId.get(e.keyword),
    quick||visible.length*activeEdges.length>600000?[]:visible);
  g.querySelectorAll('path').forEach(p=>p.setAttribute('d',r.d));
  const plus=g.querySelector('text');
  if(plus){plus.setAttribute('x',r.x);plus.setAttribute('y',r.y+4);}
}
function renderGraph(){
  const edges=$('edges'),nodes=$('nodes');
  clearTimeout(focusTimer);graph.classList.remove('focus-mode');
  edges.replaceChildren();nodes.replaceChildren();
  edgeElements.clear();nodeElements.clear();
  tree=backbone(activeEdges,byId);
  for(const e of activeEdges){
    const a=byId.get(e.paper),b=byId.get(e.keyword);
    const label=`${a.name} — ${b.name} · ${sources[e.source]||e.source}`;
    const g=el('g',{class:'graph-edge'+(e.id===selectedEdge?' selected-edge':'')+
      (tree.has(e.id)?'':' edge-secondary'),'data-edge':e.id,role:'button','aria-label':label});
    g.append(el('title',{},label),el('path',{class:'edge-hit'}),
      el('path',{class:'edge-line',...(e.source==='manual'?{'stroke-dasharray':'6 5'}:{})}));
    if(e.source==='dual')g.append(el('text',{class:'dual-mark','text-anchor':'middle'},'+'));
    g.addEventListener('click',ev=>{if(ev.shiftKey||shiftHeld)hoverMulti('e',e.id,true);else chooseEdge(e.id);});g.addEventListener('pointerenter',ev=>{if(ev.shiftKey||shiftHeld)hoverMulti('e',e.id,true);else focusEdgeSingle(e.id,true);});g.addEventListener('pointerleave',()=>{if(!multiHover.size)focusEdgeSingle(e.id,false);});
    g.addEventListener('keydown',ev=>{
      if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();chooseEdge(e.id);}
    });
    edgeElements.set(e.id,g);
    drawRoute(e);edges.append(g);
  }
  for(const n of visible){
    const paper=n.type==='paper';
    const kind=paper?'doc':n.origin==='personal'?'custom':'term';
    const g=el('g',{transform:`translate(${n.x} ${n.y})`,
      class:'graph-node node-'+kind+((selection===n.id||centers.has(n.id))?' selected-node':''),
      'data-node':n.id,tabindex:0,role:'button','aria-label':n.name});
    g.append(el('title',{},n.name),
      el('rect',{x:-n.w/2,y:-n.h/2,width:n.w,height:n.h,rx:paper?8:n.h/2,class:'node-shape'}));
    if(paper){
      g.append(el('path',{d:'M-6 -8H2L7 -3V8H-6Z M2 -8V-3H7 M-3 1H4 M-3 4H3',
        transform:`translate(${16-n.w/2} 0) scale(.82)`,class:'doc-symbol'}));
    }
    const text=el('text',{x:paper?9:0,y:n.font*.34,class:'node-label'+(paper?' paper-label':'')},n.label);
    text.style.fontSize=n.font+'px';
    if(n.textWidth){text.setAttribute('textLength',n.textWidth);text.setAttribute('lengthAdjust','spacingAndGlyphs');}
    g.append(text);
    g.addEventListener('keydown',e=>{
      if(e.key==='Enter'||e.key===' '){e.preventDefault();if(e.shiftKey)choose(n.id,true);else focus(n.id);}
    });
    g.addEventListener('pointerenter',ev=>{if(ev.shiftKey||shiftHeld)hoverMulti('n',n.id,true);else focusEdges(n.id,true);});
    g.addEventListener('pointerleave',()=>{if(!multiHover.size)focusEdges(n.id,false);});
    g.addEventListener('focus',()=>focusEdges(n.id,true));
    g.addEventListener('blur',()=>focusEdges(n.id,false));
    nodes.append(g);nodeElements.set(n.id,g);
  }
  updateTransform();updateStats();
  const hud=$('lv-graph-hud');
  if(hud)hud.textContent=`${api.workspace?.name||'（未选择工作空间）'} · 节点 ${visible.length} · 连线 ${activeEdges.length} · 数据 ${data.length}`;
}
function renderList(){const q=$('search').value.trim().toLocaleLowerCase(),ns=(mode==='paper'?api.papers():api.terms().filter(n=>related(n.id).length)).filter(n=>n.name.toLocaleLowerCase().includes(q)).sort((a,b)=>Number(!!b.pinned)-Number(!!a.pinned));$('listCount').textContent=ns.length;$('listLabel').textContent=mode==='keyword'?'全部主题 · 置顶优先':wsMode()?'全部论文':real()?'本地有效论文':'示例论文';const box=$('items');box.replaceChildren();if(!ns.length){const d=document.createElement('div');d.className='empty';d.textContent='未找到匹配的'+(mode==='keyword'?'主题':'论文');box.append(d)}ns.forEach(n=>{const b=document.createElement('button');b.className='item'+((n.id===selection||centers.has(n.id))?' selected-item':'');b.dataset.id=n.id;const dot=document.createElement('i');dot.className='item-dot '+(n.type==='paper'?'paper':n.origin);const t=document.createElement('span');t.className='itemtext';const title=document.createElement('span');title.className='item-title';title.textContent=n.name;const sub=document.createElement('span');sub.className='item-sub';sub.textContent=n.type==='paper'?(wsMode()?'工作空间 PDF':real()?'本地 PDF':'演示论文'):(n.origin==='system'?'系统词表':'个人词表')+(n.pinned?' · 已置顶':'');t.append(title,sub);const c=document.createElement('span');c.className='item-count';c.textContent=related(n.id).length;b.append(dot,t,c);b.onclick=e=>{if(e.shiftKey)choose(n.id,true);else focus(n.id)};box.append(b)})}
function addText(parent,tag,txt,cls){const e=document.createElement(tag);if(cls)e.className=cls;e.textContent=txt;parent.append(e);return e}
function detailButton(parent,txt,fn,cls){const b=addText(parent,'button',txt,cls);b.onclick=fn;return b}
function renderDetail(){const d=$('detail');d.replaceChildren();if(selectedEdge){const e=api.active().find(x=>x.id===selectedEdge)||links.find(x=>x.id===selectedEdge);if(e){relationDetails(d,e);return;}}if(!selection){addText(d,'div','点击画布中的主题、论文或连线，查看关联及证据来源。','hint');d.append(document.createElement('hr'));addText(d,'h3','探索提示');addText(d,'p','左侧选择主题或论文；Shift 多选主题；单击节点聚焦。拖动节点或空白画布，滚轮缩放。');return}const n=byId.get(selection);if(!n)return;addText(d,'div',n.type==='paper'?(real()?'论文 · 本地 PDF':wsMode()?'论文 · PDF':'论文 · 示例'):'主题 · '+(n.origin==='system'?'系统词表':'个人词表'),'hint');addText(d,'h3',n.name);addText(d,'p',`${related(n.id).length} 条有效${real()||wsMode()?'':'示例'}关联`,'detail-meta');detailButton(d,'以此节点为中心',()=>focus(n.id),'wide');if(n.type==='keyword'){detailButton(d,n.pinned?'取消置顶':'置顶主题',()=>act(()=>api.pin(n.id)),'wide');if(n.origin==='personal')detailButton(d,'编辑个人词条',()=>wordForm(n),'wide');}else{if(real()){addText(d,'p',`${n.author||'未提取'} · ${n.year||'年份未确认'}`,'detail-meta');addText(d,'p','标题来源：'+n.title_source+' · 作者来源：'+n.author_source,'muted');addText(d,'p',`DOI：${n.doi||'未确认'} · ${n.page_count} 页 · ${n.file_count} 份本地副本`,'detail-meta');addText(d,'p','版本 SHA-256：'+n.version.slice(0,16)+'…','muted');addText(d,'h4','摘要 · 本地原文');addText(d,'p',n.abstract||'未可靠识别摘要，保留论文节点。');addText(d,'p',n.abstract_provenance?.method||n.abstract_provenance?.reason||'暂无摘要','muted');detailButton(d,'阅读真实 PDF / 原文定位',()=>openLocalReader(n.id),'wide');if(n.abstract)detailButton(d,'定位摘要原文',()=>openLocalReader(n.id,n.abstract_provenance.spans[0].page,true),'wide');}else{addText(d,'p',`${n.author} · ${n.year} · ${n.version}`,'detail-meta');addText(d,'h4',wsMode()?'摘要 · 原文首段':'摘要 · 虚构示例');addText(d,'p',api.scenario==='noabstract'&&n.id==='p8'?'暂无摘要；仍保留论文及有效手动关联。':(n.abstract||(wsMode()?'未提取到摘要区文本。':'')));detailButton(d,wsMode()?'阅读 PDF 提取文本':'阅读模拟 PDF / 标记原文',()=>openReader(n.id),'wide');}}d.append(document.createElement('hr'));addText(d,'h4',n.type==='paper'?'关联主题':'关联论文');const wrap=document.createElement('div');wrap.className='detail-links';related(n.id).forEach(e=>detailButton(wrap,other(e,n.id).name+' · '+sources[e.source],()=>chooseEdge(e.id)));d.append(wrap);const excluded=links.filter(e=>e.excluded&&e.source&&!byId.get(e.keyword)?.deleted&&(e.paper===n.id||e.keyword===n.id));if(excluded.length){addText(d,'h4','已排除关系（不显示于图谱）');excluded.forEach(e=>detailButton(d,other(e,n.id).name+' · 查看 / 恢复',()=>chooseEdge(e.id),'wide'));}}
function choose(id,multi=false){if(multi){if(!centers.size&&center&&center!==id)centers.add(center);const wasIn=centers.has(id);if(wasIn)centers.delete(id);else centers.add(id);center=[...centers][0]||null;expanded.clear();selection=center;selectedEdge=null;scope();if(centers.size>1){multiHover.clear();for(const cid of centers)multiHover.set('n:'+cid,true);applyMulti();}else clearMulti();toast(wasIn?'已移出聚焦中心':'已加入聚焦中心（Shift 再点可移除）');return;}selection=id;selectedEdge=null;graph.querySelectorAll('[data-node]').forEach(e=>e.classList.toggle('selected-node',e.dataset.node===id));graph.querySelectorAll('[data-edge]').forEach(e=>e.classList.remove('selected-edge'));document.querySelectorAll('.item').forEach(e=>e.classList.toggle('selected-item',e.dataset.id===id));renderDetail()}
function chooseEdge(id){selection=null;selectedEdge=id;graph.querySelectorAll('[data-edge]').forEach(e=>e.classList.toggle('selected-edge',e.dataset.edge===id));graph.querySelectorAll('[data-node]').forEach(e=>e.classList.remove('selected-node'));document.querySelectorAll('.item').forEach(e=>e.classList.remove('selected-item'));renderDetail()}
function focus(id){centers.clear();expanded.clear();center=id;selection=id;selectedEdge=null;scope()}
function all(){centers.clear();expanded.clear();center=null;selection=null;selectedEdge=null;scope()}
if($('allGraph'))$('allGraph').onclick=all;$('closeDetail').onclick=()=>{selection=null;selectedEdge=null;renderList();renderGraph();renderDetail()};
function setMode(m){mode=m;$('keywordTab').classList.toggle('selected',m==='keyword');$('paperTab').classList.toggle('selected',m==='paper');$('keywordTab').setAttribute('aria-pressed',m==='keyword');$('paperTab').setAttribute('aria-pressed',m==='paper');$('search').placeholder=m==='keyword'?'搜索图谱中的主题…':'搜索图谱中的论文…';$('search').value='';renderList()}
$('keywordTab').onclick=()=>setMode('keyword');$('paperTab').onclick=()=>setMode('paper');$('search').oninput=renderList;
// Pointer gestures. Update positions without replacing focused elements during drag.
function moveNode(id){
  const n=byId.get(id);
  nodeElements.get(id)?.setAttribute('transform',`translate(${n.x} ${n.y})`);
  for(const e of activeEdges) if(e.paper===id||e.keyword===id)drawRoute(e,true);
}
function finishDrag(d,cancel=false){
  if(!d?.node||!d.moved)return;
  const n=d.node;
  if(cancel||visible.some(v=>v!==n&&intersects(n,v,8))){
    n.x=d.x;n.y=d.y;moveNode(n.id);
    if(!cancel)toast('位置太近，已恢复原位');
  }
  for(const e of activeEdges)drawRoute(e);
}
graph.addEventListener('pointerdown',e=>{if(drag||e.button!==0)return;const node=e.target.closest('[data-node]');if(!node&&e.target.closest('[data-edge]'))return;const p=svgPoint(e.clientX,e.clientY),n=node?byId.get(node.dataset.node):null;drag={id:e.pointerId,node:n,start:p,clientX:e.clientX,clientY:e.clientY,x:n?n.x:tx,y:n?n.y:ty,moved:false};graph.setPointerCapture(e.pointerId)});
graph.addEventListener('pointermove',e=>{if(!drag||drag.id!==e.pointerId)return;const p=svgPoint(e.clientX,e.clientY),dx=p.x-drag.start.x,dy=p.y-drag.start.y;if(Math.hypot(e.clientX-drag.clientX,e.clientY-drag.clientY)>4)drag.moved=true;if(!drag.moved)return;if(drag.node){drag.node.x=drag.x+dx/scale;drag.node.y=drag.y+dy/scale;moveNode(drag.node.id)}else{tx=drag.x+dx;ty=drag.y+dy;updateTransform()}});
graph.addEventListener('pointerup',e=>{if(!drag||drag.id!==e.pointerId)return;const d=drag;drag=null;if(graph.hasPointerCapture(e.pointerId))graph.releasePointerCapture(e.pointerId);finishDrag(d);if(!d.moved&&d.node){if(e.shiftKey)choose(d.node.id,true);else focus(d.node.id)}});graph.addEventListener('pointercancel',()=>{finishDrag(drag,true);drag=null;});
const scenarios={normal:['正常演示','已成功扫描的模拟快照。'],unconfigured:['尚未选择工作空间','请先在左侧选择或创建工作空间，图谱才会加载该空间的文献。'],first:['首次扫描','尚未取得可信快照，不展示示例论文。'],processing:['处理中','保留上次成功快照；处理中不是删除。'],empty:['可信空目录','模拟完整扫描确认无 PDF；词表仍保留。'],noabstract:['摘要缺失','示例论文 p8 保留，仅移除其自动摘要证据的有效显示。'],partial:['部分读取失败','保留上次成功快照，待核验异常文件。'],offline:['目录不可访问','显示上次成功快照，绝不把访问失败当作删除。'],lag:['图谱同步滞后','展示上次投影的模拟状态；真实同步将在 S9 实现。'],index:['索引不可用','查重校验失败，阻止写入。'],denied:['权限拒绝','阻止写入；模拟拒绝之外，后端始终校验真实测试账号权限。']};
function renderStatus(){const notice=$('canvasNotice');const labelEl=document.querySelector('.canvas-label');if(labelEl)labelEl.textContent=wsMode()?'工作空间 PDF · 真实文献':real()?'本地 PDF · 真实文献':'示例关系 · 非真实论文';$('graph').setAttribute('aria-label',wsMode()?'工作空间论文与主题关系图':real()?'本地有效论文关系图':'论文与主题关系示例图');if(!notice)return;if(real()){const l=api.library,labels={ready:'已核验本地快照',pending:'等待首次可信扫描',partial:'部分读取失败，保留上次快照',offline:'目录不可访问，保留上次快照',unconfigured:'尚未配置目录'};notice.hidden=false;notice.textContent=(labels[l.status]||l.status)+' · '+(l.last_success?'上次成功：'+new Date(l.last_success).toLocaleString():'无已核验快照')+' · 主题匹配待 S7';return;}const [label,msg]=scenarios[api.scenario]||scenarios.normal;notice.hidden=api.scenario==='normal';notice.textContent=label+' · '+msg;}
function modal(title){$('modalTitle').textContent=title;const b=$('modalBody');b.replaceChildren();if(!$('modal').open)$('modal').showModal();return b;}
function closeModal(){$('modal').close();document.body.append($('toast'));};$('modalClose').onclick=closeModal;
function group(p){const x=document.createElement('div');x.className='form-actions';p.append(x);return x;}
function input(p,label,value='',area=false){const l=document.createElement('label');l.className='field';l.append(document.createTextNode(label));const x=document.createElement(area?'textarea':'input');x.value=value;x.setAttribute('aria-label',label);if(area)x.rows=3;l.append(x);p.append(l);return x;}
function checkbox(p,label,checked=false){const l=document.createElement('label');l.className='checkfield';const x=document.createElement('input');x.type='checkbox';x.checked=checked;l.append(x,document.createTextNode(label));p.append(l);return x;}
function message(p,t){return addText(p,'p',t,'hint')}
async function act(fn,after){try{const r=await fn();scope();if(after)after(r);return true}catch(e){if(e.status===409)scope();toast(e.message);return false}}
function openScenario(){const b=modal('演示场景');message(b,'切换当前账号的虚构状态，配置保存至 SQLite；不读取 PDF。');for(const [id,[title,desc]] of Object.entries(scenarios)){const r=document.createElement('div');r.className='scenario-row';const x=document.createElement('div');addText(x,'strong',title);addText(x,'p',desc,'muted');r.append(x);detailButton(r,api.scenario===id?'当前':'模拟',()=>act(()=>api.setScenario(id),()=>{all();openScenario()}));b.append(r)}detailButton(b,'重置全部演示数据',()=>{if(confirm('重置当前账号的所有演示业务数据？其他账号不受影响。')){act(()=>api.reset(),()=>{all();closeModal()});}},'wide');}

function openScanReport(){const b=modal('本地 PDF 扫描报告');const l=api.library;if(!l){message(b,'尚未配置真实文献。');return;}const r=l.report||{};message(b,'状态：'+l.status+' · 上次成功：'+(l.last_success||'无'));addText(b,'p','当前目录：'+l.configured_path);addText(b,'p','已核验目录：'+(l.verified_path||'无'));addText(b,'p',`本次发现 ${r.files??0} 个 PDF · 成功快照 ${r.papers??0} 篇 · 提取摘要 ${r.abstracts??0} 篇 · 新解析 ${r.parsed??0} · 缓存复用 ${r.cached??0}`);for(const e of r.errors||[])addText(b,'p',typeof e==='string'?e:e.file+'：'+e.reason,'hint');message(b,'任一文件读取异常时不提交新快照。目录失联不等于删除。原文件只读。');detailButton(b,'重新扫描',()=>runScan());}
async function runScan(){const b=modal('同步本地 PDF');message(b,'正在核验本地目录与文件，请勿关闭程序。');await act(()=>api.scanLocal(),r=>{all();openScanReport();toast(r.errors?.length?'扫描异常，保留快照':'本地扫描完成')});}
function openSource(){const b=modal('本地文献目录');message(b,'请输入文献发现模块已经下载好的 PDF 所在绝对目录。只读单层目录，不递归、不下载、不联网。启用真实模式后，本账号的演示论文不再显示；测试词表保留只读，正式主题维护待 S6–S8。');const p=input(b,'单一目录路径',real()?api.path:'');const btn=detailButton(group(b),'保存并扫描真实 PDF',async()=>{if(!p.value.trim()){toast('请输入目录路径');return;}if(!real()&&!confirm('切换到真实 PDF 模式？本账号的演示数据保留为历史但不再显示演示图谱。'))return;btn.disabled=true;message(b,'正在只读扫描，请勿关闭程序。');await act(()=>api.configureLocal(p.value.trim()),r=>{setMode('paper');all();openScanReport();toast(r.errors?.length?'扫描异常，保留上次快照':'本地扫描完成')});btn.disabled=false;});if(real())addText(b,'p','上次成功：'+(api.library.last_success||'尚无'),'muted');else{detailButton(b,'查看原 S3 演示场景',openScenario,'wide');}}
function openVocabulary(filter='all',query=''){
  const b=modal('图谱词表');const buttons=group(b);
  for(const [id,label] of [['all','全部'],['system','系统词'],['personal','个人词']])detailButton(buttons,label,()=>openVocabulary(id,q.value),filter===id?'selected':'');
  const q=input(b,'检索词表',query);const list=document.createElement('div');list.className='vocab-list';b.append(list);
  if(filter==='personal'){addText(list,'p','暂无个人词条。','muted');return;}
  const pager=group(b);let seq=0,offset=0;const limit=40;
  async function rows(newOffset=0){
    const id=++seq;offset=newOffset;list.replaceChildren();pager.replaceChildren();addText(list,'p','正在查询…','muted');
    let r;
    try{r=await api.request('vocabulary/search?'+new URLSearchParams({q:q.value,mode:'contains',offset:String(offset),limit:String(limit)}));}
    catch(e){if(id===seq){list.replaceChildren();addText(list,'p',e.message,'muted')}return;}
    if(id!==seq||!b.contains(list))return;
    list.replaceChildren();
    addText(list,'p',`共 ${r.total.toLocaleString()} 个概念 · 第 ${r.total?offset+1:0}–${Math.min(offset+r.items.length,r.total)} 条`,'muted');
    for(const n of r.items){
      const row=document.createElement('div');row.className='vocab-row';const x=document.createElement('div');
      addText(x,'strong',n.name);
      addText(x,'p',`${n.source} · ${n.external_id} · ${(n.domains||[]).join(' / ')}`,'muted');
      if(n.aliases?.length)addText(x,'p','来源表达（待核验）：'+n.aliases.slice(0,8).map(a=>a.text).join('、'),'muted');
      if(n.definition)addText(x,'p',n.definition);
      row.append(x);list.append(row);
      detailButton(row,'来源详情',()=>{const d=modal('科研概念 · 只读');addText(d,'h3',n.name);for(const text of [`概念 ID：${n.id}`,`外部 ID：${n.external_id}`,`来源版本：${n.source_version}`,`来源地址：${n.source_url}`,`定义：${n.definition||'未提供'}`,`来源表达：${n.aliases.map(a=>a.text+' ['+a.status+']').join('、')||'无'}`,`映射（候选）：${n.mappings.map(m=>m.relation+' → '+m.target).join('、')||'无'}`])addText(d,'p',text);detailButton(d,'返回图谱词表',()=>openVocabulary(filter,q.value));});
    }
    if(!r.items.length)addText(list,'p','没有匹配概念。');
    if(offset>0)detailButton(pager,'上一页',()=>rows(Math.max(0,offset-limit)));
    if(offset+r.items.length<r.total)detailButton(pager,'下一页',()=>rows(offset+limit));
  }
  let debounce;q.oninput=()=>{clearTimeout(debounce);debounce=setTimeout(()=>rows(0),250)};
  rows();
}
// Real catalog: bounded server-side query; no full vocabulary transfer to graph state.
async function openResearchVocabulary(){
 const b=modal('科研系统词表 · S5 开发资源');message(b,'公共只读 · 当前未完成 S6 等价性校验，所有候选不参与自动建边。');
 let info;try{info=await api.request('vocabulary/info')}catch(e){message(b,e.message);return;}
 addText(b,'h3',`${info.concept_count.toLocaleString()} 个来源概念 · ${info.status==='verified_web_sample'?'真实网页核验样本（规模未达标）':'开发词表（待 S6 校验）'}`);
 addText(b,'p',`版本 ${info.version} · ${info.expression_count} 个表达 · 目标 ${info.target.toLocaleString()} · ${info.scale_reached?'规模达到目标下限':'未达 5 万目标下限'}`,'muted');
 const q=input(b,'检索科研词表（名称、别名或外部 ID）','');const controls=group(b);
 function select(label,values){const l=document.createElement('label');l.className='field';l.append(document.createTextNode(label));const v=document.createElement('select');v.setAttribute('aria-label',label);for(const [id,n] of values){const o=document.createElement('option');o.value=id;o.textContent=n;v.append(o)}l.append(v);controls.append(l);return v;}
 const source=select('来源',[['','全部'],...info.sources.map(x=>[x.source,x.name])]);const mode=select('检索方式',[['prefix','前缀（发现）'],['contains','包含（发现）'],['exact','精确表达（区分大小写）'],['external','外部 ID']]);
 const results=document.createElement('div');results.className='vocab-list';b.append(results);const pager=group(b);let seq=0,offset=0;const limit=40;
 async function rows(newOffset=0){const id=++seq;offset=newOffset;results.replaceChildren();pager.replaceChildren();addText(results,'p','正在查询…','muted');let r;try{r=await api.request('vocabulary/search?'+new URLSearchParams({q:q.value,source:source.value,mode:mode.value,offset:String(offset),limit:String(limit)}))}catch(e){if(id===seq){results.replaceChildren();message(results,e.message)}return;}if(id!==seq||!b.contains(results))return;results.replaceChildren();addText(results,'p',`${r.total.toLocaleString()} 个候选 · 第 ${r.total?offset+1:0}–${Math.min(offset+r.items.length,r.total)} 条`,'muted');for(const n of r.items){const row=document.createElement('div');row.className='vocab-row';const x=document.createElement('div');addText(x,'strong',n.name);addText(x,'p',`${n.source} · ${n.external_id} · ${n.domains.join(' / ')}`,'muted');if(n.aliases.length)addText(x,'p','来源表达（待核验）：'+n.aliases.slice(0,8).map(a=>a.text).join('、'),'muted');if(n.definition)addText(x,'p',n.definition);row.append(x);detailButton(row,'来源详情',()=>{const d=modal('科研概念 · 只读');addText(d,'h3',n.name);for(const text of [`概念 ID：${n.id}`,`外部 ID：${n.external_id}`,`来源版本：${n.source_version}`,`来源地址：${n.source_url}`,`定义：${n.definition||'未提供'}`,`来源表达：${n.aliases.map(a=>a.text+' ['+a.status+']').join('、')||'无'}`,`映射（候选）：${n.mappings.map(m=>m.relation+' → '+m.target).join('、')||'无'}`])addText(d,'p',text);detailButton(d,'返回科研词表',openResearchVocabulary)});results.append(row);}if(!r.items.length)addText(results,'p','没有匹配概念。');if(offset>0)detailButton(pager,'上一页',()=>rows(Math.max(0,offset-limit)));if(offset+r.items.length<r.total)detailButton(pager,'下一页',()=>rows(offset+limit));}
 let debounce; q.oninput=()=>{clearTimeout(debounce);debounce=setTimeout(()=>rows(),180)};source.onchange=mode.onchange=()=>rows();detailButton(controls,'查询',()=>rows());const notes=document.createElement('details');const summary=document.createElement('summary');summary.textContent='来源、版本及许可';notes.append(summary);for(const x of info.sources)addText(notes,'p',`${x.name} · ${x.license} · ${x.attribution} · ${x.license_url}`);b.append(notes);rows();
}
if($('vocabBtn'))$('vocabBtn').onclick=()=>{if(real())openResearchVocabulary();else openVocabulary();};
function wordForm(n){const b=modal(n?'编辑个人词条':'新增个人词条');message(b,n?'仅支持保守的名称格式修正、定义和匹配开关修改；身份迁移待 S8。':'创建词条不等于建立关系；先查重，未决不提交。');const name=input(b,'规范名称',n?.name||'');const definition=input(b,'定义（选填）',n?.definition||'',true);const enabled=checkbox(b,'显式启用个人摘要匹配',!!n?.enabled);const out=document.createElement('div');b.append(out);const controls=group(b);detailButton(controls,'返回词表',()=>openVocabulary());if(n){detailButton(controls,'保存修改',()=>act(()=>api.edit(n.id,{name:name.value,definition:definition.value,enabled:enabled.checked}),()=>{openVocabulary('personal');toast('已保存至 SQLite')}));return;}detailButton(controls,'查重并预览',async()=>{out.replaceChildren();let r;try{r=await api.check(name.value)}catch(e){toast(e.message);return;}showCandidates(out,r);if(r.status==='new')detailButton(out,'确认创建个人词条',()=>act(()=>api.create(name.value,definition.value,enabled.checked),()=>{openVocabulary('personal');toast('已创建个人词条')}));});name.oninput=()=>out.replaceChildren();}
function showCandidates(p,r){message(p,r.message);for(const n of r.candidates){const d=document.createElement('div');d.className='candidate';addText(d,'strong',n.name);addText(d,'p',`${n.origin==='system'?'系统词':'个人词'} · ${n.definition||'无可用定义（模拟）'}`,'muted');p.append(d)}}
async function openLocalReader(pid,page=1,anchor=false){const p=byId.get(pid);if(!p?.valid){toast('当前论文无有效版本');return;}const b=modal('本地 PDF 阅读 · 只读');addText(b,'h3',p.name);message(b,'原始 PDF 从本地读取；下方页图与提取文本对应已核验文件版本。S4 支持阅读、定位和临时选区，不保存真实主题关系。');const nav=group(b);const base='/api/library/papers/'+encodeURIComponent(pid), query='?version='+encodeURIComponent(p.version);const link=document.createElement('a');link.textContent='在浏览器打开原始 PDF';link.href=base+'/pdf'+query;link.target='_blank';link.rel='noopener';nav.append(link);const num=document.createElement('input');num.type='number';num.min=1;num.max=p.page_count;num.value=page;num.setAttribute('aria-label','页码');num.style.width='70px';nav.append(num);detailButton(nav,'跳转',()=>openLocalReader(pid,Math.max(1,Math.min(p.page_count,Number(num.value)||1))));const prev=detailButton(nav,'上一页',()=>openLocalReader(pid,page-1));prev.disabled=page<=1;const next=detailButton(nav,'下一页',()=>openLocalReader(pid,page+1));next.disabled=page>=p.page_count;addText(b,'p',`第 ${page} / ${p.page_count} 页 · ${p.version.slice(0,16)}…`,'muted');if(p.abstract){for(const span of p.abstract_provenance.spans)detailButton(nav,'摘要第 '+span.page+' 页',()=>openLocalReader(pid,span.page,true));}const img=document.createElement('img');img.className='pdf-page-image';img.alt='本地 PDF 第 '+page+' 页';img.src=base+'/image/'+page+query;img.onerror=()=>{img.remove();message(b,'原文件无法核验或页面渲染失败，请重新同步。');};b.append(img);addText(b,'h4','本页提取文本（只读，可选择）');const textBox=document.createElement('div');textBox.className='reader-page';textBox.id='readerText';b.append(textBox);const selected=addText(b,'p','选区位置仅本次阅读有效；真实主题标记将在 S8 实现。','muted');try{const r=await api.request('library/papers/'+encodeURIComponent(pid)+'/page/'+page+query);if(!b.contains(textBox))return;const text=r.text;const span=anchor&&p.abstract_provenance?.spans.find(x=>x.page===page);const arr=Array.from(text);if(span&&arr.slice(span.start,span.end).join('')===span.raw){textBox.append(document.createTextNode(arr.slice(0,span.start).join('')));addText(textBox,'mark',span.raw);textBox.append(document.createTextNode(arr.slice(span.end).join('')));}else{textBox.textContent=text||'本页无文本层，可查看原始页图。';if(anchor)message(b,'摘要原文定位无法核验，请重新同步。');}textBox.onmouseup=()=>{const sel=window.getSelection();if(!sel?.rangeCount||sel.isCollapsed)return;const rg=sel.getRangeAt(0);if(!textBox.contains(rg.startContainer)||!textBox.contains(rg.endContainer))return;const pr=document.createRange();pr.selectNodeContents(textBox);pr.setEnd(rg.startContainer,rg.startOffset);selected.textContent='已选中 '+sel.toString().length+' 字符 · 页码 '+page+' · UTF-16 位置 '+pr.toString().length+' · 未写入关系';};}catch(e){textBox.textContent=e.message;}}
function openReader(paper,page=1,anchor=null,abstract=false){const p=byId.get(paper);if(!p||!api.papers().some(x=>x.id===paper)){toast('当前无有效模拟论文');return;}const b=modal(wsMode()?'论文原文阅读 · PDF 提取文本':'论文原文阅读 · 模拟 PDF');addText(b,'h3',p.name);const nav=group(b);detailButton(nav,'摘要',()=>openReader(paper,1,null,true));for(let i=1;i<=p.pages.length;i++)detailButton(nav,`第 ${i} 页`,()=>openReader(paper,i));const text=abstract?(api.scenario==='noabstract'&&p.id==='p8'?'':p.abstract):p.pages[page-1];addText(b,'p',abstract?(wsMode()?'摘要 · 原文摘要区':'摘要 · abstract-mock-v1'):`第 ${page} 页 · ${p.version}`,'muted');const content=document.createElement('div');content.className='reader-page';content.id='readerText';if(anchor&&anchor.version===(abstract?(p.abstract_version||'abstract-mock-v1'):p.version)&&text.slice(anchor.offset,anchor.offset+anchor.text.length)===anchor.text){content.append(document.createTextNode(text.slice(0,anchor.offset)));addText(content,'mark',anchor.text);content.append(document.createTextNode(text.slice(anchor.offset+anchor.text.length)));}else{content.textContent=text||'没有可用摘要。';if(anchor)message(b,'证据位置或版本不匹配，请重新确认。')}b.append(content);let selected=null;const state=addText(b,'p','请用鼠标选中一段原文。','muted');const a=group(b);const highlight=detailButton(a,'普通高亮（不建边）',()=>{if(!selected)return;content.replaceChildren(document.createTextNode(text.slice(0,selected.offset)));addText(content,'mark',selected.text);content.append(document.createTextNode(text.slice(selected.offset+selected.text.length)));state.textContent='普通高亮：'+selected.text+'（没有创建主题）';});const mark=detailButton(a,'加入主题图谱',()=>{if(selected)annotationForm(p,selected)});highlight.disabled=mark.disabled=true;function capture(){const sel=window.getSelection();if(!sel?.rangeCount||sel.isCollapsed)return;const r=sel.getRangeAt(0);if(!content.contains(r.startContainer)||!content.contains(r.endContainer))return;const prefix=document.createRange();prefix.selectNodeContents(content);prefix.setEnd(r.startContainer,r.startOffset);const offset=prefix.toString().length;const str=r.toString().trim();if(!str)return;const corrected=text.indexOf(str,offset);if(corrected<0)return;selected={text:str,offset:corrected,page,version:abstract?'abstract-mock-v1':p.version,context:text,abstract};state.textContent='已选中：'+str;highlight.disabled=false;mark.disabled=false;}content.addEventListener('mouseup',capture);content.addEventListener('keyup',capture);content.tabIndex=0;}
function annotationForm(p,s){const b=modal('加入主题图谱 · 模拟校验');message(b,`选区：${s.text} · ${s.abstract?'摘要':`第 ${s.page} 页`} · ${s.version}`);addText(b,'p','自动获取上下文：'+s.context,'muted');const name=input(b,'规范名称',s.text);const def=input(b,'定义（选填）','',true);const enabled=checkbox(b,'若为个人词，显式启用摘要匹配');const restore=checkbox(b,'如果此关系已排除，确认恢复');const controls=group(b);detailButton(controls,'返回阅读',()=>openReader(p.id,s.page,s,s.abstract));const out=document.createElement('div');b.append(out);function submit(target){act(()=>api.annotate(p.id,s,target,name.value,def.value,enabled.checked,restore.checked),e=>{closeModal();chooseEdge(e.id);toast('已保存虚构原文证据至 SQLite')})}detailButton(controls,'检查候选',async()=>{out.replaceChildren();let r;try{r=await api.check(name.value,undefined,s,p.id)}catch(e){toast(e.message);return;}showCandidates(out,r);if(r.status==='equivalent')detailButton(out,'确认复用 '+r.candidates[0].name,()=>submit(r.candidates[0].id));if(r.status==='new')detailButton(out,'确认创建并关联当前论文',()=>submit(null));if(r.status==='confirm'){detailButton(out,'确认语境为神经网络架构',()=>submit(r.allowed));detailButton(out,'仍不确定，暂不提交',()=>{closeModal();toast('未创建主题')});}});name.oninput=()=>out.replaceChildren();}
function relationDetails(d,e){const p=byId.get(e.paper),k=byId.get(e.keyword);addText(d,'div',wsMode()?'关系详情 · 原文证据':'关系详情 · 演示证据','hint');addText(d,'h3',k.name);addText(d,'p',p.name);addText(d,'p',(e.excluded?'已排除 · ':'')+(sources[e.source]||'无有效证据'),'detail-meta');for(const v of e.evidence){const box=document.createElement('div');box.className='evidence';addText(box,'strong',v.kind==='auto'?'摘要命中':'手动标记');addText(box,'p',v.text);addText(box,'p',`${v.version} · ${v.kind==='auto'||v.abstract?'摘要':'第 '+v.page+' 页'} · 字符位置 ${v.offset}`,'muted');detailButton(box,'定位原文',()=>openReader(p.id,v.page||1,v,v.kind==='auto'||v.abstract));d.append(box)}detailButton(d,e.excluded?'恢复此关系':'排除此关系',()=>{if(confirm(e.excluded?'确认恢复此主题关系？':'仅隐藏此论文—主题关系，保留证据，是否继续？'))act(()=>api.exclude(e.id,!e.excluded),()=>chooseEdge(e.id))},'wide');detailButton(d,'查看论文',()=>choose(p.id),'wide');}

if(real())setMode('paper');scope();
// Poll persisted scan status; never overwrite a live dialog or in-flight write.
setInterval(async()=>{if(!real()||api.busy||$('modal').open||drag)return;const rev=api.revision,st=api.library?.status;try{await api.refresh();if(rev!==api.revision||st!==api.library?.status)scope();else renderStatus();}catch(e){console.warn('Local status refresh failed',e.message)}},6000);
}
