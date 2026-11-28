const MARKED_MATH = /(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([^\n]+?\\\)|(?<!\$)\$[^\n$]+?\$|```(?:latex|math|tex)[ \t]*\r?\n[\s\S]+?```)/giu;
const DISPLAY = /^(?:\$\$|\\\[|```)/u;
const FORMULA_MARKS = /[=+−∫∑Σ√→²³ⁿ^_]|\\[a-z]+|\//iu;
const SIMPLE_RELATIONS = /(?<![\p{L}\p{N}_\\])([a-zα-ω](?:_[a-z0-9]+)?\s*(?:=|→|≤|≥|≠|->)\s*(?:[+−-]?\d+(?:[.,]\d+)?|∞|[a-zα-ω]))(?![\p{L}\p{N}_])/giu;
const OLD_PROBLEM = /^((?:вычисли|найди|реши)\s+(?:предел(?: функции)?|производную(?: функции)?|интеграл|уравнение))\s+(.+?)(\s+(?:при|если|без|на отрезке|где)\s+.*|\.(?:\s+[А-ЯЁ].*)?)?$/iu;

export function stripMath(value) {
  return value.trim().replace(/^```(?:latex|math|tex)?\s*|\s*```$/giu, '')
    .replace(/^\$\$?|\$\$?$|^\\[[(]|\\[\])]$/gu, '').trim();
}

function isFormula(value) {
  return FORMULA_MARKS.test(value) && (!/[а-яё]/iu.test(value) || /\\(?:text|mathrm)\{/u.test(value));
}

export function mathSegments(value) {
  return value.split(MARKED_MATH).flatMap((part, position) => {
    if (position % 2) return [{ text: part, math: true, inline: !DISPLAY.test(part) }];
    return part.split(SIMPLE_RELATIONS).map((text, index) => ({ text, math: Boolean(index % 2), inline: true }));
  }).filter(part => part.text);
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
  const lastBlock = lines.findLastIndex(line => DISPLAY.test(line.trimStart()));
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
