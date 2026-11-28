const MARKED_MATH = /(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([^\n]+?\\\)|(?<!\$)\$[^\n$]+?\$|```(?:latex|math|tex)[ \t]*\r?\n[\s\S]+?```)/giu;
const DISPLAY = /^(?:\$\$|\\\[|```)/u;
const FORMULA_MARKS = /[=+−∫∑Σ√→²³ⁿ^_△∠°]|\\[a-z]+|\//iu;
const OLD_PROBLEM = /^((?:вычисли|найди|реши)\s+(?:предел(?: функции)?|производную(?: функции)?|интеграл|уравнение))\s+(.+?)(\s+(?:при|если|без|на отрезке|где)\s+.*|\.(?:\s+[А-ЯЁ].*)?)?$/iu;

export function stripMath(value) {
  return value.trim().replace(/^```(?:latex|math|tex)?\s*|\s*```$/giu, '')
    .replace(/^\$\$?|\$\$?$|^\\[[(]|\\[\])]$/gu, '').trim();
}

function isFormula(value) {
  return FORMULA_MARKS.test(value) && (!/[а-яё]/iu.test(value) || /\\(?:text|mathrm)\{/u.test(value));
}

const oldSymbols = {
  int: '∫', sum: '∑', infty: '∞', to: '→', rightarrow: '→', triangle: '△', angle: '∠',
  cdot: '·', times: '×', leq: '≤', geq: '≥', neq: '≠', approx: '≈',
  alpha: 'α', beta: 'β', theta: 'θ', pi: 'π',
};

export function plainMathText(value) {
  // Clean common notation in saved chats for display as plain text.
  let text = value.replace(MARKED_MATH, block => stripMath(block))
    .replace(/\\(?:left|right)\b/gu, '').replace(/\\(?:quad|qquad)\b|\\[,;]/gu, ' ')
    .replace(/\^(?:\\circ|\{\\circ\})/gu, '°');
  const groups = /\\sqrt\{([^{}]+)\}|\\(?:[dt]?frac)\{([^{}]+)\}\{([^{}]+)\}|\\(?:text|mathrm)\{([^{}]+)\}|\^\{([0-9]+)\}/gu;
  let previous;
  do {
    previous = text;
    text = text.replace(groups, (_, root, numerator, denominator, literal, power) => {
      if (root) return `√(${root})`;
      if (numerator) return `(${numerator})/(${denominator})`;
      if (power) return [...power].map(digit => '⁰¹²³⁴⁵⁶⁷⁸⁹'[Number(digit)]).join('');
      return literal;
    });
  } while (text !== previous);
  return text.replace(/\\([a-z]+)\b/gu, (source, word) => Object.hasOwn(oldSymbols, word) ? oldSymbols[word] : source);
}

export function problemFormulaSource(value, instruction = '') {
  const source = stripMath(value);
  const limit = source.match(/^(?:\\lim|lim)\s*(?:_\s*\{([^{}]+)\}|_?\s*\(?([a-zα-ω]\s*(?:\\to|\\rightarrow|→|->)\s*[+−-]?(?:\d+(?:[.,]\d+)?|∞|\\infty))\)?)/iu);
  if (limit) {
    const approach = (limit[1] ?? limit[2]).trim().replace(/→|->/gu, '\\to ').replace('∞', '\\infty').replace('−', '-');
    // Convert any slash in the operand after detaching the operator and its subscript.
    return '\\lim_{' + approach + '}' + asSimpleFraction(expressionSource(source.slice(limit[0].length)));
  }

  const bare = source.match(/^(?:\\lim|lim)(?=\s|\()/iu);
  const latex = expressionSource(bare ? source.slice(bare[0].length) : source);
  const approach = /(?<!\p{L})предел\p{L}*/iu.test(instruction) && plainMathText(instruction)
    .match(/(?<!\p{L})(?:при|когда)\s+([a-zα-ω])\s*(?:→|->)\s*([+−-]?(?:\d+(?:[.,]\d+)?|∞))(?!\d|[.,]\d)/iu);
  if (approach && !/\\lim(?![a-z])/iu.test(latex)) {
    const [, variable, point] = approach;
    const target = point.replace('−', '-').replace('∞', '\\infty');
    return '\\lim_{' + variable + '\\to ' + target + '}\\,' + latex;
  }
  return bare ? '\\lim\\,' + asSimpleFraction(latex) : latex;
}

function expressionSource(value) {
  const source = stripMath(value);
  if (/\\[a-z]/iu.test(source)) return source;
  const symbols = {
    '△': '\\triangle ', '∠': '\\angle ', '°': '^{\\circ}', '−': '-', '→': '\\to ',
    '∞': '\\infty ', '∫': '\\int ', '∑': '\\sum ', 'Σ': '\\sum ', '·': '\\cdot ',
    '×': '\\times ', '≤': '\\le ', '≥': '\\ge ', '≠': '\\ne ', '′': "'",
  };
  const latex = source.replace(/[△∠°−→∞∫∑Σ·×≤≥≠′]/gu, char => symbols[char])
    .replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁻]+/gu, exponent =>
      '^{' + [...exponent].map(char => '0123456789n-'['⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁻'.indexOf(char)]).join('') + '}')
    .replace(/[₀₁₂₃₄₅₆₇₈₉]+/gu, index =>
      '_{' + [...index].map(char => '₀₁₂₃₄₅₆₇₈₉'.indexOf(char)).join('') + '}')
    .replace(/(?:√|\bsqrt)\s*\(([^()]*)\)/gu, '\\sqrt{$1}')
    .replace(/√([a-z\d])/giu, '\\sqrt{$1}')
    .replace(/\b(sin|cos|tan|ln|log|exp)\b/gu, '\\$1 ');
  return asSimpleFraction(latex);
}

function asSimpleFraction(latex) {
  if (!latex.includes('/')) return latex;
  let depth = 0;
  let divider = -1;
  for (let index = 0; index < latex.length; index += 1) {
    const char = latex[index];
    if (depth === 0 && '+-=<>*'.includes(char) && index !== 0) return latex;
    if ('({['.includes(char)) depth += 1;
    if (')}]'.includes(char)) depth -= 1;
    if (char === '/' && depth === 0) {
      if (divider !== -1) return latex;
      divider = index;
    }
  }
  if (depth !== 0 || divider < 1 || divider === latex.length - 1 || /[=<>]|\\(?:le|ge|ne|cdot|times)\b/u.test(latex)) return latex;
  const numerator = latex.slice(0, divider).trim();
  const denominator = latex.slice(divider + 1).trim();
  if (!/^(?:[a-z]|[0-9.]+|\([^)]*\))$/iu.test(denominator)) return latex;
  return '\\frac{' + numerator + '}{' + denominator + '}';
}

function removeRepeatedFormula(instruction, formula) {
  const content = stripMath(formula);
  if (!isFormula(content)) return instruction;
  const escaped = content.replace(/[.*+?^${}()|[\]\\]/gu, '\\$&');
  const repeated = new RegExp('(?<![\\p{L}\\p{N}_])' + escaped + '(?![\\p{L}\\p{N}_])', 'gu');
  return instruction.split(MARKED_MATH).map((part, index) => {
    if (index % 2) return stripMath(part) === content ? '' : part;
    return part.replace(repeated, '');
  }).join('').replace(/[ \t]+([.,])/gu, '$1').replace(/[ \t]{2,}/gu, ' ').trim();
}

export function splitProblem(task) {
  const text = task.trim();
  const lines = text.split(/\r?\n/u);
  const last = lines.at(-1).trim();
  const lastBlock = lines.findLastIndex((line, index) => index < lines.length - 1 && DISPLAY.test(line.trimStart()));
  if (lines.length > 1 && DISPLAY.test(last) && isFormula(stripMath(last))) {
    return { instruction: removeRepeatedFormula(lines.slice(0, -1).join('\n'), last), formula: last };
  }
  if (lastBlock > 0 && /(?:\\\]|\$\$|```)$/u.test(last)) {
    const formula = lines.splice(lastBlock).join('\n');
    return { instruction: removeRepeatedFormula(lines.join('\n'), formula), formula };
  }
  if (lines.length > 1 && isFormula(stripMath(last))) {
    return { instruction: removeRepeatedFormula(lines.slice(0, -1).join('\n'), last), formula: last };
  }
  const inline = text.match(OLD_PROBLEM);
  if (inline && isFormula(stripMath(inline[2]))) {
    return { instruction: (inline[1] + (inline[3] || '.')).trim(), formula: inline[2] };
  }
  return { instruction: text, formula: '' };
}
