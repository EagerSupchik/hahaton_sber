import { test } from 'node:test';
import assert from 'node:assert/strict';
import { plainMathText, splitProblem } from '../src/math-format.js';

test('keeps the main expression separate from an inline condition', () => {
  const expression = String.raw`\frac{\sqrt{1+x}-1}{x}`;
  const problem = splitProblem('Вычисли предел $' + expression + '$ при y = 0.\n' + expression);
  assert.deepEqual(problem, { instruction: 'Вычисли предел при y = 0.', formula: expression });
  assert.equal(plainMathText(problem.instruction), 'Вычисли предел при y = 0.');
  assert.equal(plainMathText(problem.formula), '(√(1+x)-1)/(x)');
});

test('shows a saved question as text without formula delimiters', () => {
  const question = String.raw`Что изменится в \(\sqrt{1+x}\) при x → 0?`;
  assert.equal(plainMathText(question), 'Что изменится в √(1+x) при x → 0?');
});

test('splits the previous limit format and preserves the restriction', () => {
  const problem = splitProblem('Вычисли предел (sqrt(1+x) - 1) / x при x → 0 без использования правила Лопиталя. Обоснуй ответ.');
  assert.equal(problem.formula, '(sqrt(1+x) - 1) / x');
  assert.equal(problem.instruction, 'Вычисли предел при x → 0 без использования правила Лопиталя. Обоснуй ответ.');
});
