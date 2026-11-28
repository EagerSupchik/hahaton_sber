import { useEffect, useState } from 'react';
import { ExerciseMath } from './ExerciseMath.jsx';
import { Glyph } from './WorkspaceIcons.jsx';
import { isSolutionImage } from './solution-files.js';
import { DEMOS, TOPICS, getExercise, splitTask } from './study.js';

const SYMBOLS = { plus: '+', next: '→', send: '↑', close: '×', check: '✓', chevron: '›' };

export function Icon({ name }) {
  return <span aria-hidden="true" className={`icon icon--${name}`}>{SYMBOLS[name]}</span>;
}

export function Logo({ muted = false }) {
  return <span aria-hidden="true" className={`logo-mark${muted ? ' logo-mark--muted' : ''}`}><i /><i /><i /></span>;
}

export function Sidebar({ chats, threadId, demoId, mobileOpen, busy, onNew, onOpen, onDemo, onClose }) {
  return <>
    {mobileOpen && <button type="button" className="sidebar-backdrop" tabIndex={-1} aria-hidden="true" onClick={onClose} />}
    <aside id="chat-sidebar" className={`sidebar${mobileOpen ? ' sidebar--open' : ''}`} aria-label="Навигация по чатам" onKeyDown={event => {
      if (event.key === 'Escape') onClose();
    }}>
      <div className="brand">
        <div><strong>Чаты</strong></div>
        <button id="sidebar-close" type="button" className="icon-button sidebar-close" aria-label="Закрыть боковое меню" onClick={onClose}><Icon name="close" /></button>
      </div>
      <button type="button" className="button button-primary new-chat" disabled={busy} onClick={onNew}><Icon name="plus" /> Новый чат</button>
      <div className="sidebar-groups">
        <nav aria-label="Недавние чаты" className="sidebar-group">
          <h2>Недавние чаты</h2>
          {chats.length ? chats.map(chat => <button type="button" key={chat.id} className="nav-item" aria-current={chat.id === threadId ? 'page' : undefined} disabled={busy} onClick={() => onOpen(chat)}>
            <Icon name="chat" /><span className="nav-item-copy"><strong>{chat.title}</strong></span>
          </button>) : <p className="sidebar-empty">Здесь появятся твои разборы.</p>}
        </nav>
        <nav aria-label="Демо-чаты" className="sidebar-group">
          <h2>Демо-чаты</h2>
          {DEMOS.map(demo => <button type="button" key={demo.id} className="nav-item demo-link" aria-current={demo.id === demoId ? 'page' : undefined} disabled={busy} onClick={() => onDemo(demo)}>
            <Icon name="demo" /><span className="nav-item-copy"><strong>{demo.title}</strong><small>{demo.label}</small></span><Icon name="chevron" />
          </button>)}
        </nav>
      </div>
    </aside>
  </>;
}

export function Welcome({ selectedTopic, busy, onTopic, onOwnTask }) {
  return <div className="welcome">
    <div className="welcome-intro">
      <h1>Новый чат</h1>
    </div>
    <section className="topic-section" aria-labelledby="topic-heading">
      <div className="section-heading">
        <h2 id="topic-heading">Выбери тему</h2>
        <button type="button" className="text-button own-task" disabled={busy} onClick={onOwnTask}>Своя задача <Icon name="next" /></button>
      </div>
      <div className="topic-grid">
        {TOPICS.map(topic => <button type="button" key={topic.id} className="topic-card" aria-pressed={selectedTopic === topic.id} disabled={busy} onClick={() => onTopic(topic.id)}>
          <span className="topic-symbol" aria-hidden="true">{topic.symbol}</span>
          <span className="topic-copy"><strong>{topic.title}</strong><small>{topic.description}</small></span>
          <Icon name={selectedTopic === topic.id ? 'check' : 'chevron'} />
        </button>)}
      </div>
    </section>
  </div>;
}

function TaskStatement({ task, exerciseId, hasLegacyMaterial }) {
  const exercise = getExercise(exerciseId);
  const { statement, formula } = splitTask(task, hasLegacyMaterial);
  return <section className="exercise" aria-label={exercise?.title ?? 'Условие задачи'}>
    <p className="exercise-instruction"><strong>Постановка задачи.</strong>{' '}{exercise?.instruction ?? statement}</p>
    {(exercise || formula) && <div className="exercise-example">
      {exercise ? <ExerciseMath id={exercise.id} /> : <p>{formula}</p>}
    </div>}
  </section>;
}

