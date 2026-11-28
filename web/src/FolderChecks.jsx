import { useEffect, useRef, useState } from 'react';
import { createRequestId, request } from './api.js';
import { assessmentFormats, folderPath } from './FolderStudy.jsx';
import { Problem } from './MathContent.jsx';
import { plainMathText } from './math-format.js';
import { MAX_TEXT } from './study.js';
import { ErrorNotice } from './WorkspacePanels.jsx';
import { Glyph } from './WorkspaceIcons.jsx';

function score(work) {
  return work.status === 'completed' ? `${work.result.score} / ${work.result.max_score}` :
    work.status === 'active' ? `Задание ${work.question_index} из ${work.question_count}` : 'Прервана';
}

function draftKey(work) { return `shag.check.${work.assessment_id}.${work.exercise?.exercise_id}`; }
function readDraft(work) {
  try { return JSON.parse(localStorage.getItem(draftKey(work))) ?? { text: '' }; }
  catch { return { text: '' }; }
}
function writeDraft(work, value) {
  try { if (value) localStorage.setItem(draftKey(work), JSON.stringify(value)); else localStorage.removeItem(draftKey(work)); }
  catch { /* The current response can still be submitted. */ }
}

export function FolderChecks({ folder, requestedId, onReview, onStats }) {
  const endpoint = `${folderPath(folder.id)}/assessments`;
  const [work, setWork] = useState(null);
  const [history, setHistory] = useState([]);
  const [draft, setDraft] = useState({ text: '' });
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(null);
  const busyRef = useRef(false);
  const mounted = useRef(false);

  function show(updated) {
    setWork(updated);
    setDraft(updated.exercise ? readDraft(updated) : { text: '' });
    setHistory(previous => previous.some(item => item.assessment_id === updated.assessment_id)
      ? previous.map(item => item.assessment_id === updated.assessment_id ? updated : item) : [updated, ...previous]);
  }

  async function load(accept = () => mounted.current) {
    const all = await request(endpoint);
    if (!accept()) return;
    setHistory(all);
    const existing = requestedId ? all.find(item => item.assessment_id === requestedId) : all.find(item => item.status === 'active');
    if (requestedId && !existing) throw new Error('Проверочная больше недоступна в этой теме.');
    if (existing) show(existing);
    else { setWork(null); setDraft({ text: '' }); }
  }

  useEffect(() => {
    mounted.current = true;
    let active = true;
    load(() => active).catch(failure => { if (active) setError({ message: failure.message, retry: () => run(load) }); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; mounted.current = false; };
  }, [endpoint, requestedId]);

  async function run(action) {
    if (busyRef.current) return;
    busyRef.current = true;
    setError(null); setBusy(true);
    try { await action(); }
    catch (failure) { if (mounted.current) setError({ message: failure.message, retry: () => run(action) }); }
    finally { busyRef.current = false; if (mounted.current) setBusy(false); }
  }

  function changeDraft(value) { setDraft(value); writeDraft(work, value); setError(null); }

  function submit(event) {
    event.preventDefault();
    if (busy || !draft.text.trim() || !work.exercise) return;
    const previous = work;
    const body = { request_id: draft.requestId ?? createRequestId(), text: draft.text.trim(),
      exercise_id: work.exercise.exercise_id, expected_version: work.version };
    changeDraft({ ...draft, requestId: body.request_id });
    run(async () => {
      let updated;
      try { updated = await request(`${endpoint}/${previous.assessment_id}/submissions`, body); }
      catch (failure) {
        if (failure.status !== 409) throw failure;
        updated = await request(`${endpoint}/${previous.assessment_id}`);
        if (updated.exercise?.exercise_id === body.exercise_id) writeDraft(previous, { text: draft.text });
        else writeDraft(previous, null);
        if (mounted.current) { show(updated); setError({ message: 'Проверочная обновилась. Проверь текущее задание.' }); }
        if (updated.status === 'completed') onStats();
        return;
      }
      writeDraft(previous, updated.notice ? { text: draft.text } : null);
      if (mounted.current) show(updated);
      if (updated.status === 'completed') onStats();
    });
  }

  return <div className="ws-content-inner ws-narrow ws-checks">
    <header className="ws-page-title"><div><h1>Проверочные работы</h1><p>{folder.topic}</p></div></header>
    <ErrorNotice error={error?.message} retry={busy ? undefined : error?.retry} />
    {busy && !work && <div className="ws-load" role="status"><span className="ws-spinner" />Загружаем работы…</div>}
    {!busy && !error && history.length === 0 && <div className="ws-empty">
      <span className="ws-hero-icon"><Glyph name="tasks" size={30} /></span><h2>Пока здесь пусто</h2>
      <p>Решай задачи в чате по этой теме. Когда освоишь материал, тьютор предложит проверочную.</p>
    </div>}
    {work?.status === 'active' && <>
      <div className="ws-check-summary"><span className="ws-avatar"><Glyph name="tasks" /></span><div><strong>{score(work)}</strong><p>{assessmentFormats[work.format ?? 'explained']}</p></div>
        <progress aria-label="Выполнено заданий" max={work.question_count} value={work.question_index - 1} /></div>
      <form onSubmit={submit} className="ws-check-sheet">
        <Problem task={work.exercise.task} />
        {work.format === 'choice' ? <fieldset className="ws-check-options" disabled={busy}><legend>Выбери ответ</legend>
          {work.exercise.options?.map((option, index) => <label key={option}><input name="answer" type="radio" value={index} checked={draft.text === String(index)}
            onChange={() => changeDraft({ text: String(index) })} /><span>{plainMathText(option)}</span></label>)}</fieldset> :
          work.format === 'short' ? <label>Ответ<input maxLength={MAX_TEXT} readOnly={busy} value={draft.text} onChange={event => changeDraft({ text: event.target.value })} /></label> :
          <label>Твоё решение<textarea rows={6} maxLength={MAX_TEXT} readOnly={busy} value={draft.text} onChange={event => changeDraft({ text: event.target.value })} /></label>}
        {work.notice && <p className="ws-muted" role="status">{work.notice}</p>}
        <button className="ws-button" type="submit" disabled={busy || !draft.text.trim()}>{busy ? 'Проверяем…' : 'Сдать ответ'}</button>
      </form>
    </>}
    {work?.status === 'completed' && <>
      <div className="ws-check-summary ws-check-result"><span className="ws-avatar"><Glyph name="check" /></span><div><strong>Работа завершена</strong><p>{work.result.recommendation}</p></div><b>{score(work)}</b></div>
      {work.result.reviews.length > 0 && <div className="ws-review-list"><h2>Что разобрать</h2>{work.result.reviews.map(item => <article key={item.exercise.exercise_id}>
        <Problem task={item.exercise.task} /><p className="ws-muted">{item.status === 'incorrect' ? 'Неверный ответ' : 'Недостаточно обоснования'}</p><p>{plainMathText(item.submission)}</p>
        <button type="button" className="ws-button ws-secondary" disabled={busy} onClick={() => run(async () => {
          const session = await request(`${endpoint}/${work.assessment_id}/review`, { exercise_id: item.exercise.exercise_id });
          if (mounted.current) onReview(session.id);
        })}><Glyph name="chat" size={17} />Разобрать в чате</button>
      </article>)}</div>}
    </>}
    {history.length > 0 && <section className="ws-check-history"><h2>История работ</h2>{history.map(item => <button key={item.assessment_id} type="button" className="ws-history-item" aria-current={work?.assessment_id === item.assessment_id ? 'page' : undefined} disabled={busy} onClick={() => show(item)}>
      <Glyph name={item.status === 'completed' ? 'check' : 'clock'} /><span>{item.status === 'completed' ? new Date(item.result.submitted_at).toLocaleDateString('ru-RU') : 'Текущая проверочная'}<small>{assessmentFormats[item.format ?? 'explained']}</small></span><strong>{score(item)}</strong><Glyph name="right" size={16} />
    </button>)}</section>}
  </div>;
}
