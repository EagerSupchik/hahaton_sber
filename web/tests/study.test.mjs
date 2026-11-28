import assert from 'node:assert/strict';
import test from 'node:test';
import { makeSessionBody, nextExercise, parseOpening, splitTask } from '../src/study.js';

test('resolves a study request to an exercise rather than submitting it as the problem statement', () => {
  const plan = parseOpening('Хочу подготовиться по интегралам');
  assert.equal(plan.topic.id, 'integrals');
  assert.equal(plan.opening, 'Хочу подготовиться по интегралам');
  assert.match(makeSessionBody(plan).task, /∫/u);
  assert.equal(parseOpening('Реши задачу по пределам').topic.id, 'limits');
  assert.equal(parseOpening('Хочу подготовиться по линейной алгебре').topic.id, 'linear');
  assert.ok(parseOpening('Хочу что-то разобрать').error);
  assert.ok(parseOpening('Хочу изучить интегралы и производные').error);
});

test('preserves an explicit task, including when a topic was already selected', () => {
  const task = 'Найди производную функции f(x) = x²';
  const plan = parseOpening(task, 'limits');
  assert.equal(plan.task, task);
  assert.equal(plan.topic.id, 'derivatives');
  assert.deepEqual(makeSessionBody(plan), { task });
  assert.ok(parseOpening('Своё', null, true).error);
});

test('sends an existing scenario ID and separates a custom formula from its instruction', () => {
  const plan = parseOpening('', 'limits');
  assert.deepEqual(makeSessionBody(plan), { scenario_id: 'limit-radical' });
  const statement = 'Реши дифференциальное уравнение.';
  const formula = 'y′ = xy, y(0) = 2';
  const task = `${statement}\n${formula}`;
  assert.deepEqual(makeSessionBody({ task }), { task });
  assert.deepEqual(splitTask(task), { statement, formula });
  assert.deepEqual(splitTask(`${task}\n\nСправочный материал к задаче:\nСтарый конспект.`, true), { statement, formula });
  assert.deepEqual(splitTask('Докажи, что сумма двух чётных чисел чётна.'), {
    statement: 'Докажи, что сумма двух чётных чисел чётна.', formula: '',
  });
});

test('suggests another exercise only while the topic contains an unattempted one', () => {
  assert.equal(nextExercise('limits', ['limit-radical']).id, 'limit-polynomial');
  assert.equal(nextExercise('limits', ['limit-radical', 'limit-polynomial']), undefined);
  assert.equal(nextExercise('unknown', []), undefined);
});
