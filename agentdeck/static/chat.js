'use strict';

// The queue remains authoritative. Each chat groups its own turns, not all
// requests ever submitted to an assistant.
const Chat = (() => {
  let advanced = false, tab = 'chats', inThread = false, current, turns = [];
  let generation = 0, alerts, catalog = [], loading = false;
  const drafts = new Map();
  const key = t => [t.workspace_id,t.assistant_id,t.chat_id,t.profile_id || ''].join('/');
  const agent = id => state.assistants.find(a => a.id === id);
  const latest = () => turns.at(-1);
  const uuid = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
  const workspace = () => state.workspaces.find(w=>w.id === state.active);
  const isHosted = id => id.startsWith('model-');
  function avatar(id,size=48) {
    const name = id.replace(/^model-/,'');
    const symbol = {demo:'demo',files:'folder',inbox:'review',help:'book',me:'user',user:'user',
      codex:'codex',claude:'spark',gemini:'spark',openai:'layers',ollama:'terminal',custom:'link',
      deepseek:'activity',glm:'hash',grok:'bolt',qwen:'spark',kimi:'branch',doubao:'chat',minimax:'activity'}[name] || 'agents';
    return `<span class="portrait" data-face="${esc(name)}" aria-hidden="true"><svg viewBox="0 0 48 48" width="${size}" height="${size}">
      <rect x="5" y="5" width="38" height="38" rx="11" fill="none"/>
      ${name==='demo' ? '<path fill="white" d="M22 9a4 4 0 0 1 4 0l12 6.8-14 8-14-8z"/><path fill="white" opacity=".68" d="M9 18l14 8v14l-12-7a4 4 0 0 1-2-3z"/><path fill="white" opacity=".9" d="M39 18l-14 8v14l12-7a4 4 0 0 0 2-3z"/>' :
        name==='files' ? '<path fill="white" opacity=".75" d="M7 15q0-3 3-3h10l4 4h13q4 0 4 4v13q0 4-4 4H11q-4 0-4-4z"/><rect x="7" y="19" width="34" height="18" rx="4" fill="white"/>' :
        name==='user'||name==='me' ? '<circle cx="24" cy="18" r="8" fill="white"/><path fill="white" d="M8 42a16 14 0 1 1 32 0z"/>' :
        '<g transform="translate(9 9)">'+icon(symbol,30)+'</g>'}
      </svg></span>`;
  }
  function stamp(ts) {
    const d = new Date(ts*1000);
    return d.toDateString()===new Date(now()*1000).toDateString() ?
      timeOf(ts).slice(0,5) : (d.getMonth()+1)+'/'+d.getDate();
  }
  function desc(id) {
    if (id === 'demo') return tr('试试看，让我给 README 加一段快速开始。','Try adding a quick start to the README.');
    if (id === 'files') return tr('写一份笔记，确认后保存到工作区。','Review a note before saving it locally.');
    if (isHosted(id)) return catalog.find(p=>p.id===id.slice(6))?.model || tr('模型对话','Chat with a model');
    return tr('批准后在本机启动 CLI','Runs locally after approval');
  }
  function row(id, name, preview, attrs, meta='', count=0, selected=false) {
    return `<button type="button" class="chat-row${selected?' chosen':''}" ${attrs}>
      <span class="photo">${avatar(id,49)}${count?'<b>'+count+'</b>':''}</span>
      <span class="row-copy"><span class="row-line"><strong class="truncate">${esc(name)}</strong>
      <time>${esc(meta)}</time></span><span class="subtitle truncate">${preview}</span></span></button>`;
  }
  function list() {
    const seen = new Set(), used = new Set(), rows = [];
    const q = $('chat-search').value.trim().toLowerCase();
    const match = (...values) => values.join(' ').toLowerCase().includes(q);
    const total = state.approvals.length;
    const local = state.tasks.filter(t=>t.workspace_id===state.active);
    const waiting = new Set(state.approvals.map(a=>a.task_id));
    const counts = new Map();
    for(const t of local) if(waiting.has(t.id)) counts.set(key(t),(counts.get(key(t))||0)+1);
    function add(id, t) {
      const name = agentName(id);
      const k = t && key(t);
      if (seen.has(k || id) || !match(name,t?.prompt,desc(id))) return;
      seen.add(k || id); used.add(id);
      const requests = counts.get(k) || 0;
      const flag = requests ? tr('待审批','Review') : t?.status==='failed' && /拒绝/.test(t.error) ?
        tr('已拒绝','Rejected') : t && t.status!=='completed' ? statusName(t.status) : '';
      let summary = t?.prompt || desc(id);
      if (t && id==='files') summary = (t.status==='completed'?tr('已保存 · ','Saved · '):'')+t.prompt.split('\n')[0];
      const preview = (flag ? '<em>['+esc(flag)+'] </em>':'') + esc(summary);
      rows.push(row(id,name,preview,`data-agent-id="${esc(id)}" data-anchor="${esc(t?.id || '')}"`,
        t ? stamp(t.created_at) : '',requests, t ? key(current)===k : current.assistant_id===id));
    }
    for (const t of local) add(t.assistant_id,t);
    for (const a of state.assistants.filter(available)) if (!used.has(a.id)) add(a.id);
    if (match(tr('审批通知','Approvals'))) rows.push(row('inbox',tr('审批通知','Approvals'),
      total ? tr('有 '+total+' 项操作需要你确认','Review '+total+' pending actions') : tr('所有工作区的审批都在这里。','Requests from every workspace.'),'data-action="inbox"',total ? tr('待处理','Pending'):''));
    if (match(tr('使用指南','User guide'),'FAQ')) rows.push(row('help',tr('使用指南','User guide'),
      tr('怎么接入模型、用手机连接电脑？','Set up a model or pair your phone.'),'data-action="faq"'));
    return rows.join('') || '<p class="chat-note">'+tr('没有匹配的消息','No matches')+'</p>';
  }
  function agents() {
    const ready = state.assistants.filter(available);
    return '<div class="pref-group">'+Panels.link('providers','layers',tr('模型服务','Model providers'))+'</div>'+
      '<h3 class="group-title">'+tr('可用助手','Available')+'</h3>'+
      ready.map(a=>row(a.id,agentName(a.id),esc(desc(a.id)),`data-agent-id="${esc(a.id)}"`)).join('')+
      '<h3 class="group-title">'+tr('本机命令行','Local CLI')+'</h3>'+
      state.assistants.filter(a=>!a.demo&&!isHosted(a.id)&&a.id!=='files'&&!available(a)).map(a=>
        row(a.id,a.name,a.installed?tr('未启用','Disabled'):tr('未安装','Not installed'),'data-action="cli"')).join('')+
      '<h3 class="group-title">'+tr('添加模型','Add a model')+'</h3>'+
      catalog.filter(p=>!p.configured).map(p=>row('model-'+p.id,p.name,esc(p.default_model||'OpenAI API'),`data-edit="${esc(p.id)}"`)).join('');
  }
  function me() {
    const l = Panels.link;
    return `<div class="me-head">${avatar('me',58)}<div><strong>${esc(state.project || 'AgentDeck')}</strong><span>${esc(location.host)}</span></div></div>
      <div class="pref-group">${l('workspaces','folder',tr('工作区','Workspace'),workspace()?.name)}
      ${l('usage','usage',tr('用量统计','Usage'))}${l('templates','list',tr('任务模板','Templates'))}</div>
      <div class="pref-group">${l('remote','qr',tr('远程连接','Pair a device'))}
      ${l('notify','bell',tr('通知','Notifications'),Panels.noticeLabel())}
      ${desktop.matches?l('advanced','desk',tr('高级模式','Advanced mode')):''}</div>
      <div class="pref-group">${l('faq','book',tr('使用指南','User guide'))}${l('settings','settings',tr('设置','Settings'))}</div>
      <p class="chat-note">AgentDeck · v${esc(state.version)}</p>`;
  }
  function renderIndex() {
    $('chat').dataset.tab = tab;
    $('chat').classList.toggle('in-thread',inThread);
    const titles = {chats:tr('消息','Chats'),agents:tr('助手','Assistants'),me:tr('我','Me')};
    const glyph = {chats:'chat',agents:'agents',me:'user'};
    for (const button of $('chat-nav').querySelectorAll('button')) {
      const name = button.dataset.tab;
      button.setAttribute('aria-current',tab===name?'page':'false');
      const markup = icon(glyph[name],25)+'<span>'+titles[name]+'</span>';
      if (button._markup!==markup) { button.innerHTML=markup; button._markup=markup; }
    }
    put('chat-brand',tab==='chats'?'AgentDeck':titles[tab]);
    $('chat-online').hidden = $('chat-searchbox').hidden = tab!=='chats';
    $('chat-new').hidden = tab==='me';
    tool('chat-new','plus-circle',tr('新建对话','New chat'),27);
    $('chat-search').placeholder=tr('搜索消息或助手','Search chats or assistants');
    label('chat-search',$('chat-search').placeholder);
    put('chat-rows',tab==='chats'?list():tab==='agents'?agents():me());
  }
  function connection(text) {
    const dot = $('chat-online');
    dot.title = text;
    dot.setAttribute('aria-label',text);
    dot.classList.toggle('live',!!session?.connected && text===tr('已连接','Connected'));
  }
  function welcome(id) {
    const file = id==='files', demo = id==='demo';
    const text = file ? tr('第一行写文件名，换行写完整正文。批准后才会保存到当前工作区。','Enter a filename, then the entire file on the next lines. Review before saving.') :
      demo ? tr('我可以模拟一次代码变更。选个例子，看看审批是怎么工作的。','Try a sample change and review it before approval.') :
      isHosted(id) ? tr('消息将发给所选模型，可能产生费用。当前话题会携带最近的已完成问答。','This model receives recent completed turns in this chat. Fees may apply.') :
      tr('每条消息会请求启动一次本机命令。批准前请核对命令和目录。','Each request launches a local command after approval. Review the command and folder.');
    return `<div class="chat-welcome">${avatar(id,65)}<h2>${esc(agentName(id))}</h2><p>${text}</p>
      ${demo ? examples().map((x,i)=>`<button data-example="${i}">${esc(x)}${icon('forward')}</button>`).join('') :
        file? `<button data-example="file">${tr('试写一份笔记','Try a note')}${icon('forward')}</button>` : ''}</div>`;
  }
  function changes(t) {
    const patch = t.diff || t.preview_diff;
    if (!patch) return '';
    const file = patch.split('\n')[1]?.replace(/^\+\+\+ (b\/)?/,'') || 'Diff';
    const lines = patch.split('\n').slice(2);
    return `<button class="patch-link" data-diff="${esc(t.id)}">${icon('file',18)}
      <span class="truncate">${esc(file)}</span><b>+${lines.filter(l=>l.startsWith('+')).length}</b>
      <i>−${lines.filter(l=>l.startsWith('-')).length}</i>${icon('chevron-right',16)}</button>`;
  }
  function approval(t,a) {
    return `<section class="chat-approval">
      <div class="approval-head">${icon('review',19)}<strong>${tr('等待审批','Approval needed')}</strong>
      <time data-until="${Number(a.expires_at)}"></time></div>
      ${t.assistant_id==='demo' ? '<p>'+tr('模拟应用以下变更，不会改动本机文件。','Apply the preview in memory. No files will change.')+'</p>' : Review.approvalText(a)}
      ${changes(t)}
      <div class="decision-buttons">
        <button data-choice="reject" data-id="${esc(a.id)}">${tr('拒绝','Reject')}</button>
        <button data-choice="approve" data-id="${esc(a.id)}">${tr('批准','Approve')}</button>
      </div></section>`;
  }
  function reply(t) {
    const lines = t.logs.map(l=>eventText(t,l.message));
    let text = '';
    if (isHosted(t.assistant_id)) {
      if (lines[0]?.startsWith('连接模型 ·')) lines.shift();
      if (lines.at(-1)==='模型响应结束') lines.pop();
      text = lines.join('');
    } else if (t.assistant_id==='demo') {
      const file = (t.preview_diff || t.diff)?.split('\n')[0]?.slice(6);
      if (t.status==='completed') text = tr('已模拟应用变更。你可以打开下面的文件查看差异。','Simulated the change. Open the file to view the diff.');
      else if (t.status==='waiting') {
        text = lines[2] || tr('已生成 '+file+' 的修改方案。','The changes to '+file+' are ready.');
        if (file==='README.md') text=tr('我会在 README.md 里补上启动命令和手机连接步骤。','I’ll add the startup command and phone pairing steps to README.md.');
      } else text = lines.slice(-2).join('\n');
    } else text = lines.join('\n');
    if (t.status==='cancelled') text = tr('已停止','Stopped');
    if (t.status==='failed') text = problemText(t.error || tr('任务失败','Failed'));
    if (!text) text = t.status==='queued' ? tr('正在排队…','Queued…') :
      t.status==='waiting' ? tr('请核对下面的操作。','Review the action below.') :
      t.status==='completed' ? tr('已完成','Done') : tr('正在处理…','Working…');
    return text;
  }
  function turn(t) {
    const a = t.approvals.find(a=>a.status==='pending');
    const rejected = t.approvals.some(a=>a.status==='rejected');
    const approved = t.approvals.some(a=>a.status==='approved');
    return `<article class="turn" data-turn="${esc(t.id)}">
      <time class="turn-time">${stamp(t.created_at)}</time>
      <div class="bubble-row outgoing">${avatar('user',38)}<div class="bubble">${esc(t.prompt)}</div></div>
      <div class="bubble-row incoming">${avatar(t.assistant_id,38)}
        <div class="response"><div class="bubble reply-text ${t.status==='running'?'streaming':''}${t.status==='failed'&&!rejected?' error':''}">${esc(reply(t))}</div>
        ${a?approval(t,a):changes(t)}
        ${t.truncated?'<button class="link-button" data-full="'+esc(t.id)+'">'+tr('显示完整输出','Show full output')+'</button>':''}
        <div class="turn-tools">
        ${approved?'<span>'+icon('check-circle',14)+tr('已批准','Approved')+'</span>':''}
        ${rejected?'<span>'+tr('已拒绝','Rejected')+'</span>':''}
        ${!pending(t)?`<button data-copy="${esc(t.id)}">${icon('copy',14)}${tr('复制','Copy')}</button>` : ''}
        ${pending(t)&&!a?`<button data-stop="${esc(t.id)}">${icon('stop',14)}${tr('停止','Stop')}</button>`:''}
        ${t.status==='failed'?`<button data-retry="${esc(t.id)}">${icon('retry',14)}${tr('重试','Retry')}</button>`:''}
        </div></div>
      </div></article>`;
  }
  function renderLog() {
    const log = $('chat-log');
    const bottom = log.scrollHeight-log.clientHeight-log.scrollTop < 85;
    const html = turns.length ? turns.map(turn).join('') : loading ?
      '<p class="chat-note">'+tr('正在读取消息…','Loading…')+'</p>' : welcome(current.assistant_id);
    const changed = log._key!==key(current) || log._last!==latest()?.id;
    log._key=key(current); log._last=latest()?.id;
    put('chat-log',html);
    if (changed || bottom || (inThread && !log._shown)) log.scrollTop = log.scrollHeight;
    log._shown=inThread;
    tick();
  }
  function compose() {
    const input = $('chat-input');
    const a = agent(current.assistant_id);
    const stale = isHosted(current.assistant_id) && current.profile_id !== a?.profile_id;
    const blocked = !a || !available(a) || stale;
    input.disabled = blocked;
    input.placeholder = stale ? tr('配置已变，请新建对话','Profile changed. Start a new chat.') : blocked ? tr('助手未启用','Assistant unavailable') : a.id==='files' ?
      tr('文件名，换行写正文','Filename, then contents') : tr('输入消息','Message');
    $('chat-send').disabled = !input.value.trim() || busy || blocked ||
      (isHosted(current.assistant_id) && !!latest() && pending(latest()));
    label('chat-input',input.placeholder);
    if (document.activeElement===input || !input.value) {
      input.style.height='auto';
      if (input.scrollHeight) input.style.height=input.scrollHeight+'px';
    }
  }
  function renderChat() {
    if (!current) return;
    const id = current.assistant_id;
    const live = latest() && pending(latest());
    const info = live ? statusName(latest().status) : id==='demo' ? tr('演示模式 · 不写入磁盘','Demo · No files changed') :
      id==='files' ? tr('批准后写入','Writes on approval') : desc(id);
    const w = state.workspaces.find(w=>w.id===current.workspace_id);
    put('chat-title',avatar(id,38)+'<div><strong class="truncate">'+esc(agentName(id))+'</strong><small class="truncate">'+
      esc(info)+(w?.id!=='default' ? ' · '+esc(w?.name):'')+'</small></div>');
    tool('chat-more','more',tr('对话选项','Chat options'),24);
    tool('chat-back','chevron-left',tr('返回消息','Back to chats'),26);
    tool('chat-plus',$('plus-menu').hidden?'plus-circle':'close',tr('更多功能','More actions'),30);
    tool('chat-send','send',tr('发送','Send'),21);
    put('plus-menu',Panels.plus());
    renderLog(); compose();
  }
  function renderChatMode() {
    if (!current) return;
    renderIndex(); renderChat();
  }
  async function update() {
    const token = ++generation;
    if (!current || advanced) return;
    const t = state.tasks.find(t=>key(t)===key(current));
    if (!t) {
      if (current.id) { turns=[]; current.id=''; loading=false; renderChat(); }
      return;
    }
    const result = await request('tasks/'+t.id+'/conversation');
    // Older pending requests must remain reachable even if newer turns fill
    // the normal history window.
    const pendingIds = new Set(state?.approvals.map(a=>a.task_id));
    const missing = state?.tasks.filter(item=>pendingIds.has(item.id) && key(item)===key(t)
      && !result.tasks.some(shown=>shown.id===item.id)) || [];
    for (const item of missing) {
      if (generation!==token || advanced || !session) return;
      result.tasks.unshift(await request('tasks/'+item.id));
    }
    if (generation!==token || advanced || !session) return;
    const focus=loading && current.status==='waiting' ? current.id : null;
    current.id=t.id;
    turns = result.tasks;
    loading = false;
    renderChat();
    if (focus) $('chat-log').querySelector('[data-turn="'+focus+'"]')?.scrollIntoView({block:'center'});
  }
  function plus(open) {
    $('plus-menu').hidden=!open;
    $('chat-plus').setAttribute('aria-expanded',String(open));
    tool('chat-plus',open?'close':'plus-circle',tr('更多功能','More actions'),30);
    if(open) $('chat-input').blur();
  }
  function choose(t) {
    generation++;
    current = {...t};
    turns = []; loading=!!t.id;
    $('chat-input').value=drafts.get(key(t))||'';
    plus(false);
  }
  function start(id='demo',anchor=null,fresh=false) {
    if (!state) return;
    closeDialog();
    if (advanced) switchMode(false);
    const existing = !fresh && state.tasks.find(t=>t.assistant_id===id && t.workspace_id===state.active && (!isHosted(id) || t.profile_id===agent(id)?.profile_id));
    const t = anchor || existing || {assistant_id:id,workspace_id:state.active,chat_id:fresh?uuid():'default',profile_id:agent(id)?.profile_id};
    if (!current || key(t)!==key(current)) choose(t);
    const next = {chat:true,anchor:t.id,id,workspace:t.workspace_id,chatId:t.chat_id,profile:t.profile_id};
    if (isMobile() && !inThread) history.pushState(next,'',location.pathname);
    else history.replaceState(next,'',location.pathname);
    inThread=true; tab='chats';
    renderChatMode();
    if (anchor?.id) requestAnimationFrame(()=>{
      const item = $('chat-log').querySelector('[data-turn="'+anchor.id+'"]');
      if (item && anchor.status==='waiting') item.scrollIntoView({block:'center'});
    });
    refresh(0);
  }
  function openById(id) {
    const t = state.tasks.find(item=>item.id===id);
    if (t) start(t.assistant_id,t);
    else {
      const owner = session;
      request('tasks/'+encodeURIComponent(id)).then(task=>{
        if(session===owner) start(task.assistant_id,task);
      }).catch(e=>feedback(e.message,true));
    }
  }
  function back() {
    inThread=false; tab='chats'; $('chat-log')._shown=false; closeDialog(); plus(false);
    history.replaceState({chat:false},'',location.pathname);
    renderIndex();
  }
  function pop(data) {
    if (!data.chat) return back();
    const t=state.tasks.find(t=>t.id===data.anchor);
    inThread=true;
    start(data.id,t||{assistant_id:data.id,workspace_id:data.workspace,chat_id:data.chatId,profile_id:data.profile});
  }
  function switchMode(on) {
    if (on && !desktop.matches) return feedback(tr('请将窗口加宽到 1100 像素。','Use a window at least 1100px wide.'));
    advanced=on;
    closeDialog();
    document.documentElement.classList.toggle('light',!on);
    document.querySelector('meta[name=theme-color]').content = on?'#131416':'#f6f7f9';
    if (on) {
      const row=state.tasks.find(t=>key(t)===key(current));
      selectTask(state.approvals[0]?.task_id || row?.id || preferredTask());
      view='thread'; detail=null;
      Sidebar.clearFilters();
    } else {
      const task=state.tasks.find(t=>t.id===taskId);
      if(task) choose(task);
      tab='chats'; inThread=false;
    }
    render(); refresh(0);
  }
  function fill(text) {
    if (!inThread) start(current.assistant_id,current);
    const input=$('chat-input');
    input.value=text; input.focus(); input.dispatchEvent(new Event('input'));
  }
  function submit(e) {
    e.preventDefault();
    if (busy || $('chat-send').disabled) return;
    const t=current, input=$('chat-input'), prompt=input.value;
    const body = {assistant_id:t.assistant_id,prompt,workspace_id:t.workspace_id,chat_id:t.chat_id,profile_id:t.profile_id};
    plus(false);
    mutate('tasks',body,created=>{
      if (drafts.get(key(t))===prompt) drafts.delete(key(t));
      if (current!==t) return;
      if (input.value===prompt) input.value='';
      generation++;
      current = {...t,...created};
      if (!turns.some(x=>x.id===created.id)) turns.push({...created,logs:[],approvals:[]});
      renderChat();
    }).finally(()=>{if(state && !advanced) compose();});
  }
  async function sync() {
    const s=session;
    const [next, data] = await Promise.all([request('state'),request('providers')]);
    if (session!==s) return;
    session.generation++;
    const changed = next.active!==state.active;
    state=next; catalog=data.providers;
    if (changed) workspaceChanged();
    render(); refresh(0);
  }
  function workspaceChanged() {
    const t = state.tasks.find(t=>t.workspace_id===state.active);
    choose(t || {assistant_id:'demo',workspace_id:state.active,chat_id:'default'});
    inThread=false; if(tab!=='me') tab='chats'; $('chat-search').value='';
  }
  function notify() {
    const next = new Set(state.approvals.map(a=>a.id));
    document.title = (next.size?'('+next.size+') ':'')+'AgentDeck';
    if (dialogMode==='inbox') Panels.open('inbox');
    if (alerts) for (const item of state.approvals) if (!alerts.has(item.id)) Panels.notify(item);
    alerts=next;
  }
  function boot() {
    workspaceChanged();
    history.replaceState({chat:false},'',location.pathname);
    request('providers').then(data=>{ catalog=data.providers; if(state&&!advanced) renderIndex(); }).catch(()=>{});
    let intro=true;
    try { intro=localStorage.getItem('agentdeck.guide')!=='1'; } catch {}
    if (intro) Panels.guide();
  }
  function reset() {
    generation++; alerts=null; current=null; turns=[]; catalog=[]; drafts.clear();
    advanced=false; inThread=false; tab='chats'; loading=false;
    document.documentElement.classList.add('light');
    $('chat').hidden=true;
    $('chat-input').value=$('chat-search').value='';
    for (const id of ['chat-rows','chat-log','chat-title']) put(id,'');
  }
  function init() {
    put('rail-logo',icon('brand',27));
    put('search-symbol',icon('search',19));
    put('chat-hotkey',mod+' K');
    $('chat-form').onsubmit=submit;
    $('chat-input').oninput=()=>{ drafts.set(key(current),$('chat-input').value); compose(); };
    $('chat-input').onfocus=()=>plus(false);
    $('chat-input').onkeydown=e=>{
      if (e.key==='Enter' && !e.shiftKey && !e.isComposing && (!isMobile()||e.ctrlKey||e.metaKey)) {
        e.preventDefault(); if(!$('chat-send').disabled) $('chat-form').requestSubmit();
      }
    };
    $('chat-plus').onclick=()=>plus($('plus-menu').hidden);
    $('chat-back').onclick=back;
    $('chat-search').oninput=renderIndex;
    $('chat-nav').onclick=e=>{
      const b=e.target.closest('[data-tab]');
      if (b) { tab=b.dataset.tab; inThread=false; $('chat-rows').scrollTop=0; renderIndex(); }
    };
    $('chat').addEventListener('click',e=>{
      const b=e.target.closest('button');
      if (!b || !state) return;
      const d=b.dataset;
      if (d.agentId) return start(d.agentId,state.tasks.find(t=>t.id===d.anchor));
      if (d.edit) return Connections.edit(d.edit);
      if (d.choice) {
        const task=turns.find(t=>t.approvals.some(a=>a.id===d.id));
        return sendDecision(d.id,d.choice,task);
      }
      if (d.stop) return taskAction(d.stop,'cancel');
      if (d.retry) return retryTask(d.retry);
      if (d.example) return fill(d.example==='file'?tr('笔记.md\n今天的计划\n\n- 完成第一份笔记','note.md\nPlan for today\n\n- Finish my first note'):examples()[Number(d.example)]);
      const t=turns.find(t=>t.id===(d.diff||d.copy||d.full));
      if (t && d.diff) return Panels.diff(t);
      if (t && d.copy) return copyText(reply(t));
      if (t && d.full) request('tasks/'+d.full).then(full=>{
        dialog('full',tr('完整输出','Full output'),'<pre class="full-output">'+esc(reply(full))+'</pre>');
      }).catch(e=>feedback(e.message,true));
    });
    document.addEventListener('click', e=>{
      const b=e.target.closest('button[data-action]');
      if (b && state) { plus(false); Panels.open(b.dataset.action); }
    });
    window.visualViewport?.addEventListener('resize',()=>{
      const vp=window.visualViewport;
      if (vp.scale===1) $('chat').style.height=Math.round(vp.height)+'px';
    });
    window.addEventListener('resize',()=>{if (state&&!advanced) renderIndex();});
  }
  return {init, boot, reset, render:renderChatMode, update, sync, notify, connection, start, openById, pop,
    back, switchMode, fill, avatar, workspaceChanged, get advanced(){return advanced;},
    get current(){return current;},get latest(){return latest();}};
})();
