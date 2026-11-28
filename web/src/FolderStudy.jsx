import { Fragment, useEffect, useRef, useState } from 'react';
import { createRequestId, request } from './api.js';
import { Problem } from './MathContent.jsx';
import { plainMathText } from './math-format.js';
import { loadSolutionFiles, readSolutionFile, saveSolutionFile, solutionText, SOLUTION_TYPES } from './solution-files.js';
import { SolutionAttachment } from './StudyPanels.jsx';
import { MAX_TEXT, TOPICS } from './study.js';
import { ErrorNotice } from './WorkspacePanels.jsx';
import { Glyph } from './WorkspaceIcons.jsx';

export const folderPath = id => `/api/workspace/folders/${encodeURIComponent(id)}`;
const chatPath = id => `/api/workspace/chats/${encodeURIComponent(id)}`;

export function FolderSidebar({ folder, tab, chatId, onBack, onChat, onNew, onChecks, onOverview, creating }) {
  return <aside className="ws-folder-nav" aria-label={`Тема ${folder.name}`}>
    <button type="button" className="ws-link ws-parent" onClick={onBack}><Glyph name="back" size={18} />Все темы</button>
    <button type="button" className="ws-folder-label" onClick={onOverview} aria-current={tab === 'overview' ? 'page' : undefined}><span><Glyph name={folder.free ? 'chat' : 'topics'} /></span><strong>{folder.name}</strong></button>
    <button type="button" className="ws-button ws-new-chat" disabled={creating} onClick={onNew}><Glyph name="plus" />{creating ? 'Открываем…' : 'Новый чат'}</button>
    {!folder.free && <div className="ws-folder-tools">
      <button type="button" className="ws-link" onClick={onChecks} aria-current={tab === 'checks' ? 'page' : undefined}><Glyph name="tasks" />Проверочные работы</button>
    </div>}
    <nav className="ws-chat-list" aria-label="Чаты темы"><h2>Чаты</h2>
      {folder.chats.length === 0 && <p>Пока нет чатов</p>}
      {folder.chats.map(chat => <button key={chat.id} type="button" className="ws-link" aria-current={chat.id === chatId && tab === 'chat' ? 'page' : undefined} onClick={() => onChat(chat.id)}>
        <Glyph name={chat.status === 'completed' ? 'check' : 'chat'} size={17} /><span>{chat.title}</span></button>)}
    </nav>
  </aside>;
}

