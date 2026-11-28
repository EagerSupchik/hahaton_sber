import assert from 'node:assert/strict';
import test from 'node:test';
import { CONTROLS, PRACTICE, TESTS, gradeAssessment, reviewTask, topicProgress } from '../src/learning.js';
import { newProfile } from '../src/profiles.js';

test('keeps verified exercises separate from evidence and uses the latest result for each unique question', () => {
  const [assessment] = TESTS;
  const profile = newProfile('student', 'Студент');
  profile.solved['limit-radical'] = true;
  assert.deepEqual(topicProgress(profile, 'limits'), { correct: 0, observed: 0, percent: null, level: null, solved: 1, total: 3 });
  profile.attempts.push({ results: gradeAssessment(assessment, Object.fromEntries(assessment.questions.map(item => [item.id, item.correct]))) });
  assert.equal(topicProgress(profile, 'limits').level, 'advanced');
  profile.attempts.push({ results: gradeAssessment(CONTROLS[0], {}) });
  assert.equal(topicProgress(profile, 'limits').observed, 3);
  assert.equal(topicProgress(profile, 'limits').correct, 3);
  assert.equal(topicProgress(profile, 'derivatives').level, null);
  const wrongAnswers = Object.fromEntries(CONTROLS[0].questions.map(item => [item.id, (item.correct + 1) % item.choices.length]));
  profile.attempts.push({ results: gradeAssessment(CONTROLS[0], wrongAnswers) });
  assert.equal(topicProgress(profile, 'limits').observed, 4);
  assert.equal(topicProgress(profile, 'limits').correct, 2);
  assert.equal(topicProgress(profile, 'limits').level, 'intro');
  assert.equal(topicProgress(newProfile('other', 'Другой'), 'limits').solved, 0);
  assert.equal(PRACTICE.length, 18);
});

test('keeps the chosen option and skips the answer key when opening a mistake in the tutor', () => {
  const [item] = CONTROLS[0].questions;
  const wrongOption = (item.correct + 1) % item.choices.length;
  const context = reviewTask(item, wrongOption);
  assert.equal(context.selected, item.choices[wrongOption]);
  assert.ok(context.task.endsWith(`Ответ ученика в работе: ${item.choices[wrongOption]}.`));
  assert.ok(!context.body.includes('Ответ ученика'));
  assert.equal(reviewTask(item, null).selected, null);
});
