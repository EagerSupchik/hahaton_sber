import { useEffect, useRef, useState } from 'react';
import { request } from './api.js';
import { THEMES } from './profiles.js';
import { TOPICS, getTopic } from './study.js';
import { Glyph } from './WorkspaceIcons.jsx';

export const sections = [
  ['home', 'Обзор', 'overview'], ['tasks', 'Задачи', 'tasks'], ['tests', 'Тесты', 'check'],
  ['controls', 'Контрольные', 'clock'], ['tutor', 'Тьютор', 'chat'], ['progress', 'Прогресс', 'progress'],
];

export function WorkspaceNav({ account, page, menu, onNavigate, onClose }) {
  return <>
    {menu && <button className="ws-scrim" type="button" tabIndex={-1} aria-label="Закрыть меню" onClick={onClose} />}
    <aside className={`ws-nav${menu ? ' is-open' : ''}`} id="workspace-nav" onKeyDown={event => { if (event.key === 'Escape') onClose(); }}>
      <button type="button" className="ws-brand" onClick={() => onNavigate('home')}><span><Glyph name="logo" size={23} /></span>Шаг</button>
      <nav aria-label="Разделы обучения">{sections.map(([id, label, icon]) => <button type="button" className="ws-link" key={id}
        aria-current={(page === id || (page === 'folder' && id === 'home')) ? 'page' : undefined} onClick={() => onNavigate(id)}><Glyph name={icon} />{label}</button>)}</nav>
      <div className="ws-nav-foot">
        <button type="button" className="ws-link" aria-current={page === 'settings' ? 'page' : undefined} onClick={() => onNavigate('settings')}><Glyph name="settings" />Настройки</button>
        <button type="button" className="ws-profile-link" onClick={() => onNavigate('profile')}><span className="ws-avatar"><Glyph name="user" size={19} /></span><span>{account?.name ?? 'Войти'}{account && <small>Профиль</small>}</span><Glyph name="right" size={16} /></button>
      </div>
    </aside>
  </>;
}

export function ErrorNotice({ error, retry }) {
  return error ? <div className="ws-error" role="alert"><Glyph name="info" /><span>{error}</span>{retry && <button type="button" className="ws-button ws-secondary" onClick={retry}>Повторить</button>}</div> : null;
}

