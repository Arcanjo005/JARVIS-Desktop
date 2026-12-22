"""Tests of the production core, shell and local handlers. No account or device required."""
import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from core import JarvisCore, ChatFailure
from gui import route_v8
from gui_reference_release_1312 import JarvisGUI
from jarvis_plugins import PluginManager
from memory_store import MemoryStore
from workflow_engine import WorkflowEngine
import first_run_setup

QUESTION = "Como funciona a memória RAM?"


def fake_client(*values):
    def stream(**kwargs):
        for value in values:
            if isinstance(value, Exception):
                raise value
            if callable(value):
                value = value()
            yield NS(text=value)
    return NS(models=NS(generate_content_stream=Mock(side_effect=stream)), close=Mock())


def new_core():
    with patch.object(JarvisCore, "_load_api_key"):
        core = JarvisCore(Mock())
    core.api_key = "offline-example"
    return core


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.core = new_core()
        self.chunks = []
        self.core._make_gemini_client = Mock(side_effect=AssertionError("Unexpected transport"))

    def feed(self, *clients):
        self.core._make_gemini_client.side_effect = clients

    def ask(self, msg=QUESTION, **kwargs):
        return self.core.process_message_stream(msg, [], [], on_chunk=self.chunks.append, **kwargs)

    def test_sdk_configuration_without_network(self):
        client = JarvisCore._make_gemini_client(self.core)
        self.addCleanup(client.close)
        self.assertTrue(callable(client.models.generate_content_stream))
        self.assertEqual(self.core._generation_config("Teste").max_output_tokens, 1024)

    def test_stream_and_cache(self):
        transport = fake_client("Memória ", "volátil.")
        self.feed(transport)
        self.assertEqual(self.ask(), "Memória volátil.")
        self.assertEqual(self.chunks, ["Memória ", "volátil."])
        self.assertEqual(self.ask(), "Memória volátil.")
        self.assertEqual(transport.models.generate_content_stream.call_count, 1)
        self.assertFalse(self.core._gemini_inflight.is_set())
        self.assertTrue(self.core.last_remote_success_at)

    def test_missing_key(self):
        self.core.api_key = None
        self.assertIn("clique em API", self.ask())
        self.core._make_gemini_client.assert_not_called()

    def test_auth_does_not_leak_provider_message(self):
        self.feed(fake_client(ValueError("400 API_KEY_INVALID private-field")))
        self.assertIn("API", self.ask())
        self.assertTrue(self.core.has_auth_error())
        self.assertNotIn("private-field", str(self.core.get_api_status())+str(self.core.logger.mock_calls))
        self.assertEqual(self.core._make_gemini_client.call_count, 1)

    def test_quota_cooldown(self):
        self.feed(fake_client(RuntimeError("429 RESOURCE_EXHAUSTED")))
        self.assertIn("limite", self.ask())
        self.assertIn("limite", self.ask())
        self.assertTrue(self.core.get_api_status()["cooldown_active"])

    def test_invalid_request(self):
        self.feed(fake_client(RuntimeError("400 INVALID_ARGUMENT")))
        self.assertIn("solicitação", self.ask())
        self.assertFalse(self.core.has_auth_error())

    def test_model_access(self):
        self.feed(fake_client(RuntimeError("404 NOT_FOUND")))
        self.assertIn("modelo", self.ask())

    def test_no_text_is_a_failure(self):
        self.feed(fake_client(None, " ", ""))
        self.assertIsInstance(self.ask(), ChatFailure)
        self.assertFalse(self.core._response_cache)

    def test_reconnect_once_before_first_chunk(self):
        self.feed(fake_client(RuntimeError("503")), fake_client("Recuperado"))
        self.assertEqual(self.ask(), "Recuperado")
        self.assertEqual(self.chunks, ["Recuperado"])
        self.assertEqual(self.core._make_gemini_client.call_count, 2)

    def test_retry_has_a_bound(self):
        self.feed(fake_client(ConnectionError()), fake_client(TimeoutError()))
        self.assertIsInstance(self.ask(), ChatFailure)
        self.assertEqual(self.core._make_gemini_client.call_count, 2)
        self.assertFalse(self.core._gemini_inflight.is_set())

    def test_partial_answer_does_not_poison_cache(self):
        self.feed(fake_client("Trecho", ConnectionError("503")), fake_client("Completa"))
        result = self.ask()
        self.assertIsInstance(result, ChatFailure)
        self.assertIn("Trecho", result)
        self.assertIn("incompleta", result)
        self.assertFalse(self.core.last_remote_success_at)
        self.assertEqual(self.core._make_gemini_client.call_count, 1)
        self.assertEqual(self.ask(), "Completa")

    def test_partial_answer_timeout(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.core.TOTAL_RESPONSE_TIMEOUT_MS = 180
        self.feed(fake_client("A", lambda: release.wait(3) and "B"))
        self.assertIn("incompleta", self.ask())
        self.assertEqual(self.chunks, ["A"])
        self.assertFalse(self.core._response_cache)

    def test_late_first_chunk_does_not_mix_with_retry(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.core.FIRST_TOKEN_TIMEOUT_MS = 150
        self.feed(fake_client(lambda: release.wait(3) and "atrasado"), fake_client("válido"))
        self.assertEqual(self.ask(), "válido")
        release.set()
        self.assertEqual(self.chunks, ["válido"])

    def test_cancel_during_backoff(self):
        stopped = threading.Event()
        transport = fake_client(TimeoutError())
        transport.close.side_effect = stopped.set
        self.feed(transport, fake_client("não deve iniciar"))
        results = []
        thread = threading.Thread(target=lambda: results.append(self.ask()), daemon=True)
        thread.start()
        self.assertTrue(stopped.wait(3))
        self.assertTrue(self.core.cancel_active_response())
        thread.join(2)
        self.assertEqual(results, [""])
        self.assertEqual(self.core._make_gemini_client.call_count, 1)

    def test_new_turn_preempts_stalled_request(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def block():
            started.set()
            release.wait(4)
            return "obsoleto"

        self.feed(fake_client(block), fake_client("novo"))
        results = []
        thread = threading.Thread(target=lambda: results.append(self.ask()), daemon=True)
        thread.start()
        self.assertTrue(started.wait(3))
        self.assertEqual(self.ask("Qual a diferença entre som e luz?"), "novo")
        release.set()
        thread.join(2)
        self.assertEqual(results, [""])
        self.assertEqual(self.chunks, ["novo"])
        self.assertFalse(self.core._gemini_inflight.is_set())

    def test_stale_work_token_never_starts_remote_request(self):
        def callback(text):
            raise AssertionError(text)
        callback.is_current = lambda: False
        self.assertEqual(self.core.process_message_stream(QUESTION, [], [], on_chunk=callback), "")
        self.core._make_gemini_client.assert_not_called()

    def test_detail_bypasses_normal_cache(self):
        client = fake_client("resposta")
        self.feed(client)
        self.ask()
        self.core.jarvis_detail_mode = True
        self.ask()
        invoke = client.models.generate_content_stream
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual(invoke.call_args.kwargs["config"].max_output_tokens, 4096)

    def test_typed_retry_and_context(self):
        app = object.__new__(JarvisGUI)
        app.core = self.core
        app._jarvis_fast_mode = False
        app._last_failed_request = "Qual a diferença entre som e luz?"
        app._install_fast_chat_path()
        client = fake_client("Teste")
        self.feed(client)
        self.core.process_message_stream("tenta de novo", [], ["memória de controle"])
        prompt = client.models.generate_content_stream.call_args.kwargs["contents"]
        self.assertIn(app._last_failed_request, prompt)
        self.assertIn("memória de controle", prompt)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        app = self.app = object.__new__(JarvisGUI)
        app.logger = Mock()
        app.actions = Mock()
        app.add_message = Mock()
        app._post_context_ui_call = Mock()
        app._set_source_badge = Mock()
        app.memory_store = MemoryStore(app.logger, db_path=":memory:")
        self.addCleanup(app.memory_store.close)
        app.plugin_manager = PluginManager(app.logger, Path(__file__).resolve().parents[1] / "plugins")

    def test_reminders_both_word_orders(self):
        for request in ("me lembre em 5 minutos de almoçar", "me lembre de abrir o navegador em 10 minutos"):
            self.assertTrue(self.app._handle_desktop_shortcut(request))
        self.assertEqual([item["task"] for item in self.app.memory_store.list_pending_reminders()],
                         ["almoçar", "abrir o navegador"])
        self.assertTrue(self.app._handle_desktop_shortcut("listar lembretes"))
        self.assertIn("almoçar", self.app.add_message.call_args.args[1])
        self.assertFalse(self.app.actions.mock_calls)

    def test_non_command_never_invokes_controls(self):
        for text in ("não aumente o volume", "o que é volume?", "não me lembre de x em 2 minutos",
                     "como listar plugins?", "você pode explicar como abrir o bloco de notas?"):
            self.assertFalse(self.app._handle_desktop_shortcut(text))
        self.assertFalse(self.app.actions.mock_calls)

    def test_plugin_and_volume(self):
        self.assertTrue(self.app._handle_desktop_shortcut("listar plugins"))
        self.assertIn("exemplo", self.app.add_message.call_args.args[1])
        self.assertTrue(self.app._handle_desktop_shortcut("aumenta o volume"))
        self.app.actions.media_volume_up.assert_called_once()
        self.assertTrue(self.app._handle_desktop_shortcut("volume em 45%"))
        self.app.actions.set_volume.assert_called_once_with("45")

    def test_media_routes(self):
        self.app.media_context = Mock()
        self.app.media_context.control.return_value = {"success": True, "verified": True, "message": "OK"}
        self.app._remember_media_target = Mock()
        self.app._current_media_target = Mock(return_value="")
        for text, action, service in (("pausa o YouTube", "pause", "youtube"), ("continua o vídeo", "play", "")):
            command = route_v8(text).commands[0]
            result = self.app._execute_v8_command_result(command)
            self.assertTrue(result["handled"])
            self.app.media_context.control.assert_called_with(action, target_hint=service)

    def test_monitor_and_folder(self):
        for text, expected in (("monitor 2", "Monitor 2"), ("cria uma pasta", "Qual nome")):
            result = self.app._execute_v8_command_result(route_v8(text).commands[0])
            self.assertIn(expected, result["message"])

    def test_greetings_and_date(self):
        for greeting in ("bom dia", "boa tarde", "boa noite"):
            self.assertEqual(route_v8(greeting).kind, "conversation")
            self.assertIn(greeting, self.app._local_social_reply(greeting).lower())
        self.assertIn("v8:date", route_v8("que dia é hoje").commands)

    def test_reminder_queries_and_names(self):
        self.assertTrue(self.app._handle_desktop_shortcut("me lembra de estudar em 15 minutos"))
        self.assertTrue(self.app._handle_desktop_shortcut("quais são meus lembretes?"))
        self.assertIn("estudar", self.app.add_message.call_args.args[1])
        self.assertTrue(self.app._handle_desktop_shortcut("o que você lembra de mim?"))
        for query in ("como me chamo?", "qual é o meu nome?", "qual o meu nome?", "você se lembra do meu nome?"):
            self.assertEqual(route_v8(query).commands, ["v8:user_name:status"])

    def test_backlog_acknowledged_only_after_delivery(self):
        app = self.app
        app.root = Mock()
        app._v123_start_worker = lambda _, worker: worker()
        app._post_ui_call = Mock()
        app._exit_requested = False
        for i in range(27):
            app.memory_store.create_reminder(f"pendência {i}", "2001-01-01T00:00:00")
        app._start_persistent_reminder_watcher()
        for count in (27, 7):
            launch = app.root.after.call_args.args[1]
            launch()
            self.assertEqual(len(app.memory_store.due_reminders()), count)
            app._post_ui_call.call_args.args[0]()
        self.assertEqual(len(app.memory_store.due_reminders()), 0)
        self.assertEqual(app.add_message.call_count, 27)

    def test_interrupted_turn_does_not_break_next_workflow(self):
        app = self.app
        app._post_context_ui_call = Mock()
        app._work_generation_lock = threading.Lock()
        app._work_generation = 1
        app._work_thread_context = NS(token=1)
        app.goal_executor = Mock()
        app.goal_executor.is_cancelled.return_value = True
        with tempfile.TemporaryDirectory() as td:
            app.workflow_engine = WorkflowEngine(td)
            app.workflow_engine.start_recording("horário")
            self.assertTrue(app.workflow_engine.record_command("v8:time", True, True))
            app.workflow_engine.stop_recording()
            result = app._execute_v8_command_result("v8:workflow:run:horário")
            self.assertTrue(result["success"], result)
            app._invalidate_active_work()
            self.assertFalse(app._execute_v8_command_result("v8:workflow:run:horário")["success"])

    def test_boot_jobs_in_stages(self):
        app = self.app
        app.core = Mock()
        app.root = Mock()
        app._ui_disposed = False
        app._v123_start_worker = Mock()
        app._start_deferred_runtime()
        timings = []
        for call in app.root.after.call_args_list:
            delay, launch, name, target = call.args
            timings.append(delay)
            launch(name, target)
        self.assertEqual(timings, sorted(set(timings)))
        jobs = {call.args[0] for call in app._v123_start_worker.call_args_list}
        self.assertTrue({"JARVIS-BOOT-LEARNING", "JARVIS-BOOT-ADVANCED", "JARVIS-BOOT-APPINDEX"} <= jobs)
        self.assertNotIn("JARVIS-BOOT-VOICE", jobs)


class SetupTests(unittest.TestCase):
    @patch("first_run_setup.requests.get")
    def test_key_check_uses_the_chat_model(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"supportedGenerationMethods": ["generateContent"]}
        key = "synthetic-for-local-tests-only"
        self.assertTrue(first_run_setup.test_gemini_api_key(key)[0])
        self.assertTrue(get.call_args.args[0].endswith("/" + JarvisCore.FAST_MODEL))
        self.assertNotIn(key, get.call_args.args[0])
        get.return_value.json.return_value = {"supportedGenerationMethods": ["embedContent"]}
        self.assertFalse(first_run_setup.test_gemini_api_key(key)[0])

    @patch("first_run_setup.requests.get")
    def test_setup_never_reports_quota_or_access_error_as_success(self, get):
        for status in (400, 401, 403, 404, 429, 500):
            get.return_value.status_code = status
            self.assertFalse(first_run_setup.test_gemini_api_key("synthetic-for-local-tests-only")[0])


if __name__ == "__main__":
    unittest.main()
