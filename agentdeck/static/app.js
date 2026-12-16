'use strict';

// One session and one selection across the three layout modes.
const $ = id => document.getElementById(id);
const sheet = $('sheet');
const phone = window.matchMedia('(max-width: 759px)');
const desktop = window.matchMedia('(min-width: 1100px)');
const isMobile = () => phone.matches;
const mac = /Mac|iPhone|iPad/.test(navigator.platform);
const mod = mac ? '⌘' : 'Ctrl';
let lang = 'zh-CN';
try { if (localStorage.getItem('agentdeck.language') === 'en') lang = 'en'; } catch {}
const tr = (zh, en) => lang === 'en' ? en : zh;
let session = null, state = null, detail = null;
let taskId = '', view = 'tasks', dialogMode = '', serverSkew = 0;
let following = true, busy = false, toastTimer, detailError = false;
const now = () => (Date.now() + serverSkew) / 1000;
const active = task => ['waiting', 'running'].includes(task.status);
const pending = task => active(task) || task.status === 'queued';
const available = agent => agent.enabled && agent.installed;
const agentName = id => id === 'demo' ? tr('演示助手','Demo') :
  id === 'files' ? tr('文件助手','Files') : state?.assistants.find(a => a.id === id)?.name || id;
const pad = n => String(n).padStart(2,'0');
function timeOf(ts) {
  const d = new Date(ts * 1000);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map(pad).join(':');
}
function duration(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return '—';
  const n = Math.max(0, Math.floor(seconds));
  const h = Math.floor(n / 3600), m = Math.floor(n / 60) % 60, s = n % 60;
  if (h) return h + 'h' + (m ? ' ' + m + 'm' : '');
  if (m) return m + 'm' + (s ? ' ' + s + 's' : '');
  return s + 's';
}
function tick() {
  if (!state) return;
  for (const el of document.querySelectorAll('[data-start]')) {
    el.textContent = duration(now() - Number(el.dataset.start));
  }
  for (const el of document.querySelectorAll('[data-until]')) {
    const seconds = Math.max(0, Math.ceil(Math.min(state.approval_timeout, Number(el.dataset.until) - now())));
    el.textContent = seconds ? pad(Math.floor(seconds / 60)) + ':' + pad(seconds % 60) : tr('已超时','Expired');
  }
}
function statusName(status) {
  const labels = {
    queued:['待办','Queued'], running:['运行中','Running'], waiting:['待审批','Pending'],
    completed:['已完成','Done'], failed:['失败','Failed'], cancelled:['已取消','Cancelled']
  };
  return tr(...(labels[status] || ['未知','Unknown']));
}
function statusTag(status) {
  return `<span class="tag" data-status="${esc(status)}">${statusName(status)}</span>`;
}
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[c]);
}
function put(id, html) {
  const el = $(id);
  if (el._html === html) return;
  el.innerHTML = html;
  el._html = html;
}
function label(id, name) {
  $(id).title = name;
  $(id).setAttribute('aria-label',name);
}
function tool(id, glyph, name, size = 16) {
  put(id,icon(glyph,size));
  label(id,name);
}
function feedback(message, error = false) {
  const out = error && sheet.open ? $('sheet-error') : $('toast');
  out.textContent = message;
  out.hidden = false;
  out.classList.toggle('error',error);
  if (out === $('toast')) {
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => out.hidden = true, 3200);
  }
}
async function copyText(text) {
  try {
    if (navigator.clipboard && isSecureContext) await navigator.clipboard.writeText(text);
    else {
      // Some phone browsers have no Clipboard API on plain LAN HTTP.
      const input = document.createElement('textarea');
      input.className = 'sr-only';
      input.value = text;
      const prev = document.activeElement;
      (sheet.open ? sheet : document.body).append(input);
      try {
        input.select();
        if (!document.execCommand('copy')) throw new Error();
      } finally { input.remove(); prev?.focus({preventScroll:true}); }
    }
    feedback(tr('已复制','Copied'));
    return true;
  } catch {
    feedback(tr('复制失败，请手动选择文本','Select the text to copy it manually.'),true);
    return false;
  }
}
function displayConnection(text) {
  $('sync').textContent = text;
  Chat.connection(text);
  $('connection').classList.toggle('live', text === tr('已连接','Connected'));
}
function takeFragment() {
  if (!location.hash) return '';
  const token = new URLSearchParams(location.hash.slice(1)).get('token');
  history.replaceState(null, '', location.pathname);
  return token || '';
}
function disconnect(message = '') {
  session?.abort();
  session = state = detail = null;
  taskId = '';
  view = 'tasks';
  busy = detailError = false;
  try {
    sessionStorage.removeItem('agentdeck.token');
    sessionStorage.removeItem('agentdeck.selection');
  } catch {}
  closeDialog();
  Chat.reset();
  Mobile.reset();
  Sidebar.reset();
  Review.reset();
  for (const id of ['messages','logs','task-title','result','usage','statusbar','project']) put(id,'');
  $('prompt').value = $('key').value = '';
  $('agent').value = 'demo';
  $('app').removeAttribute('aria-busy');
  $('workspace').classList.remove('expanded');
  $('app').hidden = $('toast').hidden = true;
  $('gate').hidden = $('pair').hidden = false;
  $('connection-message').textContent = message;
  document.title = 'AgentDeck';
}

