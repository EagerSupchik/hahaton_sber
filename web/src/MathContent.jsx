import katex from 'katex';
import { plainMathText, problemFormulaSource, splitProblem, stripMath } from './math-format.js';

function ProblemFormula({ formula, instruction }) {
  try {
    const markup = katex.renderToString(problemFormulaSource(formula, instruction), {
      output: 'mathml', displayMode: true, trust: false, throwOnError: true,
      strict: 'ignore', maxExpand: 100, maxSize: 10,
    });
    return <div className="math-display" dangerouslySetInnerHTML={{ __html: markup }} />;
  } catch {
    return <p className="math-display">{plainMathText(stripMath(formula))}</p>;
  }
}

export function Problem({ task }) {
  const { instruction, formula } = splitProblem(task);
  return <section className="ws-problem" aria-label="Постановка задачи">
    <p><strong>Постановка задачи.</strong> {plainMathText(instruction)}</p>
    {formula && <ProblemFormula formula={formula} instruction={instruction} />}
  </section>;
}
