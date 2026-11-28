import { useEffect, useState } from 'react';
import { CONTROLS, DIFFICULTIES, PRACTICE, TESTS, topicProgress } from './learning.js';
import { THEMES } from './profiles.js';
import { TOPICS, getTopic } from './study.js';

export const NAVIGATION = [
  ['overview', 'Обзор', '▦'], ['tasks', 'Задачи', '▤'], ['tests', 'Тесты', '✓'],
  ['controls', 'Контрольные', '◷'], ['tutor', 'Тьютор', '▱'], ['progress', 'Прогресс', '▥'],
];

const difficultyName = id => DIFFICULTIES.find(level => level.id === id)?.title;
const initials = name => name.trim().split(/\s+/u).slice(0, 2).map(part => part[0]?.toUpperCase()).join('');
const formatDate = date => new Date(date).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });

export function Avatar({ name }) {
  return <span className="account-avatar" aria-hidden="true">{initials(name)}</span>;
}

export function PlatformNav({ profile, page, mobileOpen, onNavigate, onClose }) {
  return <>
    {mobileOpen && <button type="button" tabIndex={-1} className="platform-scrim" aria-label="Закрыть меню" onClick={onClose} />}
    <aside id="platform-navigation" className={`platform-nav${mobileOpen ? ' platform-nav--open' : ''}`} onKeyDown={event => { if (event.key === 'Escape') onClose(); }}>
      <button className="platform-brand" type="button" onClick={() => onNavigate('overview')}><span className="brand-symbol" aria-hidden="true">↗</span><span>Шаг</span></button>
      <nav aria-label="Разделы обучения">
        {NAVIGATION.map(([id, label, icon]) => <button key={id} className="platform-link" type="button" aria-current={page === id ? 'page' : undefined} onClick={() => onNavigate(id)}>
          <span aria-hidden="true">{icon}</span>{label}
        </button>)}
      </nav>
      <div className="platform-nav-bottom">
        <button type="button" className="platform-link" aria-current={page === 'settings' ? 'page' : undefined} onClick={() => onNavigate('settings')}><span aria-hidden="true">⚙</span>Настройки</button>
        <button type="button" className="platform-account" aria-current={page === 'profile' ? 'page' : undefined} onClick={() => onNavigate('profile')}><Avatar name={profile.name} /><span><strong>{profile.name}</strong><small>Профиль</small></span><b aria-hidden="true">›</b></button>
      </div>
    </aside>
  </>;
}

function PageTitle({ children }) {
  return <header className="learning-title"><h1>{children}</h1></header>;
}

function Meter({ value, label }) {
  return <progress className="learning-meter" value={value} max="100" aria-label={label} />;
}

export function Overview({ profile, onNavigate, onTopic, onPractice }) {
  const progress = TOPICS.map(topic => ({ ...topicProgress(profile, topic.id), topic }));
  const recommended = progress.find(item => item.solved < item.total);
  const recommendedTask = recommended && (PRACTICE.find(task => task.topicId === recommended.topic.id && task.difficulty === recommended.level && !profile.solved[task.id]) ??
    PRACTICE.find(task => task.topicId === recommended.topic.id && !profile.solved[task.id]));
  return <>
    <PageTitle>Высшая математика</PageTitle>
    <section className="learning-hero" aria-label="Рекомендуемая практика">
      <div><p>{profile.name === 'Гость' ? 'Рекомендуем начать' : `${profile.name}, продолжим?`}</p><h2>{recommended?.topic.title ?? 'Практика завершена'}</h2>
        <p>{recommendedTask?.title ?? 'Посмотри, как изменились результаты по темам.'}</p>
        <button className="learning-button learning-button--hero" type="button" onClick={() => recommendedTask ? onPractice(recommendedTask) : onNavigate('progress')}>{recommendedTask ? 'Открыть задачу' : 'Посмотреть прогресс'} <span aria-hidden="true">→</span></button>
      </div>
      <span className="hero-glyph" aria-hidden="true">{recommended?.topic.symbol ?? '✓'}</span>
    </section>
    <div className="learning-stats">
      <div><span>Задачи решены</span><strong>{progress.reduce((sum, item) => sum + item.solved, 0)} <small>/ {PRACTICE.length}</small></strong></div>
      <div><span>Работы сданы</span><strong>{profile.attempts.length}</strong></div>
      <div><span>Темы проверены</span><strong>{progress.filter(item => item.level).length} <small>/ {TOPICS.length}</small></strong></div>
    </div>
    <div className="learning-section-heading"><h2>Темы курса</h2><button className="learning-link" type="button" onClick={() => onTopic('all')}>Все задачи <span aria-hidden="true">→</span></button></div>
    <div className="learning-grid">
      {progress.map(({ topic, solved, total }) => <button className="learning-topic" type="button" key={topic.id} onClick={() => onTopic(topic.id)}>
        <span className="learning-symbol" aria-hidden="true">{topic.symbol}</span>
        <span><strong>{topic.title}</strong><small>{solved} из {total} задач</small><Meter value={solved / total * 100} label={`Решённые задачи по теме «${topic.title}»`} /></span><b aria-hidden="true">›</b>
      </button>)}
    </div>
  </>;
}

