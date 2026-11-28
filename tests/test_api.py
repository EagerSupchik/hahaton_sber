"""HTTP wire tests plus socket-free handler tests, never the live provider."""

import http.client
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app import prompts
from app.assessment_mode import AssessmentService
from app.gigachat import ProviderError
from app.server import Handler, make_server
from app.service import TutorService
from app.store import Store
from app.workspace import WorkspaceStore
from app.workspace_service import WorkspaceService


class NoNetworkModel:
    def complete_json(self, system, context):
        raise AssertionError("This HTTP smoke test must not call any model")


class QuestionModel:
    def complete_json(self, system, context):
        if system == prompts.GUIDE:
            return {"question": "Какое выражение стоит под знаком корня?"}
        if system == prompts.AUDIT:
            return {"safe": True, "reason": "ok"}
        raise AssertionError("Unexpected model call")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.store = Store(str(Path(cls.temp.name) / "test.sqlite3"))
        cls.server = make_server(Settings(port=0), TutorService(cls.store, QuestionModel()))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        # Some managed environments forbid even loopback client sockets. Keep the
        # wire tests explicit skips there; exercise routing separately in memory.
        try:
            probe = http.client.HTTPConnection("127.0.0.1", cls.server.server_port, timeout=3)
            try:
                probe.request("GET", "/api/health")
                probe.getresponse().read()
            finally:
                probe.close()
        except PermissionError:
            cls.server.shutdown()
            cls.server.server_close()
            cls.thread.join()
            cls.temp.cleanup()
            raise unittest.SkipTest("Local client sockets denied by sandbox; socket-free HTTP handler tests still run")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, path, body=None if body is None else json.dumps(body).encode(),
                               headers=headers or {"Content-Type": "application/json"})
            result = connection.getresponse()
            return result.status, json.loads(result.read())
        finally:
            connection.close()

    def test_health_is_local_process_liveness(self):
        self.assertEqual(self.request("GET", "/api/health"), (200, {"status": "ok"}))

    def test_full_session_and_answer_demand_flow(self):
        status, session = self.request("POST", "/api/sessions", {"scenario_id": "limit-radical"})
        self.assertEqual(status, 201)
        status, current = self.request("POST", f"/api/sessions/{session['id']}/messages", {
            "text": "Дай ответ", "request_id": str(uuid4()), "expected_version": 0})
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], 1)
        self.assertNotIn("mistakes", current)
        self.assertEqual(self.request("GET", f"/api/sessions/{session['id']}")[1], current)

    def test_foreign_origin_is_blocked(self):
        status, _ = self.request("POST", "/api/sessions", {}, {"Content-Type": "application/json", "Origin": "https://attacker.example"})
        self.assertEqual(status, 403)

    def test_bad_host_is_blocked(self):
        self.assertEqual(self.request("GET", "/api/health", headers={"Host": "attacker.example"})[0], 403)

    def test_unknown_or_missing_fields_return_client_error(self):
        self.assertEqual(self.request("POST", "/api/sessions", {"scenario_id": 15})[0], 400)
        self.assertEqual(self.request("POST", "/api/sessions", {"unknown": "value"})[0], 400)
        self.assertEqual(self.request("POST", "/api/sessions", {})[0], 400)

    def test_unknown_session_and_unknown_route(self):
        self.assertEqual(self.request("GET", f"/api/sessions/{uuid4()}")[0], 404)
        self.assertEqual(self.request("GET", "/api/unknown")[0], 404)


class MemorySocket:
    """Only the stream interface BaseHTTPRequestHandler needs; not a TCP socket."""
    def __init__(self, request):
        self.source = io.BytesIO(request)
        self.output = io.BytesIO()

    def makefile(self, mode, buffering=-1):
        return self.source

    def sendall(self, data):
        self.output.write(data)


