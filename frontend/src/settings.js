const presets = new Map([
  ['DeepSeek', 'https://api.deepseek.com'],
  ['Kimi', 'https://api.moonshot.cn/v1'],
  ['通义千问', 'https://dashscope.aliyuncs.com/compatible-mode/v1'],
  ['智谱 AI', 'https://open.bigmodel.cn/api/paas/v4'],
  ['硅基流动', 'https://api.siliconflow.cn/v1'],
  ['自定义（OpenAI 兼容）', '']
]);

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function action(label, handler, className) {
  const button = node('button', label, className);
  button.type = 'button';
  button.addEventListener('click', handler);
  return button;
}

export function initSettings(sidebar) {
  const dialog = node('dialog', '', 'lv-settings-dialog');
  dialog.setAttribute('aria-label', '设置');
  dialog.innerHTML = `
    <header><h2>设置</h2><button type="button" aria-label="关闭设置">×</button></header>
    <nav aria-label="设置分类"></nav><section></section>`;
  document.body.append(dialog);
  const nav = dialog.querySelector('nav');
  const panel = dialog.querySelector('section');
  const tabs = {account:'账号', general:'通用设置', models:'模型', data:'数据管理'};
  const client = window.LexiVaultSpace;
  let catalog = {providers:[], selected:null};
  let sequence = 0;
  let active = '';
  const busy = () => document.querySelector('#composer-form[aria-busy="true"]');
  async function update(path = '', method = 'GET', body) {
    await client?.ready;
    if (!client?.available || !client.userId) throw new Error('请先登录账号，再管理个人模型。');
    const serial = ++sequence;
    const result = await client.request('/api/models' + path, {method, body:JSON.stringify(body)});
    if (serial === sequence) {
      catalog = result;
      window.dispatchEvent(new Event('lexivault:models-changed'));
    }
    if (method !== 'GET') {
      try { localStorage.setItem('lexivault.models.changed', String(Date.now())); } catch {}
    }
  }
  function open(tab = 'models') {
    sidebar.closeMobile();
    if (!dialog.open) dialog.showModal();
    show(tab);
  }
  window.LexiVaultModels = {
    open, load: () => update(), get catalog() { return catalog; },
    select: id => update('/selection', 'PUT', {id})
  };
  window.addEventListener('storage', event => {
    if (event.key === 'lexivault.models.changed' && client?.available) {
      if (dialog.open && active === 'models') show('models');
      else if (document.getElementById('model-button')) update().catch(() => {});
    }
  });
  window.addEventListener('lexivault:account-ended', () => {
    ++sequence;
    catalog = {providers:[], selected:null};
    if (dialog.open) dialog.close();
    window.dispatchEvent(new Event('lexivault:models-changed'));
  });
  document.getElementById('settings-button')?.addEventListener('click', () => open('account'));
  dialog.querySelector('header button').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { panel.replaceChildren(); active = ''; });
  for (const [id, title] of Object.entries(tabs)) {
    const tab = action(title, () => show(id));
    tab.dataset.tab = id;
    nav.append(tab);
  }
  async function show(tab) {
    active = tab;
    for (const item of nav.children) item.setAttribute('aria-current', String(item.dataset.tab === tab));
    panel.replaceChildren(node('h3', tabs[tab]));
    panel.scrollTop = 0;
    if (tab === 'account') {
      const user = document.getElementById('account-button');
      panel.append(node('p', user?.title || '请先登录'), node('p', '模型配置跟随账号，切换工作空间后仍可使用。'));
      const logout = document.querySelector('#account-menu button');
      if (logout) panel.append(action('退出账号', () => { dialog.close(); logout.click(); }));
    } else if (tab === 'general') {
      panel.append(node('p', '外观'));
      for (const [id, label] of [['light','日间'],['dark','夜间']]) {
        const toggle = action(label, () => { document.getElementById('theme-' + id).click(); show(tab); });
        toggle.setAttribute('aria-pressed', String(document.documentElement.dataset.theme === id));
        panel.append(toggle);
      }
      const about = document.getElementById('suite-about');
      if (about) panel.append(node('p', '关于'), action('查看页面说明', () => { dialog.close(); about.showModal(); }));
    } else if (tab === 'data') {
      panel.append(node('p', '在科研智能体中导入或导出当前工作空间的对话、笔记和文献条目。备份不包含 PDF 原件或 API Key。'),
        action('备份与恢复', () => {
          dialog.close();
          if (document.getElementById('backup-input')) window.dispatchEvent(new Event('lexivault:open-data'));
          else location.assign('home.html?settings=data');
        }));
    } else {
      panel.append(node('p', '用自己的 API Key 连接模型。勾选要启用的模型后，在科研智能体中选择使用。'));
      const list = node('div', '正在读取模型…', 'lv-provider-list');
      panel.append(list);
      try {
        await update();
        if (!list.isConnected) return;
        list.replaceChildren();
        for (const provider of catalog.providers) {
          const row = node('div', '', 'lv-provider');
          const info = node('div');
          const count = provider.models.filter(m => m.enabled).length;
          const status = node('small', !provider.enabled ? '已停用' : count ? '已启用 ' + count + ' 个模型' : '尚未启用模型');
          if (provider.enabled && count) status.className = 'lv-enabled';
          info.append(node('strong', provider.name), status);
          row.append(info, action('编辑', () => edit(provider)));
          list.append(row);
        }
        list.append(action('＋ 添加模型提供商', () => edit(), 'lv-add-provider'));
        if (busy()) list.append(node('p','正在生成回答，结束后可修改模型配置。'));
      } catch (error) {
        list.replaceChildren(node('p', error.message), action('重新加载', () => show('models')));
      }
    }
  }

  function edit(provider) {
    if (busy()) return show('models');
    active = 'editor';
    const form = node('form');
    form.autocomplete = 'off';
    form.innerHTML = `
      <div class="lv-fields">
        <label>提供商<select name="preset"></select></label>
        <label>显示名称<input name="name" maxlength="60" required></label>
      </div>
      <label>API 地址<input name="base_url" type="url" placeholder="https://…/v1" required maxlength="512"></label>
      <label>API Key<input name="api_key" type="password" autocomplete="new-password" maxlength="2048"></label>
      <div class="lv-line"><button type="button" data-test>测试连接</button><button type="button" data-discover>获取模型列表</button></div>
      <p role="status"></p>
      <label class="lv-check"><input type="checkbox" name="enabled">启用该提供商</label>
      <div class="lv-line"><input aria-label="模型 ID" placeholder="手动输入模型 ID" maxlength="160" name="manual"><button type="button" data-add>添加</button></div>
      <div class="lv-options"></div>
      <div class="lv-line lv-actions"><button type="button" data-back>取消</button><button type="submit" class="lv-primary">保存</button></div>`;
    panel.replaceChildren(node('h3', provider ? '编辑模型提供商' : '添加模型提供商'), form);
    panel.scrollTop = 0;
    const {preset, name, base_url, api_key, enabled, manual} = form.elements;
    const models = new Map((provider?.models || []).map(m => [m.model_id,m.enabled]));
    const status = form.querySelector('[role=status]');
    const options = form.querySelector('.lv-options');
    const notify = (text, error = false) => {
      status.textContent = text;
      status.classList.toggle('lv-error', error);
      if (error) status.scrollIntoView({block:'nearest'});
    };
    for (const label of presets.keys()) preset.add(new Option(label, label));
    function changePreset() {
      base_url.value = presets.get(preset.value);
      name.value = base_url.value ? preset.value : '';
      api_key.value = '';
      models.clear();
      renderOptions();
      notify('');
    }
    if (provider) {
      name.value = provider.name;
      base_url.value = provider.base_url;
      preset.selectedIndex = [...presets.values()].indexOf(provider.base_url);
      if (preset.selectedIndex < 0) preset.selectedIndex = presets.size - 1;
      api_key.placeholder = '已加密保存，留空沿用原密钥';
    } else changePreset();
    enabled.checked = provider?.enabled ?? true;
    preset.onchange = changePreset;
    base_url.oninput = () => { api_key.value = ''; notify('更改地址后，请重新输入 API Key。'); };
    api_key.oninput = () => notify('');
    function renderOptions() {
      options.replaceChildren();
      for (const [id, checked] of models) {
        const row = node('div', '', 'lv-line');
        const label = node('label', '', 'lv-check');
        const box = node('input');
        box.type = 'checkbox';
        box.checked = checked;
        box.onchange = () => models.set(id, box.checked);
        label.append(box, document.createTextNode(id));
        const remove = action('×', () => { models.delete(id); row.remove(); });
        remove.setAttribute('aria-label', '移除 ' + id);
        row.append(label, remove);
        options.append(row);
      }
    }
    renderOptions();
    function addModel() {
      const id = manual.value.trim();
      if (!id || /\s/.test(id)) return notify('请填写不含空格的模型 ID。', true);
      models.set(id, true);
      manual.value = '';
      renderOptions();
      options.scrollTop = options.scrollHeight;
      notify('');
    }
    form.querySelector('[data-add]').onclick = addModel;
    manual.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); addModel(); } };
    function connection() {
      return {provider_id:provider?.id, base_url:base_url.value.trim(), api_key:api_key.value.trim() || null};
    }
    async function run(task) {
      if (form.inert) return;
      form.inert = true;
      try { await task(); }
      catch (error) { if (form.isConnected) notify(error.message, true); }
      finally { form.inert = false; }
    }
    function discover(add) {
      run(async () => {
        notify('正在读取厂商模型列表…');
        const result = await client.request('/api/models/discover', {method:'POST',body:JSON.stringify(connection())});
        if (!form.isConnected) return;
        if (add) {
          for (const id of result.models) if (!models.has(id)) models.set(id, false);
          renderOptions();
        }
        notify('连接成功，可读取 ' + result.models.length + ' 个模型。' + (add ? '请勾选需要的对话模型。' : '尚未测试生成权限。'));
      });
    }
    form.querySelector('[data-test]').onclick = () => discover(false);
    form.querySelector('[data-discover]').onclick = () => discover(true);
    form.querySelector('[data-back]').onclick = () => show('models');
    if (provider) {
      const remove = action('删除提供商', () => {
        if (!confirm('删除 ' + provider.name + ' 的密钥和模型配置？已有对话将保留。')) return;
        run(async () => {
          await update('/providers/' + provider.id + '?version=' + provider.version, 'DELETE');
          if (form.isConnected) show('models');
        });
      }, 'lv-danger');
      form.querySelector('.lv-actions').prepend(remove);
    }
    form.onsubmit = event => {
      event.preventDefault();
      if (manual.value.trim()) addModel();
      if (manual.value.trim()) return;
      if (enabled.checked && !models.size) return notify('请获取模型列表或填写模型 ID。', true);
      if (!provider && enabled.checked && ![...models.values()].some(Boolean)) return notify('请勾选要使用的模型。', true);
      run(async () => {
        await update('/providers', 'POST', {...connection(), name:name.value.trim(), version:provider?.version,
          enabled:enabled.checked, models:[...models].map(([model_id,enabled]) => ({model_id,enabled}))});
        api_key.value = '';
        if (form.isConnected) show('models');
      });
    };
  }
}
