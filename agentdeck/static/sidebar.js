'use strict';

// Keep the search field, native filter and scroll container alive across SSE updates.
const Sidebar = (() => {
  const statuses = ['waiting', 'running', 'queued', 'completed', 'failed', 'cancelled'];
  const priority = {waiting: 0, running: 1, queued: 2};
  const live = task => Object.hasOwn(priority, task.status);
  const pageSize = 40;
  const collapsed = new Set();
  let snapshot = null, selected = '', locale = '';
  let limit = pageSize;

  function mount() {
    const host = $('sidebar');
    const query = $('task-search')?.value || '';
    const filter = $('task-filter')?.value || '';
    const name = tr('任务', 'Tasks');
    const search = tr('搜索任务', 'Search tasks');
    const create = tr('新建任务', 'New task');
    const byStatus = tr('按状态筛选', 'Filter by status');
    const apple = /Mac|iPhone|iPad/.test(navigator.platform);
    const shortcut = apple ? '⌘ K' : 'Ctrl K';
    host.setAttribute('aria-label', name);
    host.innerHTML = `
      <div class="pane-head">
        <h2>${icon('tasks', 16)}${name}</h2>
        <button id="new-task" class="icon-btn" aria-label="${create}" aria-keyshortcuts="Control+Alt+n Meta+Alt+n"
          title="${create} · ${apple ? '⌘ ⌥ N' : 'Ctrl Alt N'}">${icon('plus', 18)}</button>
      </div>
      <div class="task-tools">
        <label class="task-search">
          ${icon('search', 15)}
          <input type="search" id="task-search" autocomplete="off" spellcheck="false"
            placeholder="${search}" aria-label="${search}" aria-keyshortcuts="Control+k Meta+k">
          <kbd>${shortcut}</kbd>
        </label>
        <label class="filter-control" title="${byStatus}">
          ${icon('filter', 16)}
          <select id="task-filter" aria-label="${byStatus}">
            ${['', ...statuses, 'history'].map(value => `<option value="${value}"></option>`).join('')}
          </select>
        </label>
      </div>
      <div id="filtered-by" hidden></div>
      <div id="task-list"></div>
      <div id="sidebar-agents"></div>`;
    $('task-search').value = query;
    $('task-filter').value = filter;
    host.onclick = click;
    host.oninput = e => {
      if (e.target.id === 'task-search') refilter();
    };
    host.onchange = e => {
      if (e.target.id === 'task-filter') refilter();
    };
    host.onkeydown = keydown;
    locale = name;
  }

  function render(next, id) {
    const changed = selected !== id;
    snapshot = next;
    selected = id;
    if (locale !== tr('任务', 'Tasks')) mount();
    const totals = {history: 0, '': next.tasks.length};
    const activeByAgent = new Map();
    for (const t of next.tasks) {
      totals[t.status] = (totals[t.status] || 0) + 1;
      if (!live(t)) totals.history++;
      else activeByAgent.set(t.assistant_id, (activeByAgent.get(t.assistant_id) || 0) + 1);
    }
    for (const option of $('task-filter').options) {
      const text = `${filterLabel(option.value)} (${totals[option.value] || 0})`;
      if (option.textContent !== text) option.textContent = text;
    }
    renderList(changed);
    renderAgents(activeByAgent);
  }

  function filterLabel(value) {
    if (value === 'history') return tr('历史记录', 'History');
    return value ? statusName(value) : tr('全部任务', 'All tasks');
  }

  function dateStamp(ts) {
    const date = new Date(ts * 1000), today = new Date(now() * 1000);
    const pad = n => String(n).padStart(2, '0');
    const day = `${pad(date.getMonth() + 1)}/${pad(date.getDate())}`;
    const full = `${date.getFullYear()}/${day} ${timeOf(ts)}`;
    const short = date.toDateString() === today.toDateString() ? timeOf(ts).slice(0, 5) : day;
    return `<time title="${full}" datetime="${date.toISOString()}">${short}</time>`;
  }

  function taskRow(t) {
    const id = esc(t.id);
    const name = esc(agentName(t.assistant_id));
    const title = esc(t.assistant_id==='files' ? t.prompt.split('\n')[0] : t.prompt.replace(/\s+/g, ' ').slice(0, 260));
    const retry = t.status === 'completed' ? tr('重新运行', 'Run again') : tr('重试', 'Retry');
    return `<div class="task-row" data-status="${esc(t.status)}">
      <button class="task-open" data-id="${id}" aria-current="${t.id === selected}" title="${title}">
        <span class="task-subject"><span class="task-title truncate" dir="auto">${title}</span>
          ${dateStamp(t.created_at)}</span>
        <span class="task-info">
          <span class="task-meta">${agentIcon(t.assistant_id, 14)}<span class="truncate">${name}</span>
            ${t.parent_id ? icon('retry', 12) : ''}</span>
          ${t.status==='failed' && /拒绝/.test(t.error)?'<span class="tag" data-status="rejected">'+tr('已拒绝','Rejected')+'</span>':statusTag(t.status)}
        </span>
        ${live(t) ? icon('chevron-right', 15) : ''}
      </button>
      ${live(t) ? '' : `<button class="task-retry icon-btn" data-id="${id}" title="${retry}"
        aria-label="${retry} · ${title}">${icon('retry', 14)}</button>`}
    </div>`;
  }

  function taskGroup(name, title, tasks) {
    if (!tasks.length) return '';
    const open = !collapsed.has(name);
    const remaining = tasks.length - limit;
    return `<section class="task-group">
      <button class="group-toggle" data-group="${name}" aria-expanded="${open}" aria-controls="group-${name}">
        ${icon(open ? 'chevron-down' : 'chevron-right', 13)}${title}<span>${tasks.length}</span>
      </button>
      <div id="group-${name}" ${open ? '' : 'hidden'}>
        ${open ? tasks.slice(0, limit).map(taskRow).join('') : ''}
        ${remaining > 0 ? `<button class="task-more">${tr('加载更多','Load more')} (${remaining})</button>` : ''}
      </div>
    </section>`;
  }

  function emptyList(filtered) {
    if (filtered) return `<div class="task-empty">
      ${icon('search', 19)}
      <p>${tr('没有匹配的任务', 'No matching tasks')}</p>
      <button class="btn" data-clear>${tr('清除筛选', 'Clear filters')}</button>
    </div>`;
    return `<div class="task-empty">
      ${icon('thread', 20)}
      <p>${tr('暂无任务', 'No tasks yet')}</p>
      <button class="btn" id="sidebar-start">${icon('play', 13)}${tr('运行演示', 'Run demo')}</button>
    </div>`;
  }

  function renderList(reveal = false) {
    const list = $('task-list');
    const query = $('task-search').value.trim().toLowerCase();
    const by = $('task-filter').value;
    const active = [], history = [];
    for (const t of snapshot.tasks) {
      if (by && (by === 'history' ? live(t) : t.status !== by)) continue;
      if (query && ![t.prompt, '#' + t.id, t.assistant_id, agentName(t.assistant_id)]
        .some(text => text.toLowerCase().includes(query))) continue;
      (live(t) ? active : history).push(t);
    }
    // Server returns newest first. Keep FIFO order for ties within a live state.
    active.reverse().sort((a, b) => priority[a.status] - priority[b.status]);
    const filter = $('filtered-by');
    filter.hidden = !by;
    $('task-filter').parentElement.classList.toggle('is-filtered', !!by);
    put('filtered-by', by ? `<button data-clear-status>${filterLabel(by)} · ${active.length + history.length}
      ${icon('close', 12)}<span class="sr-only">${tr('清除状态筛选', 'Clear status filter')}</span></button>` : '');

    if (reveal && selected) {
      for (const tasks of [active, history]) {
        const index = tasks.findIndex(t => t.id === selected);
        if (index < 0) continue;
        collapsed.delete(tasks === active ? 'active' : 'history');
        limit = Math.max(limit, index + 1);
      }
    }
    const html = taskGroup('active', tr('当前任务', 'Active'), active)
      + taskGroup('history', tr('历史记录', 'History'), history);
    const focused = document.activeElement;
    const preserveFocus = list.contains(focused);
    const scroll = list.scrollTop;
    put('task-list', html || emptyList(query || by));
    list.scrollTop = scroll;
    if (preserveFocus && !focused.isConnected) {
      const target = focused.dataset.id
        ? [...list.querySelectorAll(focused.matches('.task-retry') ? '.task-retry' : '.task-open')]
          .find(el => el.dataset.id === focused.dataset.id)
        : [...list.querySelectorAll('.group-toggle')].find(el => el.dataset.group === focused.dataset.group);
      target?.focus({preventScroll: true});
    }
    if (reveal && !isMobile()) {
      list.querySelector('[aria-current=true]')?.scrollIntoView({block: 'nearest'});
    }
  }

  function renderAgents(counts) {
    const assistants = snapshot.assistants;
    const ready = a => a.installed && a.enabled;
    const rows = assistants.map(a => {
      const count = counts.get(a.id);
      const text = count ? tr(`${count} 项任务`, `${count} open`) : ready(a)
        ? tr('可用', 'Ready') : a.installed ? tr('未启用', 'Disabled') : tr('未安装', 'Not installed');
      const name = esc(agentName(a.id));
      const title = ready(a) ? tr('新建任务', 'New task') : tr('查看助手', 'View assistants');
      return `<button class="rail-agent" data-agent-id="${ready(a) ? esc(a.id) : ''}"
        data-ready="${ready(a)}" title="${title} · ${name}">
        ${agentIcon(a.id, 15)}<span class="truncate">${name}</span>
        <small>${text}</small></button>`;
    }).join('');
    put('sidebar-agents', `<button id="local-agents">
      ${icon('agents', 15)}${tr('本机助手', 'Local assistants')}
      <span>${assistants.filter(ready).length}/${assistants.length}</span>${icon('chevron-right', 14)}
    </button><div class="rail-agent-list">${rows}</div>`);
  }

  function refilter() {
    collapsed.clear();
    limit = pageSize;
    $('task-list').scrollTop = 0;
    renderList();
  }

  function clearFilters() {
    if (!snapshot) return;
    $('task-search').value = $('task-filter').value = '';
    refilter();
  }

  function focusSearch() {
    if (!snapshot) return;
    if (isMobile()) navigate('tasks');
    $('task-search').focus();
    $('task-search').select();
  }

  function click(event) {
    const b = event.target.closest('button');
    if (!b || !snapshot) return;
    if (b.id === 'new-task') return newTask();
    if (b.id === 'sidebar-start') return runDemo();
    if (b.id === 'local-agents') return showAgents();
    if (b.matches('.rail-agent')) return b.dataset.agentId ? newTask(b.dataset.agentId) : showAgents();
    if (b.matches('.task-open')) return openTask(b.dataset.id);
    if (b.matches('.task-retry')) return retryTask(b.dataset.id);
    if (b.matches('[data-clear]')) return clearFilters();
    if (b.matches('[data-clear-status]')) {
      $('task-filter').value = '';
      return refilter();
    }
    if (b.matches('.task-more')) {
      const parent = b.parentElement.id;
      const oldLimit = limit;
      limit += pageSize;
      renderList();
      $(parent).querySelectorAll('.task-open')[oldLimit]?.focus();
      return;
    }
    if (b.dataset.group) {
      const group = b.dataset.group;
      if (collapsed.has(group)) collapsed.delete(group);
      else collapsed.add(group);
    }
    renderList();
  }

  function keydown(event) {
    if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
    const input = event.target.id === 'task-search';
    if (!input && !event.target.matches('.task-open')) return;
    const key = event.key;
    if (input && key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (event.target.value) {
        event.target.value = '';
        refilter();
      } else event.target.blur();
      return;
    }
    if (input && key === 'Enter') {
      event.preventDefault();
      $('task-list').querySelector('.task-open')?.click();
      return;
    }
    if (!['ArrowUp', 'ArrowDown'].includes(key) && (input || !['Home', 'End'].includes(key))) return;
    event.preventDefault();
    const rows = [...$('task-list').querySelectorAll('.task-open')];
    const i = rows.indexOf(event.target);
    if (key === 'ArrowUp' && i === 0) return focusSearch();
    if (key === 'Home' || (input && key === 'ArrowDown')) rows[0]?.focus();
    else if (key === 'End' || input) rows[rows.length - 1]?.focus();
    else rows[i + (key === 'ArrowUp' ? -1 : 1)]?.focus();
  }

  function reset() {
    snapshot = null;
    selected = locale = '';
    collapsed.clear();
    limit = pageSize;
    $('sidebar').replaceChildren();
  }

  return {render, reset, focusSearch, clearFilters};
})();
