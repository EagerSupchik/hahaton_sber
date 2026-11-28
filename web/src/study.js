export const MAX_TEXT = 4000;

export const TOPICS = [
  {
    id: 'limits', title: 'Пределы', symbol: 'lim', description: 'Подстановка и неопределённости',
    aliases: /предел|неопредел[её]нност/iu,
    exercises: [
      { id: 'limit-radical', scenarioId: 'limit-radical', title: 'Предел с корнем', instruction: 'Вычисли предел без правила Лопиталя. Обоснуй преобразования и результат.', task: 'Вычисли предел (√(1 + x) − 1) / x при x → 0 без использования правила Лопиталя. Обоснуй преобразования и результат.' },
      { id: 'limit-polynomial', scenarioId: 'limit-polynomial', title: 'Предел дроби', instruction: 'Вычисли предел без правила Лопиталя. Обоснуй преобразования и результат.', task: 'Вычисли предел (x² − 9) / (x − 3) при x → 3 без использования правила Лопиталя. Обоснуй преобразования и результат.' },
    ],
  },
  {
    id: 'derivatives', title: 'Производные', symbol: 'f′', description: 'Правила и смысл производной',
    aliases: /производн|дифференцирован|касательн/iu,
    exercises: [
      { id: 'derivative-chain', title: 'Сложная функция', instruction: 'Найди производную функции. Объясни, какие функции здесь являются внешней и внутренней, и обоснуй каждый шаг.', task: 'Найди производную функции f(x) = (x² + 1)³. Объясни, какие функции здесь являются внешней и внутренней, и обоснуй каждый шаг.' },
      { id: 'derivative-tangent', title: 'Касательная к графику', instruction: 'Найди уравнение касательной к графику в указанной точке. Обоснуй связь производной и наклона касательной.', task: 'Найди уравнение касательной к графику f(x) = x³ в точке с абсциссой x = 2. Обоснуй, как связаны производная и наклон касательной.' },
    ],
  },
  {
    id: 'integrals', title: 'Интегралы', symbol: '∫', description: 'Первообразные и замена переменной',
    aliases: /интеграл|интегрирован|первообразн/iu,
    exercises: [
      { id: 'integral-substitution', title: 'Замена переменной', instruction: 'Вычисли неопределённый интеграл. Обоснуй выбор замены и проверь первообразную.', task: 'Вычисли неопределённый интеграл ∫ 2x cos(x²) dx. Обоснуй выбор замены и проверь первообразную.' },
      { id: 'integral-area', title: 'Площадь под графиком', instruction: 'Найди площадь между графиком, осью Ox и указанными прямыми. Объясни выбор интеграла.', task: 'Найди площадь области между графиком y = x², осью Ox и прямыми x = 0 и x = 2. Объясни, как геометрический смысл определяет выбор интеграла.' },
    ],
  },
  {
    id: 'series', title: 'Ряды', symbol: '∑', description: 'Сходимость и признаки',
    aliases: /(?:^|[^а-яё])ряд(?:[а-яё]*)(?=$|[^а-яё])|сходимост/iu,
    exercises: [
      { id: 'series-comparison', title: 'Сравнение рядов', instruction: 'Исследуй сходимость ряда. Обоснуй выбор сравнения и применение признака.', task: 'Исследуй сходимость ряда Σ 1 / (n² + 1), где n начинается с 1. Обоснуй выбор сравнения и применение признака.' },
      { id: 'series-ratio', title: 'Признак Даламбера', instruction: 'Исследуй сходимость ряда. Обоснуй применимость выбранного признака и вывод.', task: 'Исследуй сходимость ряда Σ 3ⁿ / n!, где n начинается с 1. Обоснуй применимость выбранного признака и вывод.' },
    ],
  },
  {
    id: 'linear', title: 'Линейная алгебра', symbol: 'Aᵀ', description: 'Матрицы и системы уравнений',
    aliases: /линейн[а-яё]*\s+алгебр|матриц|определител|детерминант|вектор|гаусс|систем[а-яё]*\s+(?:линейн[а-яё]*\s+)?уравнен/iu,
    exercises: [
      { id: 'linear-system', title: 'Решение системы', instruction: 'Реши систему методом исключения. Обоснуй преобразования и проверь найденную пару.', task: 'Реши систему x + 2y = 5, 3x − y = 1 методом исключения. Обоснуй преобразования и проверь найденную пару.' },
      { id: 'linear-determinant', title: 'Определитель матрицы', instruction: 'Найди определитель матрицы. Объясни, что результат говорит о линейной независимости строк.', task: 'Найди определитель матрицы со строками (2, 1) и (4, 2). Объясни, что результат говорит о линейной независимости строк.' },
    ],
  },
  {
    id: 'equations', title: 'Дифференциальные уравнения', symbol: 'dy', description: 'Общие решения и начальные условия',
    aliases: /дифференциальн|диффур|раздел[ея]ем[а-яё]*\s+переменн/iu,
    exercises: [
      { id: 'equation-separable', title: 'Разделение переменных', instruction: 'Найди решение дифференциального уравнения. Обоснуй ход решения и проверь начальное условие.', task: 'Найди решение уравнения y′ = xy с начальным условием y(0) = 2. Обоснуй ход решения и проверь начальное условие.' },
      { id: 'equation-initial', title: 'Задача Коши', instruction: 'Реши задачу Коши. Обоснуй переходы и проверь найденную функцию.', task: 'Реши уравнение y′ + y = 0 с начальным условием y(0) = 3. Обоснуй переходы и проверь найденную функцию.' },
    ],
  },
];

