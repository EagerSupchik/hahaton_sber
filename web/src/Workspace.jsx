import { useEffect, useRef, useState } from 'react';
import { request } from './api.js';
import { FolderChecks } from './FolderChecks.jsx';
import { FolderChat, FolderOverview, FolderSidebar, NewFolderChat, folderPath } from './FolderStudy.jsx';
import { AccountPanel, ErrorNotice, FolderForm, FolderGrid, FolderHome, Progress, SignIn, WorkspaceNav, sections } from './WorkspacePanels.jsx';
import { Glyph } from './WorkspaceIcons.jsx';

const titles = Object.fromEntries([...sections.map(([page, title]) => [page, title]), ['profile', 'Профиль'], ['settings', 'Настройки']]);

function routeFromHash() {
  const [page, id, tab, item] = location.hash.slice(1).split('/');
  if (page === 'folder' && id) return { page, id, tab: ['chat', 'new', 'checks'].includes(tab) ? tab : 'overview', item };
  return { page: Object.hasOwn(titles, page) ? page : 'home' };
}

function hashFromRoute(route) {
  return route.page === 'folder' ? `#${['folder', route.id, route.tab, route.item].filter(Boolean).join('/')}` : route.page === 'home' ? '' : `#${route.page}`;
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
  return <div className="ws-content-inner"><header className="ws-page-title"><div><h1>Результаты проверочных</h1><p>Сданные работы из всех тематических папок.</p></div></header>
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
  const [folderForm, setFolderForm] = useState(undefined);
  const [menu, setMenu] = useState(false);
  const [folderMenu, setFolderMenu] = useState(false);
  const navButton = useRef(null);
  const folderButton = useRef(null);
  const { page, id, tab, item } = route;
  const folderState = useData(account && id ? folderPath(id) : null, account?.id, revision);
  const folders = useData(account ? '/api/workspace/folders' : null, account?.id, revision);
  const progress = useData(account && page === 'progress' ? '/api/workspace/stats' : null, account?.id, revision);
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
    const layout = matchMedia('(max-width: 760px)');
    const onResize = event => { if (!event.matches) { setMenu(false); setFolderMenu(false); } };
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
  function openFolder(folderId, view = 'overview', entry) { navigate({ page: 'folder', id: folderId, tab: view, item: entry }); }
  function selectSection(section) {
    if (account && section === 'tutor') {
      const free = folders.data?.find(item => item.free);
      if (free) { openFolder(free.id); return; }
    }
    navigate({ page: section });
  }
  function onSignedIn(profile) { setAccount(profile); setAccountError(''); refresh(); }
  async function logout() {
    try { await request('/api/account/logout', {}); setAccount(null); setAccountError(''); navigate({ page: 'home' }); }
    catch (failure) { setAccountError(failure.message); }
  }

  function chatCreated(chatId) { refresh(); openFolder(id, 'chat', chatId); }
  let content;
  let sidebar;
  if (account === undefined) content = <div className="ws-content-inner"><p role="status">Открываем «Шаг»…</p></div>;
  else if (!account) content = <div className="ws-content-inner"><ErrorNotice error={accountError} /><SignIn onSuccess={onSignedIn} /></div>;
  else if (page === 'folder') {
    if (!folder) content = <div className="ws-content-inner"><ErrorNotice error={folderState.error} retry={refresh} />{!folderState.error && <p role="status">Открываем папку…</p>}</div>;
    else {
      sidebar = <div className={`ws-folder-nav-wrap${folderMenu ? ' is-open' : ''}`}><FolderSidebar folder={folder} tab={tab} chatId={item}
        onBack={() => folder.parent_id ? openFolder(folder.parent_id) : navigate({ page: 'home' })} onOverview={() => openFolder(id)}
        onChat={entry => openFolder(id, 'chat', entry)} onChecks={() => openFolder(id, 'checks')} onNew={() => openFolder(id, 'new')}
        onSubfolder={() => { setFolderMenu(false); setFolderForm(folder); }} /></div>;
      if (tab === 'checks' && !folder.free) content = <FolderChecks key={`${id}:${item ?? ''}`} folder={folder} requestedId={item} onStats={refresh} onReview={chatCreated} />;
      else if (tab === 'new') content = <NewFolderChat key={id} folder={folder} onCreated={chatCreated} />;
      else if (tab === 'chat' && item) content = <FolderChat key={item} chatId={item} folderId={id} onUpdate={refresh} onReviewBack={work => openFolder(id, 'checks', work)} onNew={() => openFolder(id, 'new')} />;
      else content = <FolderOverview folder={folder} children={(folders.data ?? []).filter(child => child.parent_id === id)} onNew={() => openFolder(id, 'new')} onSubfolder={() => setFolderForm(folder)} onOpen={openFolder} />;
    }
  } else if (page === 'profile' || page === 'settings') content = <AccountPanel key={`${account.id}:${page}`} account={account} settings={page === 'settings'} onUpdate={setAccount} onLogout={logout} />;
  else if (page === 'progress') content = progress.data ? <Progress stats={progress.data} /> : <div className="ws-content-inner"><ErrorNotice error={progress.error} retry={refresh} />{!progress.error && <p role="status">Загружаем прогресс…</p>}</div>;
  else if (page === 'tests') content = archive.data ? <AssessmentArchive works={archive.data} onOpen={openFolder} /> : <div className="ws-content-inner"><ErrorNotice error={archive.error} retry={refresh} />{!archive.error && <p role="status">Загружаем результаты…</p>}</div>;
  else if (folders.data && (page === 'tasks' || page === 'controls')) {
    const choices = page === 'controls' ? folders.data.filter(folder => !folder.free) : folders.data;
    content = <div className="ws-content-inner"><header className="ws-page-title"><div><h1>{titles[page]}</h1><p>{page === 'controls' ? 'Открой папку, чтобы начать или продолжить работу по теме.' : 'Выбери папку для нового задания.'}</p></div></header>
      {choices.length ? <FolderGrid folders={choices} onOpen={folderId => openFolder(folderId, page === 'controls' ? 'checks' : 'new')} /> :
        <div className="ws-empty"><span className="ws-hero-icon"><Glyph name="folders" size={32} /></span><h2>Создай тематическую папку</h2><button type="button" className="ws-button" onClick={() => setFolderForm(null)}>Новая папка</button></div>}</div>;
  } else if (folders.data) content = <FolderHome folders={folders.data} account={account} onCreate={() => setFolderForm(null)} onOpen={openFolder} />;
  else content = <div className="ws-content-inner"><ErrorNotice error={folders.error} retry={refresh} />{!folders.error && <p role="status">Загружаем папки…</p>}</div>;

  function closeMenu() { setMenu(false); requestAnimationFrame(() => navButton.current?.focus()); }
  function closeFolderMenu() { setFolderMenu(false); requestAnimationFrame(() => folderButton.current?.focus()); }

  return <div className="ws-platform" data-theme={account?.theme ?? 'light'}>
    <WorkspaceNav account={account} page={page} menu={menu} onNavigate={selectSection} onClose={closeMenu} />
    <main className="ws-main" inert={menu}>
      <header className="ws-topbar">
        <button ref={navButton} type="button" className="ws-icon-button ws-mobile-menu" aria-label="Открыть меню обучения" aria-expanded={menu} aria-controls="workspace-nav" onClick={() => {
          setMenu(true); requestAnimationFrame(() => document.querySelector('.ws-brand')?.focus());
        }}><Glyph name="menu" /></button>
        <span className="ws-crumb"><button type="button" onClick={() => navigate({ page: 'home' })}>Высшая математика</button><Glyph name="right" size={13} /><b>{folder?.name ?? (page === 'folder' ? 'Папка' : titles[page])}</b></span>
        {sidebar && <button ref={folderButton} type="button" className="ws-icon-button ws-folder-toggle" aria-label="Открыть меню папки" aria-expanded={folderMenu} onClick={() => {
          setFolderMenu(true); requestAnimationFrame(() => document.querySelector('.ws-parent')?.focus());
        }}><Glyph name="folder" /></button>}
        <button type="button" className="ws-avatar ws-top-account" aria-label={account ? 'Открыть профиль' : 'Войти'} onClick={() => selectSection('profile')}><Glyph name="user" size={19} /></button>
      </header>
      <div className={`ws-main-body${sidebar ? ' has-folder' : ''}`} onKeyDown={event => { if (folderMenu && event.key === 'Escape') closeFolderMenu(); }}>
        {folderMenu && <button className="ws-folder-scrim" type="button" tabIndex={-1} aria-label="Закрыть список чатов" onClick={closeFolderMenu} />}
        {sidebar}<div className="ws-main-content" inert={folderMenu} key={`${account?.id ?? 'guest'}:${page}:${id ?? ''}:${tab ?? ''}:${item ?? ''}`}>
          {account && accountError && <ErrorNotice error={accountError} />}{content}</div>
      </div>
    </main>
    {folderForm !== undefined && account && <FolderForm parent={folderForm} onClose={() => setFolderForm(undefined)} onSave={async data => {
      const created = await request('/api/workspace/folders', data); refresh(); setFolderForm(undefined); openFolder(created.id);
    }} />}
  </div>;
}
