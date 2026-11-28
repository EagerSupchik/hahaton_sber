import katex from 'katex';
import { mathSegments, splitProblem, stripMath } from './math-format.js';

const superscripts = '⁰¹²³⁴⁵⁶⁷⁸⁹';
const subscripts = '₀₁₂₃₄₅₆₇₈₉';

export function mathSource(value) {
  let source = stripMath(value);
  source = source.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁻]+/gu, exponent => `^{${Array.from(exponent, digit => digit === 'ⁿ' ? 'n' : digit === '⁻' ? '-' : superscripts.indexOf(digit)).join('')}}`)
    .replace(/[₀₁₂₃₄₅₆₇₈₉]+/gu, index => `_{${Array.from(index, digit => subscripts.indexOf(digit)).join('')}}`)
    .replace(/−/gu, '-').replace(/√\s*\(([^()]*)\)/gu, '\\sqrt{$1}').replace(/√([A-Za-z0-9])/gu, '\\sqrt{$1}')
    .replace(/(?<![\\a-z])sqrt\(([^()]*)\)/gu, '\\sqrt{$1}').replace(/->/gu, '→')
    .replace(/[∫∑Σ∞→≤≥≠·×′]/gu, symbol => ({ '∫': '\\int ', '∑': '\\sum ', 'Σ': '\\sum ', '∞': '\\infty ', '→': '\\to ', '≤': '\\le ', '≥': '\\ge ', '≠': '\\ne ', '·': '\\cdot ', '×': '\\times ', '′': "'" })[symbol])
    .replace(/(?<![\\a-z])(?:sin|cos|tan|ln|log|exp)\b/gu, operation => `\\${operation}`);
  const limit = /^lim\s+(.+?),\s*([a-z])\s*\\to\s*(.+)$/u.exec(source);
  if (limit) source = `\\lim_{${limit[2]}\\to ${limit[3]}} ${limit[1]}`;
  return source;
}

export function Formula({ value, inline = false }) {
  let markup;
  try {
    markup = katex.renderToString(mathSource(value), { output: 'mathml', displayMode: !inline,
      throwOnError: true, trust: false, strict: 'ignore', maxExpand: 100, maxSize: 10 });
  } catch {
    return <span className={inline ? 'math-inline' : 'math-fallback'}>{stripMath(value)}</span>;
  }
  return <span className={inline ? 'math-inline' : 'math-display'} dangerouslySetInnerHTML={{ __html: markup }} />;
}

export function MathText({ text }) {
  return mathSegments(text).map((part, index) => part.math ? <Formula key={index} value={part.text} inline={part.inline} /> : part.text);
}

export function AnswerText({ text }) {
  const hasDelimiter = mathSegments(text).some(part => part.math);
  const isFormula = !/[а-яё]/iu.test(text) && (/^[+−-]?\d+(?:[.,]\d+)?$/u.test(text.trim()) || /[=+−*\/^_∑∫∞√]|\\[a-z]+/iu.test(text));
  return isFormula && !hasDelimiter ? <Formula value={text} inline /> : <MathText text={text} />;
}

export function Problem({ task }) {
  const { instruction, formula } = splitProblem(task);
  return <section className="ws-problem" aria-label="Постановка задачи">
    <p><strong>Постановка задачи.</strong> <MathText text={instruction} /></p>
    {formula && <Formula value={formula} />}
  </section>;
}
