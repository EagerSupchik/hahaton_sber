import { useEffect, useRef, useState } from 'react';
import { request } from './api.js';
import { Dashboard } from './Dashboard.jsx';
import { FolderChecks } from './FolderChecks.jsx';
import { FolderChat, FolderOverview, FolderSidebar, NewFolderChat, folderPath } from './FolderStudy.jsx';
import { AccountPanel, ErrorNotice, FolderForm, FolderHome, SignIn, WorkspaceNav, sections } from './WorkspacePanels.jsx';
import { Glyph } from './WorkspaceIcons.jsx';

const titles = Object.fromEntries([...sections.map(([page, title]) => [page, title]), ['profile', 'Профиль'], ['settings', 'Настройки']]);
const smallScreen = '(max-width: 760px)';

function routeFromHash() {
  const [page, id, tab, item] = location.hash.slice(1).split('/');
  if (['folder', 'topic'].includes(page) && id) return { page: 'topic', id, tab: ['chat', 'new', 'checks'].includes(tab) ? tab : 'overview', item };
  if (page === 'progress') return { page: 'dashboard' };
  if (page === 'controls') return { page: 'tests' };
  return { page: Object.hasOwn(titles, page) ? page : 'home' };
}

function hashFromRoute(route) {
  return route.page === 'topic' ? `#${['topic', route.id, route.tab, route.item].filter(Boolean).join('/')}` : route.page === 'home' ? '' : `#${route.page}`;
}

function useData(path, accountId, revision) {
  const [state, setState] = useState({});
  useEffect(() => {
    if (!path) return;
    let active = true;
    request(path).then(data => { if (active) setState({ path, accountId, data }); })
      .catch(error => { if (active) setState({ path, accountId, error: error.message }); });
    return () => { active = false; };
  }, [path, accountId, revision]);
  return state.path === path && state.accountId === accountId ? state : {};
}

function AssessmentArchive({ works, onOpen }) {
  const correct = works.reduce((total, work) => total + work.score, 0);
  const answered = works.reduce((total, work) => total + work.total, 0);
  return <div className="ws-content-inner"><header className="ws-page-title"><h1>Проверочные работы</h1></header>
    <div className="ws-metrics"><article><Glyph name="tasks" /><span>Сдано работ</span><strong>{works.length}</strong></article>
      <article><Glyph name="check" /><span>Правильных ответов</span><strong>{answered ? `${Math.round(100 * correct / answered)}%` : '—'}</strong></article></div>
    {works.length ? <div className="ws-check-history">{works.map(work => <button className="ws-history-item" key={work.id} type="button" onClick={() => onOpen(work.folder_id, 'checks', work.id)}>
      <Glyph name="check" /><span>{work.folder_name}<small>{new Date(work.date).toLocaleDateString('ru-RU')}</small></span><strong>{work.score} / {work.total}</strong><Glyph name="right" size={16} />
    </button>)}</div> : <div className="ws-empty"><span className="ws-hero-icon"><Glyph name="check" size={32} /></span><h2>Сданных работ пока нет</h2></div>}
  </div>;
}

