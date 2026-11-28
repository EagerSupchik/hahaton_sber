import { useEffect, useRef, useState } from 'react';
import { Tutor } from './App.jsx';
import { GeneratedControl } from './GeneratedControl.jsx';
import { createRequestId } from './api.js';
import { AssessmentList, AssessmentResult, AssessmentRun, Avatar, NAVIGATION, Overview, PlatformNav, ProfileView, ProgressView, SettingsView, TaskLibrary } from './LearningViews.jsx';
import { DIFFICULTIES, PRACTICE, getAssessment, gradeAssessment, reviewTask, suggestedDifficulty } from './learning.js';
import { newProfile, readProfiles, saveProfiles } from './profiles.js';
import { getTopic } from './study.js';

const pageNames = Object.fromEntries([...NAVIGATION.map(([id, title]) => [id, title]), ['profile', 'Профиль'], ['settings', 'Настройки']]);

function locationPage() {
  const page = location.hash.slice(1);
  return Object.hasOwn(pageNames, page) ? page : 'overview';
}

export function Platform() {
  const [state, setState] = useState(readProfiles);
  const [page, setPage] = useState(locationPage);
  const [topicFilter, setTopicFilter] = useState('all');
  const [selection, setSelection] = useState(null);
  const [intent, setIntent] = useState(null);
  const [tutorBusy, setTutorBusy] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const content = useRef(null);
  const menuToggle = useRef(null);
  const profile = state.profiles.find(item => item.id === state.active);
  const assessment = selection && getAssessment(selection.id);
  const draft = assessment && !selection.resultId && profile.drafts[assessment.id];
  const result = assessment && profile.attempts.find(attempt => attempt.id === selection.resultId);

  useEffect(() => { saveProfiles(state); }, [state]);
  useEffect(() => {
    const onHashChange = () => {
      setPage(locationPage());
      setSelection(null);
      setMobileOpen(false);
    };
    addEventListener('hashchange', onHashChange);
    return () => removeEventListener('hashchange', onHashChange);
  }, []);
  useEffect(() => {
    const media = matchMedia('(max-width: 760px)');
    const closeOnDesktop = event => { if (!event.matches) setMobileOpen(false); };
    media.addEventListener('change', closeOnDesktop);
    return () => media.removeEventListener('change', closeOnDesktop);
  }, []);
  useEffect(() => { if (content.current) content.current.scrollTop = 0; }, [page, selection?.id, selection?.resultId]);

  function updateProfile(profileId, updater) {
    setState(previous => ({ ...previous, profiles: previous.profiles.map(item => item.id === profileId ? updater(item) : item) }));
  }

  function closeMenu() {
    setMobileOpen(false);
    requestAnimationFrame(() => menuToggle.current?.focus());
  }

  function navigate(next) {
    if (mobileOpen) closeMenu();
    setPage(next);
    setSelection(null);
    if (locationPage() !== next) history.pushState(null, '', `#${next}`);
  }

  function switchProfile(id) {
    if (tutorBusy) return;
    setIntent(null);
    setSelection(null);
    setState(previous => ({ ...previous, active: id }));
  }

  function createProfile(name) {
    if (tutorBusy) return;
    const id = createRequestId();
    setIntent(null);
    setSelection(null);
    setState(previous => ({ profiles: [...previous.profiles, newProfile(id, name, profile.theme)], active: id }));
  }

  function beginAssessment(item) {
    const id = createRequestId();
    const startedAt = Date.now();
    const next = { id, answers: {}, deadline: item.minutes ? startedAt + item.minutes * 60_000 : null };
    updateProfile(profile.id, current => ({ ...current, drafts: { ...current.drafts, [item.id]: next } }));
    setSelection({ id: item.id });
  }

  function openAssessment(item) {
    if (profile.drafts[item.id]) {
      setSelection({ id: item.id });
      return;
    }
    const last = profile.attempts.findLast(attempt => attempt.assessmentId === item.id);
    if (last) setSelection({ id: item.id, resultId: last.id });
    else beginAssessment(item);
  }

  function recordAnswer(questionId, option) {
    const answeredAt = Date.now();
    updateProfile(profile.id, current => {
      const stored = current.drafts[assessment.id];
      if (!stored || stored.id !== draft.id || (stored.deadline && stored.deadline <= answeredAt)) return current;
      return { ...current, drafts: { ...current.drafts, [assessment.id]: { ...stored, answers: { ...stored.answers, [questionId]: option } } } };
    });
  }

  function finishAssessment() {
    if (!assessment || !draft) return;
    const submittedAt = new Date().toISOString();
    updateProfile(profile.id, current => {
      const stored = current.drafts[assessment.id];
      if (stored?.id !== draft.id) return current;
      const drafts = { ...current.drafts };
      delete drafts[assessment.id];
      const attempt = { id: stored.id, assessmentId: assessment.id, submittedAt, results: gradeAssessment(assessment, stored.answers) };
      return { ...current, drafts, attempts: [...current.attempts, attempt] };
    });
    setSelection({ id: assessment.id, resultId: draft.id });
  }

  function goToTopic(topic) {
    setTopicFilter(topic);
    navigate('tasks');
  }

  function openTutor(plan) {
    setIntent({ id: createRequestId(), plan });
    navigate('tutor');
  }

  function openPractice(item) {
    openTutor({ topic: getTopic(item.topicId), title: item.title, exercise: item.exercise, task: item.task, practiceId: item.id });
  }

  function openGeneratedPractice(topic, level) {
    const difficulty = DIFFICULTIES.findIndex(item => item.id === level) + 1 || suggestedDifficulty(profile, topic);
    openTutor({ topic: getTopic(topic), generate: true, difficulty });
  }

  function openGeneratedControl(serverId = profile.generatedAssessmentId) {
    if (!profile.studyKey) {
      const studyKey = createRequestId();
      updateProfile(profile.id, current => ({ ...current, studyKey: current.studyKey ?? studyKey }));
    }
    navigate('controls');
    setSelection({ id: 'generated', serverId });
  }

  function saveGeneratedControl(work, started) {
    updateProfile(profile.id, current => {
      const next = started ? { ...current, generatedAssessmentId: work.assessment_id } : current;
      if (work.status !== 'completed' || current.attempts.some(attempt => attempt.id === work.assessment_id)) return next;
      const results = work.result.evidence.map(item => ({ questionId: item.question_id, topicId: item.topic_id, correct: item.correct, answer: 0 }));
      const attempt = { id: work.assessment_id, assessmentId: 'generated', generatedTopic: work.topic,
        submittedAt: work.result.submitted_at, results };
      return { ...next, attempts: [...current.attempts, attempt] };
    });
  }

  function openGeneratedReview(work, item) {
    const topic = getTopic(work.topic);
    const task = `${item.exercise.task}\n\nРешение ученика в работе:\n${item.submission.slice(0, 3000)}`;
    openTutor({ title: `Разбор · ${topic.title}`, topic, task, displayTask: item.exercise.task,
      reviewId: `${work.assessment_id}:${item.exercise.exercise_id}`, sourceTitle: 'Сгенерированная контрольная',
      previousAnswer: item.submission, sourceAssessmentId: 'generated', sourceAttemptId: work.assessment_id });
  }

  function openReview(item, answer, work, attempt) {
    const { body, selected, task } = reviewTask(item, answer);
    openTutor({ title: `Разбор · ${getTopic(item.topicId).title}`, topic: getTopic(item.topicId), task,
      displayTask: body, reviewId: `${attempt.id}:${item.id}`, sourceTitle: work.title, previousAnswer: selected,
      sourceAssessmentId: work.id, sourceAttemptId: attempt.id });
  }

  function recordSolved(exerciseId, generatedId) {
    if (generatedId) {
      updateProfile(profile.id, current => current.generatedSolved?.[generatedId] ? current :
        { ...current, generatedSolved: { ...current.generatedSolved, [generatedId]: true } });
      return;
    }
    if (!PRACTICE.some(item => item.id === exerciseId)) return;
    updateProfile(profile.id, current => current.solved[exerciseId] ? current : { ...current, solved: { ...current.solved, [exerciseId]: true } });
  }

  function showAttempt(item, attempt) {
    if (item.kind === 'generated') { openGeneratedControl(attempt.id); return; }
    navigate(item.kind === 'control' ? 'controls' : 'tests');
    setSelection({ id: item.id, resultId: attempt.id });
  }

  function returnToResult(assessmentId, attemptId) {
    if (assessmentId === 'generated') { openGeneratedControl(attemptId); return; }
    const item = getAssessment(assessmentId);
    const attempt = profile.attempts.find(entry => entry.id === attemptId);
    if (item && attempt) showAttempt(item, attempt);
  }

  let body;
  if (page === 'overview') body = <Overview profile={profile} onNavigate={navigate} onTopic={goToTopic} onPractice={openPractice} />;
  if (page === 'tasks') body = <TaskLibrary key={profile.id} profile={profile} topic={topicFilter} onTopic={setTopicFilter} onPractice={openPractice} onGenerate={openGeneratedPractice} />;
  if (page === 'tests' || page === 'controls') body = selection?.id === 'generated' ? <GeneratedControl key={`${profile.id}:${selection.serverId ?? ''}`} profile={profile}
    initialId={selection.serverId} onSave={saveGeneratedControl} onDraft={value => updateProfile(profile.id, current => ({ ...current, generatedDraft: value }))}
    onReview={openGeneratedReview} onBack={() => setSelection(null)} /> : draft ? <AssessmentRun key={draft.id} assessment={assessment} draft={draft} onAnswer={recordAnswer} onFinish={finishAssessment} onBack={() => setSelection(null)} /> :
    result ? <AssessmentResult assessment={assessment} attempt={result} onRetry={() => beginAssessment(assessment)} onReview={openReview} onBack={() => setSelection(null)} /> :
    <AssessmentList kind={page} profile={profile} onOpen={openAssessment} onGenerated={() => openGeneratedControl()} />;
  if (page === 'progress') body = <ProgressView profile={profile} onTopic={goToTopic} onAttempt={showAttempt} onTests={() => navigate('tests')} />;
  if (page === 'profile') body = <ProfileView key={profile.id} profile={profile} profiles={state.profiles} onRename={name => updateProfile(profile.id, current => ({ ...current, name }))} onSwitch={switchProfile} onCreate={createProfile} busy={tutorBusy} />;
  if (page === 'settings') body = <SettingsView profile={profile} onTheme={theme => updateProfile(profile.id, current => ({ ...current, theme }))} onProfile={() => navigate('profile')} />;

  return <div className="platform" data-theme={profile.theme}>
    <PlatformNav profile={profile} page={page} mobileOpen={mobileOpen} onNavigate={navigate} onClose={closeMenu} />
    <main className="platform-main" inert={mobileOpen}>
      <header className="platform-topbar">
        <button className="platform-menu-toggle" type="button" ref={menuToggle} aria-label="Открыть меню обучения" aria-expanded={mobileOpen} aria-controls="platform-navigation" onClick={() => {
          setMobileOpen(true);
          requestAnimationFrame(() => document.querySelector('.platform-brand')?.focus());
        }}>☰</button>
        <span className="platform-breadcrumb"><span>Высшая математика</span><b aria-hidden="true">›</b>{pageNames[page]}</span>
        <button className="platform-top-account" type="button" aria-label="Открыть профиль" onClick={() => navigate('profile')}><Avatar name={profile.name} /></button>
      </header>
      {page !== 'tutor' && <div className="platform-content" ref={content}><div className="platform-content-inner">{body}</div></div>}
      <div className="tutor-view" hidden={page !== 'tutor'}><Tutor key={profile.id} profileId={profile.id} intent={intent} onBusyChange={setTutorBusy} onSolved={recordSolved} onReturnToResult={returnToResult} getDifficulty={topic => suggestedDifficulty(profile, topic)} /></div>
    </main>
  </div>;
}
