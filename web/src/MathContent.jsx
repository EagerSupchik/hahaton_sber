import { plainMathText, splitProblem, stripMath } from './math-format.js';

export function Problem({ task }) {
  const { instruction, formula } = splitProblem(task);
  return <section className="ws-problem" aria-label="Постановка задачи">
    <p><strong>Постановка задачи.</strong> {plainMathText(instruction)}</p>
    {formula && <span className="math-display">{plainMathText(stripMath(formula))}</span>}
  </section>;
}
