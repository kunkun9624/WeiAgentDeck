'use strict';

const Mobile = (() => {
  const tabs = {
    tasks: ['任务', 'Tasks'],
    thread: ['详情', 'Thread'],
    review: ['审批', 'Review'],
    usage: ['用量', 'Usage']
  };

  let ready = false;
  let frame = 0;
  let viewportWidth = 0;
  let fullHeight = 0;

  // On iOS the keyboard can pan the visual viewport without resizing the page.
  // Size the panes to the visible area and let the timeline, not the body, scroll.
  function fitViewport() {
    frame = 0;
    const app = $('app');
    const viewport = window.visualViewport;
    if (!isMobile() || !viewport || Math.abs(viewport.scale - 1) > 0.02) {
      app.style.removeProperty('--phone-height');
      app.style.removeProperty('--phone-offset');
      delete app.dataset.keyboard;
      return;
    }
    const width = document.documentElement.clientWidth;
    const height = Math.floor(viewport.height);
    const editing = document.activeElement?.matches('#prompt, #task-search');
    if (width !== viewportWidth || !editing) {
      viewportWidth = width;
      fullHeight = document.documentElement.clientHeight;
    }
    // Do not hide navigation for Safari's collapsing address bar.
    if (editing && fullHeight - height > 110) app.dataset.keyboard = 'open';
    else delete app.dataset.keyboard;
    app.style.setProperty('--phone-height', height + 'px');
    app.style.setProperty('--phone-offset', Math.round(viewport.offsetTop) + 'px');
  }

  function scheduleFit() {
    if (!frame) frame = requestAnimationFrame(fitViewport);
  }

  function init() {
    ready = true;
    $('mobile-nav').addEventListener('click', event => {
      const button = event.target.closest('button[data-view]');
      if (button && state) navigate(button.dataset.view);
    });
    window.addEventListener('resize', scheduleFit);
    window.visualViewport?.addEventListener('resize', scheduleFit);
    window.visualViewport?.addEventListener('scroll', scheduleFit);
    document.addEventListener('focusin', scheduleFit);
    document.addEventListener('focusout', scheduleFit);
    window.addEventListener('pageshow', scheduleFit);
    fitViewport();
  }

  function render(snapshot, currentView) {
    if (!ready) init();
    const nav = $('mobile-nav');
    nav.setAttribute('aria-label', tr('主导航', 'Navigation'));
    for (const button of nav.querySelectorAll('button[data-view]')) {
      const key = button.dataset.view;
      const label = tr(...tabs[key]);
      const count = key === 'review' ? snapshot.approvals.length : 0;
      // Keep the focused button intact when an SSE update changes the count.
      if (button.dataset.label !== label || button.dataset.count !== String(count)) {
        button.dataset.label = label;
        button.dataset.count = String(count);
        button.innerHTML = `<span class="nav-symbol">${icon(key, 19)}${count ?
          `<span class="nav-count" aria-hidden="true">${count}</span>` : ''}</span>
          <span>${label}</span>`;
        button.setAttribute('aria-label', count
          ? tr(`${label}，${count} 项待审批`, `${label}, ${count} pending`) : label);
      }
      if (key === currentView) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    }
  }

  function reset() {
    for (const button of $('mobile-nav').querySelectorAll('button[data-view]')) {
      button.removeAttribute('aria-current');
      button.removeAttribute('aria-label');
      delete button.dataset.count;
      delete button.dataset.label;
      button.replaceChildren();
    }
    scheduleFit();
  }

  return { render, reset };
})();
