'use strict';

const Panels = (() => {
  function link(action,glyph,title,aside='') {
    return `<button type="button" class="setting" data-action="${action}">${icon(glyph,20)}
      <span>${esc(title)}</span><span class="spacer"></span><small class="truncate">${esc(aside)}</small>${icon('chevron-right',15)}</button>`;
  }
  function setup() {
    return [
      ['new','chat',tr('新建对话','New chat')],['templates','list',tr('任务模板','Templates')],
      ['file','folder',tr('文件助手','Files')],['workspaces','layers',tr('工作区','Workspace')],
      ['inbox','review',tr('审批通知','Approvals')],['remote','qr',tr('远程连接','Pair a device')],
      ['providers','agents',tr('模型服务','Model providers')],['usage','usage',tr('用量统计','Usage')],
      ['faq','book',tr('使用指南','User guide')],['settings','settings',tr('设置','Settings')]
    ];
  }
  const settingsLinks = () => ['providers','remote','workspaces','faq'].map(id=>link(...setup().find(row=>row[0]===id))).join('');
  function plus() {
    const actions = setup();
    return [actions[1],actions[2],['select','agents',tr('切换助手','Switch')],actions[3],
      actions[4],actions[5],actions[6],actions[7]].map(([key,glyph,title])=>
      `<button data-action="${key}" type="button"><span>${icon(glyph,25)}</span>${title}</button>`).join('');
  }
  function guide(step=0) {
    const pages=[
      ['demo',tr('先发一条消息','Send a message'),tr('打开演示助手，试试「给 README 加一段快速开始」。不用密钥，也不会改动文件。','Open Demo and ask for a quick start in the README. No key or file changes required.')],
      ['inbox',tr('看清变更再批准','Review before approval'),tr('点文件名查看增删的行。批准或拒绝后还要再确认一次，超时自动拒绝。','Tap a filename to inspect the diff. Both choices ask you to confirm. Unanswered requests expire.')],
      ['files',tr('在手机上接着聊','Take your chats with you'),tr('在「助手」里连接模型，在「我」里查看工作区和远程连接。配对链接只给自己用。','Set up models in Assistants. Choose a workspace or pair a device in Me. Keep the pairing link private.')]
    ];
    const [face,title,text]=pages[step];
    dialog('guide',tr('欢迎使用 AgentDeck','Welcome to AgentDeck'),
      `<div class="guide-card">${Chat.avatar(face,72)}<h3>${title}</h3><p>${text}</p>
      <div class="guide-dots">${pages.map((_,i)=>'<i class="'+(i===step?'on':'')+'"></i>').join('')}</div></div>`,
      `<button class="btn" id="guide-back">${step?tr('上一步','Back'):tr('跳过','Skip')}</button>
      <button id="guide-next" class="btn primary">${step===2?tr('进入消息','Open chats'):tr('下一步','Continue')}</button>`);
    try {localStorage.setItem('agentdeck.guide','1');}catch{}
    $('guide-next').onclick=()=>step<2?guide(step+1):closeDialog();
    $('guide-back').onclick=()=>step?guide(step-1):closeDialog();
  }
  function select(fresh) {
    dialog('choose',fresh?tr('新建对话','New chat'):tr('切换助手','Switch assistant'),
      state.assistants.filter(available).map(a=>`<button type="button" class="setting" data-start-chat="${esc(a.id)}">
        ${Chat.avatar(a.id,32)}${esc(agentName(a.id))}<span class="spacer"></span>${icon('chevron-right')}</button>`).join('')+
      link('providers','plus',tr('添加模型','Add a model')));
    for (const b of $('content').querySelectorAll('[data-start-chat]')) b.onclick=()=>Chat.start(b.dataset.startChat,null,fresh);
  }
  function more() {
    const t=Chat.latest;
    dialog('options',agentName(Chat.current.assistant_id),
      link('fresh','plus',tr('新建独立对话','Start a separate chat'))+
      link('select','agents',tr('切换助手','Switch assistant'))+
      (t?link('task','history',tr('最近一次任务','Latest task'),statusName(t.status)):'')+
      (t && !pending(t)?link('delete','trash',tr('删除最近一条记录','Delete latest turn')):'')+
      link('usage','usage',tr('用量统计','Usage'))+
      (desktop.matches?link('advanced','desk',tr('高级模式','Advanced mode')):''));
  }
  function task(t) {
    dialog('task',tr('任务记录','Task record'),'<p class="confirm-prompt">'+esc(t.prompt)+'</p>'+
      '<pre class="full-output">'+esc(t.logs.map(log=>timeOf(log.ts)+'  '+eventText(t,log.message)).join('\n'))+'</pre>'+
      (t.usage?'<p>'+esc(duration(t.usage.duration))+' · '+esc(t.usage.tokens??'—')+' tokens</p>':''));
  }
  function diff(t) {
    const raw=t.diff||t.preview_diff;
    dialog('diff',t.diff?tr('变更 · Diff','Changes · Diff'):tr('变更预览 · Diff','Preview · Diff'),Review.inspect(raw),
      '<button class="btn" id="copy-diff">'+icon('copy')+tr('复制补丁','Copy patch')+'</button>');
    $('copy-diff').onclick=async()=>{if(await copyText(raw)&&$('copy-diff'))$('copy-diff').textContent=tr('已复制','Copied');};
  }
  function inbox() {
    const rows=state.approvals.map(a=>state.tasks.find(t=>t.id===a.task_id)).filter(Boolean);
    const recent=state.tasks.filter(t=>!pending(t) && !t.assistant_id.startsWith('model-')).slice(0,10);
    const entry=t=>`<button class="setting" data-target="${esc(t.id)}">${Chat.avatar(t.assistant_id,32)}
      <span class="truncate">${esc(t.prompt)}</span><span class="spacer"></span>
      ${t.error==='审批已拒绝'?tr('已拒绝','Rejected'):statusTag(t.status)}</button>`;
    const active=rows.map(entry).join('')||'<p>'+tr('目前没有待审批的操作。','No pending approvals.')+'</p>';
    const history=recent.length?'<h3 class="group-title">'+tr('最近的本机任务','Recent local tasks')+'</h3>'+recent.map(entry).join(''):'';
    if(dialogMode==='inbox') put('content',active+history);
    else dialog('inbox',tr('审批通知','Approvals'),active+history);
  }
  async function templates() {
    dialog('templates',tr('任务模板','Templates'),'<p>'+tr('正在读取…','Loading…')+'</p>');
    try {
      const result=await request('templates');
      if (dialogMode!=='templates') return;
      put('content', result.templates.map(item=>`<div class="template-line">
        <button class="setting" data-template-prompt="${esc(item.prompt)}">${icon('file',18)}
          <span class="truncate">${esc(item.name)}</span><span class="spacer"></span>${icon('forward',15)}</button>
        ${/^[a-f0-9]{32}$/.test(item.id)?`<button class="icon-btn" aria-label="${tr('编辑','Edit')}" data-edit-template="${item.id}">${icon('edit')}</button>`:''}</div>`).join(''));
      put('actions','<button class="btn primary" id="template-add">'+tr('新建模板','New template')+'</button>');
      $('template-add').onclick=()=>editTemplate({});
      for(const b of $('content').querySelectorAll('[data-edit-template]')) b.onclick=()=>editTemplate(result.templates.find(t=>t.id===b.dataset.editTemplate));
    } catch(e) { if(dialogMode==='templates') feedback(e.message,true); }
  }
  function editTemplate(item) {
    dialog('template-edit',tr('编辑模板','Edit template'),
      `<label class="field">${tr('名称','Name')}<input id="template-name" maxlength="80" value="${esc(item.name)}"></label>
      <label class="field">${tr('内容','Prompt')}<textarea id="template-text" rows="5" maxlength="4000">${esc(item.prompt)}</textarea></label>`,
      (item.id?'<button class="btn danger" id="template-delete">'+tr('删除','Delete')+'</button>':'')+
        '<button class="btn primary" id="template-save">'+tr('保存','Save')+'</button>');
    $('template-save').onclick=()=>mutate('templates',{id:item.id,name:$('template-name').value,prompt:$('template-text').value},templates);
    if(item.id) $('template-delete').onclick=()=>{
      dialog('remove-template',tr('删除模板？','Delete template?'),'<p>'+esc(item.name)+'</p>',
        '<button class="btn danger" id="remove-template">'+tr('确认删除','Delete')+'</button>');
      $('remove-template').onclick=()=>mutate('templates/'+item.id,{},templates,'DELETE');
    };
  }
  function workspaces() {
    dialog('workspaces',tr('工作区','Workspaces'),
      '<p>'+tr('切换后，已提交的任务仍在原工作区运行。下方目录用于保存文件助手的内容。','Running tasks keep their original workspace. These folders hold Files documents.')+'</p>'+
      state.workspaces.map(w=>`<button class="setting workspace-row" data-workspace-id="${esc(w.id)}">
      ${icon('folder',18)}<span>${esc(w.name)}<small>${esc(w.path)}</small></span>${state.active===w.id?icon('check',20):''}</button>`).join('')+
      `<label class="field">${tr('新工作区名称','Workspace name')}<input id="workspace-name" maxlength="80" autocomplete="off"></label>`,
      '<button class="btn primary" id="workspace-add">'+tr('新建并切换','Create and switch')+'</button>');
    const change=body=>mutate('workspaces',body,data=>{
      Object.assign(state,data); Chat.workspaceChanged(); render(); workspaces();
    });
    $('workspace-add').onclick=()=>change({name:$('workspace-name').value});
    for(const b of $('content').querySelectorAll('[data-workspace-id]')) b.onclick=()=>change({id:b.dataset.workspaceId});
  }
  function commands() {
    dialog('commands',tr('搜索与快捷操作','Search and commands'),
      `<input type="search" id="command-search" class="field-input" placeholder="${tr('搜索任务或操作','Search tasks or actions')}"><div id="matches"></div>`);
    const input=$('command-search');
    input.oninput=()=>{
      const match=value=>value.toLowerCase().includes(input.value.trim().toLowerCase());
      const cmds=setup();
      if(desktop.matches) cmds.unshift(['advanced','desk',tr('高级模式','Advanced mode')]);
      put('matches',cmds.filter(r=>match(r[2])).map(r=>link(...r)).join('')+
        state.tasks.filter(t=>match(t.prompt)).slice(0,12).map(t=>`<button class="setting" data-target="${esc(t.id)}">${icon('history')}<span class="truncate">${esc(t.prompt)}</span></button>`).join('')||
        '<p class="chat-note">'+tr('没有匹配项','No matches')+'</p>');
    };
    input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)$('matches').querySelector('button')?.click();};
    input.oninput(); input.focus();
  }
  function faq() {
    const items = [
      [tr('如何连接模型？','How do I connect a model?'),tr('打开「助手 → 模型服务」，选服务商后填入 API Key。点「拉取模型」或手动输入模型 ID，保存后点「对话」。Ollama 默认连接运行 AgentDeck 那台电脑上的服务。','Choose Assistants → Model providers. Fetch models or type an ID, save, then choose Chat. Ollama runs on the host.')],
      [tr('提示密钥无效怎么办？','Why was my key rejected?'),tr('核对服务商和 API 地址，重新粘贴完整密钥。确认账户有模型权限和额度。系统密钥环不可用时可选「仅本次运行」。','Check the provider, base URL, full API key, model permissions and credit. Use temporary storage if your keyring is locked.')],
      [tr('为什么没看到文件？','Where are my changes?'),tr('演示助手只展示补丁，模型对话只返回文字。文件助手会按首行文件名和后续完整正文生成差异，批准后才写入「我 → 工作区」显示的目录。支持 .txt、.md、.csv 和 .json。','Demo previews patches. Models return text. Files writes .txt, .md, .csv or .json after approval. The first line is the filename. Find the directory in Me → Workspace.')],
      [tr('手机如何访问？','How do I pair a phone?'),tr('在可信网络用 --host auto 重启电脑服务，扫描终端二维码。跨网络访问请查看「我 → 远程连接」。链接相当于操作权限，请勿转发。','Restart with --host auto on trusted Wi-Fi and scan the terminal QR. See Me → Pair a device for remote access. Keep the link private.')],
      [tr('怎么打开桌面三栏？','Where is the desktop view?'),tr('将浏览器窗口加宽到 1100 像素，在「我」里选择「高级模式」。点顶部「消息模式」返回。','At 1100px or wider, choose Me → Advanced mode. Select Chats in the toolbar to return.')],
      [tr('审批和费用怎么算？','What requires approval?'),tr('演示、文件写入和启动本机 CLI 都要审批。一次 CLI 授权涵盖整个进程。发送模型消息会直接请求服务商，费用以服务商账单为准。','Demo, file writes and local CLI launches require approval. Approval authorizes the entire process. Model requests are sent directly. Check your bill for charges.')]
    ];
    dialog('faq',tr('使用指南','User guide'),link('guide','play',tr('重看三步引导','Replay introduction'))+
      items.map(([q,a])=>`<details class="question"><summary>${q}</summary><p>${a}</p></details>`).join(''));
  }
  function enabled() {
    try{return 'Notification' in window && Notification.permission==='granted' && localStorage.getItem('agentdeck.notify')==='on';}
    catch{return false;}
  }
  function noticeLabel(){return enabled()?tr('已开启','On'):tr('已关闭','Off');}
  async function toggleNotice() {
    if (!('Notification' in window) || !isSecureContext) return feedback(tr('浏览器通知需要本机地址或 HTTPS。','Use HTTPS or localhost for notifications.'),true);
    try{
      const on=enabled();
      if(!on && (await Notification.requestPermission()!=='granted' || Notification.permission!=='granted')) return feedback(tr('请先在浏览器中允许通知。','Allow notifications in your browser.'),true);
      localStorage.setItem('agentdeck.notify',on?'off':'on'); render();
      feedback(on?tr('已关闭通知','Notifications off'):tr('页面打开时可接收审批提醒','Approval alerts are on while this page is open.'));
    } catch {feedback(tr('当前浏览器未开放通知权限。','Notifications are unavailable.'),true);}
  }
  async function notify(item) {
    if(!enabled()) return;
    const options={body:tr('有一项操作需要你确认。','An action needs your approval.'),tag:item.id,icon:'/icon-192.png'};
    try{
      const worker=await navigator.serviceWorker?.getRegistration();
      if(worker?.active) await worker.showNotification('AgentDeck',options);
      else new Notification('AgentDeck',options);
    }catch{feedback(options.body);}
  }
  function open(action) {
    const actions={
      new:()=>select(true),fresh:()=>Chat.start(Chat.current.assistant_id,null,true),select:()=>select(false),
      file:()=>Chat.start('files'), templates,workspaces,inbox,commands,faq,guide,notify:toggleNotice,
      providers:Connections.providers,remote:Connections.remote,usage:showUsage,settings:openSettings,
      advanced:()=>Chat.switchMode(true),cli:showAgents,more,task:()=>task(Chat.latest),
      delete:()=>taskAction(Chat.latest.id,'delete')
    };
    if(Object.hasOwn(actions,action)) actions[action]();
  }
  return {link,settingsLinks,plus,guide,templates,diff,commands,noticeLabel,notify,open};
})();
