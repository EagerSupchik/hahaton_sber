import { useEffect, useRef, useState } from 'react';

const STORAGE = 'shag.sessions.v1';
function recentSessions() {
  try { const data = JSON.parse(localStorage.getItem(STORAGE) || '[]'); return Array.isArray(data) ? data.filter(x => typeof x.id === 'string' && typeof x.title === 'string').slice(0, 8) : []; }
  catch { return []; }
}
async function api(path, body) {
  const response = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : undefined);
  const data = await response.json();
  if (!response.ok) { const error = new Error(data.error || 'Не удалось выполнить запрос'); error.status = response.status; throw error; }
  return data;
}
function TaskMath({ id }) {
  const radical = id === 'limit-radical';
  return <math display="block" aria-label={radical ? 'Предел при икс, стремящемся к нулю: корень из один плюс икс минус один, делённое на икс' : 'Предел при икс, стремящемся к трём: икс квадрат минус девять, делённое на икс минус три'}>
    <munder><mo>lim</mo><mrow><mi>x</mi><mo>→</mo><mn>{radical ? '0' : '3'}</mn></mrow></munder>
    <mfrac>{radical ? <mrow><msqrt><mrow><mn>1</mn><mo>+</mo><mi>x</mi></mrow></msqrt><mo>−</mo><mn>1</mn></mrow> : <mrow><msup><mi>x</mi><mn>2</mn></msup><mo>−</mo><mn>9</mn></mrow>}
      {radical ? <mi>x</mi> : <mrow><mi>x</mi><mo>−</mo><mn>3</mn></mrow>}</mfrac>
  </math>;
}
export function App() {
  const [scenarios, setScenarios] = useState([]), [session, setSession] = useState(null);
  const [recent, setRecent] = useState(recentSessions), [text, setText] = useState('');
  const [customTask, setCustomTask] = useState(''), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [showTasks, setShowTasks] = useState(false), [pending, setPending] = useState(null);
  const initialized = useRef(false), inFlight = useRef(false), end = useRef(null), input = useRef(null), dialog = useRef(null);
  function remember(current, options = scenarios) {
    const title = options.find(x => x.id === current.scenario_id)?.title || 'Своя задача';
    setRecent(previous => { const next = [{ id: current.id, title }, ...previous.filter(x => x.id !== current.id)].slice(0, 8); try { localStorage.setItem(STORAGE, JSON.stringify(next)); } catch {} return next; });
  }
  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true; setBusy(true);
    (async () => {
      const options = await api('/api/scenarios'); setScenarios(options);
      let current; const saved = recentSessions()[0];
      if (saved) { try { current = await api('/api/sessions/' + encodeURIComponent(saved.id)); } catch (failure) { if (failure.status !== 404) throw failure; } }
      if (!current) current = await api('/api/sessions', { scenario_id: 'limit-radical' });
      setSession(current); remember(current, options);
    })().catch(failure => setError(failure.message)).finally(() => setBusy(false));
  }, []);
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [session?.messages.length, busy]);
  useEffect(() => { if (showTasks) dialog.current?.showModal(); else dialog.current?.close(); }, [showTasks]);
  async function startTask(body) {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setError('');
    try { const current = await api('/api/sessions', body); setSession(current); remember(current); setText(''); setPending(null); setShowTasks(false); }
    catch (failure) { setError(failure.message); }
    finally { inFlight.current = false; setBusy(false); }
  }
  async function openSession(id) {
    if (busy || inFlight.current) return;
    setBusy(true); setError('');
    try { const current = await api('/api/sessions/' + encodeURIComponent(id)); setSession(current); remember(current); setText(''); setPending(null); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  async function send(hint = false, retry = null) {
    if (!session || busy || inFlight.current || session.status === 'completed' || (!retry && !hint && !text.trim())) return;
    const body = retry || { text: hint ? 'Мне нужен вопрос проще' : text.trim(), hint, request_id: crypto.randomUUID(), expected_version: session.version };
    inFlight.current = true; setBusy(true); setError(''); setPending(body);
    try { const current = await api('/api/sessions/' + session.id + '/messages', body); setSession(current); remember(current); setPending(null); if (!body.hint) setText(''); }
    catch (failure) {
      setError(failure.message);
      if (failure.status === 409) { try { setSession(await api('/api/sessions/' + session.id)); setPending(null); } catch {} }
    } finally { inFlight.current = false; setBusy(false); input.current?.focus(); }
  }
  const scenario = scenarios.find(x => x.id === session?.scenario_id), completed = session?.status === 'completed';
  return <div className="workspace">
    <aside className="sidebar" aria-label="Занятия">
      <a className="wordmark" href="/" aria-label="Шаг — главная">Шаг</a>
      <button className="new-session primary" disabled={busy} onClick={() => setShowTasks(true)}>Новое занятие</button>
      <nav aria-label="Недавние занятия"><p className="nav-label">Твои занятия</p>{recent.map(item => <button key={item.id} className={'session-link ' + (item.id === session?.id ? 'selected' : '')} disabled={busy} onClick={() => openSession(item.id)} aria-current={item.id === session?.id ? 'page' : undefined}><span>{item.title}</span><small>{item.id === session?.id ? 'Открыто сейчас' : 'Продолжить занятие'}</small></button>)}</nav>
      <p className="sidebar-note">Понимание начинается<br />с твоего следующего шага.</p>
    </aside>
    <main className="lesson">
      <header className="lesson-header"><p className="lesson-status" role="status">{completed ? 'Самостоятельный вывод сделан' : 'Исследуем задачу'}</p>
        <h1>{scenario?.title || (session ? 'Разберём твою задачу' : 'С чего начнём?')}</h1>
        <p className="task-intro">{scenario ? 'Рассмотрим предел:' : 'Условие задачи:'}</p>
        {scenario ? <><TaskMath id={scenario.id} /><p className="task-constraint">Без правила Лопиталя. Обоснуй свой ход рассуждений.</p></> : <p className="custom-statement">{session?.task || 'Загружаем занятие…'}</p>}
      </header>
      <section className="conversation" aria-label="Диалог с тьютором" aria-live="polite" aria-relevant="additions" aria-busy={busy}>
        {session?.messages.map((message, index) => <article className={'message ' + message.role} key={session.id + '-' + index}><span className="avatar" aria-hidden="true">{message.role === 'assistant' ? 'Ш' : 'Я'}</span><div className="message-content"><h2>{message.role === 'assistant' ? <><strong>Шаг</strong> <span>(GigaChat)</span></> : 'Ты'}</h2><p>{message.content}</p></div></article>)}
        {busy && session && <p className="thinking" role="status">Готовим следующий вопрос…</p>}<div ref={end} />
      </section>
      <footer className="composer-area">
        {error && <div className="error" role="alert"><p>{error}</p>{pending && <button disabled={busy} onClick={() => send(false, pending)}>Повторить отправку</button>}{!session && <button disabled={busy} onClick={() => window.location.reload()}>Попробовать снова</button>}</div>}
        {completed ? <div className="completion"><p>Ты самостоятельно обосновал решение. Готов к следующему шагу?</p><button className="primary" onClick={() => setShowTasks(true)}>Выбрать новую задачу</button></div> : <form className="composer" onSubmit={event => { event.preventDefault(); send(); }}>
          <label className="sr-only" htmlFor="reasoning">Твоё рассуждение</label><textarea id="reasoning" ref={input} value={text} onChange={event => setText(event.target.value)} maxLength={4000} placeholder="Запиши своё рассуждение…" disabled={busy || !session} onKeyDown={event => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); send(); } }} />
          <div className="composer-actions"><button className="primary" type="submit" disabled={busy || !session || !text.trim()}>Отправить</button><button type="button" className="secondary" disabled={busy || !session} onClick={() => send(true)}>Нужен вопрос проще</button></div>
        </form>}
        {!completed && <p className="composer-note">Твоё рассуждение важнее готового ответа <span>Ctrl + Enter — отправить</span></p>}
      </footer>
    </main>
    <dialog ref={dialog} onCancel={() => setShowTasks(false)} onClose={() => setShowTasks(false)} aria-labelledby="new-title">
      <div className="dialog-heading"><h2 id="new-title">Новый шаг</h2><button className="text-button" onClick={() => setShowTasks(false)} disabled={busy}>Закрыть</button></div><p>Выбери задачу или принеси свою.</p>
      <div className="task-list">{scenarios.map(item => <button key={item.id} disabled={busy} onClick={() => startTask({ scenario_id: item.id })}><span>{item.title}</span><small>{item.topic}</small></button>)}</div>
      <form onSubmit={event => { event.preventDefault(); startTask({ task: customTask.trim() }); }}><label htmlFor="custom-task">Своя задача по высшей математике</label><textarea id="custom-task" value={customTask} onChange={event => setCustomTask(event.target.value)} placeholder="Напиши условие целиком…" minLength={10} maxLength={4000} required disabled={busy} /><button className="primary" disabled={busy || customTask.trim().length < 10}>Начать разбор</button></form>
    </dialog>
  </div>;
}