export const DEMOS = [
  {
    id: 'demo-limit', topicId: 'limits', exerciseId: 'limit-radical', title: 'Предел с корнем', label: 'Как начать рассуждение',
    messages: [
      ['assistant', 'Что ты замечаешь, когда подставляешь предельное значение в числитель и знаменатель?'],
      ['user', 'Оба обращаются в ноль. Похоже, так значение предела не найти.'],
      ['assistant', 'Что в числителе мешает тебе увидеть общий множитель?'],
      ['user', 'В числителе разность с корнем. Я не вижу, как её упростить.'],
      ['assistant', 'Какое знакомое свойство разности могло бы помочь избавиться от корня в числителе?'],
    ],
  },
  {
    id: 'demo-integral', topicId: 'integrals', exerciseId: 'integral-substitution', title: 'Интеграл с заменой', label: 'Как завершить разбор', completed: true,
    messages: [
      ['assistant', 'Как связаны выражение внутри косинуса и множитель перед ним?'],
      ['user', 'Перед косинусом стоит производная x². Я возьму t = x², тогда dt = 2x dx.'],
      ['assistant', 'Как ты проверишь первообразную после возвращения к исходной переменной?'],
      ['user', 'Получается sin(x²) + C. По правилу цепочки её производная равна cos(x²) · 2x, это исходное выражение.'],
    ],
  },
];

const LEGACY_MATERIAL_SEPARATOR = '\n\nСправочный материал к задаче:\n';

export function getTopic(id) {
  return TOPICS.find(topic => topic.id === id);
}

export function getExercise(id) {
  return TOPICS.flatMap(topic => topic.exercises).find(exercise => exercise.id === id);
}

export function nextExercise(topicId, practicedIds) {
  return getTopic(topicId)?.exercises.find(exercise => !practicedIds.includes(exercise.id));
}

export function parseOpening(value, selectedTopicId, ownTask) {
  const text = value.trim();
  const matches = TOPICS.filter(topic => topic.aliases.test(text));
  const taskRequest = /^(вычисли|найди|докажи|реши|исследуй|определи|проверь|построй|разложи|обоснуй|упрости)(?=$|[\s:])/iu;
  const practiceRequest = /(?:задач[а-яё]*|пример[а-яё]*)\s+по\s/iu;
  const mathNotation = /[=∫∑Σ√→²³ⁿ]|\d\s*[xy]|[xy]\s*[/^]/u;
  if (ownTask || (text.length >= 10 && (mathNotation.test(text) || (taskRequest.test(text) && !practiceRequest.test(text))))) {
    if (text.length < 10) return { error: 'Напиши полное условие задачи. Нужно хотя бы 10 символов.' };
    return { task: text, topic: matches.length === 1 ? matches[0] : getTopic(selectedTopicId) };
  }

  const topic = getTopic(selectedTopicId) ?? (matches.length === 1 ? matches[0] : undefined);
  if (topic) return { topic, exercise: topic.exercises[0], opening: text };

  if (matches.length > 1) return { error: 'Ты упомянул несколько тем. Выбери одну, с которой хочешь начать.' };
  if (!text || /хочу|подготов|разобра|потренир|тема|изучи|помоги|что такое/iu.test(text)) {
    return { error: 'Выбери тему из списка или напиши полное условие своей задачи.' };
  }
  if (text.length < 10) return { error: 'Укажи тему или напиши полное условие задачи.' };
  return { task: text };
}

export function makeSessionBody({ exercise, task = exercise?.task }) {
  return exercise?.scenarioId ? { scenario_id: exercise.scenarioId } : { task };
}

export function splitTask(task, hasLegacyMaterial = false) {
  const content = hasLegacyMaterial ? task.split(LEGACY_MATERIAL_SEPARATOR)[0] : task;
  const lines = content.trim().split(/\r?\n/u);
  const lastLine = lines.at(-1).trim();
  if (!/[а-яё]/iu.test(lastLine) && /[=∫∑Σ√→²³ⁿ^]/u.test(lastLine)) {
    return { statement: lines.slice(0, -1).join('\n').trim(), formula: lastLine };
  }
  return { statement: content.trim(), formula: '' };
}
