// Hand-drawn 24-unit paths. The four assistant glyphs denote a local demo,
// code, chat and a connected tool.
const { icon, agentIcon } = (() => {
  const brand = 'M1 4h5.5l6.4 8-6.4 8H1l6.4-8zM9.5 4H18l4.4 5.5h-8.5zM13.9 14.5h8.5L18 20H9.5z';
  const ring = 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Z';
  const windowPath = 'M4.5 4.5h15a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2Z';
  const paths = {
    brand,
    chat: 'M3 10.5a8.6 7.6 0 1 1 3.6 6.2L3 18l1.1-3.8A7 7 0 0 1 3 10.5ZM8.6 10h.1m5.4 0h.1M13 19.5c1.8.8 3.5.7 5-.1l3.1.9-.8-3a6 6 0 0 0 .5-6.4',
    layers: 'M3 7l9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4',
    bell: 'M6 10a6 6 0 0 1 12 0c0 3 1 4.5 2 6H4c1-1.5 2-3 2-6ZM10 20q2 2 4 0M12 4V2',
    book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5Q16 3 12 6v14',
    'plus-circle': ring + 'M8 12h8m-4-4v8',
    desk: 'M3 4h18v13H3zM9 4v13m6-13v13M8 21h8',
    spark: 'M10 4Q11 12 19 13 11 14 10 22 9 14 1 13 9 12 10 4ZM19 2v6m-3-3h6',
    qr: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h2v3h-2v4m7-7v3m-3 1v3h3',

    user: 'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2',
    demo: 'M12 2.5l8.3 4.75v9.5L12 21.5l-8.3-4.75v-9.5ZM3.7 7.25 12 12l8.3-4.75M12 12v9.5M8 5l8.3 4.75',
    codex: 'm7 6-5 6 5 6m10-12 5 6-5 6M14 4l-4 16',
    claude: 'M5 4h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-8l-6 4v-4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM7.5 9h9m-9 4h5',
    gemini: 'M13.5 9.5a5.75 5.75 0 1 1-11.5 0 5.75 5.75 0 1 1 11.5 0Zm8.5 5a5.75 5.75 0 1 1-11.5 0 5.75 5.75 0 1 1 11.5 0Z',
    tasks: 'M9 5h12M9 12h12M9 19h12M3 5l1.2 1.2L6.3 4m-3.3 8 1.2 1.2 2.1-2.2M4 19h1',
    thread: 'M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 3v-3a2 2 0 0 1-1-2V6a2 2 0 0 1 2-2Zm2 5 2.5 2L7 13m6 0h4',
    review: 'm12 2 8 3v6c0 5-3.4 8.4-8 11-4.6-2.6-8-6-8-11V5Zm-3.5 9.5 2.5 2.6 4.8-5',
    usage: 'M4 20h16M5 16V9m7 7V4m7 12v-5',
    plus: 'M4.5 12h15M12 4.5v15',
    close: 'M5.5 5.5l13 13m0-13-13 13',
    search: 'M16.8 10a6.8 6.8 0 1 1-13.6 0 6.8 6.8 0 0 1 13.6 0ZM15 15l5.8 5.8',
    filter: 'M3 6h18M6 12h12M9 18h6',
    'chevron-down': 'M5.5 9 12 15.5 18.5 9',
    'chevron-right': 'm9 5.5 6.5 6.5L9 18.5',
    'chevron-left': 'M15 5.5 8.5 12l6.5 6.5',
    'chevron-up': 'm5.5 15 6.5-6.5 6.5 6.5',
    back: 'M21 12H3m7-7-7 7 7 7',
    forward: 'M3 12h18m-7-7 7 7-7 7',
    send: 'M12 20V4m-7.5 7.5L12 4l7.5 7.5',
    clock: ring + 'M12 6.5V12l4 2.5',
    stop: 'M6.5 5h11A1.5 1.5 0 0 1 19 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 17.5v-11A1.5 1.5 0 0 1 6.5 5Z',
    retry: 'M3 4v6h6M3.5 10A8.5 8.5 0 1 1 5 17',
    trash: 'M3 6h18m-12 0V3h6v3M5 6l1 14q0 1 1.5 1h9q1.5 0 1.5-1l1-14m-9 4v7m4-7v7',
    copy: 'M6 15H4.5A1.5 1.5 0 0 1 3 13.5v-9A1.5 1.5 0 0 1 4.5 3h9A1.5 1.5 0 0 1 15 4.5V6m-4.5 3h9a1.5 1.5 0 0 1 1.5 1.5v9a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 9 19.5v-9A1.5 1.5 0 0 1 10.5 9Z',
    check: 'm3.5 12.5 5.3 5.2L20.5 6',
    reject: ring + 'm-12-3 6 6m0-6-6 6',
    terminal: windowPath + 'M6.5 9l3 3-3 3m6.5 0h4.5',
    diff: 'M4 7h7M7.5 3.5v7M13 17h7M4 20 20 4',
    file: 'M5 3h9l5 5v13H5ZM14 3v5h5',
    history: 'M2.5 4.5v6h6m-5.5 0a9 9 0 1 1 2.4 7.7M12 7v5.5l3.5 2',
    agents: 'M6 7.5h12A2 2 0 0 1 20 9.5v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2ZM9 12v3m6-3v3M12 7.5V3H9M2 12v3m20-3v3',
    settings: 'M3 7h3m6 0h9M3 17h9m6 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z',
    'panel-left': windowPath + 'M9 4.5v15',
    'panel-right': windowPath + 'M15 4.5v15',
    more: 'M5 12h.01M12 12h.01M19 12h.01',
    keyboard: 'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM6 9h.2M10 9h.2M14 9h.2M18 9h.2M6 12h.2M10 12h.2M14 12h.2M18 12h.2M8 15.3h8',
    shield: 'm12 2 8 3v6c0 5-3.4 8.4-8 11-4.6-2.6-8-6-8-11V5Z',
    wifi: 'M2 8q10-9 20 0M5.5 12q6.5-5.8 13 0M9 16q3-2.5 6 0m-3 3.7h.01',
    globe: ring + 'M3 12h18M12 3c5 4 5 14 0 18-5-4-5-14 0-18Z',
    'arrow-down': 'M12 4v16m-7-7 7 7 7-7',
    'arrow-up': 'M12 20V4m-7 7 7-7 7 7',
    menu: 'M3 6h18M3 12h18M3 18h18',
    expand: 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
    collapse: 'M3 9h6V3m6 0v6h6m0 6h-6v6m-6 0v-6H3',
    loader: 'M21 12a9 9 0 1 1-9-9',
    info: ring + 'M12 11v5.5m0-9v.4',
    alert: 'M10.5 4.5q1.5-2.5 3 0l8 13.5q1.3 2.5-1.8 2.5H4.3q-3.1 0-1.8-2.5ZM12 9v4.5m0 3.5v.2',
    pause: 'M8 4v16M16 4v16',
    play: 'M6 4l13 8-13 8Z',
    circle: ring,
    folder: 'M3 5h7l2.5 2.5H21V19H3Zm0 5.5h18',
    wrap: 'M3 5.5h14a4 4 0 0 1 0 8h-5m3-3-3 3 3 3M3 12h4M3 18.5h6',
    hash: 'M10 3 6 21m12-18-4 18M4 9h17M3 15h17',
    link: 'M10 8 13 5a4.25 4.25 0 0 1 6 6l-3 3m-2 2-3 3a4.25 4.25 0 0 1-6-6l3-3m1 5 6-6',
    unlink: 'M12 6l1-1a4.25 4.25 0 0 1 6 6l-1 1m-6 6-1 1a4.25 4.25 0 0 1-6-6l1-1M4 4l16 16',
    list: 'M8 5h13M8 12h13M8 19h13M3 5h.5M3 12h.5M3 19h.5',
    'check-circle': ring + 'M8 12.5l2.7 2.7 5.6-6',
    branch: 'M6 8v8M6 14c0-5 12 0 12-6M8.5 5.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm12 0a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm-12 13a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z',
    activity: 'M2 12h5l3-8 4 16 3-8h5',
    bolt: 'M14 2 4 14h7l-1 8L20 10h-7Z',
    pin: 'M14 3l7 7-3 .5-4 5-.5 4L4.5 10.5l4-.5 5-4ZM9 15l-6 6',
    edit: 'm15.5 4.5 1.5-1.4q1-1 2 0l1.9 1.9q1 1 0 2L8 20l-5 1 1-5Zm0 0 4 4',
  };
  const has = (name) => typeof name === 'string' && Object.prototype.hasOwnProperty.call(paths, name);
  const assistants = new Set(['demo', 'codex', 'claude', 'gemini']);

  function svg(name, size, isAgent) {
    const glyph = has(name) ? name : 'circle';
    const width = Number.isFinite(size) && size > 0 ? size : 16;
    const attrs = isAgent ? ` class="agent-icon" data-agent="${glyph}"` : '';
    const paint = glyph === 'brand' ? 'fill="currentColor"' :
      `fill="none" stroke="currentColor" stroke-width="${glyph === 'more' ? 3.3 : 1.75}"`;
    return `<svg xmlns="http://www.w3.org/2000/svg" data-icon="${glyph}"${attrs} aria-hidden="true" focusable="false" width="${width}" height="${width}" viewBox="0 0 24 24" ${paint} stroke-linecap="round" stroke-linejoin="round"><path d="${paths[glyph]}"/></svg>`;
  }
  return {
    icon: (name, size = 16) => svg(name, size, false),
    agentIcon: (id, size = 17) => svg(assistants.has(id) ? id : 'terminal', size, true)
  };
})();
