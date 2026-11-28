import { test } from 'node:test';
import assert from 'node:assert/strict';
import katex from 'katex';
import { plainMathText, problemFormulaSource, splitProblem } from '../src/math-format.js';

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

test('renders newer and saved problems as fractions without changing arithmetic', () => {
  const latex = String.raw`\frac{\sqrt{1+x}-1}{x}`;
  assert.equal(problemFormulaSource(latex), latex);
  for (const expression of [latex, '(√(1 + x) − 1) / x']) {
    assert.match(katex.renderToString(problemFormulaSource(expression), { output: 'mathml' }), /<mfrac>/u);
  }
  assert.equal(problemFormulaSource('1/x+1'), '1/x+1');
});

test('renders the limit operator for saved tasks and avoids duplicating an explicit one', () => {
  const instruction = 'Вычисли предел функции при x → 0 без использования правила Лопиталя.';
  const fraction = String.raw`\frac{\sqrt{1+x}-1}{x}`;
  const explicit = String.raw`\lim_{x\to 0}` + fraction;
  const restored = problemFormulaSource(fraction, instruction);
  assert.match(restored, /^\\lim_\{x\\to 0\}/u);
  assert.equal(problemFormulaSource(explicit, instruction), explicit);
  assert.match(katex.renderToString(restored, { output: 'mathml', displayMode: true }), /<munder>.*<mi>lim<\/mi>/u);
  assert.equal(problemFormulaSource(fraction, 'Найди значение функции при x → 0.'), fraction);
});

test('keeps the limit outside the fraction in a generated assessment', () => {
  const instruction = 'Вычислите предел при x → 0, используя первый замечательный предел.';
  for (const expression of [
    'lim_{x→0} sin(5x)/x',
    'lim (x -> 0) sin(5x)/x',
    'lim_{x\\to 0} \\sin(5x) / x',
    '\\lim_{x\\to 0}\\frac{\\sin(5x)}{x}',
  ]) {
    const { formula } = splitProblem(instruction + '\n' + expression);
    const source = problemFormulaSource(formula, instruction);
    assert.match(source, /^\\lim_\{x\s*\\to\s*0\}\\frac\{/u);
    const mathml = katex.renderToString(source, { output: 'mathml', displayMode: true });
    assert.match(mathml, /<munder>.*<mi>lim<\/mi>.*<\/munder><mfrac>/u);
  }
});
