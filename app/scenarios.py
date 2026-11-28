"""Task statements only: no reference answers or canned solution trees."""

SCENARIOS = [
    {
        "id": "limit-radical",
        "title": "Предел без Лопиталя",
        "topic": "Пределы",
        "task": "Вычисли предел (sqrt(1+x) - 1) / x при x → 0 без использования правила Лопиталя. Обоснуй преобразования и результат.",
        "task_display": r"Вычисли предел функции при \(x\to 0\) без использования правила Лопиталя. Обоснуй ответ." "\n"
                        r"\frac{\sqrt{1+x}-1}{x}",
        "mathml": "<math xmlns=\"http://www.w3.org/1998/Math/MathML\" display=\"block\"><munder><mo>lim</mo><mrow><mi>x</mi><mo>→</mo><mn>0</mn></mrow></munder><mfrac><mrow><msqrt><mrow><mn>1</mn><mo>+</mo><mi>x</mi></mrow></msqrt><mo>−</mo><mn>1</mn></mrow><mi>x</mi></mfrac></math>",
    },
    {
        "id": "limit-polynomial",
        "title": "Предел рациональной функции",
        "topic": "Пределы",
        "task": "Вычисли предел (x² - 9) / (x - 3) при x → 3 без использования правила Лопиталя. Обоснуй преобразования и результат.",
        "mathml": "<math xmlns=\"http://www.w3.org/1998/Math/MathML\" display=\"block\"><munder><mo>lim</mo><mrow><mi>x</mi><mo>→</mo><mn>3</mn></mrow></munder><mfrac><mrow><msup><mi>x</mi><mn>2</mn></msup><mo>−</mo><mn>9</mn></mrow><mrow><mi>x</mi><mo>−</mo><mn>3</mn></mrow></mfrac></math>",
    },
    {
        "id": "pythagoras-proof",
        "title": "Доказательство теоремы Пифагора",
        "topic": "Геометрия",
        "task": "Докажи теорему Пифагора для указанного прямоугольного треугольника. Обоснуй ход доказательства.\n"
                r"\triangle ABC,\quad \angle C=90^\circ",
    },
]

DEMO_SCENARIOS = {"pythagoras-proof": "custom", "limit-radical": "limits"}

