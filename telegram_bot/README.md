# Шаг в Telegram

Бот использует вопросы, учебные сценарии и GigaChat из основного проекта. Он работает в личных чатах и хранит занятия в локальной SQLite. Для запуска достаточно Python 3.12+ и доступа к Telegram и GigaChat.

## Запуск из корня проекта

1. Создай бота командой `/newbot` в [@BotFather](https://t.me/BotFather).
2. Если файла `.env` ещё нет, скопируй `.env.example` в `.env`. Укажи `GIGACHAT_CREDENTIALS` и добавь строку `TELEGRAM_BOT_TOKEN=твой_токен`. Версия модели берётся из общей настройки `GIGACHAT_MODEL`. Храни ключи в локальном `.env`, который исключён из Git.
3. Запусти бота и отправь ему `/start` в Telegram.

```powershell
python -m telegram_bot
```

Для одного токена достаточно одного запущенного экземпляра. Бот получает сообщения через `getUpdates`. Если на токене уже настроен webhook, используй токен нового бота либо отключи webhook у существующего. [Документация Telegram Bot API](https://core.telegram.org/bots/api#getupdates).

По умолчанию данные сохраняются в `data/telegram-tutor.sqlite3`. Для разных токенов используй разные пути через `TELEGRAM_BOT_DB`.

Если Python не доверяет сертификату сервера авторизации GigaChat, скачай корневой сертификат Минцифры в формате PEM и объедини его с системными сертификатами. [Официальная инструкция GigaChat](https://developers.sber.ru/docs/ru/gigachat/certificates).

```powershell
$env:GIGACHAT_ROOT_CERT = 'C:\путь\к\russian_trusted_root_ca_pem.crt'
@'
import ssl
from pathlib import Path
from os import environ

context = ssl.create_default_context()
context.load_verify_locations(cafile=environ['GIGACHAT_ROOT_CERT'])
bundle = Path('data/gigachat-ca-bundle.pem')
bundle.parent.mkdir(exist_ok=True)
bundle.write_text(''.join(ssl.DER_cert_to_PEM_cert(cert) for cert in context.get_ca_certs(binary_form=True)), encoding='ascii')
'@ | python -
```

После этого укажи в локальном `.env` `GIGACHAT_CA_BUNDLE=data/gigachat-ca-bundle.pem`.

## Команды

| Команда | Что делает |
| --- | --- |
| `/start`, `/help` | Показывает команды |
| `/tasks` | Показывает готовые задачи |
| `/task 1` | Начинает задачу под выбранным номером |
| `/generate` | Создаёт задачу на одну из доступных тем |
| `/generate производные` | Создаёт задачу по выбранной теме |
| `/new` | Просит прислать условие своей задачи |
| `/new <условие>` | Начинает занятие с указанным условием |
| `/hint` | Просит тьютора упростить вопрос |
| `/current` | Показывает последний вопрос текущего занятия |

Если занятия ещё нет, можно сразу прислать условие задачи. В ходе занятия опиши свой шаг или попроси о помощи обычными словами. Например, «не знаю», «намекни» или «как ещё можно начать?». Бот может предложить более простой шаг или другой способ рассуждения. Для готовых задач следом за содержательным ответом на такой вопрос бот продолжает выбранный способ. Следующий содержательный шаг или запрос подсказки может отправить условие и часть учебного диалога в GigaChat.

Для генерации доступны пределы, производные и интегралы. Бот подбирает новые коэффициенты и сразу открывает занятие. Сама генерация выполняется локально.

## Проверки

```powershell
python -m unittest telegram_bot.test_bot -v
python -m unittest discover -s tests -v
```