export function SignIn({ onSuccess }) {
  const [mode, setMode] = useState('login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const registering = mode === 'register';
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError('');
    try { onSuccess(await request(`/api/account/${mode}`, data)); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <section className="ws-auth">
    <div className="ws-auth-intro"><span className="ws-hero-icon"><Glyph name="folders" size={33} /></span><h1>Твои темы.<br />Твой темп.</h1>
      <p>Собирай чаты и проверочные работы в учебных папках.</p>
      <div className="ws-auth-folder"><Glyph name="folder" /><span>Свободные чаты</span></div>
    </div>
    <form className="ws-auth-form" onSubmit={submit}>
      <div className="ws-segment" aria-label="Аккаунт">
        <button type="button" aria-pressed={!registering} disabled={busy} onClick={() => { setMode('login'); setError(''); }}>Вход</button>
        <button type="button" aria-pressed={registering} disabled={busy} onClick={() => { setMode('register'); setError(''); }}>Регистрация</button>
      </div>
      <h2>{registering ? 'Создай аккаунт' : 'Войди в «Шаг»'}</h2>
      {registering && <label>Имя<input name="name" maxLength={48} required autoComplete="name" /></label>}
      <label>Электронная почта<input name="email" type="email" required maxLength={254} autoComplete="email" /></label>
      <label>Пароль<input name="password" type="password" required minLength={registering ? 8 : undefined} maxLength={128}
        autoComplete={registering ? 'new-password' : 'current-password'} /></label>
      <ErrorNotice error={error} />
      <button type="submit" className="ws-button" disabled={busy}>{busy ? 'Подождите…' : registering ? 'Зарегистрироваться' : 'Войти'}</button>
    </form>
  </section>;
}

function FolderTile({ folder, onOpen }) {
  return <button className={`ws-folder-card${folder.free ? ' is-free' : ''}`} type="button" onClick={() => onOpen(folder.id)}>
    <span className="ws-folder-icon"><Glyph name={folder.free ? 'chat' : 'folder'} size={29} /></span><span className="ws-folder-card-title">{folder.name}</span>
    <span className="ws-folder-topic">{folder.free ? 'Отдельные разговоры' : folder.topic}</span>
    <span className="ws-folder-count"><Glyph name="chat" size={15} />{folder.chat_count}{Boolean(folder.folder_count) && <><Glyph name="folder" size={15} />{folder.folder_count}</>}</span>
    <span className="ws-folder-open"><Glyph name="right" size={18} /></span>
  </button>;
}

export function FolderGrid({ folders, onOpen }) {
  return <div className="ws-folder-grid">{folders.map(folder => <FolderTile key={folder.id} folder={folder} onOpen={onOpen} />)}</div>;
}

export function FolderHome({ folders, account, onCreate, onOpen }) {
  return <div className="ws-content-inner">
    <header className="ws-page-title"><div><h1>Мои папки</h1><p>{account.name}, выбери тему, с которой хочешь продолжить.</p></div><button type="button" className="ws-button" onClick={onCreate}><Glyph name="plus" />Новая папка</button></header>
    <FolderGrid folders={folders.filter(folder => !folder.parent_id)} onOpen={onOpen} />
  </div>;
}

export function FolderForm({ parent, onClose, onSave }) {
  const dialog = useRef(null);
  const [topic, setTopic] = useState(parent?.topic ?? '');
  const [catalog, setCatalog] = useState(parent?.catalog_topic ?? 'custom');
  const [material, setMaterial] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(false);
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);
  async function loadMaterial(event) {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    setError('');
    if (!/\.(txt|md)$/iu.test(file.name) || file.size > 24000) { setError('Выбери текстовый файл TXT или Markdown до 24 КБ.'); return; }
    setReading(true);
    try {
      const text = (await file.text()).trim();
      if (!text || text.length > 6000 || /[\u0000\uFFFD]/u.test(text)) throw new Error('Материал должен содержать до 6000 символов в UTF-8.');
      setMaterial(text);
    } catch (failure) { setError(failure.message); }
    finally { setReading(false); }
  }
  async function submit(event) {
    event.preventDefault();
    if (busy || reading) return;
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError('');
    try { await onSave({ ...fields, topic, catalog_topic: catalog, material, parent_id: parent?.id ?? null }); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <dialog className="ws-dialog" ref={dialog} aria-labelledby="folder-form-heading" onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <form onSubmit={submit}><div className="ws-dialog-heading"><h2 id="folder-form-heading">{parent ? 'Новая подпапка' : 'Новая папка'}</h2><button type="button" className="ws-icon-button" disabled={busy} aria-label="Закрыть" onClick={onClose}><Glyph name="close" /></button></div>
      <label>Название папки<input name="name" maxLength={72} required placeholder="Например, подготовка к зачёту" /></label>
      <label>Раздел<select value={catalog} onChange={event => { setCatalog(event.target.value); setTopic(getTopic(event.target.value)?.title ?? ''); }}>
        <option value="custom">Своя тема</option>{TOPICS.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
      <label>Тема занятий<input value={topic} onChange={event => setTopic(event.target.value)} required minLength={2} maxLength={140} placeholder="Например, пределы последовательностей" /></label>
      <label>Материалы <small>необязательно</small><textarea rows={3} maxLength={6000} value={material} onChange={event => setMaterial(event.target.value)} placeholder="Вставь конспект, выдержку или обозначения курса" /></label>
      <label className="ws-file"><Glyph name="attach" size={17} /><span>Загрузить TXT или Markdown</span><input type="file" aria-label="Загрузить материалы" accept=".txt,.md,text/plain,text/markdown" onChange={loadMaterial} disabled={busy || reading} /></label>
      <ErrorNotice error={error} />
      <div className="ws-dialog-actions"><button className="ws-button ws-secondary" type="button" disabled={busy} onClick={onClose}>Отмена</button><button className="ws-button" type="submit" disabled={busy || reading}>{busy ? 'Сохраняем…' : 'Создать'}</button></div>
    </form>
  </dialog>;
}

export function Progress({ stats }) {
  return <div className="ws-content-inner"><header className="ws-page-title"><div><h1>Прогресс</h1><p>Подтверждённые решения и результаты работ по темам.</p></div></header>
    {!stats.length ? <div className="ws-empty"><Glyph name="progress" size={35} /><h2>Пока нет результатов</h2></div> :
      <div className="ws-stats">{stats.map(item => <article key={item.topic}>
        <div><h2>{getTopic(item.topic)?.title ?? (item.topic === 'free' ? 'Свободные чаты' : item.topic)}</h2><p>Решено в чате: {item.solved} из {item.chats}</p></div>
        <div><strong>{item.solved || item.answered ? `${['', 'Начальный', 'Базовый', 'Повышенный'][item.difficulty]} уровень` : 'Пока нет данных об уровне'}</strong><p>{item.answered ? `Проверочные: ${item.correct} из ${item.answered}` : 'Проверочные ещё не сданы'}</p></div>
      </article>)}</div>}
  </div>;
}

export function AccountPanel({ account, settings, onUpdate, onLogout }) {
  const [name, setName] = useState(account.name);
  const [theme, setTheme] = useState(account.theme);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError(''); setSaved(false);
    try { onUpdate(await request('/api/account/settings', { name: name.trim(), theme })); setSaved(true); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <div className="ws-content-inner"><header className="ws-page-title"><h1>{settings ? 'Настройки' : 'Профиль'}</h1></header>
    <form className="ws-account-panel" onSubmit={submit}>
      {settings ? <><label>Оформление<select value={theme} onChange={event => { setTheme(event.target.value); setSaved(false); }}>{THEMES.map(option => <option key={option.id} value={option.id}>{option.title}</option>)}</select></label></> :
        <><label>Имя<input value={name} onChange={event => { setName(event.target.value); setSaved(false); }} required maxLength={48} /></label><label>Электронная почта<input value={account.email} readOnly /></label></>}
      <ErrorNotice error={error} /><div className="ws-dialog-actions"><span role="status">{saved && 'Изменения сохранены'}</span><button type="submit" className="ws-button" disabled={busy}>Сохранить</button></div>
    </form>
    {!settings && <button className="ws-button ws-secondary ws-logout" type="button" onClick={onLogout}><Glyph name="logout" />Выйти из аккаунта</button>}
  </div>;
}
