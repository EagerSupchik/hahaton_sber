import katex from 'katex';

const TOKENS = /(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([^\n]+?\\\)|(?<!\$)\$[^\n$]+?\$)/gu;
const superscripts = '⁰¹²³⁴⁵⁶⁷⁸⁹';
const subscripts = '₀₁₂₃₄₅₆₇₈₉';

export function mathSource(value) {
  let source = value.trim().replace(/^```(?:latex|math|tex)?\s*|\s*```$/giu, '')
    .replace(/^\$\$?|\$\$?$|^\\[[(]|\\[\])]$/gu, '');
  source = source.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁻]+/gu, exponent => `^{${Array.from(exponent, digit => digit === 'ⁿ' ? 'n' : digit === '⁻' ? '-' : superscripts.indexOf(digit)).join('')}}`)
    .replace(/[₀₁₂₃₄₅₆₇₈₉]+/gu, index => `_{${Array.from(index, digit => subscripts.indexOf(digit)).join('')}}`)
    .replace(/−/gu, '-').replace(/√\s*\(([^()]*)\)/gu, '\\sqrt{$1}').replace(/√([A-Za-z0-9])/gu, '\\sqrt{$1}')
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
    return <span className={inline ? 'math-inline' : 'math-fallback'}>{value}</span>;
  }
  return <span className={inline ? 'math-inline' : 'math-display'} dangerouslySetInnerHTML={{ __html: markup }} />;
}

export function MathText({ text }) {
  return text.split(TOKENS).map((part, index) => index % 2 ? <Formula key={index} value={part} inline={!part.startsWith('$$') && !part.startsWith('\\[')} /> : part);
}

export function AnswerText({ text }) {
  const hasDelimiter = text.split(TOKENS).length > 1;
  const isFormula = !/[а-яё]/iu.test(text) && (/^[+−-]?\d+(?:[.,]\d+)?$/u.test(text.trim()) || /[=+−*\/^_∑∫∞√]|\\[a-z]+/iu.test(text));
  return isFormula && !hasDelimiter ? <Formula value={text} inline /> : <MathText text={text} />;
}

export function Problem({ task }) {
  const lines = task.trim().replace(/\n```(?:latex|math|tex)?\s*\n([\s\S]+?)\n```\s*$/u, '\n\\[$1\\]').split(/\r?\n/u);
  const last = lines.at(-1).trim();
  const displayStart = lines.findLastIndex(line => /^\s*(?:\\\[|\$\$)/u.test(line));
  const explicitlyMarked = displayStart >= 1 && /(?:\\\]|\$\$)$/u.test(last);
  const looksLikeFormula = /[=∫∑Σ√→²³ⁿ^]|\\[a-z]+|^\$/iu.test(last) && (!/[а-яё]/iu.test(last) || /\\(?:text|mathrm)\{/u.test(last));
  const formula = explicitlyMarked ? lines.splice(displayStart).join('\n') : lines.length > 1 && looksLikeFormula ? lines.pop() : '';
  return <section className="ws-problem" aria-label="Постановка задачи">
    <p><strong>Постановка задачи.</strong> <MathText text={lines.join('\n')} /></p>
    {formula && <Formula value={formula} />}
  </section>;
}
