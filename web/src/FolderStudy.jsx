import { useEffect, useRef, useState } from 'react';
import { createRequestId, request } from './api.js';
import { MathText, Problem } from './MathContent.jsx';
import { loadSolutionFiles, readSolutionFile, saveSolutionFile, solutionText, SOLUTION_TYPES } from './solution-files.js';
import { SolutionAttachment } from './StudyPanels.jsx';
import { MAX_TEXT, TOPICS } from './study.js';
import { ErrorNotice, FolderGrid } from './WorkspacePanels.jsx';
import { Glyph } from './WorkspaceIcons.jsx';

export const folderPath = id => `/api/workspace/folders/${encodeURIComponent(id)}`;
const chatPath = id => `/api/workspace/chats/${encodeURIComponent(id)}`;

export function FolderSidebar({ folder, tab, chatId, onBack, onChat, onNew, onChecks, onSubfolder, onOverview }) {
  return <aside className="ws-folder-nav" aria-label={`Папка ${folder.name}`}>
    <button type="button" className="ws-link ws-parent" onClick={onBack}><Glyph name="back" size={18} />{folder.parent_id ? 'Родительская папка' : 'Все папки'}</button>
    <button type="button" className="ws-folder-label" onClick={onOverview} aria-current={tab === 'overview' ? 'page' : undefined}><span><Glyph name={folder.free ? 'chat' : 'folder'} /></span><strong>{folder.name}</strong></button>
    <button type="button" className="ws-button ws-new-chat" onClick={onNew}><Glyph name="plus" />Новый чат</button>
    {!folder.free && <div className="ws-folder-tools">
      <button type="button" className="ws-link" onClick={onChecks} aria-current={tab === 'checks' ? 'page' : undefined}><Glyph name="tasks" />Проверочные работы</button>
      <button type="button" className="ws-link" onClick={onSubfolder}><Glyph name="folders" />Новая подпапка</button>
    </div>}
    <nav className="ws-chat-list" aria-label="Чаты папки"><h2>Чаты</h2>
      {folder.chats.length === 0 && <p>Пока нет чатов</p>}
      {folder.chats.map(chat => <button key={chat.id} type="button" className="ws-link" aria-current={chat.id === chatId && tab === 'chat' ? 'page' : undefined} onClick={() => onChat(chat.id)}>
        <Glyph name={chat.status === 'completed' ? 'check' : 'chat'} size={17} /><span>{chat.title}</span></button>)}
    </nav>
  </aside>;
}

export function FolderOverview({ folder, children, onNew, onSubfolder, onOpen }) {
  return <div className="ws-content-inner ws-folder-overview">
    <header className="ws-page-title"><div><h1>{folder.name}</h1><p>{folder.free ? 'Каждый чат начинается с чистого листа.' : folder.topic}</p></div></header>
    {!folder.free && <>{folder.material && <details className="ws-material"><summary>Материалы папки</summary><p><MathText text={folder.material} /></p></details>}
      <div className="ws-section-title"><h2>Подпапки</h2><button type="button" className="ws-button ws-secondary" onClick={onSubfolder}><Glyph name="plus" size={16} />Новая подпапка</button></div>
      {children.length ? <FolderGrid folders={children} onOpen={onOpen} /> : <p className="ws-muted">Пока нет подпапок.</p>}</>}
    {folder.chats.length === 0 && <div className="ws-empty"><span className="ws-hero-icon"><Glyph name="chat" size={32} /></span><h2>Начни новый чат</h2>
      <button type="button" className="ws-button" onClick={onNew}><Glyph name="plus" size={18} />Новый чат</button></div>}
  </div>;
}