// Localize the host's failure messages only. Never translate a CLI's stdout.
function problemText(message) {
  if (lang !== 'en') return message;
  const problems = {
    '任务或审批不存在':'Task or request no longer exists.',
    '审批已处理或已失效':'Request already handled or expired.',
    '审批已超时':'Request expired.',
    '审批已拒绝':'Approval declined.',
    '已拒绝，未写入文件。':'Declined. No files were written.',
    '审批超时，已自动拒绝':'Request declined after timeout.',
    '任务已结束':'Task already finished.',
    '请等待任务结束后再重跑':'Wait for the task to finish before retrying.',
    '任务尚未结束，不能重试':'Wait for the task to finish before retrying.',
    '请先停止任务，再删除历史记录':'Stop the task before deleting it.',
    '任务描述应为 1 至 4000 个字符':'Enter 1 to 4,000 characters.',
    '请选择助手并输入 1 至 4000 个字符的任务':'Choose an assistant and enter 1 to 4,000 characters.',
    '请移除任务描述中的敏感信息':'Remove sensitive data from the prompt.',
    '任务包含无效字符':'The prompt contains invalid characters.',
    '未知助手':'Unknown assistant.',
    '请在本机使用 --enable-cli 启用真实助手':'Start the server with --enable-cli to use installed assistants.',
    '未找到助手，请检查安装与 PATH':'Assistant missing. Check the installation and PATH.',
    '助手未启用或不可用，请检查本机配置':'Assistant unavailable. Check the server configuration.',
    '助手执行异常，请检查本机配置':'Assistant failed. Check the server configuration.',
    '无法启动助手，请检查本机安装和执行权限':'Launch failed. Check installation and permissions.',
    '助手运行超时，已停止':'Assistant stopped after timeout.',
    '助手未完整接收任务输入':'Assistant did not receive the full prompt.',
    '服务意外中断，请检查工作区后再重试':'Server interrupted. Check the workspace before retrying.',
    '服务正在关闭':'Server shutting down.',
    '本机数据库不可用，请检查磁盘和文件权限':'Database unavailable. Check disk space and permissions.',
    '请使用终端显示的连接地址':'Use the address shown in the terminal.',
    '仅允许同源请求':'Use the same origin as the server.'
  };
  if (Object.hasOwn(problems,message)) return problems[message];
  return message.replace(/^助手异常退出，退出码 (-?\d+)$/, 'Assistant exited with code $1.');
}
async function request(path, options = {}, stream = false) {
  const s = session;
  if (!s) throw new Error(tr('请重新连接','Please reconnect.'));
  const controller = stream || new AbortController();
  const abort = () => controller.abort();
  if (!stream) s.signal.addEventListener('abort', abort);
  const timer = stream ? null : setTimeout(abort, path === 'models' ? 45000 : 18000);
  try {
    const response = await fetch('/api/' + path, {
      ...options, signal: controller.signal, cache: 'no-store', redirect: 'error',
      credentials: 'same-origin', headers: {Authorization: 'Bearer ' + s.token,
        ...(options.body ? {'Content-Type': 'application/json'} : {})}
    });
    if (s !== session) throw new Error('连接已切换');
    if (response.status === 401) {
      disconnect(tr('令牌失效，请重新扫码。','This token expired. Scan the code again.'));
      throw new Error('请重新连接');
    }
    if (stream && response.ok) return response;
    const value = await response.json();
    if (!response.ok) {
      const e = new Error(problemText(value.error || tr('请求失败','Request failed.')));
      e.status = response.status;
      throw e;
    }
    if (path === 'state') {
      const dt = Date.parse(response.headers.get('Date'));
      if (Number.isFinite(value.server_time)) serverSkew = value.server_time * 1000 - Date.now();
      else if (Number.isFinite(dt)) serverSkew = dt + 500 - Date.now();
    }
    return value;
  } finally {
    clearTimeout(timer);
    if (!stream) s.signal.removeEventListener('abort', abort);
  }
}

// Merge bursts of notifications into one state fetch and one visible detail fetch.
function refresh(delay = 75) {
  const s = session;
  if (!s) return;
  if (s.fetching) { s.dirty = true; return; }
  if (s.timer && delay) return;
  clearTimeout(s.timer);
  s.timer = setTimeout(async () => {
    if (s !== session) return;
    s.timer = null;
    s.fetching = true;
    // A GET started before a successful edit may omit the task just created,
    // or still contain an approval that has already been resolved.
    const generation = s.generation;
    try {
      const next = await request('state');
      if (s !== session || s.generation !== generation) return;
      const changedWorkspace = state.active !== next.active;
      state = next;
      if (changedWorkspace) Chat.workspaceChanged();
      if (taskId && !state.tasks.some(t => t.id === taskId)) selectTask(preferredTask());
      $('gate').hidden = true;
      render();
      if (!Chat.advanced) {
        await Chat.update();
        if (session === s && s.connected) displayConnection(tr('已连接','Connected'));
        return;
      }
      const id = taskId;
      if (id) {
        try {
          const t = await request('tasks/' + encodeURIComponent(id));
          if (s === session && s.generation === generation && id === taskId) {
            detail = t;
            detailError = false;
            if (!Chat.advanced) return;
            renderThread();
            Review.render(state, detail);
            tick();
          }
        } catch (e) {
          if (s !== session || s.generation !== generation || id !== taskId) return;
          if (e.status === 404) { selectTask(''); refresh(0); }
          else { detailError = true; renderThread(); throw e; }
        }
      }
      if (session === s && s.connected) displayConnection(tr('已连接','Connected'));
    } catch (e) {
      if (s !== session || s.generation !== generation) return;
      displayConnection(tr('重连中','Reconnecting'));
      refreshAfterError(s);
    } finally {
      s.fetching = false;
      if (s === session && s.dirty) { s.dirty = false; refresh(100); }
    }
  }, delay);
}

function refreshAfterError(s) {
  if (s.recovery) return;
  s.recovery = setTimeout(() => {
    s.recovery = null;
    if (session === s) refresh(0);
  }, 4000);
}

// Native EventSource cannot send a Bearer header. Consume the SSE stream via fetch.
async function subscribe(s) {
  while (s === session) {
    let reader;
    const controller = new AbortController();
    const abort = () => controller.abort();
    s.signal.addEventListener('abort', abort);
    let timeout = setTimeout(abort, 12000);
    try {
      const response = await request('events', {}, controller);
      reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      s.connected = true;
      displayConnection(tr('已连接','Connected'));
      while (s === session) {
        // A heartbeat arrives every 12 s. Mobile Wi-Fi can stall without closing.
        clearTimeout(timeout);
        timeout = setTimeout(abort, 30000);
        const {done, value} = await reader.read();
        if (done || s !== session) break;
        buffer += decoder.decode(value, {stream: true});
        const lines = buffer.split('\n');
        buffer = lines.pop();
        for (const line of lines) {
          if (line.startsWith('data:') && JSON.parse(line.slice(5)).revision !== state?.revision) refresh();
        }
      }
    } catch {
      // Poll between stream reconnects, including browsers without streaming fetch.
    } finally {
      s.connected = false;
      clearTimeout(timeout);
      s.signal.removeEventListener('abort', abort);
      abort();
      if (reader) reader.cancel().catch(() => {});
    }
    if (s !== session) return;
    displayConnection(tr('重连中','Reconnecting'));
    refresh();
    await new Promise(resolve => setTimeout(resolve, 3500));
  }
}