export function TaskLibrary({ profile, topic, onTopic, onPractice, onGenerate }) {
  const [difficulty, setDifficulty] = useState('all');
  const selected = topic === 'all' ? null : topicProgress(profile, topic);
  const visible = PRACTICE.filter(task => (topic === 'all' || task.topicId === topic) && (difficulty === 'all' || task.difficulty === difficulty));
  return <>
    <PageTitle>Задачи</PageTitle>
    <div className="learning-filters">
      <label>Тема <select value={topic} onChange={event => onTopic(event.target.value)}><option value="all">Все темы</option>{TOPICS.map(item => <option value={item.id} key={item.id}>{item.title}</option>)}</select></label>
      <label>Сложность <select value={difficulty} onChange={event => setDifficulty(event.target.value)}><option value="all">Все уровни</option>{DIFFICULTIES.map(level => <option value={level.id} key={level.id}>{level.title}</option>)}</select></label>
      <button className="learning-button" type="button" disabled={topic === 'all'} onClick={() => onGenerate(topic, difficulty)}>Сгенерировать задачу</button>
    </div>
    {selected && <div className="learning-filter-summary"><strong>{selected.solved} из {selected.total} решено</strong>{selected.level && <span>Рекомендуемый уровень · {difficultyName(selected.level)}</span>}</div>}
    {DIFFICULTIES.map(level => {
      const tasks = visible.filter(task => task.difficulty === level.id);
      return tasks.length > 0 && <section className="task-level" key={level.id} aria-label={level.title}>
        <div className="learning-section-heading"><h2>{level.title}</h2><span>{tasks.filter(task => profile.solved[task.id]).length} / {tasks.length}</span></div>
        <div className="learning-grid">{tasks.map(task => <article className="learning-card" key={task.id}>
          <div className="learning-card-meta"><span>{getTopic(task.topicId).title}</span>{profile.solved[task.id] && <span className="solved-label">✓ Решено</span>}</div>
          <h3>{task.title}</h3><p>{task.statement}</p>
          <button className="learning-link" type="button" onClick={() => onPractice(task)}>{profile.solved[task.id] ? 'Решить ещё раз' : 'Решить'} <span aria-hidden="true">→</span></button>
        </article>)}</div>
      </section>;
    })}
  </>;
}

export function AssessmentList({ kind, profile, onOpen, onGenerated }) {
  const control = kind === 'controls';
  return <>
    <PageTitle>{control ? 'Контрольные' : 'Тесты'}</PageTitle>
    {control && <div className="generated-actions"><button className="learning-button" type="button" onClick={onGenerated}>
      {profile.generatedAssessmentId ? 'Открыть сгенерированную контрольную' : 'Сгенерировать контрольную'}
    </button></div>}
    <div className="learning-grid">{(control ? CONTROLS : TESTS).map(assessment => {
      const last = profile.attempts.findLast(attempt => attempt.assessmentId === assessment.id);
      const draft = profile.drafts[assessment.id];
      return <article className="learning-card assessment-card" key={assessment.id}>
        <div className="learning-card-meta"><span>{assessment.questions.length} {control ? 'заданий' : 'задания'}{assessment.minutes ? ` · ${assessment.minutes} мин` : ''}</span>{last && <span>{last.results.filter(item => item.correct).length} / {last.results.length}</span>}</div>
        <h2>{assessment.title}</h2>
        {assessment.description && <p>{assessment.description}</p>}
        <button className="learning-button learning-button--secondary" type="button" onClick={() => onOpen(assessment)}>{draft ? 'Продолжить' : last ? 'Посмотреть результат' : 'Начать'} <span aria-hidden="true">→</span></button>
      </article>;
    })}</div>
  </>;
}

