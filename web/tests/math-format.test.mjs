import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mathSegments, splitProblem, stripMath } from '../src/math-format.js';

test('keeps the main expression separate from an inline condition', () => {
  const expression = String.raw`\frac{\sqrt{1+x}-1}{x}`;
  const problem = splitProblem('Вычисли предел $' + expression + '$ при y = 0.\n' + expression);
  assert.deepEqual(problem, { instruction: 'Вычисли предел при y = 0.', formula: expression });
  assert.deepEqual(mathSegments(problem.instruction).filter(part => part.math).map(part => part.text), ['y = 0']);
});

test('renders marked math and a plain variable relation in one tutor question', () => {
  const segments = mathSegments(String.raw`Что изменится в \(\sqrt{1+x}\) при x → 0?`);
  assert.deepEqual(segments.filter(part => part.math).map(part => stripMath(part.text)), [String.raw`\sqrt{1+x}`, 'x → 0']);
});

test('splits the previous limit format and preserves the restriction', () => {
  const problem = splitProblem('Вычисли предел (sqrt(1+x) - 1) / x при x → 0 без использования правила Лопиталя. Обоснуй ответ.');
  assert.equal(problem.formula, '(sqrt(1+x) - 1) / x');
  assert.equal(problem.instruction, 'Вычисли предел при x → 0 без использования правила Лопиталя. Обоснуй ответ.');
});
