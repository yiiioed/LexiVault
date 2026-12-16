export function projectDisplayName(name) {
  return Array.from(name.trim()).slice(0, 100).join('');
}

export function removeConversations(data, ids) {
  for (const item of data.conversations) {
    if (ids.has(item.id)) {
      for (const message of item.messages) delete data.projectSources[message.id];
    }
  }
  for (const id of ids) delete data.chatProjects[id];
  data.conversations = data.conversations.filter(item => !ids.has(item.id));
  if (ids.has(data.activeId)) data.activeId = data.conversations[0]?.id || null;
}

export function projectSidebar({state, space, client, blocked, save, render, conversationRow, newChat, newProjectId, icon, itemLabel, toast}) {
  const $ = id => document.getElementById(id);
  const dialog = $('project-dialog'), form = $('project-form');
  const expanded = new Set(), folders = new Set();
  let editing, selected, entries = [], generation = 0, autoName = '';
  function button(label, action, title = label) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = label;
    b.title = title;
    b.setAttribute('aria-label',title);
    b.onclick = action;
    return b;
  }
  function displayName(entry) { return entry.path.split('/').pop() || space.name; }
  function pick(entry) {
    selected = entry;
    if (!form.elements.name.value.trim() || form.elements.name.value === autoName) {
      autoName = projectDisplayName(displayName(entry));
      form.elements.name.value = autoName;
    }
    $('project-selected').textContent = '已选 · ' + (entry.path || space.name);
    paintTree();
  }
  function paintTree() {
    const tree = $('project-tree'), query = form.elements.search.value.trim().toLowerCase();
    tree.replaceChildren();
    for (const entry of entries) {
      const parts = entry.path.split('/');
      if (query && !entry.path.toLowerCase().includes(query)) continue;
      if (!query && parts.slice(0,-1).some((_,i)=>!folders.has(parts.slice(0,i+1).join('/')))) continue;
      const row = document.createElement('div');
      row.className = 'project-file-row';
      if (!query) row.style.paddingInlineStart = Math.min(parts.length-1,9)*12 + 'px';
      if (entry.kind === 'folder' && entry.path && !query) {
        const toggle = button(folders.has(entry.path) ? '▾' : '▸', ()=>{
          if (folders.has(entry.path)) folders.delete(entry.path); else folders.add(entry.path);
          paintTree();
        }, '展开或收起 ' + entry.path);
        toggle.setAttribute('aria-expanded',String(folders.has(entry.path)));
        row.append(toggle);
      }
      const item = button(query ? entry.path : displayName(entry),()=>pick(entry), entry.path || space.name);
      item.setAttribute('aria-pressed',String(selected?.path === entry.path));
      row.append(item);
      tree.append(row);
    }
    if (!tree.childElementCount) tree.textContent = '没有匹配的文件或文件夹';
  }
  async function open(project) {
    if (!space) return toast('请先打开工作空间。');
    if (blocked()) return;
    const gen = ++generation;
    editing = project;
    selected = project ? {path:project.path,kind:project.kind} : null;
    autoName = project?.name || '';
    form.elements.name.value = autoName;
    form.elements.search.value = '';
    $('project-heading').textContent = project ? '项目设置' : '创建项目';
    $('project-selected').textContent = project ? '已选 · '+(project.path || space.name) : '';
    $('project-error').textContent = '';
    $('project-remove').hidden = !project;
    $('project-tree').textContent = '正在读取工作空间…';
    entries = [];
    folders.clear();
    dialog.showModal();
    try {
      const tree = await client.request('/api/workspaces/'+space.id+'/files');
      if (!dialog.open || gen !== generation) return;
      entries = [{path:'',kind:'folder'},...tree.entries.filter(e=>['folder','pdf','markdown'].includes(e.kind))
        .sort((a,b)=>a.path.localeCompare(b.path,'zh-CN'))];
      if (project) {
        const parts = project.path.split('/');
        parts.slice(0,-1).forEach((_,i)=>folders.add(parts.slice(0,i+1).join('/')));
        if (!entries.some(e=>e.path===project.path && e.kind===project.kind)) $('project-error').textContent='原资料已移动或删除，请重新选择。';
      }
      paintTree();
    } catch (e) { if (gen===generation && dialog.open) $('project-tree').textContent=e.message; }
  }
  form.elements.search.oninput = paintTree;
  form.onsubmit = e=>{
    e.preventDefault();
    if (!selected || !entries.some(v=>v.path===selected.path && v.kind===selected.kind)) {
      $('project-error').textContent='请从目录中选择当前存在的文件或文件夹。'; return;
    }
    const name = form.elements.name.value.trim();
    if (!name) return;
    if (name !== projectDisplayName(name)) {
      $('project-error').textContent='项目名称最多可填写 100 个字符。'; return;
    }
    const data = state();
    if (!editing && data.projects.length>=100) { $('project-error').textContent='最多可创建 100 个项目。'; return; }
    const project = editing || {id:newProjectId()};
    Object.assign(project,{name,path:selected.path,kind:selected.kind});
    if (!editing) data.projects.push(project);
    expanded.add(project.id);
    dialog.close();
    if (!editing) newChat(true,project.id);
    else { save(); render(); }
  };
  function removeProject(project) {
    if (blocked()) return;
    const data = state();
    const ids = new Set(Object.keys(data.chatProjects).filter(id => data.chatProjects[id] === project.id));
    const count = data.conversations.filter(item => ids.has(item.id)).length;
    if (!confirm('删除项目“'+project.name+'”？该项目下的 '+count+' 个对话也将删除，本地资料文件会保留。')) return;
    data.projects = data.projects.filter(p=>p.id!==project.id);
    removeConversations(data, ids);
    expanded.delete(project.id);
    if (dialog.open) dialog.close();
    save(); render();
  }
  $('project-remove').onclick = ()=>{ if (editing) removeProject(editing); };
  $('add-project').onclick = ()=>open(null);
  function paint() {
    const list = $('project-list'), data = state();
    list.replaceChildren();
    for (const project of data.projects) {
      const row = document.createElement('div');
      row.className='project-item';
      const title = button('',()=>{
        if (expanded.has(project.id)) expanded.delete(project.id); else expanded.add(project.id);
        paint();
      },project.name);
      title.className='project-name';
      title.append(icon('folder'), itemLabel(project.name));
      title.setAttribute('aria-expanded',String(expanded.has(project.id)));
      const options = document.createElement('div');
      options.popover = 'auto';
      options.className = 'project-options';
      const more = button('⋯',null,project.name+'的更多选项');
      more.className = 'project-more';
      more.popoverTargetElement = options;
      options.addEventListener('beforetoggle',event=>{
        if(event.newState!=='open') return;
        const anchor=more.getBoundingClientRect();
        options.style.left=Math.max(4,anchor.right-132)+'px';
        const below=innerHeight-anchor.bottom>=100;
        options.style.top=below ? anchor.bottom+'px' : 'auto';
        options.style.bottom=below ? 'auto' : innerHeight-anchor.top+'px';
      });
      options.append(button('项目设置',()=>{options.hidePopover();open(project);}),
        button('删除项目',()=>{options.hidePopover();removeProject(project);}));
      row.append(title,button('＋',()=>newChat(true,project.id),'在'+project.name+'中新建对话'),more,options);
      list.append(row);
      if (!expanded.has(project.id)) continue;
      const chats=document.createElement('div'); chats.className='project-threads';
      for (const c of data.conversations.filter(c=>data.chatProjects[c.id]===project.id)) {
        chats.append(conversationRow(c));
      }
      list.append(chats);
    }
  }
  if (state().chatProjects[state().activeId]) expanded.add(state().chatProjects[state().activeId]);
  return {paint};
}
