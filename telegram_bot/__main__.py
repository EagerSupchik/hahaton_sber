"""Run the Telegram bot with long polling and the standard library."""

import json
import logging
import os
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, build_opener, urlopen

from app.config import Settings
from app.gigachat import GigaChatClient, NoRedirect
from app.service import TutorService
from app.store import Store
from telegram_bot.bot import HELP, TutorBot
from telegram_bot.formatting import telegram_markdown
from telegram_bot.model import TelegramModel


LOGGER = logging.getLogger(__name__)


class TelegramError(Exception):
    def __init__(self, status: int | None = None, retry_after: int = 0):
        super().__init__(f"Ошибка Telegram Bot API ({status or 'сеть'})")
        self.status = status
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str):
        self._url = f"https://api.telegram.org/bot{token}/"
        self._file_url = f"https://api.telegram.org/file/bot{token}/"

    def document_bytes(self, file_id: str, limit: int) -> bytes:
        try:
            file = self._call("getFile", {"file_id": file_id}, timeout=15)
            path = file.get("file_path") if isinstance(file, dict) else None
            if not isinstance(path, str) or any(part in {"", ".", ".."} for part in path.split("/")):
                raise ValueError("Не удалось получить документ. Пришли его ещё раз.")
            with build_opener(NoRedirect()).open(self._file_url + quote(path, safe="/"), timeout=15) as response:
                raw = response.read(limit + 1)
        except (TelegramError, OSError, HTTPException):
            raise ValueError("Telegram не отдал документ. Попробуй отправить его ещё раз.") from None
        if len(raw) > limit:
            raise ValueError("Документ должен быть не больше 2 МБ.")
        return raw

    def _call(self, method: str, data: dict, timeout: int):
        request = Request(
            self._url + method, data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            try:
                response = urlopen(request, timeout=timeout)
            except HTTPError as error:
                response = error
            with response:
                status = response.status
                try:
                    payload = json.load(response)
                except ValueError:
                    payload = {}
        except (OSError, HTTPException):
            raise TelegramError() from None

        if not isinstance(payload, dict):
            raise TelegramError(status)
        if status == 200 and payload.get("ok") is True and "result" in payload:
            return payload["result"]
        parameters = payload.get("parameters") or {}
        retry_after = parameters.get("retry_after", 0)
        raise TelegramError(payload.get("error_code", status), retry_after)

    def updates(self, offset: int | None) -> list[dict]:
        # Acknowledge each update before receiving the next one so only one can be replayed.
        data = {"timeout": 25, "limit": 1, "allowed_updates": ["message"]}
        if offset is not None:
            data["offset"] = offset
        result = self._call("getUpdates", data, timeout=35)
        if not isinstance(result, list):
            raise TelegramError()
        return result

    def send(self, chat_id: int, text: str) -> None:
        compact, rich = telegram_markdown(text)
        if rich is not None:
            try:
                self._call("sendRichMessage", {
                    "chat_id": chat_id, "rich_message": {"markdown": rich},
                }, timeout=15)
                return
            except TelegramError as error:
                if error.status not in {400, 404}:
                    raise
        data = {
            "chat_id": chat_id, "text": compact, "parse_mode": "MarkdownV2",
        }
        if text == HELP:
            data["reply_markup"] = {"keyboard": [[{"text": "Новая тема"}, {"text": "Мои темы"}]], "resize_keyboard": True}
        self._call("sendMessage", data, timeout=15)


def poll(bot: TutorBot, telegram: TelegramClient) -> None:
    offset = None
    delay = 1
    while True:
        try:
            updates = telegram.updates(offset)
            if not updates:
                offset = None
            for update in updates:
                reply = bot.response(update)
                if reply is not None:
                    try:
                        telegram.send(*reply)
                    except TelegramError as error:
                        if error.status not in {400, 403}:
                            raise
                        LOGGER.warning("Telegram отклонил отправку сообщения (%s)", error.status)
                offset = update["update_id"] + 1
        except TelegramError as error:
            if error.status in {401, 404, 409}:
                raise
            wait = max(delay, error.retry_after)
            LOGGER.warning("%s. Повтор через %s с.", error, wait)
            time.sleep(wait)
            delay = min(delay * 2, 30)
        else:
            delay = 1


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = Settings.from_env()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise SystemExit("Укажи токен BotFather в TELEGRAM_BOT_TOKEN в файле .env.")

    db_path = os.environ.get("TELEGRAM_BOT_DB") or "data/telegram-tutor.sqlite3"
    telegram = TelegramClient(token)
    bot = TutorBot(TutorService(Store(db_path), TelegramModel(GigaChatClient(settings))), telegram.document_bytes)
    try:
        LOGGER.info("Бот запущен. Для остановки нажми Ctrl+C.")
        poll(bot, telegram)
    except KeyboardInterrupt:
        return
    except TelegramError as error:
        if error.status == 409:
            raise SystemExit("Telegram отклонил опрос. Проверь, запущен ли другой экземпляр бота или настроен webhook.") from None
        raise SystemExit("Telegram отклонил запрос. Проверь TELEGRAM_BOT_TOKEN.") from None


if __name__ == "__main__":
    main()