function AssessmentQuestion({ item, index, selected, onAnswer }) {
  return <fieldset className="assessment-question">
    <legend><span>{index + 1}.</span> {item.prompt}</legend>
    {item.formula && <p className="assessment-formula">{item.formula}</p>}
    <div className="assessment-options">{item.choices.map((choice, option) => <label key={choice}>
      <input type="radio" name={item.id} checked={selected === option} onChange={() => onAnswer(item.id, option)} /><span>{choice}</span>
    </label>)}</div>
  </fieldset>;
}

export function AssessmentRun({ assessment, draft, onAnswer, onFinish, onBack }) {
  const [now, setNow] = useState(Date.now);
  const seconds = draft.deadline ? Math.max(0, Math.ceil((draft.deadline - now) / 1000)) : null;
  const answered = Object.keys(draft.answers).length;
  useEffect(() => {
    if (!draft.deadline) return;
    const tick = () => setNow(Date.now());
    tick();
    const timer = setInterval(tick, 500);
    return () => clearInterval(timer);
  }, [draft.deadline]);
  useEffect(() => { if (seconds === 0) onFinish(); }, [seconds, onFinish]);
  return <>
    <button className="learning-link back-link" type="button" onClick={onBack}>← К списку</button>
    <PageTitle>{assessment.title}</PageTitle>
    <div className="assessment-overview"><span>Отвечено на {answered} из {assessment.questions.length}</span>{seconds !== null && <time aria-label="Осталось времени">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}</time>}</div>
    <form onSubmit={event => { event.preventDefault(); onFinish(); }}>
      {assessment.questions.map((item, index) => <AssessmentQuestion key={item.id} item={item} index={index} selected={draft.answers[item.id]} onAnswer={onAnswer} />)}
      <button className="learning-button" type="submit" disabled={answered === 0}>Сдать работу</button>
    </form>
  </>;
}

export function AssessmentResult({ assessment, attempt, onRetry, onReview, onBack }) {
  const correct = attempt.results.filter(result => result.correct).length;
  const resultById = new Map(attempt.results.map(result => [result.questionId, result]));
  return <>
    <button className="learning-link back-link" type="button" onClick={onBack}>← К списку</button>
    <PageTitle>{assessment.title}</PageTitle>
    <section className="assessment-overview result-overview"><div><span>Верных ответов</span><strong>{correct} / {attempt.results.length}</strong></div><button className="learning-button learning-button--secondary" type="button" onClick={onRetry}>Пройти снова</button></section>
    <div className="learning-section-heading"><h2>Ответы</h2><span>{formatDate(attempt.submittedAt)}</span></div>
    {assessment.questions.map((item, index) => {
      const result = resultById.get(item.id);
      if (!result) return null;
      return <article className="result-row" key={item.id}>
        <span className={result.correct ? 'result-correct' : 'result-revisit'} aria-label={result.correct ? 'Верно' : 'Нужно разобрать'}>{result.correct ? '✓' : '·'}</span>
        <div><h3>{index + 1}. {item.prompt}</h3>{item.formula && <p className="result-formula">{item.formula}</p>}<p>{result.answer === null ? 'Ответ пропущен' : `Твой ответ: ${item.choices[result.answer]}`}</p></div>
        {!result.correct && <button className="learning-link" type="button" onClick={() => onReview(item, result.answer, assessment, attempt)}>Разобрать с тьютором <span aria-hidden="true">→</span></button>}
      </article>;
    })}
  </>;
}

