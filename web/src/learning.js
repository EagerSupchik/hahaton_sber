import { TOPICS } from './study.js';

export const DIFFICULTIES = [
  { id: 'intro', title: 'Начальный' }, { id: 'core', title: 'Базовый' }, { id: 'advanced', title: 'Повышенный' },
];

export function suggestedDifficulty(profile, topicId) {
  const { level } = topicProgress(profile, topicId);
  return Math.max(1, DIFFICULTIES.findIndex(item => item.id === level) + 1);
}

const advanced = {
  limits: ['Предел с тригонометрией', 'Вычисли предел и обоснуй каждый переход.', 'lim (1 − cos x) / x²,  x → 0'],
  derivatives: ['Экстремумы функции', 'Найди точки экстремума и объясни, как меняется знак производной.', 'f(x) = x³ − 3x² + 2'],
  integrals: ['Интегрирование по частям', 'Вычисли интеграл по частям и проверь первообразную.', '∫ x ln(x) dx,  x > 0'],
  series: ['Абсолютная и условная сходимость', 'Определи вид сходимости и обоснуй вывод двумя признаками.', '∑ (−1)ⁿ⁻¹ / √n,  n ≥ 1'],
  linear: ['Собственные значения', 'Найди собственные значения и по одному собственному вектору для каждого.', 'A = [[4, 1], [2, 3]]'],
  equations: ['Линейное уравнение', 'Реши задачу Коши и проверь начальное условие.', 'y′ − y = eˣ,  y(0) = 1'],
};

export const PRACTICE = TOPICS.flatMap(topic => {
  const [title, statement, formula] = advanced[topic.id];
  return [
    ...topic.exercises.map((exercise, index) => ({ id: exercise.id, title: exercise.title, statement: exercise.instruction, topicId: topic.id, difficulty: DIFFICULTIES[index].id, exercise })),
    { id: `${topic.id}-advanced`, title, statement, topicId: topic.id, difficulty: 'advanced', task: `${statement}\n${formula}` },
  ];
});

const question = (id, topicId, prompt, formula, choices, correct) => ({ id, topicId, prompt, formula, choices, correct });

const questionBank = {
  limits: [
    question('lim-sub', 'limits', 'Вычисли предел.', 'lim (3x − 1),  x → 2', ['4', '5', '6', 'Предела нет'], 1),
    question('lim-cancel', 'limits', 'Вычисли предел.', 'lim (x² − 4) / (x − 2),  x → 2', ['0', '2', '4', 'Предела нет'], 2),
    question('lim-sides', 'limits', 'Существует ли двусторонний предел?', 'lim |x| / x,  x → 0', ['Да, равен 0', 'Да, равен 1', 'Да, равен −1', 'Нет'], 3),
  ],
  derivatives: [
    question('der-poly', 'derivatives', 'Найди производную.', 'f(x) = 4x³ − 2x', ['12x² − 2', '4x² − 2', '12x²', '4x³ − 2'], 0),
    question('der-chain', 'derivatives', 'Найди производную.', 'f(x) = (x + 1)⁴', ['(x + 1)³', '4(x + 1)³', '4x³', '4(x + 1)⁴'], 1),
    question('der-slope', 'derivatives', 'Найди наклон касательной в заданной точке.', 'f(x) = x²,  x = 3', ['3', '6', '9', '1'], 1),
  ],
  integrals: [
    question('int-power', 'integrals', 'Выбери первообразную.', '∫ 3x² dx', ['3x + C', 'x² + C', 'x³ + C', '3x³ + C'], 2),
    question('int-def', 'integrals', 'Вычисли определённый интеграл.', '∫₀² x dx', ['1', '2', '3', '4'], 1),
    question('int-sub', 'integrals', 'Выбери удобную замену переменной.', '∫ 2x · exp(x²) dx', ['t = x²', 't = 2x', 't = x + 2', 't = eˣ'], 0),
  ],
  series: [
    question('ser-p', 'series', 'Определи сходимость ряда.', '∑ 1 / n²,  n ≥ 1', ['Сходится', 'Расходится', 'Сходимость зависит от первого члена'], 0),
    question('ser-harm', 'series', 'Определи сходимость гармонического ряда.', '∑ 1 / n,  n ≥ 1', ['Сходится', 'Расходится', 'Сходится условно'], 1),
    question('ser-geo', 'series', 'Найди сумму геометрического ряда.', '∑ (1/2)ⁿ,  n ≥ 0', ['1/2', '1', '2', 'Ряд расходится'], 2),
  ],
  linear: [
    question('lin-det', 'linear', 'Найди определитель матрицы.', 'A = [[2, 1], [3, 4]]', ['5', '8', '11', '−5'], 0),
    question('lin-sys', 'linear', 'Выбери решение системы.', 'x + y = 5,  x − y = 1', ['(2, 3)', '(3, 2)', '(5, 1)', '(1, 5)'], 1),
    question('lin-zero', 'linear', 'Что следует из линейной зависимости двух строк квадратной матрицы?', '', ['Определитель равен 1', 'Определитель отрицателен', 'Определитель равен 0', 'Матрица обязательно диагональная'], 2),
  ],
  equations: [
    question('eq-sep', 'equations', 'Выбери общее решение.', 'y′ = 2y', ['y = C + 2x', 'y = Ce²ˣ', 'y = 2Cx', 'y = eˣ + C'], 1),
    question('eq-initial', 'equations', 'Выбери решение задачи Коши.', 'y′ = −y,  y(0) = 3', ['y = 3eˣ', 'y = e⁻ˣ', 'y = 3e⁻ˣ', 'y = 3 − x'], 2),
    question('eq-slope', 'equations', 'Найди значение производной в начальной точке.', 'y′ = x + y,  y(0) = 2', ['0', '1', '2', '4'], 2),
  ],
};

