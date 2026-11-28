"""Read text from the document explicitly attached to a topic."""

from io import BytesIO
from pathlib import PurePath

from telegram_bot.topic_store import MATERIAL_LIMIT


MAX_DOCUMENT = 2 * 1024 * 1024


def get_material(document, download) -> str:
    extension = PurePath(document.get("file_name", "")).suffix.lower()
    if extension not in {".txt", ".md", ".pdf"}:
        raise ValueError("К теме можно добавить текст, TXT, Markdown или PDF с текстовым слоем.")
    if document.get("file_size", 0) > MAX_DOCUMENT:
        raise ValueError("Документ должен быть не больше 2 МБ. Можно прислать нужный отрывок текстом.")
    if download is None:
        raise ValueError("Загрузка файла недоступна. Пришли материал текстом через /materials.")
    data = download(document["file_id"], MAX_DOCUMENT)
    if extension == ".pdf":
        return _pdf_text(data)
    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        raise ValueError("Сохрани документ в UTF-8 или пришли отрывок текстом.") from None
    if not text or "\x00" in text:
        raise ValueError("В документе не удалось прочитать текст. Пришли нужный отрывок отдельно.")
    return text


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("Для PDF нужно установить зависимость из telegram_bot/requirements.txt. Можно прислать TXT или Markdown.") from None
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 30:
            raise ValueError("Пришли PDF без пароля, до 30 страниц, или вставь нужный отрывок.")
        parts = []
        length = 0
        for page in reader.pages:
            text = (page.extract_text() or "").strip()
            length += len(text) + 2
            if length > MATERIAL_LIMIT + 2:
                raise ValueError(f"В PDF больше {MATERIAL_LIMIT} символов. Пришли только нужные страницы.")
            if text:
                parts.append(text)
    except ValueError:
        raise
    except Exception:
        raise ValueError("Не удалось прочитать PDF. Пришли нужный отрывок текстом.") from None
    if not parts:
        raise ValueError("В PDF нет текстового слоя. Пришли текст из конспекта или PDF с распознанным текстом.")
    return "\n\n".join(parts)