export function ProgressView({ profile, onTopic, onAttempt, onTests }) {
  return <>
    <PageTitle>Прогресс</PageTitle>
    {Object.keys(profile.generatedSolved ?? {}).length > 0 && <p className="learning-filter-summary">Решено сгенерированных задач · {Object.keys(profile.generatedSolved).length}</p>}
    <div className="progress-list">{TOPICS.map(topic => {
      const progress = topicProgress(profile, topic.id);
      return <article className="progress-row" key={topic.id}>
        <span className="learning-symbol" aria-hidden="true">{topic.symbol}</span>
        <div><h2>{topic.title}</h2><p>{progress.solved} из {progress.total} задач решено</p></div>
        <div className="progress-evidence"><strong>{progress.level ? `${difficultyName(progress.level)} уровень` : progress.observed ? 'Мало данных' : 'Ещё нет результатов'}</strong>
          {progress.observed > 0 && <><Meter value={progress.percent} label={`Верные ответы по теме «${topic.title}»`} /><small>{progress.correct} из {progress.observed} верных ответов</small></>}</div>
        <button className="learning-link" type="button" onClick={() => onTopic(topic.id)}>Задачи <span aria-hidden="true">→</span></button>
      </article>;
    })}</div>
    <div className="learning-section-heading"><h2>Последние работы</h2></div>
    {profile.attempts.length ? <div className="progress-list">
      {[...profile.attempts].reverse().slice(0, 8).map(attempt => {
        const assessment = attempt.generatedTopic ? { title: `${getTopic(attempt.generatedTopic)?.title} · контрольная`, kind: 'generated' }
          : [...TESTS, ...CONTROLS].find(item => item.id === attempt.assessmentId);
        return assessment && <button type="button" className="progress-attempt" key={attempt.id} onClick={() => onAttempt(assessment, attempt)}>
          <span>{assessment.title}<small>{formatDate(attempt.submittedAt)}</small></span><strong>{attempt.results.filter(result => result.correct).length} / {attempt.results.length}</strong><b aria-hidden="true">›</b>
        </button>;
      })}</div> : <button className="learning-button learning-button--secondary" type="button" onClick={onTests}>Пройти тест</button>}
  </>;
}

export function ProfileView({ profile, profiles, onRename, onCreate, onSwitch, busy }) {
  const [name, setName] = useState(profile.name);
  const [newName, setNewName] = useState('');
  return <>
    <PageTitle>Профили</PageTitle>
    <div className="profile-columns">
      <section className="learning-card profile-panel"><div className="profile-name"><Avatar name={profile.name} /><h2>{profile.name}</h2></div>
        <form onSubmit={event => { event.preventDefault(); onRename(name.trim()); }}><label>Имя профиля<input required maxLength={32} value={name} onChange={event => setName(event.target.value)} /></label>
          <button type="submit" className="learning-button" disabled={!name.trim() || name.trim() === profile.name}>Сохранить</button></form>
      </section>
      <section className="learning-card profile-panel"><h2>На этом устройстве</h2>
        <div className="profile-list">{profiles.map(item => <button key={item.id} type="button" disabled={busy || item.id === profile.id} onClick={() => onSwitch(item.id)}>
          <Avatar name={item.name} /><span>{item.name}</span>{item.id === profile.id && <small>Активен</small>}
        </button>)}</div>
        <form onSubmit={event => { event.preventDefault(); if (newName.trim()) onCreate(newName.trim()); }}><label>Имя нового профиля<input required maxLength={32} value={newName} onChange={event => setNewName(event.target.value)} /></label>
          <button type="submit" className="learning-button learning-button--secondary" disabled={busy || !newName.trim()}>Создать профиль</button></form>
      </section>
    </div>
  </>;
}

export function SettingsView({ profile, onTheme, onProfile }) {
  return <>
    <PageTitle>Настройки</PageTitle>
    <section className="settings-section"><div className="learning-section-heading"><h2>Оформление</h2></div>
      <div className="theme-grid">{THEMES.map(theme => <button key={theme.id} type="button" className={`theme-option theme-preview--${theme.id}`} aria-pressed={profile.theme === theme.id} onClick={() => onTheme(theme.id)}>
        <span className="theme-preview" aria-hidden="true"><i /><i /><i /></span><strong>{theme.title}</strong>
      </button>)}</div>
    </section>
    <section className="settings-section"><div className="learning-section-heading"><h2>Профиль</h2></div><button type="button" className="learning-button learning-button--secondary" onClick={onProfile}>{profile.name} <span aria-hidden="true">→</span></button></section>
  </>;
}