async function connect(token) {
  let selection = {};
  try {
    if (token && token === sessionStorage.getItem('agentdeck.token')) {
      selection = JSON.parse(sessionStorage.getItem('agentdeck.selection') || '{}') || {};
    }
  } catch {}
  disconnect();
  if (!token) return;
  const s = session = new AbortController();
  s.generation = 0;
  s.token = token;
  $('connection-message').textContent = tr('连接中…','Connecting…');
  $('pair').hidden = true;
  try {
    const next = await request('state');
    if (session !== s) return;
    try { sessionStorage.setItem('agentdeck.token', token); } catch {}
    state = next;
    const saved = state.tasks.some(t => t.id === selection.id);
    selectTask(saved ? selection.id : preferredTask());
    view = ['tasks','thread','review','usage'].includes(selection.view) ? selection.view : (isMobile() ? 'tasks' : 'thread');
    if (!isMobile() && view === 'usage') view = 'thread';
    if (desktop.matches) view = 'thread';
    history.replaceState({view, id:taskId}, '', location.pathname);
    remember();
    $('gate').hidden = true;
    Chat.boot();
    render();
    displayConnection(tr('连接中','Connecting'));
    subscribe(s);
    refresh(0);
  } catch {
    if (session === s) disconnect(tr('连接失败，请检查服务和网络。','Check the server and network, then retry.'));
  }
}

function preferredTask() {
  return state.approvals[0]?.task_id || state.tasks.find(active)?.id || state.tasks[0]?.id || '';
}
function remember() {
  try { sessionStorage.setItem('agentdeck.selection',JSON.stringify({view,id:taskId})); } catch {}
}
function selectTask(id) {
  if (taskId === id) return;
  taskId = id;
  detail = null;
  detailError = false;
  following = true;
  $('timeline').scrollTop = 0;
  $('workspace').classList.remove('expanded');
  put('logs','');
  remember();
}
function navigate(next, push = true) {
  if (!state) return;
  closeDialog();
  if (!Chat.advanced) return;
  if (next === 'usage' && !isMobile()) return showUsage();
  if (next === 'review' && !taskId) selectTask(preferredTask());
  if (desktop.matches) next = 'thread';
  if (view !== next && push && !desktop.matches) {
    history.pushState({view:next, id:taskId}, '',location.pathname);
  } else history.replaceState({view:next, id:taskId}, '',location.pathname);
  view = next;
  remember();
  render();
  if (taskId && !detail) refresh(0);
  if (following) $('logs').scrollTop = $('logs').scrollHeight;
}
function openTask(id, target = 'thread') {
  if (!Chat.advanced) return Chat.openById(id);
  selectTask(id);
  navigate(target);
  refresh(0);
}
function newTask(agentId = 'demo') {
  if (!Chat.advanced) return Chat.start(agentId);
  selectTask('');
  navigate('thread');
  if (!agentId || !state.assistants.some(a=>a.id === agentId && available(a))) agentId = 'demo';
  $('agent').value = agentId;
  syncComposer();
  $('prompt').focus();
}
function inbox() {
  const id = state.approvals[0]?.task_id || taskId || preferredTask();
  openTask(id,'review');
  if (desktop.matches) $('review').focus({preventScroll:true});
}