export const TESTS = TOPICS.map(topic => ({ id: `test-${topic.id}`, kind: 'test', title: topic.title, questions: questionBank[topic.id] }));

export const CONTROLS = [
  { id: 'control-analysis', kind: 'control', title: 'Математический анализ', description: 'Пределы, производные и интегралы', minutes: 12,
    questions: [questionBank.limits[1], question('ctl-limit', 'limits', 'Вычисли предел.', 'lim sin(x) / x,  x → 0', ['0', '1', '−1', 'Предела нет'], 1), questionBank.derivatives[2], question('ctl-der', 'derivatives', 'Найди производную.', 'f(x) = e²ˣ', ['e²ˣ', '2eˣ', '2e²ˣ', 'eˣ'], 2), questionBank.integrals[1], questionBank.integrals[2]] },
  { id: 'control-methods', kind: 'control', title: 'Ряды, алгебра и уравнения', description: 'Сходимость, матрицы и задачи Коши', minutes: 12,
    questions: [questionBank.series[0], questionBank.series[2], questionBank.linear[0], question('ctl-matrix', 'linear', 'Найди след матрицы.', 'A = [[1, 2], [3, 4]]', ['3', '4', '5', '10'], 2), questionBank.equations[1], questionBank.equations[2]] },
];

export function getAssessment(id) {
  return [...TESTS, ...CONTROLS].find(assessment => assessment.id === id);
}

export function gradeAssessment(assessment, answers) {
  return assessment.questions.map(item => ({
    questionId: item.id, topicId: item.topicId,
    answer: Number.isInteger(answers[item.id]) ? answers[item.id] : null,
    correct: answers[item.id] === item.correct,
  }));
}

export function reviewTask(item, answer) {
  const body = [item.prompt, item.formula].filter(Boolean).join('\n');
  const selected = item.choices[answer] ?? null;
  return { body, selected, task: `${body}\n\nОтвет ученика в работе: ${selected ?? 'вопрос был пропущен'}.` };
}

export function topicProgress(profile, topicId) {
  const latest = new Map();
  for (const attempt of profile.attempts) {
    for (const result of attempt.results) {
      if (result.topicId === topicId && result.answer !== null) latest.set(result.questionId, result.correct);
    }
  }
  const correct = [...latest.values()].filter(Boolean).length;
  const observed = latest.size;
  const percent = observed ? Math.round(correct / observed * 100) : null;
  const level = observed < 2 ? null : percent >= 80 ? 'advanced' : percent >= 55 ? 'core' : 'intro';
  const exercises = PRACTICE.filter(exercise => exercise.topicId === topicId);
  const solved = exercises.filter(exercise => profile.solved[exercise.id]).length;
  return { correct, observed, percent, level, solved, total: exercises.length };
}
