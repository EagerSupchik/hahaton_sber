const paths = {
  logo: <><path d="M4 17l6-6 4 4 6-8"/><path d="M15 7h5v5"/></>,
  overview: <><rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/></>,
  folder: <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>,
  folders: <><path d="M6 7V5a2 2 0 0 1 2-2h4l2 2h5a2 2 0 0 1 2 2v8M3 10a2 2 0 0 1 2-2h4l2 2h5a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></>,
  tasks: <><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h4"/></>,
  topics: <><path d="M3 4h6a3 3 0 0 1 3 3v13a4 4 0 0 0-4-2H3zm18 0h-6a3 3 0 0 0-3 3v13a4 4 0 0 1 4-2h5z"/></>,
  question: <><circle cx="12" cy="12" r="9"/><path d="M9.2 9a3 3 0 0 1 5.8 1c0 2-3 2-3 4m0 3h.01"/></>,
  swap: <><path d="M4 8h15l-4-4m5 12H5l4 4"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  chat: <path d="M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-5 4v-4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z"/>,
  progress: <path d="M3 20h18M6 16v-4m6 4V8m6 8V4"/>,
  settings: <><path d="M4 7h16M4 12h16M4 17h16"/><path d="M8 5v4m8 1v4m-6 1v4"/></>,
  user: <><circle cx="12" cy="8" r="3.5"/><path d="M5 20v-2a7 7 0 0 1 14 0v2"/></>,
  plus: <path d="M12 5v14M5 12h14"/>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  right: <path d="m9 6 6 6-6 6"/>,
  back: <path d="m14 6-6 6 6 6"/>,
  send: <><path d="M12 19V5m-6 6 6-6 6 6"/></>,
  attach: <path d="m8 13 6-6a2 2 0 0 1 3 3l-8 8a4 4 0 0 1-6-6l9-9m-2 14 9-9"/>,
  menu: <path d="M4 6h16M4 12h16M4 18h16"/>,
  logout: <><path d="M11 20H5V4h6m3 4 4 4-4 4m-5-4h9"/></>,
  info: <><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></>,
  empty: <><path d="M4 7h16l-2 12H6zM8 7l2-3h4l2 3"/><path d="M9 12h6"/></>,
};

export function Glyph({ name, size = 20 }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}