// All writes share one in-flight guard. On network uncertainty refresh, never
// re-submit a task or approval automatically.
async function mutate(path, data, success, method = 'POST') {
  if (busy || !session) return;
  const s = session;
  busy = true;
  $('sheet-error').hidden = true;
  $('app').setAttribute('aria-busy','true');
  syncComposer();
  try {
    const response = await request(path,{method,body:method === 'DELETE' ? undefined : JSON.stringify(data)});
    if (session === s) {
      s.generation++;
      success(response);
    }
    return response;
  } catch (e) {
    if (session !== s) return;
    feedback(e instanceof TypeError || e.name === 'AbortError' ?
      tr('未收到响应，请先核对任务状态。','No response. Check the task before retrying.') : e.message,true);
  } finally {
    if (session === s) {
      busy = false;
      $('app').removeAttribute('aria-busy');
      syncComposer();
      refresh(0);
    }
  }
}
function sendTask(assistant_id,prompt,fromComposer = false) {
  const content = assistant_id === 'files' ? prompt : prompt.trim();
  if (!content) return;
  const selected = state.assistants.find(a=>a.id===assistant_id);
  return mutate('tasks',{assistant_id,prompt:content,workspace_id:state.active,profile_id:selected?.profile_id}, t => {
    if (fromComposer && $('prompt').value === prompt) {
      $('prompt').value = '';
      resizePrompt();
      $('prompt').blur();
    }
    Sidebar.clearFilters();
    openTask(t.id);
  });
}
function examples() {
  return [
    tr('为 README 补充快速开始指南','Add a quick start to the README'),
    tr('优化深色主题配色','Improve contrast in the dark theme'),
    tr('添加 API 健康检查','Add an API health check')
  ];
}
function runDemo() { return sendTask('demo',examples()[2]); }
function retryTask(id) {
  return mutate('tasks/'+encodeURIComponent(id)+'/retry',{},t=>{
    Sidebar.clearFilters();
    openTask(t.id);
  });
}
async function sendDecision(id, decision, visibleTask=detail) {
  // Detail can be one revision ahead of the list. Use the actual card the
  // operator saw. The store validates the pending state again at commit.
  const shown = visibleTask?.approvals?.find(a=>a.id===id && a.status==='pending');
  const item = shown || state.approvals.find(a => a.id === id);
  if (!item) {
    feedback(tr('审批状态已变化，请重新查看。','This request changed. Check it again.'),true);
    refresh(0);
    return;
  }
  if (busy) return feedback(tr('正在提交上一项操作，请稍后再试。','Please wait for the previous action.'),true);
  const approve = decision === 'approve';
  const task = shown ? visibleTask : state.tasks.find(t => t.id === item.task_id);
  const path = 'approvals/' + encodeURIComponent(id);
  const current = session;
  let challenge;
  if (state.remote) {
    try {
      const result = await request(path+'/confirm', {method:'POST',body:JSON.stringify({decision})});
      if (current !== session) return;
      challenge = result.challenge;
    } catch (err) { feedback(err.message,true); refresh(0); return; }
  }
  dialog('decision', approve ? tr('批准这项操作？','Approve this action?') : tr('拒绝这项操作？','Reject this action?'),
    '<p class="confirm-prompt">'+esc(task?.prompt)+'</p><div class="decision-info">'+Review.approvalText(item)+'</div>',
    '<button id="decision-back" class="btn">'+tr('返回','Back')+'</button>'+
    '<button id="decision-ok" class="btn '+(approve?'primary':'danger')+'">'+
      (approve ? tr('确认批准','Approve') : tr('确认拒绝','Reject'))+'</button>');
  $('decision-back').onclick = closeDialog;
  $('decision-ok').onclick = () => mutate(path, {decision, confirm:true, challenge}, () => {
    closeDialog();
    feedback(approve ? tr('已批准','Approved') : tr('已拒绝','Rejected'));
  });
}
function taskAction(id, action) {
  const del = action === 'delete';
  const item = state.tasks.find(t=>t.id === id);
  if (!item) return;
  const title = del ? tr('删除任务记录？','Delete task history?') : tr('停止任务？','Stop this task?');
  const hint = del ? tr('同时删除日志、审批记录和用量。','Logs, decisions and usage will also be removed.') :
    tr('已写入的文件不会回滚。','Existing file changes will remain.');
  dialog('confirm',title,`<p class="confirm-prompt">${esc(item.prompt)}</p><p>${hint}</p>`,
    `<button class="btn" id="dismiss">${tr('返回','Back')}</button>
    <button class="btn danger" id="confirm-action">${del ? tr('删除','Delete') : tr('停止','Stop')}</button>`);
  $('dismiss').onclick = closeDialog;
  $('confirm-action').onclick = () => mutate('tasks/'+id+(del?'':'/cancel'),{},()=>{
    closeDialog();
    if (del && !Chat.advanced) Chat.back();
    if (del && id === taskId && Chat.advanced) {
      selectTask(state.tasks.find(t=>t.id!==id)?.id || '');
      navigate(isMobile()?'tasks':'thread',false);
    }
    feedback(del ? tr('记录已删除','Deleted') : tr('任务已停止','Stopped'));
  }, del?'DELETE':'POST');
}