export function FolderOverview({ folder, onChat, onNew, creating }) {
  return <div className="ws-content-inner ws-folder-overview">
    <header className="ws-page-title"><div><h1>{folder.name}</h1>{folder.free ? <p>Каждый чат начинается с чистого листа.</p> : folder.name !== folder.topic && <p>{folder.topic}</p>}</div></header>
    {folder.material && <details className="ws-material"><summary>Материалы темы</summary><p>{folder.material}</p></details>}
    {folder.chats.length === 0 ? <div className="ws-empty"><span className="ws-hero-icon"><Glyph name="chat" size={32} /></span><h2>Начни новый чат</h2>
      <button type="button" className="ws-button" disabled={creating} onClick={onNew}><Glyph name="plus" size={18} />{creating ? 'Открываем…' : 'Новый чат'}</button></div> :
      <div className="ws-check-history">{folder.chats.map(chat => <button key={chat.id} type="button" className="ws-history-item" onClick={() => onChat(chat.id)}>
        <Glyph name={chat.status === 'completed' ? 'check' : 'chat'} /><span>{chat.title}</span><Glyph name="right" size={16} />
      </button>)}</div>}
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

export const assessmentFormats = {
  choice: 'Тест', short: 'Только ответ', explained: 'С пояснениями',
};

function AssessmentOffer({ offer, busy, onDecide, onOpen }) {
  const [format, setFormat] = useState(offer.format ?? 'explained');
  if (offer.status === 'declined') return null;
  if (offer.work_id) return <div className="ws-offer">
    <Glyph name="tasks" /><div><strong>{offer.status === 'ready' ? 'Проверочная работа готова' : 'В этой теме уже есть проверочная'}</strong>
      <button type="button" className="ws-link ws-inline" onClick={() => onOpen(offer.work_id)}>{offer.status === 'ready' ? 'Открыть проверочную' : 'Продолжить работу'}<Glyph name="right" size={16} /></button></div>
  </div>;
  const confirmed = offer.status === 'confirmed';
  return <div className="ws-offer"><Glyph name="tasks" /><div>
    <strong>Хочешь проверить, как освоил тему?</strong>
    <fieldset className="ws-offer-formats" disabled={busy || confirmed}><legend>Формат работы</legend>
      {Object.entries(assessmentFormats).map(([id, label]) => <label key={id}><input type="radio" name="assessment-format" value={id} checked={format === id} onChange={() => setFormat(id)} /><span>{label}</span></label>)}
    </fieldset>
    <div className="ws-offer-actions">
      {!confirmed && <button type="button" className="ws-button ws-secondary" disabled={busy} onClick={() => onDecide('declined')}>Не сейчас</button>}
      <button type="button" className="ws-button" disabled={busy} onClick={() => onDecide(format)}>{busy ? 'Подождите…' : confirmed ? 'Продолжить создание' : 'Создать проверочную'}</button>
    </div>
  </div></div>;
}

export function FolderChat({ chatId, folder, onUpdate, onReviewBack, onNew, onTopics }) {
  const [view, setView] = useState(null);
  const [draft, setDraft] = useState('');
  const [attachment, setAttachment] = useState(null);
  const [files, setFiles] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [changing, setChanging] = useState(false);
  const scroll = useRef(null);
  const input = useRef(null);
  const session = view?.session;
  const latestRequest = useRef(null);

  useEffect(() => {
    let active = true;
    request(chatPath(chatId)).then(value => {
      if (!active) return;
      if (value.chat.folder_id !== folder.id) { setError({ message: 'Чат не найден в этой теме.' }); return; }
      setView(value);
    }).catch(failure => { if (active) setError({ message: failure.message }); });
    loadSolutionFiles(chatId).then(items => { if (active) setFiles(Object.fromEntries(items.map(item => [item.index, item.file]))); }).catch(() => {});
    return () => { active = false; };
  }, [chatId, folder.id]);
  useEffect(() => { if (scroll.current && session?.version > 0) scroll.current.scrollTop = scroll.current.scrollHeight; }, [session?.version, session?.assessment_offer?.status, busy]);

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
        setDraft(''); setAttachment(null); setChanging(false);
        if (file) {
          const index = updated.messages.findLastIndex(message => ['user', 'action'].includes(message.role));
          setFiles(previous => ({ ...previous, [index]: file }));
          try { await saveSolutionFile({ sessionId: chatId, index, file }); }
          catch { setError({ message: 'Не удалось сохранить вложение в браузере.' }); }
        }
      }
      latestRequest.current = null;
      if (updated.status !== session.status || updated.subtopic !== session.subtopic) onUpdate();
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

  function submit(hint = false, command) {
    if (busy || !session) return;
    try {
      const text = command ?? (hint ? 'Мне нужен вопрос проще' : solutionText(draft, attachment));
      if (!text) return;
      const change = changing && !command && !hint;
      const previous = latestRequest.current;
      const body = previous && previous.text === text && previous.hint === hint && Boolean(previous.change_subtopic) === change && previous.expected_version === session.version ? previous :
        { text, hint, ...(change ? { change_subtopic: true } : {}), expected_version: session.version, request_id: createRequestId() };
      latestRequest.current = body;
      send(body, hint || command ? null : attachment?.file);
    } catch (failure) { setError({ message: failure.message }); }
  }

  async function decide(decision) {
    const offer = session.assessment_offer;
    if (busy || !offer) return;
    setBusy(true); setError(null);
    try {
      const updated = await request(`${chatPath(chatId)}/assessment-offer`, { offer_id: offer.id, decision });
      setView(previous => ({ ...previous, session: updated }));
      onUpdate();
    } catch (failure) {
      try { setView(await request(chatPath(chatId))); } catch { /* Keep the open chat available for a retry. */ }
      setError({ message: failure.message });
    } finally { setBusy(false); }
  }

  if (!view) return <div className="ws-content-inner"><ErrorNotice error={error?.message} />{!error && <p role="status">Открываем чат…</p>}</div>;
  const reviewId = view.chat.review_key?.split(':')[0];
  const thematic = !folder.free && !reviewId;
  const choosing = changing || session.choosing_subtopic;
  const tasks = new Map((session.tasks ?? (session.task ? [{ index: 0, task: session.task_display || session.task }] : [])).map(item => [item.index, item.task]));
  const currentTaskIndex = [...tasks.keys()].at(-1) ?? 0;
  const latestTutorEntry = session.messages.findLast(({ role }, index) =>
    index >= currentTaskIndex && (role === 'assistant' || role === 'guidance'));
  const offer = session.assessment_offer;
  const reviewAnswer = reviewId && <div className="ws-review-answer"><strong>Ответ в проверочной</strong><p>{plainMathText(view.chat.review_text ?? '')}</p></div>;
  return <section className="ws-chat" aria-label="Учебный чат">
    <div className="ws-chat-scroll" ref={scroll}><div className="ws-content-inner ws-narrow">
      {reviewId && <button type="button" className="ws-link ws-inline" onClick={() => onReviewBack(reviewId)}><Glyph name="back" size={16} />К результату работы</button>}
      <h1 className="ws-chat-title">{session.subtopic || view.chat.title}</h1>
      <div className="ws-messages" role="log" aria-live="polite">{session.messages.map((message, index) => <Fragment key={index}>
        {tasks.has(index) && <Problem task={tasks.get(index)} />}
        {index === 0 && reviewAnswer}
        {message.role !== 'guidance' && <article className={`ws-message ${['user', 'action'].includes(message.role) ? 'is-student' : 'is-tutor'}`}>
        {message.role === 'assistant' && <span className="ws-avatar"><Glyph name="logo" size={17} /></span>}
        <div>{['notice', 'assistant'].includes(message.role) && <small>{message.role === 'assistant' ? 'Шаг' : 'Учебный чат'}</small>}
          <p>{plainMathText(message.content)}</p>
          {message.role === 'notice' && <button type="button" className="ws-link ws-inline" onClick={onTopics}>К темам<Glyph name="right" size={16} /></button>}
          {files[index] && <SolutionAttachment file={files[index]} />}</div>
      </article>}</Fragment>)}
        {tasks.has(session.messages.length) && <Problem task={tasks.get(session.messages.length)} />}
        {session.messages.length === 0 && reviewAnswer}
      </div>
      {session.choosing_subtopic && <p className="ws-muted ws-chat-state" role="status">Напиши, какую подтему хочешь повторить.</p>}
      {!choosing && session.task && session.status === 'active' && session.messages.length === 0 && <button className="ws-button ws-secondary" type="button" disabled={busy}
        onClick={() => submit(true, 'С чего начать?')}>Начать разбор</button>}
      {session.status === 'completed' && !choosing && thematic && <div className="ws-completed"><Glyph name="check" /><strong>Задача решена</strong></div>}
      {offer && <AssessmentOffer key={`${offer.id}:${offer.status}`} offer={offer} busy={busy} onDecide={decide} onOpen={onReviewBack} />}
      {!busy && !error && !choosing && session.status === 'active' && latestTutorEntry?.role === 'guidance' &&
        <button className="ws-button ws-secondary ws-chat-state" type="button"
          onClick={() => submit(true, 'Дай короткую подсказку')}>Продолжить разбор</button>}
      {busy && <p className="ws-muted" role="status">Подождите…</p>}
    </div></div>
    <div className="ws-dock"><div className="ws-content-inner ws-narrow">
      <ErrorNotice error={error?.message} retry={busy ? undefined : error?.retry} />
      {session.status === 'completed' && !thematic ? <div className="ws-completed"><Glyph name="check" /><strong>Задача решена</strong><button type="button" className="ws-button" onClick={onNew}>Новый чат</button></div> :
        <form className="ws-composer" onSubmit={event => { event.preventDefault(); submit(); }}>
          {attachment && <div className="ws-composer-file"><SolutionAttachment file={attachment.file} compact onRemove={busy ? undefined : () => setAttachment(null)} />
            {!attachment.text && <p>Добавь текст решения, чтобы тьютор мог его проверить.</p>}</div>}
          <textarea ref={input} aria-label={choosing ? 'Подтема' : 'Твоё рассуждение'} rows={2} maxLength={MAX_TEXT} value={draft} readOnly={busy}
            placeholder={choosing ? 'Например, пределы при x → ∞' : session.status === 'completed' ? 'Можно попросить следующую задачу или сменить подтему…' : 'Напиши, как ты рассуждаешь…'}
            onChange={event => { setDraft(event.target.value); setError(null); }} onPaste={event => {
              const file = [...event.clipboardData.files].find(item => item.type.startsWith('image/'));
              if (file && !busy) { event.preventDefault(); attach(file); }
            }} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(); } }} />
          <div className="ws-compose-actions"><label className="ws-composer-tool ws-file" title="Прикрепить файл"><Glyph name="plus" size={18} /><input type="file" aria-label="Прикрепить файл" accept={SOLUTION_TYPES} disabled={busy} onChange={event => { attach(event.target.files[0]); event.target.value = ''; }} /></label>
            <button type="button" className="ws-composer-tool" aria-label="Вопрос проще" title="Вопрос проще" disabled={busy || choosing || session.status === 'completed'} onClick={() => submit(true)}><Glyph name="question" size={18} /></button>
            {thematic && Boolean(session.task) && !session.choosing_subtopic && <button type="button" className="ws-composer-tool ws-composer-switch" aria-pressed={changing} disabled={busy} onClick={() => {
              setChanging(value => !value); input.current?.focus();
            }}><Glyph name="swap" size={17} />{changing ? 'Отменить смену' : 'Сменить подтему'}</button>}
            {thematic && session.status === 'completed' && !choosing && <button type="button" className="ws-composer-tool ws-composer-switch" disabled={busy} onClick={() => submit(false, 'Следующая задача')}>Следующая задача</button>}
            <button type="submit" className="ws-button ws-send" aria-label="Отправить" disabled={busy || !(draft.trim() || attachment?.text)}><Glyph name="send" /></button></div>
        </form>}
    </div></div>
  </section>;
}
