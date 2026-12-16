'use strict';

// Credentials and QR images only live inside the current dialog. Neither goes
// to localStorage, the clipboard, a URL query, or the asset cache.
const Connections = (() => {
  function errorMessage(error) {
    if (error.name === 'AbortError' || error instanceof TypeError) {
      return tr('没有收到回应。请检查网络，重新打开面板核对配置。', 'No response. Check your connection and reopen the panel to verify the settings.');
    }
    const message = error.message;
    if (lang === 'en') {
      if (/401|鉴权|密钥无效|API Key 无效/.test(message)) return 'The provider rejected this key. Check the provider and paste the full API key.';
      if (/403|权限不足/.test(message)) return 'Access denied. Check model permissions in the provider console.';
      if (/402|余额不足/.test(message)) return 'Check the account balance and quota in the provider console.';
      if (/429|限流/.test(message)) return 'Check your remaining quota or try again later.';
      if (/HTTP 5\d\d/.test(message)) return 'The provider is temporarily unavailable. Try again later.';
      if (/暂无模型/.test(message)) return 'No Ollama models found. Download one on the host and try again.';
      if (/没有找到可用模型/.test(message)) return 'Check the API key permissions or enter a model ID manually.';
      if (/模型 ID，最长/.test(message)) return 'Enter a model ID up to 160 characters long with no spaces.';
      if (/密钥环|密钥串|凭据|主密码/.test(message)) return 'Could not access encrypted storage. Unlock the keyring or choose “This run only”.';
      if (/模型列表/.test(message)) return 'Could not load models. Check the base URL, or enter a model ID from the provider console.';
      if (/无法连接|网络|超时/.test(message)) return 'Could not reach the provider. Check the base URL and network.';
      if (/更换服务地址/.test(message)) return 'Enter the API key again when changing the base URL.';
      if (/地址/.test(message)) return 'Check the base URL. Use HTTPS or a local loopback address.';
      if (/API Key/.test(message)) return 'Check the API key or enter a new one for this endpoint.';
    }
    return message;
  }

  let sequence = 0;
  async function load(mode, title, path, show) {
    const current = ++sequence;
    dialog(mode, title, `<div class="cn-loading">${icon('loader', 18)}${tr('正在读取…','Loading…')}</div>`);
    const pending = $('content').firstElementChild;
    try {
      const data = await request(path);
      if (current === sequence && pending.isConnected && sheet.open) show(data);
    } catch (error) {
      if (current !== sequence || !pending.isConnected || !sheet.open) return;
      pending.textContent = errorMessage(error);
      const retry = document.createElement('button');
      retry.className = 'btn';
      retry.textContent = tr('重试','Retry');
      retry.onclick = () => load(mode, title, path, show);
      pending.append(retry);
    }
  }

  function displayName(p) {
    const names = {
      ollama: 'Ollama', custom: tr('OpenAI 兼容接口','OpenAI compatible'),
      qwen: tr('通义千问','Qwen'), doubao: tr('豆包','Doubao'), glm: tr('智谱 GLM','GLM')
    };
    return names[p.id] || p.name;
  }

  function storageLabel(storage) {
    if (storage === 'temporary') return tr('仅本次运行', 'This run only');
    if (storage === 'encrypted') return tr('主密码加密', 'Master password');
    return tr('系统凭据存储', 'System key store');
  }

  function row(p, secure) {
    const codex = p.id === 'codex';
    const id = codex ? 'codex' : 'model-' + p.id;
    const hint = codex ? (p.configured ? tr('本机 CLI 已启用','Local CLI is enabled') : tr('本机 CLI · 查看启用步骤','Local CLI · Setup'))
      : p.configured ? p.model + ' · ' + storageLabel(p.storage)
      : p.id === 'custom' ? tr('填写服务地址和模型 ID', 'Use your own endpoint')
      : p.id === 'ollama' ? tr('本地运行，无需密钥', 'Local models, no API key required') : '';
    return `<div class="cn-provider">
      <button type="button" data-provider="${esc(p.id)}">
        ${Chat.avatar(id, 35)}
        <span class="cn-copy"><strong>${esc(displayName(p))}</strong>${hint ? `<small>${esc(hint)}</small>` : ''}</span>
        ${icon('chevron-right', 16)}
      </button>
      ${p.configured && (secure || codex) ? `<button type="button" class="btn" data-chat-id="${esc(id)}">${tr('对话','Chat')}</button>` : ''}
    </div>`;
  }

  function providers(result) {
    const title = tr('模型服务', 'Model providers');
    return load('providers', title, 'providers', data => {
      const codex = state.assistants.find(a => a.id === 'codex');
      const items = data.providers.slice();
      items.splice(1, 0, {id:'codex', name:'Codex', configured:codex && available(codex)});
      const ready = items.filter(p => p.configured);
      if (result?.provider) ready.sort((a,b) => Number(b.id === result.provider) - Number(a.id === result.provider));
      const extra = p => ['ollama','custom'].includes(p.id);
      const section = (heading, list) => list.length ?
        `<section><h3>${heading}</h3>${list.map(p => row(p, data.secure)).join('')}</section>` : '';
      const notice = result?.storage ? tr('配置已保存。发一条消息测试连接。', 'Settings saved. Send a message to test the connection.')
        : result?.removed ? tr('已移除配置。','Configuration removed.') : '';
      dialog('providers', title, `<div class="cn-panel" id="provider-list">
        ${notice ? `<div class="cn-notice" role="status">${icon('check-circle', 18)}${esc(notice)}</div>` : ''}
        ${data.note ? `<p role="alert">${esc(errorMessage({message:data.note}))}</p>` : ''}
        ${data.secure ? '' : `<p>${tr('局域网 HTTP 没有加密。请在电脑本机或通过 HTTPS 配置和使用模型。', 'LAN HTTP has no encryption. Configure and use models over HTTPS or on the host computer.')}</p>`}
        ${section(tr('已配置','Configured'), ready)}
        ${section(tr('本地与自定义','Local and custom'), items.filter(p => !p.configured && extra(p)))}
        ${section(tr('添加服务','Add a provider'), items.filter(p => !p.configured && !extra(p)))}
        </div>`);
      $('provider-list').onclick = event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.dataset.chatId) {
          closeDialog();
          const newEndpoint = result?.fresh && button.dataset.chatId === result.assistant_id;
          Chat.start(button.dataset.chatId, null, Boolean(newEndpoint));
        } else if (button.dataset.provider === 'codex') {
          codexHelp(codex);
        } else if (button.dataset.provider) {
          editProvider(data, button.dataset.provider);
        }
      };
    });
  }

  const back = () => `<button type="button" class="btn" id="provider-back">${icon('chevron-left',14)}${tr('返回','Back')}</button>`;
  function codexHelp(agent) {
    dialog('provider', 'Codex', `<div class="cn-panel">
      <div class="cn-identity">${Chat.avatar('codex', 42)}
        <div><strong>Codex CLI</strong><p>${agent?.installed ? (agent.enabled ? tr('已启用','Enabled') : tr('已安装，未启用','Installed, disabled')) : tr('未检测到本机命令','CLI not found')}</p></div>
      </div>
      <p>${tr('Codex 使用电脑上已登录的命令行工具。先在终端运行 codex，完成登录并确认可以对话。','Codex uses the CLI signed in on your computer. Run codex in a terminal, sign in and check that it works.')}</p>
      <p>${tr('停止 AgentDeck 后，在项目目录重新启动。','Stop AgentDeck, then restart it from your project directory.')}</p>
      <pre>python3 -m agentdeck --enable-cli</pre>
      <p>${tr('Windows 可将 python3 换成 py -3。批准后，CLI 可以按当前用户的权限执行操作。请保留 CLI 自身的权限检查。','On Windows, use py -3 in place of python3. Approval launches the CLI with your user permissions. Keep the CLI permission checks on.')}</p>
      </div>`, back());
    $('provider-back').onclick = () => providers();
  }

  function edit(id) {
    if (id === 'codex') return codexHelp(state.assistants.find(a => a.id === 'codex'));
    return load('provider', tr('模型配置','Model settings'), 'providers',
      data => editProvider(data, id.replace(/^model-/, '')));
  }

  function editProvider(data, id) {
    const provider = data.providers.find(p => p.id === id);
    if (!provider) return providers();
    const {configured, key_optional, storage} = provider;
    const custom = id === 'custom';
    const title = displayName(provider);
    if (!data.secure || (custom && !configured && !data.local)) {
      dialog('provider', title, `<div class="cn-panel"><p>${!data.secure ?
        tr('当前连接没有加密。请在运行 AgentDeck 的电脑上打开本机链接，或通过 HTTPS 访问，再填写密钥。','This connection is unencrypted. Open the local link on the computer running AgentDeck, or connect via HTTPS before entering a key.') :
        tr('请在运行 AgentDeck 的电脑上，通过本机链接添加自定义地址。','Use the local link on the host computer to add a custom endpoint.')}</p></div>`, back());
      $('provider-back').onclick = () => providers();
      return;
    }
    const hint = id === 'ollama' ? tr('先在电脑上启动 Ollama，并下载要使用的模型。','Start Ollama on the host and download a model first.')
      : custom ? tr('填写可信服务的 API 根地址，通常以 /v1 结尾。','Use a trusted API base URL, usually ending in /v1.')
      : id === 'doubao' ? tr('可手填火山方舟控制台中的接入点 ID。','You can enter your Ark endpoint ID manually.')
      : tr('使用服务商控制台的 API Key。发送消息可能产生费用。','Use an API key from the provider console. Messages may incur charges.');
    const base = custom && !configured ? '' : provider.base_url;
    const initialModel = custom && !configured ? '' : provider.model || provider.default_model;
    dialog('provider', title, `<div class="cn-panel" id="provider-editor">
      <div class="cn-identity">${Chat.avatar('model-' + id, 42)}
        <div><strong>${configured ? storageLabel(storage) : tr('连接模型','Connect a model')}</strong><p>${hint}</p></div>
      </div>
      <label for="provider-url">${tr('服务地址','Base URL')}</label>
      <input id="provider-url" type="url" value="${esc(base)}" ${data.local ? '' : 'readonly'}
        autocomplete="off" spellcheck="false" maxlength="500" placeholder="https://example.com/v1">
      ${data.local ? '' : `<p>${tr('服务地址只能在电脑本机修改。', 'To change the endpoint, use the local link on the host.')}</p>`}
      <label for="provider-key">API Key ${key_optional ? tr('（可选）','(optional)') : ''}</label>
      <input id="provider-key" type="password" maxlength="512" autocomplete="new-password" spellcheck="false"
        placeholder="${configured ? tr('留空沿用原设置','Leave blank to keep the current key') : key_optional ? tr('无需认证时留空','Leave blank if not required') : tr('粘贴密钥','Paste the API key')}">
      <div class="cn-inline"><label for="provider-model">${tr('模型 ID','Model ID')}</label>
        <button type="button" id="fetch-models">${tr('拉取模型','Load models')}</button>
      </div>
      <input id="provider-model" value="${esc(initialModel)}" maxlength="160" autocomplete="off"
        spellcheck="false" placeholder="${tr('手动填写或从列表选择','Enter an ID or select one below')}">
      <select id="provider-select" aria-label="${tr('可用模型','Available models')}" hidden></select>
      <div id="provider-status" role="status"></div>
      <label class="cn-temporary">
        <input type="checkbox" id="provider-temporary" ${storage === 'temporary' ? 'checked' : ''}>
        ${tr('仅本次运行','This run only')}
      </label>
      <p id="provider-note"></p>
      ${configured ? `<button type="button" id="remove-provider">${tr('移除配置','Remove configuration')}</button>` : ''}
    </div>`, back() + `<span class="spacer"></span><button type="button" class="btn primary" id="save-provider"></button>`);
    $('provider-back').onclick = () => providers();
    const panel = $('provider-editor'), save = $('save-provider'), fetchButton = $('fetch-models');
    const input = $('provider-model'), key = $('provider-key'), url = $('provider-url');
    const temporary = $('provider-temporary'), select = $('provider-select'), status = $('provider-status');
    const current = () => panel.isConnected && sheet.open;
    function updateStorage() {
      save.textContent = temporary.checked ? tr('临时使用','Use temporarily') : tr('加密保存','Save securely');
      $('provider-note').textContent = temporary.checked ?
        tr('重启服务后临时设置失效。原有的加密配置会保留。','Temporary settings expire on restart. Existing encrypted settings are retained.') :
        tr('密钥保存在运行服务的电脑上。保存不会调用模型。','Keys stay on the host computer. Saving does not test the model.');
    }
    updateStorage();
    temporary.onchange = updateStorage;
    function resetList() {
      select.hidden = true;
      status.textContent = '';
      $('sheet-error').hidden = true;
    }
    key.oninput = url.oninput = resetList;
    input.oninput = () => {
      select.value = input.value;
      $('sheet-error').hidden = true;
    };
    select.onchange = () => { if (select.value) input.value = select.value; };
    function setBusy(busy) {
      for (const el of panel.querySelectorAll('button,input,select')) el.disabled = busy;
      save.disabled = busy;
      $('provider-back').disabled = busy;
    }
    async function submit(discover) {
      const body = {provider:id};
      const apiKey = key.value.trim();
      $('sheet-error').hidden = true;
      if (!url.value.trim()) {
        url.focus();
        return feedback(tr('请填写服务商提供的 API 根地址。','Enter the provider’s API base URL.'), true);
      }
      if (data.local) body.base_url = url.value.trim();
      if (apiKey) body.api_key = apiKey;
      if (!configured && !key_optional && !apiKey) {
        key.focus();
        return feedback(tr('请先粘贴服务商提供的 API Key。','Paste your API key first.'), true);
      }
      if (discover) {
        resetList();
        status.textContent = tr('正在获取模型列表…','Loading models…');
      } else {
        body.model = input.value.trim();
        body.temporary = temporary.checked;
        if (!body.model) {
          input.focus();
          return feedback(tr('请手填模型 ID，或先拉取模型。','Enter a model ID or load models first.'), true);
        }
        status.textContent = tr('正在保存…','Saving…');
      }
      setBusy(true);
      try {
        const response = await request(discover ? 'models' : 'credentials', {method:'POST',body:JSON.stringify(body)});
        if (!discover) {
          key.value = '';
          const fresh = !configured || body.model !== initialModel || url.value.trim() !== base;
          return changed({...response, fresh}, current);
        }
        if (!current()) return;
        const models = response.models;
        status.textContent = models.length ? tr('已获取 ' + models.length + ' 个模型。请选择可对话的模型。', models.length + ' models loaded. Choose a chat model.') :
          tr('没有找到可用模型。可在上方手动输入模型 ID。','No models found. Enter a model ID above.');
        if (!models.length) return;
        const choices = document.createDocumentFragment();
        choices.append(new Option(tr('选择模型','Choose a model'), ''));
        for (const model of models) choices.append(new Option(model, model));
        select.replaceChildren(choices);
        if (models.includes(input.value)) select.value = input.value;
        else if (models.length === 1 && !configured) input.value = select.value = models[0];
        select.hidden = false;
        select.scrollIntoView({block:'nearest'});
      } catch (error) {
        if (!current()) return;
        status.textContent = '';
        feedback(errorMessage(error), true);
      } finally {
        if (current()) setBusy(false);
      }
    }
    fetchButton.onclick = () => submit(true);
    save.onclick = () => submit(false);
    if (configured) $('remove-provider').onclick = () => remove(provider);
  }

  async function changed(result, current) {
    if (!session) return;
    try { await Chat.sync(); } catch { refresh(0); }
    if (current()) await providers(result);
  }

  function remove(p) {
    dialog('remove-provider', tr('移除配置？','Remove configuration?'), `<div class="cn-panel">
      <strong>${esc(displayName(p))}</strong>
      <p>${tr('同时移除临时和加密配置。历史消息会保留。','This removes temporary and encrypted settings. Message history is kept.')}</p></div>`,
      back() + `<span class="spacer"></span><button type="button" id="confirm-remove" class="btn danger">${tr('确认移除','Remove')}</button>`);
    const confirm = $('confirm-remove');
    $('provider-back').onclick = () => edit(p.id);
    confirm.onclick = async () => {
      confirm.disabled = true;
      try {
        await request('credentials', {method:'DELETE',body:JSON.stringify({provider:p.id})});
        await changed({removed:true}, () => confirm.isConnected && sheet.open);
      } catch (error) {
        if (confirm.isConnected && sheet.open) feedback(errorMessage(error), true);
      } finally {
        confirm.disabled = false;
      }
    };
  }

  function command(text) {
    return `<div class="cn-command"><code>${esc(text)}</code>
      <button type="button" class="icon-btn" aria-label="${tr('复制命令','Copy command')}">${icon('copy')}</button></div>`;
  }

  function remote() {
    const title = tr('远程连接','Remote access');
    return load('remote', title, 'remote', data => {
      const lan = data.mode === 'lan', proxy = data.mode === 'proxy';
      const mode = proxy ? tr('HTTPS 代理','HTTPS proxy') : lan ? tr('局域网','Local network') : tr('仅限本机','This computer only');
      const port = Number(data.port) || 8765;
      const start = (data.windows ? 'py -3' : 'python3') + ' -m agentdeck' + (port === 8765 ? '' : ' --port ' + port);
      const relay = 'http://127.0.0.1:' + port;
      const qr = (lan || proxy) && /^data:image\/svg\+xml[;,]/i.test(data.qr);
      const diagnostic = (name, tool, content) => {
        const status = !tool?.installed ? tr('未检测到','Not found') :
          tool.status !== 'available' || tool.online === false ? tr('需要检查','Check setup') : tr('已检测到','Detected');
        return `<details><summary>${name}<small>${status}</small>${icon('chevron-right',15)}</summary>${content}</details>`;
      };
      dialog('remote', title, `<div id="remote-panel" class="cn-panel">
        <div class="cn-identity">
          <div class="cn-network">${icon(proxy ? 'globe' : lan ? 'wifi' : 'shield', 22)}</div>
          <div><strong>${mode}</strong><p>${esc(data.origin)}</p></div>
        </div>
        ${qr ? `<div class="cn-pair">
            <button class="btn primary" type="button" id="show-qr" aria-expanded="false" aria-controls="pair-qr">${tr('显示配对码','Show pairing code')}</button>
            <div id="pair-qr" hidden></div>
            <p>${tr('扫码者可以发送消息和审批操作。请勿截图或分享。','Anyone who scans can send messages and approve actions. Keep the code private.')}</p>
          </div>` : lan || proxy ? `<p>${tr('请在电脑终端查看完整配对链接。请勿转发。','Find the private pairing link in the host terminal. Do not share it.')}</p>` : ''}
        <section>
          <h3>${tr('连接另一台设备','Connect another device')}</h3>
          <p>${tr('切换方式前，先在电脑终端按 Ctrl+C 停止当前服务，再从项目目录重新启动。', 'To change modes, stop the current server with Ctrl+C and restart it from the project directory.')}</p>
          <details ${proxy ? '' : 'open'}>
            <summary>${tr('同一 Wi-Fi','Same Wi-Fi')}${icon('chevron-right',15)}</summary>
            ${command(start + ' --host auto')}
            <p>${tr('手机和电脑连接同一可信网络。用手机相机扫描电脑上的配对码。','Connect both devices to the same trusted network, then scan the code on your computer with your phone camera.')}</p>
            <p>${tr('HTTP 明文连接只适合可信网络。使用模型请配置受信任的 HTTPS 证书或下方的代理。','Plain HTTP is suitable only for trusted networks. To use models, configure trusted HTTPS or one of the proxies below.')}</p>
          </details>
          ${diagnostic('Tailscale', data.tailscale, `<p>${tr('在手机和电脑上登录同一专用网络。先在电脑上运行下方命令，保持终端开启。','Join the same tailnet on both devices. Run this on the host and keep the terminal open.')}</p>
            ${command('tailscale serve ' + port)}
            <p>${tr('在另一个终端启动 AgentDeck，把示例域名替换成上一步显示的实际域名。','Start AgentDeck in a second terminal. Replace the sample hostname with the one printed by Tailscale.')}</p>
            ${command(start + ' --public-url https://device.tailnet.ts.net')}`)}
          ${diagnostic('Cloudflare Tunnel', data.cloudflared, `<p>${tr('创建命名隧道，用 Cloudflare Access 限制访问。将专用域名指向以下本机地址，保留原始 Host。','Create a named tunnel protected by Cloudflare Access. Route a dedicated hostname to this origin and preserve the original Host header.')}</p>
            <pre>${esc(relay)}</pre>
            <p>${tr('启动隧道后，替换示例域名并运行下方命令。','Start the tunnel and replace the example hostname in this command.')}</p>
            ${command(start + ' --public-url https://deck.example.com')}`)}
          ${diagnostic('frp', data.frpc, `<p>${tr('通过受访问控制的 HTTPS 代理转发到 frpc。保留原始 Host，关闭流式响应缓冲，回源到以下地址。','Use a restricted HTTPS proxy with frpc. Preserve the Host header, disable stream buffering and forward to this address.')}</p>
            <pre>${esc(relay)}</pre>
            <p>${tr('替换示例域名后启动。不要直接向公网开放本机端口。','Replace the hostname before starting. Do not expose the local port publicly.')}</p>
            ${command(start + ' --public-url https://deck.example.com')}`)}
        </section>
      </div>`, `<button type="button" class="btn" id="check-remote">${icon('retry', 15)}${tr('重新检测','Check again')}</button>`);
      $('check-remote').onclick = remote;
      for (const button of $('remote-panel').querySelectorAll('.cn-command button')) {
        button.onclick = async () => {
          if (await copyText(button.previousElementSibling.textContent)) {
            button.innerHTML = icon('check');
            setTimeout(() => { button.innerHTML = icon('copy'); }, 1300);
          }
        };
      }
      if (qr) pair(data.qr);
    });
  }

  function pair(uri) {
    const target = $('pair-qr'), button = $('show-qr');
    let timer;
    function hide() {
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', hide);
      sheet.removeEventListener('close', hide);
      target.replaceChildren();
      target.hidden = true;
      button.setAttribute('aria-expanded', 'false');
      button.textContent = tr('显示配对码','Show pairing code');
    }
    button.onclick = () => {
      if (!target.hidden) return hide();
      const image = new Image();
      image.alt = tr('私密配对码','Private pairing code');
      image.src = uri;
      target.append(image);
      target.hidden = false;
      button.textContent = tr('隐藏配对码','Hide pairing code');
      button.setAttribute('aria-expanded', 'true');
      document.addEventListener('visibilitychange', hide);
      sheet.addEventListener('close', hide);
      timer = setTimeout(hide, 60000);
    };
  }

  return {providers, edit, remote};
})();