// Keep the original server lines for copy. Never translate model or CLI output.
function eventText(t, line) {
  if (lang !== 'en') return line;
  if (t.assistant_id === 'files') {
    return line.replace(/^正在检查 (.+)$/, 'Checking $1')
      .replace(/^已生成真实差异。批准后将新建 (.+)。$/, 'Review the diff before creating $1.')
      .replace(/^已生成真实差异。批准后将替换 (.+)。$/, 'Review the diff before replacing $1.')
      .replace(/^已保存 (.+)。$/, 'Saved $1.');
  }
  if (t.assistant_id !== 'demo') return line;
  const phrases = {
    '我先在演示工作区里试一下。':"I'll try this in the demo workspace.",
    '我准备提高文字与深色背景的对比度。':"I'll increase text contrast against dark backgrounds.",
    '我准备为示例路由添加健康检查。':"I'll add a health check to the sample route.",
    '我准备为说明文档补充启动命令和连接步骤。':"I'll add startup and pairing instructions to the README.",
    '你可以先看差异，再决定是否批准。':'Review the diff before deciding whether to approve.',
    '演示完成。电脑上的文件没有改动。':'Demo complete. Your files are unchanged.',
    // Older installations can still display their saved activity in English.
    '已载入演示工作区':'Demo workspace ready',
    '等待审批':'Waiting for approval',
    '演示结束，未写入磁盘':'Demo complete. No files written.',
    '拟定变更 · 提高文字与深色背景的对比度':'Plan · Increase contrast on dark backgrounds',
    '拟定变更 · 为示例路由添加健康检查':'Plan · Add a health endpoint',
    '拟定变更 · 为说明文档补充启动命令和连接步骤':'Plan · Document startup and pairing',
    '审批已拒绝':'Approval declined',
    '审批超时，已自动拒绝':'Approval expired'
  };
  if (Object.hasOwn(phrases,line)) return phrases[line];
  return line.replace(/^看过 (.+) 了，一共 (\d+) 行。$/, 'Read $1 ($2 lines).')
    .replace(/^改动 1 个文件，新增 (\d+) 行，删除 (\d+) 行。$/, '1 file changed (+$1, −$2).')
    .replace(/^已在演示中更新 (.+)。$/, 'Updated $1 in the demo.')
    .replace(/^读取 (.+) · (\d+) 行$/, 'Read $1 · $2 lines')
    .replace('生成补丁 · 1 个文件','Patch · 1 file')
    .replace('已模拟应用补丁','Simulated patch');
}
function renderThread() {
  const t = detail;
  const row = t || state.tasks.find(item=>item.id===taskId);
  const live = row && pending(row);
  $('retry').hidden = $('delete').hidden = !row || live;
  $('stop').hidden = !live;
  $('terminal').hidden = !t;
  $('show-review').hidden = !row;
  $('show-review').classList.toggle('attention',row?.status === 'waiting');
  put('task-title', row ?
    `${icon('thread')}<h2 class="truncate">${esc(row.prompt.split('\n')[0])}</h2>${statusTag(row.status)}`
    : `${icon('edit')}<h2>${tr('新建任务','New task')}</h2>`);
  if (!t) {
    put('result','');
    if (taskId) {
      put('messages', detailError ?
        `<div class="welcome">${icon('alert')}${tr('读取失败','Could not load task')}
          <button class="btn" id="reload-task">${tr('重新加载','Reload')}</button></div>`
        : `<div class="welcome">${icon('loader')}${tr('读取任务…','Loading task…')}</div>`);
    } else {
      put('messages', `<div class="welcome">
        <img src="/deck.svg" width="148" height="81" alt="">
        <h2>${tr('选择任务，或从下方发送','Select a task or send one below')}</h2>
        <p>${tr('演示在内存中运行，不改动文件。','The demo runs in memory and leaves your files untouched.')}</p>
        <button id="run-demo" class="btn">${icon('play',14)}${tr('运行演示','Run demo')}</button>
      </div>`);
    }
    return;
  }
  const demo = t.assistant_id === 'demo' || t.assistant_id === 'files';
  const time = ts => `<time class="mono">${timeOf(ts)}</time>`;
  const summary = {
    queued:tr('已加入队列，等待空闲名额。','Queued for a free slot.'),
    running:tr('正在执行任务。','Working on the task.'),
    waiting:demo ? tr('补丁已生成，等待你确认。','Patch ready for review.') :
      tr('等待启动授权。请核对命令和工作目录。','Check the command and working directory before launch.'),
    completed:t.assistant_id.startsWith('model-') ? tr('模型已回复。','The model has replied.') : t.diff ? tr('任务完成，可查看变更。','Finished. Changes are ready for review.') :
      tr('进程已退出，没有返回统一补丁。','Process finished without a unified patch.'),
    failed:problemText(t.error || tr('任务失败','Task failed')),
    cancelled:tr('任务已停止。','Task stopped.')
  };
  put('messages', `<article class="entry">
      <span class="entry-icon">${icon('user',16)}</span>
      <div class="entry-body">
        <div class="entry-row"><strong>${tr('你','You')}</strong>${time(t.created_at)}
        ${t.parent_id ? `<button class="parent" data-parent="${esc(t.parent_id)}">${icon('branch',13)}${tr('重跑自','From')} #${esc(t.parent_id.slice(0,7))}</button>` : ''}</div>
        <p>${esc(t.prompt)}</p>
      </div>
    </article>
    <article class="entry agent-entry">
      <span class="entry-icon">${agentIcon(t.assistant_id,17)}</span>
      <div class="entry-body">
        <div class="entry-row"><strong>${esc(agentName(t.assistant_id))}</strong>
        ${t.started_at ? time(t.started_at) : ''}</div>
        <p class="${t.status === 'failed' ? 'error' : ''}">${esc(summary[t.status])}</p>
      </div>
    </article>`);

  const logs = $('logs');
  const previousY = logs.scrollTop;
  const lines = t.logs.map(log=>`<div class="log-line">${time(log.ts)}<span>${esc(eventText(t,log.message))}</span></div>`).join('');
  put('logs', lines || `<div class="muted">${tr('等待输出…','Waiting for output…')}</div>`);
  logs.scrollTop = following ? logs.scrollHeight : previousY;
  $('line-count').textContent = tr(t.logs.length+' 行',t.logs.length === 1 ? '1 line' : t.logs.length+' lines');
  syncLogTools();
  const elapsed = !t.started_at ? '' : t.finished_at ? duration(t.finished_at-t.started_at) :
    `<span data-start="${t.started_at}"></span>`;
  put('result', `<span class="mono">#${esc(t.id.slice(0,8))}</span>
    ${elapsed ? `<span class="run-time">${icon('clock',13)}${elapsed}</span>` : ''}
    ${t.status === 'waiting' || t.diff ? `<button id="jump-review">${t.status === 'waiting' ?
        tr('查看审批','Review request') : tr('查看变更','View diff')}${icon('forward',14)}</button>` : ''}`);
  tick();
}
function syncLogTools() {
  const full = $('workspace').classList.contains('expanded');
  tool('expand-log',full ? 'collapse':'expand',full ? tr('还原日志','Restore log') : tr('放大日志','Expand log'),14);
  $('follow').setAttribute('aria-pressed',String(following));
  tool('follow','arrow-down',following ? tr('暂停跟随','Pause auto-scroll') : tr('跟随输出','Follow output'),15);
}
function render() {
  if (!state) return;
  Chat.notify();
  $('app').hidden = !Chat.advanced;
  $('chat').hidden = Chat.advanced;
  if (!Chat.advanced) {
    if (dialogMode === 'usage') put('content',Review.usage(state));
    if (dialogMode === 'parallel') renderMonitor();
    Chat.render(); tick(); return;
  }
  const approvals = state.approvals.length;
  const tasks = state.tasks;
  const slots = tasks.filter(active).length;
  document.title = (approvals ? '('+approvals+') ' : '') + (state.project || '指挥台') + ' · AgentDeck';
  $('app').dataset.view = view;
  const projectName = state.active==='default' ? state.project : state.workspaces.find(w=>w.id===state.active)?.name;
  put('project',icon('folder',15)+'<span class="truncate">'+esc(projectName || tr('本地工作区','Local workspace'))+'</span>');
  put('inbox',icon('review')+`<span>${tr('审批','Review')}</span><b>${approvals}</b>`);
  $('inbox').classList.toggle('attention',approvals>0);
  put('monitor',icon('activity')+`<span>${tr('并行视图','Parallel')}</span>`);
  put('statusbar',`<button data-open="monitor">${icon('activity',14)}${tr('并发','Active')} ${slots}/${state.concurrency}</button>
    ${['queued','running','waiting','completed','failed'].map(key=>`<span>${statusName(key)} ${tasks.filter(t=>t.status===key).length}</span>`).join('')}
    <div class="spacer"></div>
    <button data-open="settings">${icon('shield',13)}${tr('审批超时','Approval limit')} ${duration(state.approval_timeout)}</button>
    <span class="mono">v${esc(state.version)}</span>`);
  Sidebar.render(state,taskId);
  renderThread();
  Review.render(state,detail);
  Mobile.render(state,view);
  $('usage').hidden = view !== 'usage' || !isMobile();
  if (!$('usage').hidden) put('usage',Review.usage(state));
  if (dialogMode === 'usage') put('content',Review.usage(state));
  if (dialogMode === 'parallel') renderMonitor();
  syncComposer();
  tick();
}
function syncComposer() {
  const picker = $('agent');
  const prev = picker.value;
  put('agent', state.assistants.map(a => {
    const suffix = !a.installed ? tr('未安装','Missing') : !a.enabled ? tr('未启用','Disabled') : '';
    return `<option value="${esc(a.id)}" ${available(a) ? '' : 'disabled'}>${esc(agentName(a.id))}${suffix ? ' · '+suffix : ''}</option>`;
  }).join(''));
  if (prev && state.assistants.some(a=>a.id===prev && available(a))) picker.value = prev;
  const demo = picker.value === 'demo';
  put('picker-label',agentIcon(picker.value,16)+esc(agentName(picker.value))+icon('chevron-down',13));
  $('templates').hidden = false;
  $('send').disabled = busy || !$('prompt').value.trim();
  $('chars').hidden = $('prompt').value.length < 3500;
  $('chars').textContent = $('prompt').value.length + '/4000';
  put('compose-hint',demo ?
    tr('演示模式 · 不写入磁盘','Demo · No disk writes') :
    picker.value.startsWith('model-') ? tr('直接发送给模型 · 可能计费','Sends to the model · May incur fees') :
    picker.value === 'files' ? tr('首行文件名，余行完整正文 · 批准后写入','Filename on first line, then contents · Writes after approval') :
    tr('真实 CLI · 批准后可修改文件或产生费用','Local CLI · May edit files or incur charges after approval'));
  $('compose-hint').classList.toggle('attention',!demo);
}
function resizePrompt() {
  const input = $('prompt');
  input.style.height = 'auto';
  if (input.scrollHeight) input.style.height = input.scrollHeight+'px';
}
function closeDialog() {
  if (sheet.open) sheet.close();
  dialogMode = '';
  put('content','');
  put('actions','');
  $('sheet-error').hidden = true;
}
function dialog(mode,title,body,actions='') {
  dialogMode = mode;
  sheet.dataset.mode = mode;
  $('sheet-title').textContent = title;
  put('content',body);
  put('actions',actions);
  $('sheet-error').hidden = true;
  if (!sheet.open) sheet.showModal();
  $('content').scrollTop = 0;
}
function showUsage() {
  dialog('usage',tr('用量统计','Usage'),Review.usage(state));
}
function showAgents() {
  dialog('agents',tr('本机助手','Assistants'),`<div class="agents-list">
    ${state.assistants.map(a=>`<div class="agent-item">${agentIcon(a.id,18)}<strong>${esc(agentName(a.id))}</strong>
      <span class="spacer"></span>${available(a) ?
        `<button class="btn" data-choose="${esc(a.id)}">${icon('plus',14)}${tr('新建任务','New task')}</button>` :
        !a.installed ? tr('未安装','Not installed') : tr('未启用','Disabled')}</div>`).join('')}
    </div>
    <p>${tr('在项目目录用 <code>--enable-cli</code> 启用本机助手。用 <code>--config</code> 指定命令配置。','Start in the project directory with <code>--enable-cli</code>. Use <code>--config</code> to set commands.')}</p>
    <p>${tr('审批只控制进程启动。请保留 CLI 自带的权限检查。','Approval permits a process to start. Keep each CLI’s own permission checks enabled.')}</p>`);
}
function openSettings() {
  dialog('settings',tr('设置与连接','Settings'),`
    <label class="setting">${icon('globe')}${tr('界面语言','Language')}<span class="spacer"></span>
      <select id="language"><option value="zh-CN">简体中文</option><option value="en">English</option></select>
    </label>
    <div class="setting">${icon('link')}${esc(location.host)}<span class="spacer"></span>${location.protocol === 'https:'?'HTTPS':'HTTP'}</div>
    <div class="setting">${icon('clock')}${tr('审批时限','Approval limit')}<span class="spacer"></span>${state.approval_timeout} s</div>
    <button class="setting" data-open="monitor">${icon('activity')}${tr('并行视图','Parallel view')}<span class="spacer"></span>${icon('chevron-right',14)}</button>
    <button class="setting" data-open="agents">${icon('agents')}${tr('本机助手','Assistants')}<span class="spacer"></span>${icon('chevron-right',14)}</button>
    <p>${tr('持有链接的人可以派发和批准任务。仅在可信网络中使用，HTTP 未加密。要让旧链接失效，请重启服务。','Anyone with the link can submit and approve tasks. Use a trusted network. HTTP is unencrypted. Restart the server to revoke the link.')}</p>
    <p>${tr('密钥请填在模型设置里。任务、日志和补丁会尝试脱敏。','Keep secrets out of tasks. Redaction is best effort.')}</p>
    <p>${tr('在浏览器菜单中选择“添加到主屏幕”。完整安装需要可信 HTTPS 或本机回环地址。','Use Add to Home Screen in your browser menu. Installation requires trusted HTTPS or localhost.')}</p>`,
    `<span class="mono muted">v${esc(state.version)}</span><span class="spacer"></span>
    <button id="disconnect" class="btn danger">${icon('unlink',14)}${tr('断开此标签页','Disconnect tab')}</button>`);
  $('language').value=lang;
  $('language').onchange = event => {
    setLanguage(event.target.value);
    openSettings();
  };
  $('disconnect').onclick = () => disconnect(tr('已断开，电脑上的任务仍在运行。','Disconnected. Tasks continue on the computer.'));
  $('content').insertAdjacentHTML('beforeend', Panels.settingsLinks());
}
function showExamples() { return Panels.templates(); }
function showMonitor() {
  dialog('parallel',tr('并行视图','Parallel view'),'');
  renderMonitor();
}
function renderMonitor() {
  const running = state.tasks.filter(active).reverse();
  const queued = state.tasks.filter(t=>t.status==='queued');
  put('content', `<div class="monitor-summary">${tr('并发','Active')} ${running.length}/${state.concurrency}　${tr('待办','Queued')} ${queued.length}</div>
    <div class="monitors">${running.map(t=>
      `<button class="monitor-task" data-target="${esc(t.id)}">
        <span class="monitor-title">${agentIcon(t.assistant_id)}${esc(agentName(t.assistant_id))}<span class="spacer"></span>${statusTag(t.status)}</span>
        <strong class="truncate">${esc(t.prompt)}</strong>
        <span class="monitor-log">${(state.tails?.[t.id] || []).map(l=>
          `<span class="truncate"><time>${timeOf(l.ts)}</time> ${esc(eventText(t,l.message))}</span>`).join('')}</span>
      </button>`).join('')}</div>
    ${!running.length ? `<p class="empty">${tr('暂无运行中的任务。','No active tasks.')}</p>` : ''}
    ${queued.reverse().map(t=>`<button class="setting" data-target="${esc(t.id)}">${agentIcon(t.assistant_id)}
      <span class="truncate">${esc(t.prompt)}</span><span class="spacer"></span>${statusTag(t.status)}</button>`).join('')}`);
}

function setLanguage(code) {
  lang = code === 'en' ? 'en' : 'zh-CN';
  document.documentElement.lang = lang;
  try { localStorage.setItem('agentdeck.language',lang); } catch {}
  $('pair-language').textContent = tr('English','中文');
  $('pair-title').textContent = tr('连接电脑','Connect to your computer');
  $('pair-help').textContent = tr('同一局域网内，扫描终端二维码，或粘贴完整链接。','On the same network, scan the terminal QR code or paste the pairing link.');
  $('link').textContent = tr('连接','Connect');
  $('key').placeholder = tr('终端链接或令牌','Pairing link or token');
  label('key',$('key').placeholder);
  put('back-chat',icon('chat',16)+tr('消息模式','Chats'));
  put('home',icon('brand',21)+'AgentDeck');
  put('review-back',icon('back',14)+tr('返回详情','Back to thread'));
  label('monitor',tr('并行视图','Parallel view'));
  label('connection',tr('连接信息','Connection details'));
  label('inbox',tr('查看审批','Review requests'));
  label('review',tr('变更与审批','Review'));
  label('usage',tr('用量','Usage'));
  label('split-left',tr('调整任务栏宽度','Resize task list'));
  label('split-right',tr('调整审查栏宽度','Resize review'));
  tool('settings','settings',tr('设置','Settings'),17);
  tool('show-usage','usage',tr('用量统计','Usage'),17);
  tool('show-agents','agents',tr('本机助手','Assistants'),17);
  tool('close','close',tr('关闭','Close'),17);
  tool('stop','stop',tr('停止任务','Stop task'));
  tool('retry','retry',tr('重新运行','Run again'));
  tool('delete','trash',tr('删除记录','Delete task'));
  tool('copy-log','copy',tr('复制日志','Copy log'),14);
  tool('templates','list',tr('任务模板','Templates'),16);
  put('show-review',icon('panel-right',15)+tr('审查','Review'));
  put('log-title',icon('terminal',15)+tr('运行日志','Output'));
  label('logs',tr('运行日志','Output'));
  $('prompt').placeholder=tr('描述一个新任务…','Describe a new task…');
  label('prompt',tr('任务内容','Task prompt'));
  label('agent',tr('选择助手','Choose assistant'));
  label('send',tr('发送','Send'));
  put('send','<span>'+tr('发送','Send')+'</span>'+icon('arrow-up',15));
  put('shortcut','<kbd>'+mod+'</kbd><kbd>↵</kbd>');
  if (state) {
    displayConnection(session?.connected ? tr('已连接','Connected') : tr('连接中','Connecting'));
    render();
  }
}

// Keep independent preferred widths across resizes. When space runs out, the
// review pane shares the right column with the thread instead of squeezing it.
function splitters() {
  const desk = $('desk');
  const left = $('split-left'), right = $('split-right');
  const prefs = {};
  for (const key of ['left','right']) {
    try { prefs[key] = Number(localStorage.getItem('agentdeck.'+key)); } catch {}
  }
  function layout() {
    const width = window.innerWidth;
    const maxLeft = Math.min(440, Math.floor(width * (desktop.matches ? .29 : .41)));
    const l = Math.round(Math.max(224,Math.min(maxLeft,prefs.left || Math.max(260,width*.205))));
    const maxRight = Math.min(660,width-l-412);
    const r = Math.round(Math.max(312,Math.min(maxRight,prefs.right || width*.285)));
    for (const [key,el,value,min,max] of [['left',left,l,224,maxLeft],['right',right,r,312,maxRight]]) {
      desk.style.setProperty('--'+key,value+'px');
      el.setAttribute('aria-valuemin',min);
      el.setAttribute('aria-valuemax',Math.max(min,max));
      el.setAttribute('aria-valuenow',value);
    }
  }
  for (const [key,el,sign] of [['left',left,1],['right',right,-1]]) {
    const save = () => {
      try { localStorage.setItem('agentdeck.'+key,String(prefs[key] || 0)); } catch {}
    };
    const set = value => {
      prefs[key] = value;
      layout();
      prefs[key] = Number(el.getAttribute('aria-valuenow'));
    };
    let start, at;
    el.onpointerdown = e => {
      if (e.button !== 0) return;
      el.setPointerCapture(e.pointerId);
      start = e.clientX;
      at = Number(el.getAttribute('aria-valuenow'));
      desk.classList.add('resizing');
    };
    el.onpointermove = e => {
      if (el.hasPointerCapture(e.pointerId)) set(at + sign*(e.clientX-start));
    };
    el.onlostpointercapture = () => { desk.classList.remove('resizing'); save(); };
    el.ondblclick = () => { prefs[key] = 0; layout(); save(); };
    el.onkeydown = e => {
      if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
      e.preventDefault();
      set(Number(el.getAttribute('aria-valuenow'))+sign*(e.key==='ArrowRight'?12:-12));
      save();
    };
  }
  window.addEventListener('resize',layout);
  layout();
}
function init() {
  Chat.init();
  navigator.serviceWorker?.addEventListener('message', e=>{
    if (state && e.data?.open==='approvals') Panels.open('inbox');
  });
  setLanguage(lang);
  splitters();
  $('pair-language').onclick = () => setLanguage(tr('en','zh-CN'));
  $('pair').onsubmit = e => {
    e.preventDefault();
    const raw = $('key').value.trim();
    const token = raw.includes('#') ? new URLSearchParams(raw.split('#')[1]).get('token') : raw;
    if (!token || !/^[A-Za-z0-9._~-]+$/.test(token)) {
      $('connection-message').textContent = tr('请粘贴完整链接或令牌。','Paste the full link or token.');
      return;
    }
    connect(token);
  };
  $('back-chat').onclick = () => Chat.switchMode(false);
  $('home').onclick = () => navigate(isMobile()?'tasks':'thread');
  $('settings').onclick = $('connection').onclick = openSettings;
  $('show-agents').onclick = showAgents;
  $('show-usage').onclick = showUsage;
  $('monitor').onclick = showMonitor;
  $('inbox').onclick = inbox;
  $('show-review').onclick = () => navigate('review');
  $('review-back').onclick = () => navigate('thread');
  $('close').onclick = closeDialog;
  sheet.oncancel = e => { e.preventDefault(); closeDialog(); };
  sheet.onclick = e => {
    if (e.target !== sheet) return;
    const r = sheet.getBoundingClientRect();
    if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) closeDialog();
  };
  document.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b || !state) return;
    const {open,template,choose,target,parent} = b.dataset;
    if (open === 'settings') openSettings();
    if (open === 'monitor') showMonitor();
    if (open === 'agents') showAgents();
    if (target || parent) openTask(target || parent);
    if (choose) newTask(choose);
    if (template != null) {
      closeDialog();
      $('prompt').value = examples()[Number(template)];
      resizePrompt();
      syncComposer();
      $('prompt').focus();
    }
    if (b.dataset.templatePrompt !== undefined) {
      closeDialog();
      if (!Chat.advanced) return Chat.fill(b.dataset.templatePrompt);
      $('prompt').value = b.dataset.templatePrompt;
      resizePrompt();
      syncComposer();
      $('prompt').focus();
    }
    if (b.id === 'run-demo') runDemo();
    if (b.id === 'reload-task') refresh(0);
    if (b.id === 'jump-review') {
      if (!desktop.matches) navigate('review');
      else {
        $('review').querySelector('.review-body')?.scrollTo(0,0);
        $('review').focus();
      }
    }
  });
  $('composer').onsubmit = e => {
    e.preventDefault();
    sendTask($('agent').value,$('prompt').value,true);
  };
  $('prompt').oninput = () => { resizePrompt(); syncComposer(); };
  $('agent').onchange = syncComposer;
  $('templates').onclick = showExamples;
  $('retry').onclick = () => retryTask(taskId);
  $('stop').onclick = () => taskAction(taskId,'cancel');
  $('delete').onclick = () => taskAction(taskId,'delete');
  $('copy-log').onclick = () => {
    if (detail) copyText(detail.logs.map(log=>timeOf(log.ts)+'  '+log.message).join('\n'));
  };
  $('expand-log').onclick = () => {
    $('workspace').classList.toggle('expanded');
    syncLogTools();
    if (following) $('logs').scrollTop = $('logs').scrollHeight;
  };
  $('follow').onclick = () => {
    following = !following;
    if (following) $('logs').scrollTop = $('logs').scrollHeight;
    syncLogTools();
  };
  $('logs').onscroll = e => {
    const area = e.currentTarget;
    if (!area.clientHeight) return;
    const atBottom = area.scrollHeight - area.scrollTop - area.clientHeight < 12;
    if (following !== atBottom) { following = atBottom; syncLogTools(); }
  };
  document.addEventListener('keydown',e=>{
    if (!state || sheet.open || e.isComposing) return;
    if (e.key === 'Escape' && $('workspace').classList.contains('expanded')) $('expand-log').click();
    if (!(e.metaKey || e.ctrlKey) || e.repeat) return;
    if (e.key === 'Enter' && e.target === $('prompt')) {
      e.preventDefault();
      if (!$('send').disabled) $('composer').requestSubmit();
    } else if (e.key.toLowerCase()==='k') {
      e.preventDefault(); if (Chat.advanced) Sidebar.focusSearch(); else Panels.commands();
    } else if (e.altKey && e.code==='KeyN') {
      e.preventDefault(); newTask();
    }
  });
  for (const media of [phone,desktop]) media.addEventListener('change',()=>{
    if (!state) return;
    if (!desktop.matches && Chat.advanced) Chat.switchMode(false);
    if (!Chat.advanced) return;
    const next = isMobile() ? (taskId || $('prompt').value ? 'thread' : 'tasks') : 'thread';
    navigate(next,false);
    resizePrompt();
  });
  window.addEventListener('popstate',e=>{
    if (!state || !e.state) return;
    if (!Chat.advanced) return Chat.pop(e.state);
    const {id, view:next} = e.state;
    if (state.tasks.some(t=>t.id===id)) selectTask(id);
    if (['tasks','thread','review','usage'].includes(next)) navigate(next,false);
  });
  window.addEventListener('hashchange',()=>{
    const token = takeFragment();
    if (token) connect(token);
  });
  document.addEventListener('visibilitychange',()=>{ if (!document.hidden) refresh(0); });
  window.addEventListener('online',()=>refresh(0));
  setInterval(tick,1000);
  let key = takeFragment();
  if (!key) try { key = sessionStorage.getItem('agentdeck.token'); } catch {}
  connect(key);
  if (window.isSecureContext && 'serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(()=>{});
}
init();