export function Workspace() {
  const [account, setAccount] = useState(undefined);
  const [accountError, setAccountError] = useState('');
  const [route, setRoute] = useState(routeFromHash);
  const [revision, setRevision] = useState(0);
  const [folderForm, setFolderForm] = useState(false);
  const [newChat, setNewChat] = useState(null);
  const [menu, setMenu] = useState(false);
  const [isNarrow, setIsNarrow] = useState(() => matchMedia(smallScreen).matches);
  const [navCollapsed, setNavCollapsed] = useState(false);
  const [folderMenu, setFolderMenu] = useState(false);
  const navButton = useRef(null);
  const folderButton = useRef(null);
  const { page, tab, item } = route;
  const folders = useData(account ? '/api/workspace/folders' : null, account?.id, revision);
  const id = route.id ?? (page === 'tutor' ? folders.data?.find(item => item.free)?.id : undefined);
  const folderState = useData(account && id ? folderPath(id) : null, account?.id, revision);
  const dashboard = useData(account && page === 'dashboard' ? '/api/workspace/dashboard' : null, account?.id, revision);
  const archive = useData(account && page === 'tests' ? '/api/workspace/assessments' : null, account?.id, revision);
  const folder = folderState.data;

  useEffect(() => {
    let active = true;
    request('/api/account/me').then(value => { if (active) setAccount(value); }).catch(failure => {
      if (!active) return;
      setAccount(null);
      if (failure.status !== 401) setAccountError(failure.message);
    });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    const onHistory = () => { setRoute(routeFromHash()); setMenu(false); setFolderMenu(false); };
    const layout = matchMedia(smallScreen);
    const onResize = event => { setIsNarrow(event.matches); setMenu(false); setFolderMenu(false); };
    addEventListener('popstate', onHistory);
    addEventListener('hashchange', onHistory);
    layout.addEventListener('change', onResize);
    return () => {
      removeEventListener('popstate', onHistory);
      removeEventListener('hashchange', onHistory);
      layout.removeEventListener('change', onResize);
    };
  }, []);

  function refresh() { setRevision(value => value + 1); }
  function navigate(next) {
    setRoute(next); setMenu(false); setFolderMenu(false);
    const hash = hashFromRoute(next);
    if (hash !== location.hash) history.pushState(null, '', location.pathname + location.search + hash);
  }
  function openFolder(folderId, view = 'overview', entry) { navigate({ page: 'topic', id: folderId, tab: view, item: entry }); }
  function selectSection(section) { navigate({ page: section }); }
  function onSignedIn(profile, demo = false) {
    setAccount(profile); setAccountError(''); refresh();
    if (demo) navigate({ page: 'home' });
  }
  async function logout() {
    try { await request('/api/account/logout', {}); setAccount(null); setAccountError(''); navigate({ page: 'home' }); }
    catch (failure) { setAccountError(failure.message); }
  }

  function chatCreated(chatId) { refresh(); openFolder(id, 'chat', chatId); }
  async function startChat() {
    if (folder.free) { openFolder(id, 'new'); return; }
    if (newChat?.id === id && !newChat.error) return;
    const origin = location.hash;
    setNewChat({ id });
    try {
      const session = await request(`${folderPath(id)}/chats`, {});
      if (location.hash === origin) chatCreated(session.id);
      else refresh();
      setNewChat(previous => previous?.id === id ? null : previous);
    } catch (failure) { setNewChat(previous => previous?.id === id ? { id, error: failure.message } : previous); }
  }
  let content;
  let sidebar;
  if (account === undefined) content = <div className="ws-content-inner"><p role="status">Открываем «Шаг»…</p></div>;
  else if (!account) content = <div className="ws-content-inner"><ErrorNotice error={accountError} /><SignIn onSuccess={onSignedIn} /></div>;
  else if (page === 'topic' || page === 'tutor') {
    if (!folder) content = <div className="ws-content-inner"><ErrorNotice error={folderState.error ?? folders.error} retry={refresh} />{!folderState.error && !folders.error && <p role="status">Открываем тему…</p>}</div>;
    else {
      const creating = newChat?.id === id && !newChat.error;
      sidebar = <div className={`ws-folder-nav-wrap${folderMenu ? ' is-open' : ''}`}><FolderSidebar folder={folder} tab={tab} chatId={item}
        onBack={() => navigate({ page: 'home' })} onOverview={() => openFolder(id)}
        onChat={entry => openFolder(id, 'chat', entry)} onChecks={() => openFolder(id, 'checks')} onNew={startChat} creating={creating} /></div>;
      if (tab === 'checks' && !folder.free) content = <FolderChecks key={`${id}:${item ?? ''}`} folder={folder} requestedId={item} onStats={refresh} onReview={chatCreated} />;
      else if (tab === 'new' && folder.free) content = <NewFolderChat key={id} folder={folder} onCreated={chatCreated} />;
      else if (tab === 'chat' && item) content = <FolderChat key={item} chatId={item} folder={folder} onUpdate={refresh} onReviewBack={work => openFolder(id, 'checks', work)}
        onNew={startChat} onTopics={() => selectSection('home')} />;
      else content = <FolderOverview folder={folder} onChat={entry => openFolder(id, 'chat', entry)} onNew={startChat} creating={creating} />;
    }
  } else if (page === 'profile' || page === 'settings') content = <AccountPanel key={`${account.id}:${page}`} account={account} settings={page === 'settings'} onUpdate={setAccount} onLogout={logout} onSettings={() => selectSection(page === 'profile' ? 'settings' : 'profile')} />;
  else if (page === 'dashboard') content = dashboard.data ? <Dashboard data={dashboard.data} onOpen={openFolder} /> : <div className="ws-content-inner"><ErrorNotice error={dashboard.error} retry={refresh} />{!dashboard.error && <p role="status">Загружаем прогресс…</p>}</div>;
  else if (page === 'tests') content = archive.data ? <AssessmentArchive works={archive.data} onOpen={openFolder} /> : <div className="ws-content-inner"><ErrorNotice error={archive.error} retry={refresh} />{!archive.error && <p role="status">Загружаем результаты…</p>}</div>;
  else if (folders.data) content = <FolderHome folders={folders.data} onCreate={() => setFolderForm(true)} onOpen={openFolder} />;
  else content = <div className="ws-content-inner"><ErrorNotice error={folders.error} retry={refresh} />{!folders.error && <p role="status">Загружаем темы…</p>}</div>;

  function closeMenu() { setMenu(false); requestAnimationFrame(() => navButton.current?.focus()); }
  function closeFolderMenu() { setFolderMenu(false); requestAnimationFrame(() => folderButton.current?.focus()); }

  return <div className={`ws-platform${navCollapsed ? ' is-nav-collapsed' : ''}`} data-theme={account?.theme ?? 'light'}>
    <WorkspaceNav page={page === 'topic' ? (folder?.free ? 'tutor' : 'home') : page} menu={menu} onNavigate={selectSection} onClose={closeMenu} />
    <main className="ws-main" inert={menu}>
      <header className="ws-topbar">
        <button ref={navButton} type="button" className="ws-icon-button ws-menu-toggle" aria-label="Меню обучения" aria-expanded={isNarrow ? menu : !navCollapsed} aria-controls="workspace-nav" onClick={() => {
          if (isNarrow) { setMenu(true); requestAnimationFrame(() => document.querySelector('.ws-brand')?.focus()); }
          else setNavCollapsed(value => !value);
        }}><Glyph name="menu" /></button>
        <span className="ws-crumb"><button type="button" onClick={() => navigate({ page: 'home' })}>Высшая математика</button><Glyph name="right" size={13} /><b>{folder?.name ?? (page === 'topic' ? 'Тема' : titles[page])}</b></span>
        {sidebar && <button ref={folderButton} type="button" className="ws-icon-button ws-folder-toggle" aria-label="Открыть меню темы" aria-expanded={folderMenu} onClick={() => {
          setFolderMenu(true); requestAnimationFrame(() => document.querySelector('.ws-parent')?.focus());
        }}><Glyph name="topics" /></button>}
        <button type="button" className="ws-top-account" aria-label={account ? `Профиль: ${account.name}` : 'Войти'} onClick={() => selectSection('profile')}>
          {account && <span className="ws-account-name">{account.name}</span>}<span className="ws-avatar"><Glyph name="user" size={19} /></span>
        </button>
      </header>
      <div className={`ws-main-body${sidebar ? ' has-folder' : ''}`} onKeyDown={event => { if (folderMenu && event.key === 'Escape') closeFolderMenu(); }}>
        {folderMenu && <button className="ws-folder-scrim" type="button" tabIndex={-1} aria-label="Закрыть список чатов" onClick={closeFolderMenu} />}
        {sidebar}<div className="ws-main-content" inert={folderMenu} key={`${account?.id ?? 'guest'}:${page}:${id ?? ''}:${tab ?? ''}:${item ?? ''}`}>
          {account && accountError && <ErrorNotice error={accountError} />}
          {newChat?.id === id && newChat?.error && <ErrorNotice error={newChat.error} retry={startChat} />}{content}</div>
      </div>
    </main>
    {folderForm && account && <FolderForm onClose={() => setFolderForm(false)} onSave={async data => {
      const created = await request('/api/workspace/folders', data); refresh(); setFolderForm(false); openFolder(created.id);
    }} />}
  </div>;
}
