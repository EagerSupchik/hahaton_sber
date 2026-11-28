import { useEffect, useRef, useState } from 'react';
import { createRequestId, createSession, generateExercise, getSession, readChats, saveChats, sendMessage } from './api.js';
import { Conversation, Icon, Sidebar, SolutionAttachment, Welcome } from './StudyPanels.jsx';
import { SOLUTION_TYPES, loadSolutionFiles, readSolutionFile, saveSolutionFile, solutionText } from './solution-files.js';
import { MAX_TEXT, getExercise, getTopic, makeSessionBody, nextExercise, parseOpening, splitTask } from './study.js';

const NEW_CHAT = 'new';
const HINT_TEXT = 'Мне нужен вопрос проще';

export function Tutor({ profileId, intent, onBusyChange, onSolved, onReturnToResult, getDifficulty }) {
  const [chats, setChats] = useState(() => readChats(profileId));
  const [thread, setThread] = useState(null);
  const [demo, setDemo] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [selectedTopic, setSelectedTopic] = useState(null);
  const [ownTask, setOwnTask] = useState(false);
  const [draftFiles, setDraftFiles] = useState({});
  const [solutions, setSolutions] = useState({});
  const [menuOpen, setMenuOpen] = useState(false);
  const [activity, setActivity] = useState(null);
  const [failure, setFailure] = useState(null);
  const [pendingBySession, setPendingBySession] = useState({});
  const locked = useRef(false);
  const handledIntent = useRef(null);
  const scroll = useRef(null);
  const composerInput = useRef(null);
  const menuToggle = useRef(null);

  const current = thread?.sessions.at(-1);
  const activeLesson = thread?.item.lessons.at(-1);
  const pending = current ? pendingBySession[current.id] : null;
  const draftFile = current ? draftFiles[current.id] : null;
  const currentTopic = getTopic(thread?.item.topicId) ?? (current?.scenario_id ? getTopic('limits') : undefined);
  const draftKey = thread?.item.id ?? NEW_CHAT;
  const draft = drafts[draftKey] ?? '';
  const completed = current?.status === 'completed';
  const welcome = !thread && !demo;
  const busy = Boolean(activity);
  const next = completed && currentTopic ? activeLesson.generatedId || nextExercise(currentTopic.id,
    thread.item.lessons.map((lesson, index) => lesson.exerciseId ?? thread.sessions[index].scenario_id)) : undefined;
  const visibleError = failure ?? (pending && !busy && !completed ? {
    message: 'Осталось сообщение без подтверждения. Можно повторить отправку или вернуться к черновику.',
    retry: () => send(pending),
  } : null);

  useEffect(() => { saveChats(chats, profileId); }, [chats, profileId]);
  useEffect(() => { onBusyChange(busy); }, [busy, onBusyChange]);
  useEffect(() => {
    const mobileLayout = matchMedia('(max-width: 760px)');
    function closeOnDesktop(event) {
      if (!event.matches) setMenuOpen(false);
    }
    mobileLayout.addEventListener('change', closeOnDesktop);
    return () => mobileLayout.removeEventListener('change', closeOnDesktop);
  }, []);
  useEffect(() => {
    const container = scroll.current;
    if (container) container.scrollTop = demo || !current ? 0 : container.scrollHeight;
  }, [current?.id, current?.version, demo?.id, activity === 'send']);

  function focusComposer() {
    requestAnimationFrame(() => composerInput.current?.focus({ preventScroll: true }));
  }

  function changeDraft(value, key = draftKey) {
    setDrafts(previous => ({ ...previous, [key]: value }));
  }

  function remember(item) {
    setChats(previous => [item, ...previous.filter(chat => chat.id !== item.id)].slice(0, 16));
  }

  async function run(kind, work, retry) {
    if (locked.current) return;
    locked.current = true;
    setActivity(kind);
    setFailure(null);
    try {
      await work();
    } catch (error) {
      setFailure({ message: error.message, retry });
    } finally {
      locked.current = false;
      setActivity(null);
    }
  }

  function newChat(focus = false) {
    if (locked.current) return;
    setThread(null);
    setDemo(null);
    changeDraft('', NEW_CHAT);
    setSelectedTopic(null);
    setOwnTask(false);
    setFailure(null);
    setMenuOpen(false);
    if (focus) focusComposer();
  }

  function openDemo(selected) {
    if (locked.current) return;
    setThread(null);
    setDemo(selected);
    setFailure(null);
    closeMenu();
  }

  function openChat(item) {
    closeMenu();
    if (item.id === thread?.item.id) return;
    return run('open', async () => {
      const loaded = await Promise.all(item.lessons.map(async lesson => {
        try { return { lesson, session: await getSession(lesson.id) }; }
        catch (error) { if (error.status === 404) return null; throw error; }
      }));
      const available = loaded.filter(Boolean);
      if (available.length === 0) {
        setChats(previous => previous.filter(chat => chat.id !== item.id));
        setFailure({ message: 'Этот чат больше не доступен на сервере.' });
        return;
      }
      const restored = { ...item, lessons: available.map(entry => entry.lesson) };
      const records = await Promise.all(available.map(({ session }) => loadSolutionFiles(session.id).catch(() => [])));
      setSolutions(previous => {
        const restoredSolutions = { ...previous };
        for (const { sessionId, index, file } of records.flat()) {
          restoredSolutions[sessionId] = { ...restoredSolutions[sessionId], [index]: file };
        }
        return restoredSolutions;
      });
      setThread({ item: restored, sessions: available.map(entry => entry.session) });
      setDemo(null);
      remember(restored);
      for (const { lesson, session } of available) recordCompletion(session, lesson);
    }, () => openChat(item));
  }

  function startExercise(plan, continuation = null) {
    return run('start', async () => {
      const generated = plan.generate ? await generateExercise(plan.topic.id, plan.difficulty, plan.previousFormula) : null;
      const body = generated ? { task: generated.task, difficulty: generated.difficulty } : makeSessionBody(plan);
      const created = await createSession(body);
      const lesson = { id: created.id, exerciseId: plan.exercise?.id, practiceId: plan.practiceId,
        displayTask: plan.displayTask, reviewId: plan.reviewId, sourceTitle: plan.sourceTitle, previousAnswer: plan.previousAnswer,
        sourceAssessmentId: plan.sourceAssessmentId, sourceAttemptId: plan.sourceAttemptId, generatedId: generated?.exercise_id };
      const ownTitle = plan.task?.split('\n')[0];
      const item = continuation ? {
        ...continuation.item,
        title: plan.topic?.title ?? continuation.item.title,
        topicId: plan.topic?.id ?? continuation.item.topicId,
        lessons: [...continuation.item.lessons, lesson],
      } : {
        id: created.id,
        title: generated?.title ?? plan.title ?? (ownTitle ? (ownTitle.length > 42 ? `${ownTitle.slice(0, 41).trimEnd()}…` : ownTitle) : plan.topic.title),
        topicId: plan.topic?.id,
        opening: plan.opening,
        lessons: [lesson],
      };
      setThread({ item, sessions: [...(continuation?.sessions ?? []), created] });
      setDemo(null);
      if (welcome) changeDraft('', NEW_CHAT);
      remember(item);
      focusComposer();
    }, () => startExercise(plan, continuation));
  }

  function replaceCurrent(updated) {
    setThread(previous => {
      const latest = previous.sessions.at(-1);
      if (latest.id !== updated.id || latest.version > updated.version) return previous;
      return { ...previous, sessions: [...previous.sessions.slice(0, -1), updated] };
    });
    recordCompletion(updated, thread.item.lessons.at(-1));
  }

  function recordCompletion(session, lesson) {
    if (session.status === 'completed' && !lesson.reviewId) onSolved(lesson.practiceId ?? lesson.exerciseId ?? session.scenario_id, lesson.generatedId);
  }

  function setPending(request) {
    setPendingBySession(previous => ({ ...previous, [current.id]: request }));
  }

  function changeDraftFile(attachment) {
    setDraftFiles(previous => ({ ...previous, [current.id]: attachment }));
  }

  function attachFile(file) {
    if (!file || !current || completed || pending) return;
    return run('file', async () => { changeDraftFile(await readSolutionFile(file)); });
  }

  function send(request) {
    if (!current || completed) return;
    const { body, file } = request;
    return run('send', async () => {
      setPending(request);
      let updated;
      try {
        updated = await sendMessage(current.id, body);
      } catch (error) {
        if (error.status !== 409) throw error;
        const updated = await getSession(current.id);
        replaceCurrent(updated);
        setPending(null);
        setFailure({ message: updated.status === 'completed' ? 'Задача уже завершена. Диалог обновлён.' : 'Диалог обновился. Твой черновик сохранён.' });
        focusComposer();
        return;
      }
      if (file) {
        const index = updated.messages.findLastIndex(message => message.role === 'user');
        if (index !== -1) {
          const sessionId = current.id;
          setSolutions(previous => ({ ...previous, [sessionId]: { ...previous[sessionId], [index]: file } }));
          try { await saveSolutionFile({ sessionId, index, file }); }
          catch { setFailure({ message: 'Файл виден в чате, но браузер не смог сохранить его после перезагрузки.' }); }
        }
      }
      replaceCurrent(updated);
      remember(thread.item);
      setPending(null);
      if (!body.hint) {
        changeDraft('');
        changeDraftFile(null);
      }
      focusComposer();
    }, () => send(request));
  }

  function reply(hint = false) {
    if (!current || completed || pending || locked.current) return;
    let text;
    try { text = hint ? HINT_TEXT : solutionText(draft, draftFile); }
    catch (error) { setFailure({ message: error.message }); return; }
    if (!text) return;
    send({ body: { text, hint, request_id: createRequestId(), expected_version: current.version }, file: hint ? null : draftFile?.file });
  }

  function submit(event) {
    event.preventDefault();
    if (locked.current || demo || completed || pending) return;
    if (current) {
      reply();
      return;
    }
    if (!draft.trim() && !selectedTopic) return;
    const plan = parseOpening(draft, selectedTopic, ownTask);
    if (plan.error) {
      setFailure({ message: plan.error });
      return;
    }
    if (plan.exercise) startExercise({ topic: plan.topic, opening: plan.opening, generate: true, difficulty: getDifficulty(plan.topic.id) });
    else startExercise(plan);
  }

  function continuePractice() {
    if (!next || !thread || !current) return;
    if (activeLesson.generatedId) {
      startExercise({ topic: currentTopic, generate: true, difficulty: getDifficulty(currentTopic.id),
        previousFormula: splitTask(current.task).formula }, thread);
    } else startExercise({ topic: currentTopic, exercise: next }, thread);
  }

  function selectTopic(topicId) {
    setSelectedTopic(previous => previous === topicId ? null : topicId);
    setOwnTask(false);
    setFailure(null);
  }

  function selectOwnTask() {
    setSelectedTopic(null);
    setOwnTask(true);
    setFailure(null);
    focusComposer();
  }

  function closeMenu() {
    if (!menuOpen) return;
    setMenuOpen(false);
    requestAnimationFrame(() => menuToggle.current?.focus());
  }

  function showMenu() {
    setMenuOpen(true);
    requestAnimationFrame(() => document.getElementById('sidebar-close')?.focus());
  }

  useEffect(() => {
    if (!intent || busy || handledIntent.current === intent.id) return;
    handledIntent.current = intent.id;
    const existing = intent.plan.reviewId && chats.find(chat => chat.lessons.some(lesson => lesson.reviewId === intent.plan.reviewId));
    if (existing) openChat(existing);
    else startExercise(intent.plan);
  }, [intent, busy]);

  const title = demo?.title ?? thread?.item.title ?? 'Новый чат';
  const sendDisabled = busy || Boolean(pending) || (!draft.trim() && !draftFile?.text && !(welcome && selectedTopic));
  const placeholder = welcome ? ownTask ? 'Напиши условие и вынеси формулу на новую строку…' :
    selectedTopic ? 'Добавь, что хочешь потренировать, или начни разбор…' : 'Например, хочу подготовиться по интегралам…' : 'Напиши, как ты рассуждаешь…';
  const composerNote = activity === 'start' ? 'Открываем задачу…' : activity === 'open' ? 'Загружаем диалог…' :
    activity === 'file' ? 'Готовим файл…' : !welcome ? 'Enter — отправить · Shift + Enter — новая строка' : '';

  return <div className="workspace">
    <Sidebar chats={chats} threadId={thread?.item.id} demoId={demo?.id} mobileOpen={menuOpen} busy={busy} onNew={() => newChat(true)} onOpen={openChat} onDemo={openDemo} onClose={closeMenu} />
    <section className="main-view" aria-label="Тьютор" inert={menuOpen}>
      <header className="topbar">
        <div className="breadcrumb">
          <button type="button" className="icon-button menu-toggle" ref={menuToggle} aria-label="Открыть список чатов" aria-expanded={menuOpen} aria-controls="chat-sidebar" onClick={showMenu}><Icon name="chat" /></button>
          <span className="breadcrumb-current">{title}</span>
        </div>
      </header>

      <div className="content-scroll" ref={scroll}>
        <div className="content-width">
          {welcome ? <Welcome selectedTopic={selectedTopic} busy={busy} onTopic={selectTopic} onOwnTask={selectOwnTask} /> :
            <><h1 className="sr-only">{title}</h1><Conversation thread={thread} demo={demo} sending={activity === 'send'} pending={pending} canContinue={Boolean(next)} solutions={solutions} onReturnToResult={onReturnToResult} /></>}
        </div>
      </div>

      <footer className="composer-dock">
        <div className="content-width dock-width">
          {visibleError && <div className="error-panel" role="alert">
            <p>{visibleError.message}</p>
            <div>
              {visibleError.retry && <button type="button" className="text-button" disabled={busy} onClick={visibleError.retry}>Повторить</button>}
              {pending && !completed && <button type="button" className="text-button" disabled={busy} onClick={() => { setPending(null); setFailure(null); focusComposer(); }}>К черновику</button>}
            </div>
          </div>}

          {demo ? <div className="footer-actions">
            <button type="button" className="button button-primary" disabled={busy} onClick={() => startExercise({ topic: getTopic(demo.topicId), exercise: getExercise(demo.exerciseId) })}>Начать разбор <Icon name="next" /></button>
            <button type="button" className="button button-secondary" disabled={busy} onClick={() => newChat(true)}>Выбрать тему</button>
          </div> : completed ? <div className="footer-actions">
            {next && <button type="button" className="button button-primary" disabled={busy} onClick={continuePractice}>Следующий пример <Icon name="next" /></button>}
            <button type="button" className={`button ${next ? 'button-secondary' : 'button-primary'}`} disabled={busy} onClick={() => newChat()}>Новая тема</button>
          </div> : <form className="composer" onSubmit={submit} aria-label="Отправить сообщение">
            {welcome && (selectedTopic || ownTask) && <div className="composer-chips">
              {selectedTopic && <button type="button" className="chip" disabled={busy} onClick={() => selectTopic(selectedTopic)} aria-label={`Убрать тему «${getTopic(selectedTopic).title}»`}><Icon name="book" />{getTopic(selectedTopic).title}<Icon name="close" /></button>}
              {ownTask && <button type="button" className="chip" disabled={busy} onClick={() => { setOwnTask(false); setFailure(null); }} aria-label="Убрать режим своей задачи">Своя задача<Icon name="close" /></button>}
            </div>}
            {draftFile && <div className="solution-draft">
              <SolutionAttachment file={draftFile.file} compact onRemove={busy || pending ? undefined : () => { changeDraftFile(null); setFailure(null); }} />
              {!draftFile.text && <p id="file-note">Файл сохранится в чате. Напиши основные шаги, чтобы тьютор мог их проверить.</p>}
            </div>}
            <label className="sr-only" htmlFor="message">{welcome ? 'Тема или условие задачи' : 'Твоё рассуждение'}</label>
            <textarea id="message" ref={composerInput} rows={2} value={draft} maxLength={MAX_TEXT} placeholder={placeholder} aria-describedby={draftFile && !draftFile.text ? 'file-note' : undefined} readOnly={busy || Boolean(pending)} onChange={event => { changeDraft(event.target.value); setFailure(null); }} onPaste={event => {
              if (welcome || busy || pending) return;
              const image = Array.from(event.clipboardData.files).find(file => file.type.startsWith('image/'));
              if (image) {
                event.preventDefault();
                attachFile(image);
              }
            }} onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                event.preventDefault();
                event.currentTarget.form.requestSubmit();
              }
            }} />
            <div className="composer-actions">
              {!welcome && <div className="composer-tools">
                <label className="composer-tool file-tool">
                  <input type="file" disabled={busy || Boolean(pending)} accept={SOLUTION_TYPES} aria-label={draftFile ? 'Заменить файл решения' : 'Прикрепить файл решения'} onChange={event => {
                    const file = event.currentTarget.files[0];
                    event.currentTarget.value = '';
                    attachFile(file);
                  }} />
                  <Icon name="attachment" /> {draftFile ? 'Заменить файл' : 'Прикрепить файл'}
                </label>
                <button type="button" className="composer-tool" aria-label="Нужен вопрос проще" disabled={busy || Boolean(pending)} onClick={() => reply(true)}><Icon name="spark" /> Вопрос проще</button>
              </div>}
              <button type="submit" className={`button button-primary send-button${welcome ? ' send-button--start' : ''}`} disabled={sendDisabled} aria-label={welcome ? 'Начать разбор' : 'Отправить'}>{welcome && <span>Начать</span>}<Icon name="send" /></button>
            </div>
          </form>}
          {!demo && !completed && composerNote && <p className="composer-note" aria-live="polite">{composerNote}</p>}
        </div>
      </footer>
    </section>
  </div>;
}