export function SolutionAttachment({ file, compact = false, onRemove }) {
  const [url, setUrl] = useState('');
  const [preview, setPreview] = useState('');
  useEffect(() => {
    const objectUrl = compact ? '' : URL.createObjectURL(file);
    setUrl(objectUrl);
    setPreview('');

    // The site's image policy allows data URLs. Object URLs are used for downloads.
    const reader = isSolutionImage(file) ? new FileReader() : null;
    if (reader) {
      reader.onload = () => setPreview(reader.result);
      reader.readAsDataURL(file);
    }
    return () => {
      if (reader?.readyState === FileReader.LOADING) reader.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file, compact]);

  return <div className={`solution-attachment${compact ? ' solution-attachment--compact' : ''}`}>
    {preview && <img src={preview} alt="Фото решения" onError={() => setPreview('')} />}
    <div className="solution-file-label">
      {compact || !url ? <span>{file.name}</span> : <a href={url} download={file.name}>{file.name}</a>}
      {onRemove && <button type="button" className="icon-button" aria-label="Убрать файл решения" onClick={onRemove}><Glyph name="close" size={16} /></button>}
    </div>
  </div>;
}

function Message({ role, content, file, pending = false }) {
  const tutor = role === 'assistant';
  return <article className={`message message--${role}${pending ? ' message--pending' : ''}`}>
    {tutor && <Logo muted />}
    <div className="message-body">
      <h3>{tutor ? 'Шаг' : 'Ты'}</h3>
      <p>{content}</p>
      {file && <SolutionAttachment file={file} />}
    </div>
  </article>;
}

function Completion({ demo = false, canContinue = false }) {
  const detail = demo ? 'Студент объяснил ход решения и проверил результат.' :
    canContinue ? 'Ты обосновал решение. Можно перейти к следующему примеру или выбрать новую тему.' : 'Ты обосновал решение.';
  return <div className="completion-note" role="status">
    <span><Icon name="check" /></span>
    <div><strong>Задача решена!</strong><p>{detail}</p></div>
  </div>;
}

export function Conversation({ thread, demo, sending, pending, canContinue, solutions, onReturnToResult }) {
  if (demo) {
    const exercise = getExercise(demo.exerciseId);
    return <div className="conversation" aria-label="Демонстрационный диалог">
      <p className="demo-description"><Icon name="demo" /> Готовый пример диалога. Чтобы отвечать самому, начни разбор.</p>
      <TaskStatement task={exercise.task} exerciseId={exercise.id} />
      {demo.messages.map(([role, content], index) => <Message key={index} role={role} content={content} />)}
      {demo.completed && <Completion demo />}
    </div>;
  }

  return <div className="conversation" aria-label="Диалог с тьютором">
    {thread.item.opening && <Message role="user" content={thread.item.opening} />}
    {thread.sessions.map((session, sessionIndex) => {
      const lesson = thread.item.lessons[sessionIndex];
      return <section key={session.id} className="conversation-lesson" aria-label={`Задача ${sessionIndex + 1}`}>
        {lesson.sourceTitle && <div className="review-source">
          <div><p>Разбор работы «{lesson.sourceTitle}»</p><p>{lesson.previousAnswer === null ? 'Вопрос был пропущен' : `Твой ответ: ${lesson.previousAnswer}`}</p></div>
          {lesson.sourceAttemptId && <button type="button" className="learning-link" onClick={() => onReturnToResult(lesson.sourceAssessmentId, lesson.sourceAttemptId)}>← К результату</button>}
        </div>}
        <TaskStatement task={lesson.displayTask ?? session.task} exerciseId={lesson.exerciseId ?? session.scenario_id} hasLegacyMaterial={Boolean(lesson.lectureTitle)} />
        <div className="messages" role="log" aria-live={sessionIndex === thread.sessions.length - 1 ? 'polite' : 'off'}>
          {session.messages.map((message, index) => <Message key={index} role={message.role} content={message.content} file={solutions[session.id]?.[index]} />)}
        </div>
        {session.status === 'completed' && <Completion canContinue={canContinue && sessionIndex === thread.sessions.length - 1} />}
      </section>;
    })}
    {sending && pending && <>
      <Message role="user" content={pending.body.text} file={pending.file} pending />
      <div className="thinking" role="status"><span className="thinking-dots" aria-hidden="true"><i /><i /><i /></span> Шаг готовит вопрос…</div>
    </>}
  </div>;
}
