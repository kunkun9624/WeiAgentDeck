'use strict';

// Unified patches, approvals and usage share the same inspector on phones and desktops.
const Review = (() => {
  let selected = '', history = false, raw = '', parsed = null, wrapped = true;
  let bound = false, busy = new Set();
  const num = value => value == null ? '—' : value.toLocaleString('en-US');
  const usd = value => value == null ? '—' : '$' + Number(value).toFixed(4);
  const deadline = item => `<time data-until="${Number(item.expires_at)}"></time>`;

  function parsePatch(source) {
    const lines = source.replace(/\r\n/g, '\n').split('\n');
    if (!lines[lines.length - 1]) lines.pop();
    const files = [];
    let current, old = 0, next = 0, left = 0, right = 0, adds = 0, drops = 0;
    const start = (from, to) => {
      current = { from, to, rows: [], adds: 0, drops: 0 };
      files.push(current);
    };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      // A changed source line can itself look like a file header ("--- ").
      // Only look for a file boundary after both sides of a hunk are consumed.
      if (!left && !right && line.startsWith('--- ') && lines[i + 1]?.startsWith('+++ ')) {
        const path = s => s.slice(4).split('\t', 1)[0].replace(/^[ab]\//, '');
        start(path(line), path(lines[++i]));
        continue;
      }
      if (!current) start('', '');
      const hunk = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line);
      if (hunk) {
        old = Number(hunk[1]);
        left = Number(hunk[2] ?? 1);
        next = Number(hunk[3]);
        right = Number(hunk[4] ?? 1);
        current.rows.push(`<span class="diff-hunk">${esc(line)}</span>`);
      } else if ((left || right) && /^[ +\-]/.test(line)) {
        const add = line[0] === '+', drop = line[0] === '-';
        if (add) { current.adds++; adds++; }
        if (drop) { current.drops++; drops++; }
        const before = !add && left > 0 ? old++ : '';
        const after = !drop && right > 0 ? next++ : '';
        if (before !== '') left--;
        if (after !== '') right--;
        current.rows.push(`<span class="diff-line ${add ? 'added' : drop ? 'removed' : 'context'}"><span class="old-line" aria-hidden="true">${before}</span><span class="new-line" aria-hidden="true">${after}</span><span class="diff-sign">${line[0]}</span><span class="diff-code">${esc(line.slice(1))}</span></span>`);
      } else {
        current.rows.push(`<span class="diff-note">${esc(line)}</span>`);
      }
    }
    return { files, adds, drops };
  }

  function stats(part) {
    return `<span class="diff-stats"><span>+${part.adds}</span><span>−${part.drops}</span></span>`;
  }

  function diffFile(file, index, total) {
    const name = file.to === '/dev/null' ? file.from
      : file.from && file.from !== '/dev/null' && file.from !== file.to
        ? file.from + ' → ' + file.to : file.to;
    return `<details open class="diff-file" data-index="${index}">
      <summary>${icon('chevron-down', 13)}${icon('file', 14)}
        <span class="truncate" title="${esc(name)}">${esc(name || tr('补丁', 'Patch'))}</span>
        ${total > 1 ? stats(file) : ''}
      </summary>
      <div class="diff-codebox" tabindex="0" aria-label="${esc(name || tr('补丁', 'Patch'))}">
        <code>${file.rows.join('')}</code>
      </div>
    </details>`;
  }

  function tool(action, glyph, title, extra = '') {
    return `<button type="button" class="icon-btn" data-review="${action}" title="${title}" aria-label="${title}" ${extra}>${icon(glyph, 15)}</button>`;
  }

  function patch(task) {
    const preview = !task.diff && Boolean(task.preview_diff);
    if (!raw) {
      const active = ['queued', 'running', 'waiting'].includes(task.status);
      return `<div class="review-empty">${icon('diff', 19)}
        <span>${active ? tr('等待补丁', 'Waiting for patch') : tr('没有可显示的补丁', 'No patch returned')}</span>
      </div>`;
    }
    if (!parsed) parsed = parsePatch(raw);
    return `<section id="diff" class="${wrapped ? 'is-wrapped' : ''}">
      <div class="review-row">
        <h3 class="${preview ? 'diff-preview' : ''}">${preview ? tr('变更预览', 'Preview') : tr('变更', 'Changes')}</h3>
        ${stats(parsed)}
        <div class="diff-tools">
          ${tool('wrap', 'wrap', tr('自动换行', 'Wrap lines'), `aria-pressed="${wrapped}"`)}
          ${tool('copy', 'copy', tr('复制补丁', 'Copy patch'))}
        </div>
      </div>
      ${parsed.files.map((file, i, files) => diffFile(file, i, files.length)).join('')}
    </section>`;
  }

  function approvalText(item) {
    // Only localize the built-in host messages. Preserve arbitrary adapter text.
    const demo = /^(?:模拟修改 (.+)，仅在内存中应用补丁，不会改动本机文件。|仅修改内存中的 (.+)，不写入磁盘。)$/.exec(item.reason);
    const cli = /^以当前用户权限在 (.+) 中运行，可能改动文件、联网或计费。此处只审批整个进程，无法拦截其内部操作。$/.exec(item.reason);
    let reason = item.reason;
    if (demo) reason = tr('仅模拟写入，不改动本机文件。', `In-memory preview of ${demo[1] || demo[2]}. No files will be changed.`);
    const file = /^将(新建|替换)磁盘上的文件，写入 (\d+) 字节。请先核对差异和路径。$/.exec(item.reason);
    if (file) reason = tr(item.reason, (file[1] === '新建' ? 'Create' : 'Replace') + ' the file on disk (' + file[2] + ' bytes). Check the path and changes first.');
    if (cli) reason = tr(item.reason, `Run in ${cli[1]} as the current user. This may modify files, use the network or incur charges. Approval covers the entire process.`);
    const command = demo ? item.command.replace('  (演示)', tr('  (演示)', '  (demo)')) : item.command;
    return `<pre dir="ltr">${esc(command)}</pre><p>${esc(reason)}</p>`;
  }

  function decision(item) {
    return `<section class="approval-card">
      <div class="review-row">
        <h3>${icon('shield', 15)}${tr('待审批', 'Pending')}</h3>
        <span class="review-timer">${icon('clock', 13)}${tr('超时自动拒绝', 'Auto-reject in')} ${deadline(item)}</span>
      </div>
      ${approvalText(item)}
    </section>
    <div class="review-actions">
      <button type="button" class="btn" data-decision="reject" data-id="${esc(item.id)}">${icon('close', 15)}${tr('拒绝', 'Reject')}</button>
      <button type="button" class="btn primary" data-decision="approve" data-id="${esc(item.id)}">${icon('check', 15)}${tr('批准', 'Approve')}</button>
    </div>`;
  }

  function otherRequests(snapshot, task) {
    const pending = snapshot.approvals.filter(item => item.task_id !== task?.id);
    if (!pending.length) return '';
    const prompts = new Map(snapshot.tasks.map(t => [t.id, t.prompt]));
    return `<section class="review-queue">
      <h3>${task ? tr('其他待审批', 'Other requests') : tr('待审批', 'Pending')} <span>${pending.length}</span></h3>
      <div>${pending.map(item => `<button type="button" data-review-task="${esc(item.task_id)}">
        ${icon('shield', 14)}<span class="truncate">${esc(prompts.get(item.task_id) || item.task_id)}</span>
        ${deadline(item)}${icon('chevron-right', 13)}
      </button>`).join('')}</div>
    </section>`;
  }

  function records(items) {
    const names = {
      approved: tr('已批准', 'Approved'), rejected: tr('已拒绝', 'Rejected'),
      expired: tr('已超时', 'Expired'), cancelled: tr('已取消', 'Cancelled')
    };
    return `<section class="review-records">${items.map(item => `<article>
      <div class="review-row"><strong>${names[item.status]}</strong>
      <time>${tr('发起于', 'Requested')} ${timeOf(item.created_at)}</time></div>
      ${approvalText(item)}
    </article>`).join('')}</section>`;
  }

  function metrics(u, elapsed, all = false) {
    return `<dl class="usage-metrics">
      ${all ? `<div><dt>${tr('任务', 'Tasks')}</dt><dd>${num(u.tasks)}</dd></div>` : ''}
      <div><dt>${tr('耗时', 'Duration')}</dt><dd>${elapsed}</dd></div>
      <div><dt>Tokens</dt><dd>${num(u?.tokens)}</dd></div>
      <div><dt>${tr('费用', 'Cost')} · USD</dt><dd>${usd(u?.cost)}</dd></div>
    </dl>`;
  }

  function estimate() {
    return `<span class="usage-estimate">${tr('估算', 'Estimate')}</span>`;
  }

  function taskUsage(task) {
    const elapsed = task.usage ? duration(task.usage.duration)
      : task.started_at ? `<span data-start="${Number(task.started_at)}"></span>` : '—';
    return `<section class="review-usage">
      <div class="review-row">
        <h3>${tr('本次用量', 'Task usage')}${task.usage?.estimated ? estimate() : ''}</h3>
        <button type="button" data-review="usage">${tr('全部用量', 'All usage')}${icon('chevron-right', 13)}</button>
      </div>
      ${metrics(task.usage, elapsed)}
    </section>`;
  }

  function usage(snapshot) {
    const count = snapshot.usage.reduce((n, row) => n + row.tasks, 0);
    const seconds = snapshot.usage.reduce((n, row) => n + row.duration, 0);
    return `<div class="usage-summary">
      <div class="pane-head"><h2>${icon('usage')}${tr('用量', 'Usage')}</h2></div>
      <div class="usage-body">
        <p class="usage-total">${tr('已结束', 'Finished')} <strong>${num(count)}</strong>
          <span>·</span> ${tr('总耗时', 'Total time')} <strong>${duration(seconds)}</strong></p>
        ${snapshot.assistants.map(agent => {
          const row = snapshot.usage.find(u => u.assistant_id === agent.id) || {tasks: 0, duration: 0};
          return `<section><h3>${agentIcon(agent.id)}${esc(agentName(agent.id))}
            ${row.estimated ? estimate() : ''}</h3>
            ${metrics(row, duration(row.duration), true)}</section>`;
        }).join('')}
        <p class="usage-note">${tr('演示免费。模型用量与费用为估算，以服务商账单为准。— 表示无数据或无费率。耗时包含等待审批的时间，删除任务后同步扣除。', 'Demo is free. Model costs are estimates. Check your provider’s bill. A dash means unknown. Duration includes approval time. Deleted tasks are excluded.')}</p>
      </div></div>`;
  }

  function render(snapshot, task) {
    const panel = $('review');
    if (!bound) {
      panel.addEventListener('click', handle);
      bound = true;
    }
    const request = task?.approvals.find(item => item.status === 'pending');
    const past = (task?.approvals || []).filter(item => item.status !== 'pending');
    const key = task?.id || '';
    const changed = selected !== key;
    selected = key;
    if (changed || request || !past.length) history = false;
    const nextRaw = task?.diff || task?.preview_diff || '';
    if (nextRaw !== raw) {
      raw = nextRaw;
      parsed = null;
    }
    const queue = otherRequests(snapshot, task);
    const context = task ? `<div class="review-context">
        <div>${agentIcon(task.assistant_id)}${esc(agentName(task.assistant_id))}${statusTag(task.status)}</div>
        <p>${esc(task.prompt)}</p></div>` : '';
    const idle = taskId ? tr('正在读取任务…', 'Loading task…')
      : tr('选择任务查看审批与变更', 'Select a task to review');
    const body = task ? `${context}${request ? decision(request) : ''}
      ${history ? records(past) : patch(task)}` : `<div class="review-empty">${icon('review', 20)}<span>${idle}</span></div>`;
    const markup = `<div class="pane-head">
        <h2>${icon('review')}${tr('变更与审批', 'Review')}</h2>
        ${past.length ? `<button type="button" data-review="history" aria-pressed="${history}">
          ${icon(history ? 'diff' : 'history', 14)}${history ? tr('查看变更', 'Show changes') : tr('审批记录', 'Approval history')}
        </button>` : ''}
      </div>
      <div class="review-body">
        ${request ? body + queue : queue + body}
        ${task ? taskUsage(task) : ''}
      </div>`;

    // A sibling task can change while this patch is being read. Preserve the
    // current fold and scroll offsets when its approval arrives or disappears.
    const old = panel.querySelector('.review-body');
    const y = changed ? 0 : old?.scrollTop || 0;
    const folded = changed ? [] : Array.from(panel.querySelectorAll('.diff-file'), el => ({
      open: el.open, x: el.querySelector('.diff-codebox').scrollLeft
    }));
    const focus = panel.contains(document.activeElement) && document.activeElement.dataset.review;
    put('review', markup);
    const bodyEl = panel.querySelector('.review-body');
    if (old !== bodyEl) {
      panel.querySelectorAll('.diff-file').forEach((el, i) => {
        if (folded[i]) {
          el.open = folded[i].open;
          el.querySelector('.diff-codebox').scrollLeft = folded[i].x;
        }
      });
      bodyEl.scrollTop = y;
      if (!changed && focus) panel.querySelector(`[data-review="${focus}"]`)?.focus({preventScroll: true});
    }
    if (request && busy.has(request.id)) lock(request.id, true);
  }

  function lock(id, disabled) {
    for (const button of $('review').querySelectorAll('[data-decision]')) {
      if (id === button.dataset.id) button.disabled = disabled;
    }
  }

  async function handle(event) {
    const button = event.target.closest('button');
    if (!button || !state) return;
    const {review, reviewTask, decision, id} = button.dataset;
    if (reviewTask) return openTask(reviewTask, 'review');
    if (decision && !busy.has(id)) {
      busy.add(id);
      lock(id, true);
      try {
        await sendDecision(id, decision);
      } finally {
        busy.delete(id);
        lock(id, false);
      }
      return;
    }
    if (review === 'copy') return copyText(raw);
    if (review === 'usage') return isMobile() ? navigate('usage') : showUsage();
    if (review === 'history' || review === 'wrap') {
      if (review === 'history') history = !history;
      else wrapped = !wrapped;
      render(state, detail);
      tick();
    }
  }

  function reset() {
    selected = raw = '';
    parsed = null;
    history = false;
    wrapped = true;
    busy.clear();
    put('review', '');
  }

  function inspect(source) {
    const patch = parsePatch(source);
    return '<div class="is-wrapped">' + stats(patch) + patch.files.map(diffFile).join('') + '</div>';
  }
  return { render, usage, reset, inspect, approvalText };
})();

