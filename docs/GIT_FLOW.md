# Git Flow команды

main — только стабильные релизы. develop — интеграция. Работа участников — только feature/* от develop. Основной репозиторий: https://github.com/EagerSupchik/hahaton_sber.

В этой среде создание develop и feature/math-socratic-tutor завершилось Permission denied при записи .git/refs/heads/develop.lock. Изменений Git-метаданных и коммитов нет; исходники находятся в рабочем каталоге на main. Это ограничение среды, а не реализованный переход в ветку. Команды ниже выполняет Илья в обычном терминале с доступом к .git.

## Один раз: общий каркас

Перед командами проверить git status и сохранить только изменения этого проекта. Не включать .env, базу SQLite, node_modules и временные файлы.

~~~powershell
git status --short
git switch -c develop
git switch -c feature/project-bootstrap
git add .gitignore .env.example README.md app docs scripts tests web design-qa.md
git diff --cached --stat
git commit -m "feat: bootstrap Socratic math tutor and team contracts"
git switch develop
git merge --no-ff feature/project-bootstrap -m "Merge project bootstrap into develop"
git push -u origin develop
~~~

Push здесь — явный шаг публикации общей базы для команды. Эти команды ещё не выполнялись. Если develop уже существует, переключиться на него вместо повторного создания; не сбрасывать и не перезаписывать его.

## Каждый участник: своя ветка

На своём компьютере, после публикации общей базы:

~~~powershell
git fetch origin
git switch develop
git pull --ff-only origin develop
git switch -c feature/ilya-api-state
~~~

Паша подставляет feature/pasha-gigachat-tutor, Лёша — feature/lesha-web-ui, Егор — feature/egor-tests-demo. Если ветка уже создана, использовать git switch с её именем без -c.

После законченной задачи: добавить конкретные свои файлы, сделать коммит и push своей feature-ветки. Открыть PR с base=develop, указать задачу I-1/P-1/L-1/E-1 и проверки. Не направлять PR сразу в main.

Обновление своей ветки без переписывания истории:

~~~powershell
git fetch origin
git merge origin/develop
~~~

Не использовать force push, reset --hard, общий cherry-pick без согласования и ручное копирование файлов поверх чужой ветки.

## Релиз

Илья создаёт release/0.1.0 от проверенного develop. В release разрешены только исправления и документация. После полного прогона PR идёт в main, затем изменения релиза возвращаются в develop. Тег v0.1.0 ставится на принятый релизный коммит. Команда не считает релиз готовым до браузерной проверки Web UI и репетиции обязательного сценария.

