import { useEffect, useRef, useState } from 'react';
import { createRequestId, generateAssessment, getGeneratedAssessment, submitGeneratedAssessment } from './api.js';
import { DIFFICULTIES, suggestedDifficulty } from './learning.js';
import { MAX_TEXT, TOPICS, getTopic, splitTask } from './study.js';

function Task({ task }) {
  const { statement, formula } = splitTask(task);
  return <section className="exercise" aria-label="Условие задачи">
    <p className="exercise-instruction"><strong>Постановка задачи.</strong> {statement}</p>
    {formula && <div className="exercise-example"><p>{formula}</p></div>}
  </section>;
}

export function GeneratedControl({ profile, initialId, onSave, onDraft, onReview, onBack }) {
  const [topic, setTopic] = useState(TOPICS[0].id);
  const [difficulty, setDifficulty] = useState(() => suggestedDifficulty(profile, TOPICS[0].id));
  const [assessment, setAssessment] = useState(null);
  const [creating, setCreating] = useState(!initialId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const locked = useRef(false);
  const draft = profile.generatedDraft?.exerciseId === assessment?.exercise?.exercise_id ? profile.generatedDraft : null;

  function apply(updated, started = false) {
    setAssessment(updated);
    onSave(updated, started);
  }

  async function run(action) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError(null);
    try { await action(); }
    catch (failure) { setError({ message: failure.message, retry: () => run(action) }); }
    finally { locked.current = false; setBusy(false); }
  }

  useEffect(() => {
    if (initialId) run(async () => apply(await getGeneratedAssessment(profile.studyKey, initialId)));
  }, [initialId, profile.studyKey]);

  function start(event) {
    event.preventDefault();
    const body = { topic, difficulty, request_id: createRequestId() };
    run(async () => apply(await generateAssessment(profile.studyKey, body), true));
  }

  function submit(event) {
    event.preventDefault();
    if (!draft?.text.trim() || !assessment?.exercise) return;
    const { text, exerciseId } = draft;
    const body = { text: text.trim(), exercise_id: exerciseId, expected_version: assessment.version,
      request_id: draft.requestId ?? createRequestId() };
    onDraft({ ...draft, requestId: body.request_id });
    run(async () => {
      let updated;
      try { updated = await submitGeneratedAssessment(profile.studyKey, assessment.assessment_id, body); }
      catch (failure) {
        if (failure.status !== 409) throw failure;
        updated = await getGeneratedAssessment(profile.studyKey, assessment.assessment_id);
        apply(updated);
        if (updated.exercise?.exercise_id === exerciseId) onDraft({ exerciseId, text });
        else onDraft(null);
        setError({ message: 'Проверочная обновилась. Проверь текущее задание.' });
        return;
      }
      apply(updated);
      if (!updated.notice) onDraft(null);
      else onDraft({ exerciseId, text });
    });
  }

  return <>
    <button className="learning-link back-link" type="button" onClick={onBack}>← К контрольным</button>
    <header className="learning-title"><h1>{assessment ? getTopic(assessment.topic)?.title : 'Сгенерированная контрольная'}</h1></header>
    {error && <div className="error-panel" role="alert"><p>{error.message}</p>{error.retry && <button className="learning-link" type="button" onClick={error.retry}>Повторить</button>}</div>}
    <div role="status">{busy ? assessment ? 'Проверяем решение…' : creating ? 'Готовим и проверяем задания…' : 'Открываем работу…' : assessment?.notice}</div>
    {!assessment && (creating || error) && <form className="learning-filters" onSubmit={start}>
      <label>Тема <select disabled={busy} value={topic} onChange={event => { setTopic(event.target.value); setDifficulty(suggestedDifficulty(profile, event.target.value)); }}>
        {TOPICS.map(item => <option value={item.id} key={item.id}>{item.title}</option>)}
      </select></label>
      <label>Сложность <select disabled={busy} value={difficulty} onChange={event => setDifficulty(Number(event.target.value))}>
        {DIFFICULTIES.map((level, i) => <option value={i + 1} key={level.id}>{level.title}</option>)}
      </select></label>
      <button className="learning-button" type="submit" disabled={busy}>Сгенерировать контрольную</button>
    </form>}
    {assessment?.status === 'active' && <form onSubmit={submit}>
      <p className="assessment-overview">Задание {assessment.question_index} из {assessment.question_count}</p>
      <Task task={assessment.exercise.task} />
      <label className="generated-answer">Решение с обоснованием<textarea rows={6} maxLength={MAX_TEXT} readOnly={busy}
        value={draft?.text ?? ''} onChange={event => onDraft({ exerciseId: assessment.exercise.exercise_id, text: event.target.value })} /></label>
      <button className="learning-button" type="submit" disabled={busy || !draft?.text.trim()}>Сдать ответ</button>
    </form>}
    {assessment?.status === 'completed' && <>
      <section className="assessment-overview result-overview"><div><span>Решено с обоснованием</span><strong>{assessment.result.score} / {assessment.result.max_score}</strong></div>
        <button className="learning-button learning-button--secondary" type="button" onClick={() => { setAssessment(null); setCreating(true); }}>Новая контрольная</button></section>
      {assessment.result.reviews.map(item => <article className="result-row" key={item.exercise.exercise_id}>
        <div><h3>{item.exercise.title}</h3><p>{item.status === 'incorrect' ? 'Неверный вывод' : 'Недостаточно обоснования'}</p></div>
        <button className="learning-link" type="button" onClick={() => onReview(assessment, item)}>Разобрать с тьютором →</button>
      </article>)}
    </>}
  </>;
}