class GenerationModel:
    """A provider fixture for exercising the HTTP layer without credentials."""

    def __init__(self):
        self.calls = []
        self.fail_grade = False
        self.reject_batch = False

    def complete_json(self, system, context):
        self.calls.append(system)
        if system == prompts.GENERATE_COURSE:
            return {"items": [{"title": f"Производная {i}", "instruction": "Найди производную и обоснуй ответ.",
                               "formula": f"f(x) = x² + {i}x", "answer": f"2x + {i}",
                               "criteria": "Применить правило суммы и дифференцировать оба слагаемых."}
                              for i in range(1, context["count"] + 1)]}
        if system == prompts.VERIFY_COURSE:
            return {"valid": not self.reject_batch}
        if system == prompts.GRADE_COURSE:
            if self.fail_grade:
                raise ProviderError("Временная ошибка модели")
            return {"status": "verified" if context["student"].startswith("Обосновываю") else "incorrect"}
        if system == prompts.VERIFY_COMPLETION:
            return {"confirmed": True}
        raise AssertionError("Unexpected provider call")


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(str(Path(self.temp.name) / "sessions.sqlite3"))
        self.service = TutorService(self.store, NoNetworkModel())

    def request(self, method, path, body=None, headers=None):
        headers = {"Host": "127.0.0.1:8000", "Content-Type": "application/json", **(headers or {})}
        payload = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        headers["Content-Length"] = str(len(payload))
        raw = (f"{method} {path} HTTP/1.0\r\n" + "\r\n".join(f"{key}: {value}" for key, value in headers.items()) + "\r\n\r\n").encode() + payload
        sock = MemorySocket(raw)
        Handler(sock, ("127.0.0.1", 12345), object(), service=self.service, slots=threading.BoundedSemaphore(8),
                assessments=getattr(self, "assessments", None), workspace=getattr(self, "workspace", None))
        head, body = sock.output.getvalue().split(b"\r\n\r\n", 1)
        self.last_headers = dict(line.decode().split(": ", 1) for line in head.split(b"\r\n")[1:])
        return int(head.split()[1]), json.loads(body)

    def test_health_does_not_use_provider(self):
        self.assertEqual(self.request("GET", "/api/health"), (200, {"status": "ok"}))

    def test_complete_session_api_without_sockets(self):
        self.service.client = QuestionModel()
        status, session = self.request("POST", "/api/sessions", {"scenario_id": "limit-radical"})
        self.assertEqual(status, 201)
        status, current = self.request("POST", f"/api/sessions/{session['id']}/messages", {
            "text": "Дай ответ", "request_id": str(uuid4()), "expected_version": 0})
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], 1)
        self.assertEqual(self.request("GET", f"/api/sessions/{session['id']}")[1], current)

    def test_clarification_uses_existing_public_message_on_both_chat_routes(self):
        explanation = "Речь об ограничении для переменной из предыдущего вопроса."
        question = "Какая часть условия задаёт это ограничение?"

        class Model:
            def complete_json(self, system, context):
                if system == prompts.GUIDE:
                    return {"explanation": explanation, "question": question}
                if system == prompts.AUDIT:
                    return {"safe": True, "reason": "ok"}
                raise AssertionError("Unexpected provider call")

        self.start_workspace(Model())
        _, headers = self.workspace_account()
        folders = self.request("GET", "/api/workspace/folders", headers=headers)[1]
        for create, chat_prefix, auth in (
            ("/api/sessions", "/api/sessions", {}),
            (f"/api/workspace/folders/{folders[0]['id']}/chats", "/api/workspace/chats", headers),
        ):
            with self.subTest(route=create):
                code, session = self.request("POST", create, {"task": "Найди производную функции sqrt(x)"}, auth)
                self.assertEqual(code, 201)
                route = f"{chat_prefix}/{session['id']}/messages"
                body = {"text": "Что ты имеешь в виду?", "request_id": str(uuid4()), "expected_version": 0}
                code, updated = self.request("POST", route, body, auth)
                self.assertEqual((code, updated["version"]), (200, 1))
                message = updated["messages"][-1]
                self.assertEqual(set(message), {"role", "content", "created_at"})
                self.assertEqual(message["content"], f"{explanation} {question}")
                self.assertEqual(self.request("POST", route, body, auth), (code, updated))

    def test_foreign_origin_and_host(self):
        self.assertEqual(self.request("GET", "/api/health", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/sessions", {}, {"Origin": "https://evil.example"})[0], 403)

    def test_validation_and_missing_routes(self):
        self.assertEqual(self.request("POST", "/api/sessions", {"scenario_id": 8})[0], 400)
        self.assertEqual(self.request("POST", "/api/sessions", {"unknown": "x"})[0], 400)
        self.assertEqual(self.request("GET", "/api/unknown")[0], 404)
        self.assertEqual(self.request("GET", "/api/sessions/not-a-uuid")[0], 404)

    def test_private_file_cannot_be_served(self):
        self.assertEqual(self.request("GET", "/../../.env")[0], 404)
        self.assertEqual(self.request("GET", "/%2e%2e/%2e%2e/.env")[0], 404)

    def test_plaintext_post_is_rejected(self):
        self.assertEqual(self.request("POST", "/api/sessions", {}, {"Content-Type": "text/plain"})[0], 415)

    def test_preview_proxy_origin_matches_host(self):
        self.assertEqual(self.request("GET", "/api/health", headers={"Host": "terminal.local:4173", "Origin": "http://terminal.local:4173"})[0], 200)

    def test_generated_exercise_is_verified_and_exposes_only_the_problem(self):
        model = GenerationModel()
        self.service.client = model
        code, exercise = self.request("POST", "/api/ai/tasks", {"topic": "derivatives", "difficulty": 3})
        self.assertEqual(code, 201)
        self.assertEqual(model.calls, [prompts.GENERATE_COURSE, prompts.VERIFY_COURSE])
        self.assertEqual(set(exercise), {"exercise_id", "topic", "difficulty", "task", "title"})
        code, session = self.request("POST", "/api/sessions", {"task": exercise["task"], "difficulty": 3})
        self.assertEqual((code, session["difficulty"]), (201, 3))
        self.assertEqual(session["messages"], [])
        model.reject_batch = True
        self.assertEqual(self.request("POST", "/api/ai/tasks", {"topic": "derivatives", "difficulty": 3})[0], 503)

    def test_generated_assessment_is_private_retryable_and_restorable(self):
        model = GenerationModel()
        self.assessments = AssessmentService(self.store.path, model, question_count=2)
        headers = {"X-Study-Key": str(uuid4())}
        request = {"topic": "derivatives", "difficulty": 2, "request_id": str(uuid4())}
        self.assertEqual(self.request("POST", "/api/ai/assessments", request)[0], 403)
        code, work = self.request("POST", "/api/ai/assessments", request, headers)
        self.assertEqual(code, 201)
        self.assertEqual(self.request("POST", "/api/ai/assessments", request, headers), (code, work))
        url = f"/api/ai/assessments/{work['assessment_id']}"
        self.assertEqual(self.request("GET", url, headers={"X-Study-Key": str(uuid4())})[0], 404)
        self.assertNotIn("answer", work["exercise"])
        notice = {"exercise_id": work["exercise"]["exercise_id"], "text": "Что от меня требуется?",
                  "expected_version": 0, "request_id": str(uuid4())}
        before = len(model.calls)
        code, clarified = self.request("POST", url + "/submissions", notice, headers)
        self.assertEqual((code, clarified["version"], clarified["question_index"]), (200, 0, 1))
        self.assertIn("кратко обоснуй", clarified["notice"])
        self.assertEqual(len(model.calls), before)
        self.assertEqual(self.request("POST", url + "/submissions", notice, headers), (code, clarified))
        submission = {"exercise_id": work["exercise"]["exercise_id"], "text": "Обосновываю правило суммы",
                      "expected_version": 0, "request_id": str(uuid4())}
        model.fail_grade = True
        self.assertEqual(self.request("POST", url + "/submissions", submission, headers)[0], 503)
        self.assertEqual(self.request("GET", url, headers=headers)[1]["version"], 0)
        model.fail_grade = False
        code, next_work = self.request("POST", url + "/submissions", submission, headers)
        self.assertEqual((code, next_work["question_index"]), (200, 2))
        self.assertEqual(self.request("POST", url + "/submissions", submission, headers), (code, next_work))
        final = {"exercise_id": next_work["exercise"]["exercise_id"], "text": "Мой ответ неверный",
                 "expected_version": 1, "request_id": str(uuid4())}
        code, completed = self.request("POST", url + "/submissions", final, headers)
        self.assertEqual((code, completed["status"], completed["result"]["score"]), (200, "completed", 1))
        review = completed["result"]["reviews"][0]
        self.assertEqual(review["submission"], final["text"])
        self.assertNotIn("answer", review["exercise"])
        self.assertNotIn("criteria", review["exercise"])
        self.assessments = AssessmentService(self.store.path, model, question_count=2)
        self.assertEqual(self.request("GET", url, headers=headers), (200, completed))

    def workspace_account(self, email="student@example.test"):
        status, account = self.request("POST", "/api/account/register", {"name": "Студент", "email": email, "password": "test-password-2026"})
        self.assertEqual(status, 201)
        cookie = self.last_headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return account, {"Cookie": cookie.split(";", 1)[0]}

    def start_workspace(self, model=None):
        if model is not None:
            self.service.client = model
        self.assessments = AssessmentService(self.store.path, self.service.client, question_count=2)
        self.workspace = WorkspaceService(WorkspaceStore(self.store), self.service, self.assessments)

    def test_workspace_registration_login_and_owner_scope(self):
        self.start_workspace()
        self.assertEqual(self.request("GET", "/api/workspace/folders")[0], 401)
        account, headers = self.workspace_account()
        _, other = self.workspace_account("other@example.test")
        _, folders = self.request("GET", "/api/workspace/folders", headers=headers)
        self.assertEqual([item["name"] for item in folders], ["Свободные чаты"])
        free = "/api/workspace/folders/" + folders[0]["id"]
        self.assertEqual(self.request("GET", free, headers=other)[0], 404)
        self.assertEqual(self.request("GET", free + "/assessments", headers=headers)[0], 404)
        data = {"name": "Производные", "topic": "Производные", "catalog_topic": "derivatives", "parent_id": folders[0]["id"]}
        self.assertEqual(self.request("POST", "/api/workspace/folders", data, headers)[0], 400)
        data["parent_id"] = None
        status, folder = self.request("POST", "/api/workspace/folders", data, headers)
        self.assertEqual(status, 201)
        data["parent_id"] = folder["id"]
        self.assertEqual(self.request("POST", "/api/workspace/folders", data, headers)[0], 400)
        status, session = self.request("POST", free + "/chats", {"task": "Найди производную функции x²"}, headers)
        self.assertEqual(status, 201)
        chat = "/api/workspace/chats/" + session["id"]
        self.assertEqual(self.request("GET", chat, headers=other)[0], 404)
        self.assertEqual(self.request("GET", "/api/sessions/" + session["id"], headers=headers)[0], 404)
        self.assertEqual(self.request("GET", chat, headers=headers)[1]["session"]["id"], session["id"])
        self.assertEqual(self.request("POST", "/api/account/logout", {}, headers)[0], 200)
        self.assertEqual(self.request("GET", "/api/account/me", headers=headers)[0], 401)
        self.assertEqual(self.request("POST", "/api/account/login", {"email": account["email"], "password": "bad"})[0], 401)
        self.assertEqual(self.request("POST", "/api/account/login", {"email": account["email"], "password": "test-password-2026"})[1], account)

    def test_workspace_folder_context_and_assessment_review(self):
        class Model(GenerationModel):
            last_context = None

            def complete_json(self, system, context):
                if system == prompts.ASSESS:
                    return {"quality": "partial", "misconception": "", "demonstrated_step": "",
                            "is_final": False, "reasoning_valid": False,
                            "conclusion_quote": "", "reasoning_quote": ""}
                if system == prompts.GUIDE:
                    self.last_context = context
                    if context.get("hint"):
                        return {"question": "Какое слагаемое в выражении содержит переменную?"}
                    if context.get("turn_kind") == "direct_answer_request":
                        return {"question": "Какие слагаемые ты видишь в функции?"}
                    return {"question": "Какое правило применимо к каждому слагаемому?"}
                if system == prompts.AUDIT:
                    return {"safe": True, "reason": "ok"}
                return super().complete_json(system, context)

        model = Model()
        self.start_workspace(model)
        _, headers = self.workspace_account()
        _, folders = self.request("GET", "/api/workspace/folders", headers=headers)
        free = "/api/workspace/folders/" + folders[0]["id"]
        _, folder = self.request("POST", "/api/workspace/folders", {"name": "Анализ", "topic": "Производные",
                                  "catalog_topic": "derivatives", "material": "Правило суммы"}, headers)
        base = "/api/workspace/folders/" + folder["id"]
        original = self.request("POST", base + "/chats", {"task": "Найди производную многочлена"}, headers)[1]
        self.request("POST", f"/api/workspace/chats/{original['id']}/messages", {
            "text": "Дай ответ", "request_id": str(uuid4()), "expected_version": 0}, headers)
        self.request("POST", f"/api/workspace/chats/{original['id']}/messages", {
            "text": "Я рассмотрел слагаемые отдельно", "request_id": str(uuid4()), "expected_version": 1}, headers)
        for folder_path in (base, free):
            session = self.request("POST", folder_path + "/chats", {"task": "Найди производную функции x²"}, headers)[1]
            route = f"/api/workspace/chats/{session['id']}/messages"
            status, response = self.request("POST", route, {
                "text": "Я выделил слагаемые функции", "request_id": str(uuid4()), "expected_version": 0}, headers)
            self.assertEqual(status, 200)
            if folder_path == base:
                context = model.last_context["study_context"]
                self.assertEqual(context["materials"], "Правило суммы")
                notes = context["previous_chats"][0]["student_notes"]
                self.assertIn("Я рассмотрел слагаемые отдельно", notes)
                self.assertNotIn("Дай ответ", notes)
                self.assertEqual(context["progress"]["chats"], 2)
            else:
                self.assertNotIn("study_context", model.last_context)
            model.last_context = None
            status, simplified = self.request("POST", route, {
                "text": "Мне нужен вопрос проще", "hint": True, "request_id": str(uuid4()),
                "expected_version": response["version"]}, headers)
            self.assertEqual((status, simplified["version"], simplified["difficulty"]), (200, 2, 1))
            self.assertEqual(model.last_context["turn_kind"], "scaffold")

        self.assertEqual(self.request("GET", base + "/assessments", headers=headers), (200, []))
        self.assertEqual(self.request("POST", base + "/assessments", {"request_id": str(uuid4())}, headers)[0], 404)
        work = self.assessments.start_generated(f'account:{folder["account_id"]}:{folder["id"]}',
                                                 topic="derivatives", difficulty=1, request_id=str(uuid4()))
        work_url = base + "/assessments/" + work["assessment_id"]
        for index in range(2):
            status, work = self.request("POST", work_url + "/submissions", {"text": "Мой ответ неверный",
                "request_id": str(uuid4()), "expected_version": index, "exercise_id": work["exercise"]["exercise_id"]}, headers)
            self.assertEqual(status, 200)
        self.assertEqual(work["result"]["score"], 0)
        self.assertEqual(self.request("GET", "/api/workspace/assessments", headers=headers)[1][0]["score"], 0)
        review_body = {"exercise_id": work["result"]["reviews"][0]["exercise"]["exercise_id"]}
        status, first = self.request("POST", work_url + "/review", review_body, headers)
        self.assertEqual(status, 201)
        self.assertEqual(self.request("POST", work_url + "/review", review_body, headers)[1]["id"], first["id"])

    def test_thematic_practice_personalizes_check_only_after_consent(self):
        class Model(GenerationModel):
            generation = []
            next_number = 0

            def complete_json(self, system, context):
                if system in {prompts.GENERATE_COURSE, prompts.GENERATE_CHOICES}:
                    self.generation.append(context)
                    items = super().complete_json(prompts.GENERATE_COURSE, context)["items"]
                    for item in items:
                        self.next_number += 1
                        item["formula"] = f"f(x) = x² + {self.next_number}x"
                        item["answer"] = f"2x + {self.next_number}"
                        if system == prompts.GENERATE_CHOICES:
                            item["options"] = [f"x + {self.next_number}", item["answer"], "2x", "0"]
                    return {"items": items}
                if system == prompts.ASSESS:
                    return {"quality": "correct", "misconception": "", "demonstrated_step": "Применено правило суммы",
                            "is_final": True, "reasoning_valid": True,
                            "conclusion_quote": "моя производная равна", "reasoning_quote": "дифференцирую каждое слагаемое отдельно"}
                if system == prompts.VERIFY_COMPLETION:
                    return {"confirmed": True}
                if system == prompts.GUIDE:
                    return {"question": "Какие слагаемые ты видишь в условии упражнения?"}
                if system == prompts.AUDIT:
                    return {"safe": True, "reason": "ok"}
                if system == prompts.GRADE_COURSE and context.get("format") == "short":
                    return {"status": "verified" if context["student"] == context["answer"] else "incorrect"}
                return super().complete_json(system, context)

        model = Model()
        self.start_workspace(model)
        _, headers = self.workspace_account()
        _, other = self.workspace_account("another@example.test")
        _, folder = self.request("POST", "/api/workspace/folders", {"name": "Производные", "topic": "Производные",
                                  "catalog_topic": "derivatives"}, headers)
        base = f'/api/workspace/folders/{folder["id"]}'
        status, session = self.request("POST", base + "/chats", {}, headers)
        chat = f'/api/workspace/chats/{session["id"]}'
        self.assertEqual((status, session["task"], session["choosing_subtopic"]), (201, "", True))
        self.assertEqual(session["messages"], [])
        self.assertEqual(model.generation, [])
        self.assertEqual(self.request("GET", base + "/assessments", headers=headers), (200, []))

        def send(text, **options):
            nonlocal session
            data = {"text": text, "request_id": str(uuid4()), "expected_version": session["version"], **options}
            code, session = self.request("POST", chat + "/messages", data, headers)
            self.assertEqual(code, 200, session)
            self.assertEqual((code, session), self.request("POST", chat + "/messages", data, headers))

        send("Правило суммы")
        self.assertEqual(session["subtopic"], "Правило суммы")
        self.assertEqual(session["tasks"][0]["index"], 1)
        send("Применяю правило суммы, дифференцирую каждое слагаемое отдельно, моя производная равна 2x + 1.")
        self.assertEqual((session["status"], session["assessment_offer"]), ("completed", None))
        send("Давай теперь производную произведения")
        self.assertEqual(session["subtopic"], "производную произведения")
        self.assertEqual(model.generation[-1]["study_context"]["progress"]["confirmed_exercises"], 1)
        self.assertEqual(len(session["tasks"]), 2)
        send("По правилу суммы дифференцирую каждое слагаемое отдельно, моя производная равна 2x + 2.")
        declined = {"offer_id": session["assessment_offer"]["id"], "decision": "declined"}
        url = chat + "/assessment-offer"
        self.assertEqual(self.request("POST", url, declined, other)[0], 404)
        self.assertEqual(self.request("POST", url, declined, headers)[1]["assessment_offer"]["status"], "declined")
        self.assertEqual(self.request("GET", base + "/assessments", headers=headers), (200, []))

        send("Правило цепочки", change_subtopic=True)
        send("По правилу суммы дифференцирую каждое слагаемое отдельно, моя производная равна 2x + 3.")
        decision = {"offer_id": session["assessment_offer"]["id"], "decision": "choice"}
        status, confirmed = self.request("POST", url, decision, headers)
        self.assertEqual((status, confirmed["assessment_offer"]["status"]), (200, "ready"))
        self.assertEqual(self.request("POST", url, decision, headers), (status, confirmed))
        self.assertEqual(self.request("GET", chat, headers=headers)[1]["session"], confirmed)
        self.assertEqual(len(model.generation), 4)
        self.assertEqual(model.generation[-1]["study_context"]["subtopic"], "Правило цепочки")
        self.assertGreaterEqual(model.generation[-1]["difficulty"], 2)
        self.assertGreater(len(model.generation[-1]["study_context"]["previous_chats"]), 1)
        _, (work,) = self.request("GET", base + "/assessments", headers=headers)
        self.assertEqual(work["format"], "choice")
        self.assertEqual(len(work["exercise"]["options"]), 4)
        self.assertNotIn("answer", work["exercise"])
        work_url = base + "/assessments/" + work["assessment_id"]
        for index, choice in enumerate(("1", "0")):
            status, work = self.request("POST", work_url + "/submissions", {"text": choice,
                "request_id": str(uuid4()), "expected_version": index, "exercise_id": work["exercise"]["exercise_id"]}, headers)
            self.assertEqual(status, 200)
        self.assertEqual(work["result"]["score"], 1)
        self.assertIn("x + ", work["result"]["reviews"][0]["submission"])
        dashboard = self.request("GET", "/api/workspace/dashboard", headers=headers)[1]
        self.assertEqual((dashboard["activity"][0]["turns"], dashboard["activity"][0]["works"]), (6, 1))
        self.assertEqual(self.request("GET", "/api/workspace/dashboard", headers=other)[1]["activity"], [])

        send("Следующая задача")
        send("По правилу суммы дифференцирую каждое слагаемое отдельно, моя производная равна 2x + 6.")
        decision = {"offer_id": session["assessment_offer"]["id"], "decision": "short"}
        model.reject_batch = True
        self.assertEqual(self.request("POST", url, decision, headers)[0], 503)
        self.assertEqual(self.request("GET", chat, headers=headers)[1]["session"]["assessment_offer"]["status"], "confirmed")
        model.reject_batch = False
        status, confirmed = self.request("POST", url, decision, headers)
        self.assertEqual((status, confirmed["assessment_offer"]["status"]), (200, "ready"))
        work_url = base + "/assessments/" + confirmed["assessment_offer"]["work_id"]
        _, work = self.request("GET", work_url, headers=headers)
        self.assertEqual(work["format"], "short")
        self.assertNotIn("options", work["exercise"])
        for index, suffix in enumerate((11, 12)):
            status, work = self.request("POST", work_url + "/submissions", {"text": f"2x + {suffix}",
                "request_id": str(uuid4()), "expected_version": index, "exercise_id": work["exercise"]["exercise_id"]}, headers)
            self.assertEqual(status, 200)
        self.assertEqual(work["result"]["score"], 2)

    def test_demo_opens_both_tasks_without_a_model_or_shared_history(self):
        self.start_workspace()
        headers = []
        ids = []
        for _ in range(2):
            status, account = self.request("POST", "/api/account/demo", {})
            self.assertEqual((status, account["name"]), (201, "Демонстрационный аккаунт"))
            headers.append({"Cookie": self.last_headers["Set-Cookie"].split(";", 1)[0]})
            ids.append(account["id"])
        self.assertNotEqual(ids[0], ids[1])
        _, folders = self.request("GET", "/api/workspace/folders", headers=headers[0])
        self.assertEqual(len(folders), 3)
        found = {}
        for folder in [item for item in folders if not item["free"]]:
            _, topic = self.request("GET", f'/api/workspace/folders/{folder["id"]}', headers=headers[0])
            path = f'/api/workspace/chats/{topic["chats"][0]["id"]}'
            status, view = self.request("GET", path, headers=headers[0])
            self.assertEqual((status, view["session"]["messages"]), (200, []))
            self.assertEqual(self.request("GET", path, headers=headers[1])[0], 404)
            found[view["session"]["scenario_id"]] = view["session"]
        self.assertIn("прямоугольного треугольника", found["pythagoras-proof"]["task"])
        self.assertIn("без использования правила Лопиталя", found["limit-radical"]["task_display"])
        self.assertEqual(found["limit-radical"]["task_display"].splitlines()[-1], "(√(1 + x) − 1) / x")

    def test_workspace_routes_other_topics_and_opens_requested_assessment(self):
        model = GenerationModel()
        self.start_workspace(model)
        _, headers = self.workspace_account()
        _, folder = self.request("POST", "/api/workspace/folders", {
            "name": "Интегралы", "topic": "Интегралы", "catalog_topic": "integrals",
        }, headers)
        topic_url = f'/api/workspace/folders/{folder["id"]}'
        _, session = self.request("POST", topic_url + "/chats", {}, headers)
        chat_url = f'/api/workspace/chats/{session["id"]}'

        def send(text, **fields):
            nonlocal session
            payload = {"text": text, "request_id": str(uuid4()), "expected_version": session["version"], **fields}
            status, session = self.request("POST", chat_url + "/messages", payload, headers)
            self.assertEqual(status, 200, session)
            self.assertEqual(self.request("POST", chat_url + "/messages", payload, headers), (status, session))

        send("Можешь пояснить за пределы?")
        self.assertEqual((session["task"], session["choosing_subtopic"]), ("", True))
        self.assertIn("открой или создай чат по теме «Пределы»", session["messages"][-1]["content"])
        send("Создай контрольную по пределам")
        self.assertIsNone(session["assessment_offer"])
        send("Создай контрольную")
        offer = session["assessment_offer"]
        self.assertEqual((offer["status"], model.calls), ("pending", []))
        self.assertEqual(self.request("GET", chat_url, headers=headers)[1]["session"]["assessment_offer"], offer)
        status, _ = self.request("POST", chat_url + "/assessment-offer", {"offer_id": offer["id"], "decision": "declined"}, headers)
        self.assertEqual(status, 200)
        send("Составь проверочную с пояснениями")
        new_offer = session["assessment_offer"]
        self.assertNotEqual(new_offer["id"], offer["id"])
        self.assertEqual(model.calls, [])
        status, session = self.request("POST", chat_url + "/assessment-offer", {
            "offer_id": new_offer["id"], "decision": "explained",
        }, headers)
        self.assertEqual((status, session["assessment_offer"]["status"]), (200, "ready"))
        work_url = topic_url + "/assessments/" + session["assessment_offer"]["work_id"]
        status, work = self.request("GET", work_url, headers=headers)
        self.assertEqual((status, work["format"]), (200, "explained"))
        status, work = self.request("POST", work_url + "/submissions", {
            "exercise_id": work["exercise"]["exercise_id"], "expected_version": work["version"],
            "text": "Обосновываю каждый переход", "request_id": str(uuid4()),
        }, headers)
        self.assertEqual((status, work["question_index"]), (200, 2))

        _, active = self.request("POST", topic_url + "/chats", {"task": "Найди интеграл функции x^2"}, headers)
        chat_url = f'/api/workspace/chats/{active["id"]}'
        session = active
        call_count = len(model.calls)
        send("Поясни, пожалуйста, пределы")
        self.assertEqual(session["task"], active["task"])
        send("пределы", change_subtopic=True)
        self.assertEqual(session["task"], active["task"])
        self.assertEqual(len(model.calls), call_count)


if __name__ == "__main__":
    unittest.main()