export function NewFolderChat({ folder, onCreated }) {
  const [topic, setTopic] = useState('');
  const [task, setTask] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  async function submit(event) {
    event.preventDefault();
    const entered = task.trim();
    if (folder.free && !entered && !topic) { setError('Выбери тему или введи условие задачи.'); return; }
    if (entered && entered.length < 10) { setError('Условие должно содержать хотя бы 10 символов.'); return; }
    setBusy(true); setError('');
    try {
      const session = await request(`${folderPath(folder.id)}/chats`, { task: entered, catalog_topic: topic });
      if (mounted.current) onCreated(session.id);
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <div className="ws-content-inner ws-narrow"><header className="ws-page-title"><div><h1>Новый чат</h1><p>{folder.free ? 'Выбери тему или введи своё условие.' : folder.topic}</p></div></header>
    <form className="ws-account-panel" onSubmit={submit}>
      {folder.free && <label>Тема<select value={topic} onChange={event => setTopic(event.target.value)} disabled={busy}><option value="">Выбрать тему</option>
        {TOPICS.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>}
      <label>Своё условие<textarea rows={5} maxLength={MAX_TEXT} value={task} onChange={event => setTask(event.target.value)} readOnly={busy}
        placeholder="Постановка задачи, формула с новой строки" /></label>
      <ErrorNotice error={error} />
      <button type="submit" className="ws-button" disabled={busy}>{busy ? 'Открываем чат…' : 'Начать разбор'}</button>
    </form>
  </div>;
}

export function FolderChat({ chatId, folderId, onUpdate, onReviewBack, onNew }) {
  const [view, setView] = useState(null);
  const [draft, setDraft] = useState('');
  const [attachment, setAttachment] = useState(null);
  const [files, setFiles] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const scroll = useRef(null);
  const input = useRef(null);
  const session = view?.session;
  const latestRequest = useRef(null);

  useEffect(() => {
    let active = true;
    request(chatPath(chatId)).then(value => {
      if (!active) return;
      if (value.chat.folder_id !== folderId) { setError({ message: 'Чат не найден в этой папке.' }); return; }
      setView(value);
    }).catch(failure => { if (active) setError({ message: failure.message }); });
    loadSolutionFiles(chatId).then(items => { if (active) setFiles(Object.fromEntries(items.map(item => [item.index, item.file]))); }).catch(() => {});
    return () => { active = false; };
  }, [chatId, folderId]);
  useEffect(() => { if (scroll.current && session?.version > 0) scroll.current.scrollTop = scroll.current.scrollHeight; }, [session?.version, busy]);

  async function attach(file) {
    if (!file || busy) return;
    setError(null);
    try { setAttachment(await readSolutionFile(file)); latestRequest.current = null; }
    catch (failure) { setError({ message: failure.message }); }
  }

  async function send(body, file) {
    setBusy(true); setError(null);
    try {
      const updated = await request(`${chatPath(chatId)}/messages`, body);
      setView(previous => ({ ...previous, session: updated }));
      if (!body.hint) {
        setDraft(''); setAttachment(null);
        if (file) {
          const index = updated.messages.findLastIndex(message => message.role === 'user');
          setFiles(previous => ({ ...previous, [index]: file }));
          try { await saveSolutionFile({ sessionId: chatId, index, file }); }
          catch { setError({ message: 'Не удалось сохранить вложение в браузере.' }); }
        }
      }
      latestRequest.current = null;
      if (updated.status !== session.status) onUpdate();
    } catch (failure) {
      if (failure.status === 409) {
        try {
          setView(await request(chatPath(chatId)));
          latestRequest.current = null;
          setError({ message: 'Чат обновился. Проверь черновик и отправь его снова.' });
        } catch (refreshError) { setError({ message: refreshError.message, retry: () => send(body, file) }); }
      } else setError({ message: failure.message, retry: () => send(body, file) });
    } finally { setBusy(false); requestAnimationFrame(() => input.current?.focus()); }
  }

  function submit(hint = false) {
    if (busy || !session) return;
    try {
      const text = hint ? 'Мне нужен вопрос проще' : solutionText(draft, attachment);
      if (!text) return;
      const previous = latestRequest.current;
      const body = previous && previous.text === text && previous.hint === hint && previous.expected_version === session.version ? previous :
        { text, hint, expected_version: session.version, request_id: createRequestId() };
      latestRequest.current = body;
      send(body, hint ? null : attachment?.file);
    } catch (failure) { setError({ message: failure.message }); }
  }

  if (!view) return <div className="ws-content-inner"><ErrorNotice error={error?.message} />{!error && <p role="status">Открываем чат…</p>}</div>;
  const reviewId = view.chat.review_key?.split(':')[0];
  return <section className="ws-chat" aria-label="Учебный чат">
    <div className="ws-chat-scroll" ref={scroll}><div className="ws-content-inner ws-narrow">
      {reviewId && <button type="button" className="ws-link ws-inline" onClick={() => onReviewBack(reviewId)}><Glyph name="back" size={16} />К результату работы</button>}
      <h1 className="ws-chat-title">{view.chat.title}</h1>
      <Problem task={session.task} />
      {reviewId && <div className="ws-review-answer"><strong>Ответ в проверочной</strong><p><MathText text={view.chat.review_text ?? ''} /></p></div>}
      <div className="ws-messages" role="log" aria-live="polite">{session.messages.map((message, index) => <article key={index} className={`ws-message ${message.role === 'user' ? 'is-student' : 'is-tutor'}`}>
        {message.role === 'assistant' && <span className="ws-avatar"><Glyph name="logo" size={17} /></span>}
        <div><small>{message.role === 'user' ? 'Ты' : 'Шаг'}</small><p><MathText text={message.content} /></p>{files[index] && <SolutionAttachment file={files[index]} />}</div>
      </article>)}</div>
      {busy && <p className="ws-muted" role="status">Готовим следующий вопрос…</p>}
    </div></div>
    <div className="ws-dock"><div className="ws-content-inner ws-narrow">
      <ErrorNotice error={error?.message} retry={busy ? undefined : error?.retry} />
      {session.status === 'completed' ? <div className="ws-completed"><Glyph name="check" /><strong>Задача решена</strong><button type="button" className="ws-button" onClick={onNew}>Новый чат</button></div> :
        <form className="ws-composer" onSubmit={event => { event.preventDefault(); submit(); }}>
          {attachment && <div className="ws-composer-file"><SolutionAttachment file={attachment.file} compact onRemove={busy ? undefined : () => setAttachment(null)} />
            {!attachment.text && <p>Добавь текст решения, чтобы тьютор мог его проверить.</p>}</div>}
          <textarea ref={input} aria-label="Твоё рассуждение" rows={2} maxLength={MAX_TEXT} value={draft} readOnly={busy} placeholder="Напиши, как ты рассуждаешь…"
            onChange={event => { setDraft(event.target.value); setError(null); }} onPaste={event => {
              const file = [...event.clipboardData.files].find(item => item.type.startsWith('image/'));
              if (file && !busy) { event.preventDefault(); attach(file); }
            }} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(); } }} />
          <div className="ws-compose-actions"><label className="ws-file"><Glyph name="attach" size={18} /><span>Прикрепить файл</span><input type="file" aria-label="Прикрепить решение" accept={SOLUTION_TYPES} disabled={busy} onChange={event => { attach(event.target.files[0]); event.target.value = ''; }} /></label>
            <button type="button" className="ws-link ws-inline" disabled={busy} onClick={() => submit(true)}>Вопрос проще</button>
            <button type="submit" className="ws-button ws-send" aria-label="Отправить" disabled={busy || !(draft.trim() || attachment?.text)}><Glyph name="send" /></button></div>
        </form>}
    </div></div>
  </section>;
}
