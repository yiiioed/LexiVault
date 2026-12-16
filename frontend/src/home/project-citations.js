export function showProjectSources(body, content, sources, open) {
  if (!sources?.length) return;
  const link = (label, index, page) => {
    const button = document.createElement('button');
    button.type='button';
    button.className='project-reference';
    button.textContent=label;
    button.title=sources[index].path;
    button.onclick=()=>open(index,page);
    return button;
  };
  const walker=document.createTreeWalker(content,NodeFilter.SHOW_TEXT);
  const texts=[];
  while(walker.nextNode()) if (!walker.currentNode.parentElement.closest('pre,code,a')) texts.push(walker.currentNode);
  for(const text of texts) {
    const parts=document.createDocumentFragment();
    let start=0;
    for(const match of text.data.matchAll(/\[(\d+)(?::p(\d+))?\]/gi)) {
      parts.append(text.data.slice(start,match.index));
      const index=Number(match[1])-1, source=sources[index], page=Number(match[2] || source?.page);
      if(source && (!match[2] || (page>0 && (source.original ? !source.pages || page<=source.pages : page===source.page)))) {
        parts.append(link(match[0],index,page));
      } else parts.append(document.createTextNode('〔引用待核对〕'));
      start=match.index+match[0].length;
    }
    if(start){parts.append(text.data.slice(start));text.replaceWith(parts);}
  }
  const details=document.createElement('details');details.className='project-source-list';
  const summary=document.createElement('summary');summary.textContent='本轮参考资料（'+sources.length+'）';details.append(summary);
  for(const [i,s] of sources.entries()){
    const suffix=s.page?' · 第 '+s.page+' 页':s.original?' · PDF 原件':'';
    const item=link('['+(i+1)+'] '+s.path+suffix,i,s.page);
    if(s.excerpt)item.title=s.excerpt;
    details.append(item);
  }
  body.append(details);
}
