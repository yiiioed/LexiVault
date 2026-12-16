// Keep the provider-native record for acquisition and combine access evidence.
const norm=x=>(x||'').normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ');
const doiOf=p=>norm(p.doi).replace(/^https?:\/\/(?:dx\.)?doi\.org\//,'').replace(/^doi:\s*/,'');
const titleKey=p=>p.title && p.year && p.authors?.[0] ? [norm(p.title),p.year,norm(p.authors[0])].join('|') : '';
export function samePaper(a,b) {
  if(a.provider===b.provider && a.id===b.id)return true;
  const d=doiOf(a),other=doiOf(b);
  return d&&other ? d===other : !!titleKey(a)&&titleKey(a)===titleKey(b);
}
export function mergeResults(batches,{from,to,oa,pdf,sort}) {
  const records=[], ids=new Map(), titles=new Map();
  for(let i=0;i<Math.max(0,...batches.map(b=>b.length));i++) for(const batch of batches){
    const p=batch[i];
    if(!p || (p.year==null ? from>1900 || to<2100 : p.year<from || p.year>to))continue;
    const doi=doiOf(p);
    const native=p.provider+':'+p.id, key=titleKey(p);
    const candidates=titles.get(key)||[];
    let r=ids.get(native)||(doi&&ids.get('doi:'+doi));
    if(!r && candidates.length===1 && (!doi || !candidates[0].doi || candidates[0].doi===doi))r=candidates[0];
    if(!r){r={paper:p,doi,sources:[],open:false,pdf:false};records.push(r);}
    if(key&&!candidates.includes(r)){candidates.push(r);titles.set(key,candidates);}
    ids.set(native,r);if(doi){ids.set('doi:'+doi,r);r.doi||=doi;}
    if(!r.sources.includes(p.provider))r.sources.push(p.provider);
    if(p.pdf_available&&!r.pdf)r.paper=p;
    r.open||=p.provider==='arxiv'||p.is_oa===true;r.pdf||=p.pdf_available===true;
  }
  const list=records.filter(r=>(!oa||r.open)&&(!pdf||r.pdf)).map(r=>({...r.paper,sources:r.sources,is_oa:r.open}));
  if(sort==='title') list.sort((a,b)=>a.title.localeCompare(b.title,'zh-CN'));
  if(sort==='oldest'||sort==='newest')list.sort((a,b)=>sort==='oldest'?a.year-b.year:b.year-a.year);
  return list;
}
