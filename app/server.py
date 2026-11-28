"""Local HTTP API and built Web UI, using only the Python standard library."""

import hashlib
import json
import logging
import mimetypes
import threading
from functools import partial
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from uuid import UUID

from app.assessment_mode import AssessmentService
from app.config import Settings
from app.generated_content import generate_course_exercises
from app.gigachat import GigaChatClient, ProviderError
from app.scenarios import SCENARIOS
from app.service import TutorService
from app.store import Conflict, NotFound, Store
from app.workspace import LoginLimit, SESSION_SECONDS, Unauthorized, WorkspaceStore
from app.workspace_service import WorkspaceService, _require_fields

LOGGER = logging.getLogger(__name__)
WEB_ROOT = Path(__file__).resolve().parents[1] / "web" / "dist" / "client"


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, service: TutorService, slots: threading.BoundedSemaphore, assessments=None,
                 workspace=None, secure_cookie=False, **kwargs):
        self.service = service
        self.assessments = assessments
        self.slots = slots
        self.workspace = workspace
        self.secure_cookie = secure_cookie
        super().__init__(*args, **kwargs)

    def log_message(self, format, *args):
        # Do not log session IDs, messages, keys, or provider response bodies.
        LOGGER.info("HTTP request completed")

    def _send(self, status: int, body: bytes, content_type: str = "application/json; charset=utf-8", cookie=None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict | list, *, cookie=None) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), cookie=cookie)

    def _trusted_request(self) -> bool:
        host = self.headers.get("Host", "")
        try:
            hostname = urlparse("//" + host).hostname
        except ValueError:
            return False
        if hostname not in {"127.0.0.1", "localhost", "terminal.local"}:
            return False
        origin = self.headers.get("Origin")
        # Vite proxies /api with the original Host and Origin headers.
        return not origin or origin == "http://" + host or (self.secure_cookie and origin == "https://" + host)

    def _token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            return cookie["shag_session"].value if "shag_session" in cookie else ""
        except CookieError:
            return ""

    def _cookie(self, token):
        age = SESSION_SECONDS if token else 0
        secure = "; Secure" if self.secure_cookie else ""
        return f"shag_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}"

    def _account_request(self, path, data):
        repository = self.workspace.repository
        if path in {"register", "login"}:
            fields = ("email", "password", "name") if path == "register" else ("email", "password")
            _require_fields(data, fields)
            repository.throttle(f"{path}:{self.client_address[0]}", 30)
            email = repository.email(data["email"])
            if path == "login":
                repository.throttle(f"login:{self.client_address[0]}:{email}", 8)
            account, token = getattr(repository, path)(**data)
            if self._token():
                repository.logout(self._token())
            self._json(201 if path == "register" else 200, account, cookie=self._cookie(token))
        elif path == "logout":
            repository.logout(self._token())
            self._json(200, {"ok": True}, cookie=self._cookie(""))
        elif path == "demo":
            _require_fields(data, ())
            repository.throttle(f"demo:{self.client_address[0]}", 20)
            account, token = repository.demo()
            if self._token():
                repository.logout(self._token())
            self._json(201, account, cookie=self._cookie(token))
        elif path == "settings":
            _require_fields(data, ("name", "theme"))
            self._json(200, repository.settings(repository.account(self._token())["id"], **data))
        else:
            raise NotFound("Маршрут не найден")

    def _legacy_session_id(self, path, suffix=""):
        session_id = self._session_id(path, suffix)
        if self.workspace and self.workspace.repository.owns_session(session_id):
            raise NotFound("Занятие не найдено")
        return session_id

    @staticmethod
    def _session_id(path: str, suffix: str = "") -> str:
        value = path.removeprefix("/api/sessions/")
        if suffix:
            if not value.endswith(suffix):
                raise NotFound("Маршрут не найден")
            value = value[:-len(suffix)]
        try:
            return str(UUID(value))
        except ValueError:
            raise NotFound("Занятие не найдено") from None

    def _study_key(self) -> str:
        try:
            key = UUID(self.headers.get("X-Study-Key", ""))
            if key.version != 4:
                raise ValueError
        except ValueError:
            raise PermissionError("Не удалось определить локальный профиль") from None
        return hashlib.sha256(key.bytes).hexdigest()

    @staticmethod
    def _assessment_id(path: str, suffix: str = "") -> str:
        try:
            return str(UUID(path.removeprefix("/api/ai/assessments/").removesuffix(suffix)))
        except ValueError:
            raise NotFound("Проверочная не найдена") from None

    def do_GET(self):
        if not self._trusted_request():
            self._json(403, {"error": "Недопустимый источник запроса"})
            return
        path = urlparse(self.path).path
        try:
            if path == "/api/health":
                # Process liveness only; deliberately no GigaChat connection check.
                self._json(200, {"status": "ok"})
            elif path == "/api/scenarios":
                self._json(200, SCENARIOS)
            elif self.workspace and path == "/api/account/me":
                self._json(200, self.workspace.repository.account(self._token()))
            elif self.workspace and path.startswith("/api/workspace/"):
                account = self.workspace.repository.account(self._token())
                self._json(200, self.workspace.get(account["id"], path.removeprefix("/api/workspace/")))
            elif path.startswith("/api/sessions/"):
                self._json(200, self.service.store.get(self._legacy_session_id(path)).public())
            elif self.assessments and path.startswith("/api/ai/assessments/"):
                self._json(200, self.assessments.get(self._study_key(), self._assessment_id(path)))
            elif path.startswith("/api/"):
                raise NotFound("Маршрут не найден")
            else:
                self._static(path)
        except NotFound as error:
            self._json(404, {"error": str(error)})
        except PermissionError as error:
            self._json(403, {"error": str(error)})
        except Unauthorized as error:
            self._json(401, {"error": str(error)})

    def _static(self, path: str) -> None:
        relative = unquote(path).lstrip("/") or "index.html"
        target = (WEB_ROOT / relative).resolve()
        if not target.is_relative_to(WEB_ROOT.resolve()) or not target.is_file():
            if path == "/" and not (WEB_ROOT / "index.html").exists():
                self._send(503, "Сначала соберите Web UI: cd web && npm install && npm run build".encode("utf-8"), "text/plain; charset=utf-8")
                return
            raise NotFound("Файл не найден")
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in {".js", ".mjs"}:
            content_type = "text/javascript"
        if content_type.startswith("text/"):
            content_type += "; charset=utf-8"
        self._send(200, target.read_bytes(), content_type)

    def do_POST(self):
        if not self._trusted_request():
            self._json(403, {"error": "Недопустимый источник запроса"})
            return
        if not self.slots.acquire(blocking=False):
            self._json(429, {"error": "Сервер занят; повторите чуть позже"})
            return
        try:
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                self._json(415, {"error": "Ожидается application/json"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                self._json(413, {"error": "Пустой или слишком большой запрос"})
                return
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Ожидается JSON-объект")
            path = urlparse(self.path).path
            if self.workspace and path.startswith("/api/account/"):
                self._account_request(path.removeprefix("/api/account/"), data)
            elif self.workspace and path.startswith("/api/workspace/"):
                account = self.workspace.repository.account(self._token())
                status, response = self.workspace.post(account["id"], path.removeprefix("/api/workspace/"), data)
                self._json(status, response)
            elif path == "/api/sessions":
                if set(data) - {"scenario_id", "task", "difficulty"}:
                    raise ValueError("Неизвестные поля запроса")
                for key, value in data.items():
                    if key != "difficulty" and not isinstance(value, str):
                        raise ValueError("Ожидается строка")
                self._json(201, self.service.create(**data))
            elif path == "/api/ai/tasks":
                if set(data) not in ({"topic", "difficulty"}, {"topic", "difficulty", "previous_formula"}):
                    raise ValueError("Выберите тему и сложность")
                previous = data.get("previous_formula", "")
                if not isinstance(previous, str) or len(previous) > 180:
                    raise ValueError("Некорректное предыдущее выражение")
                items = generate_course_exercises(self.service.client, data["topic"], data["difficulty"], 1,
                                                  (previous,) if previous else ())
                self._json(201, items[0].public())
            elif self.assessments and path == "/api/ai/assessments":
                if set(data) != {"topic", "difficulty", "request_id"}:
                    raise ValueError("Выберите параметры проверочной")
                self._json(201, self.assessments.start_generated(self._study_key(), **data))
            elif self.assessments and path.startswith("/api/ai/assessments/") and path.endswith("/submissions"):
                if set(data) != {"exercise_id", "text", "request_id", "expected_version"}:
                    raise ValueError("Некорректное решение")
                self._json(200, self.assessments.submit(self._study_key(), self._assessment_id(path, "/submissions"), **data))
            elif path.startswith("/api/sessions/") and path.endswith("/messages"):
                if set(data) - {"text", "request_id", "expected_version", "hint"}:
                    raise ValueError("Неизвестные поля запроса")
                if not {"text", "request_id", "expected_version"} <= set(data):
                    raise ValueError("Не хватает обязательных полей")
                self._json(200, self.service.reply(self._legacy_session_id(path, "/messages"), **data))
            else:
                raise NotFound("Маршрут не найден")
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"error": "Проверьте формат и поля запроса"})
        except NotFound as error:
            self._json(404, {"error": str(error)})
        except PermissionError as error:
            self._json(403, {"error": str(error)})
        except Unauthorized as error:
            self._json(401, {"error": str(error)})
        except LoginLimit as error:
            self._json(429, {"error": str(error)})
        except Conflict as error:
            self._json(409, {"error": str(error)})
        except ProviderError as error:
            self._json(503, {"error": str(error)})
        except Exception:
            LOGGER.error("Unhandled request failure (details omitted)")
            self._json(500, {"error": "Не удалось сохранить сообщение; попробуйте повторить"})
        finally:
            self.slots.release()


def make_server(settings: Settings, service: TutorService | None = None) -> ThreadingHTTPServer:
    if service is None:
        service = TutorService(Store(settings.db_path), GigaChatClient(settings))
    assessments = AssessmentService(service.store.path, service.client)
    workspace = WorkspaceService(WorkspaceStore(service.store), service, assessments)
    handler = partial(Handler, service=service, assessments=assessments, workspace=workspace,
                      secure_cookie=settings.secure_cookie, slots=threading.BoundedSemaphore(8))
    server = ThreadingHTTPServer((settings.host, settings.port), handler)
    server.daemon_threads = True
    return server


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings.from_env()
    with make_server(settings) as server:
        print(f"Шаг: http://{settings.host}:{settings.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

