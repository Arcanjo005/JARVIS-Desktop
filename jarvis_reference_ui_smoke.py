#!/usr/bin/env python3
"""Real Tk smoke test for the final 1.3.12 production shell."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import traceback
import unittest
from unittest.mock import Mock, patch
import time
from types import SimpleNamespace

from PIL import ImageGrab

from gui_reference_release_1312 import JarvisGUI
from core import JarvisCore
from gui_reference_exact_v3 import MessageText
from jarvis_ui_selftest import CaptureLogger, walk

ROOT = Path(__file__).resolve().parent


class ReferenceTestApplication(JarvisGUI):
    def _start_deferred_runtime(self):
        pass

    def _start_persistent_reminder_watcher(self):
        pass

    def _start_jarvis_player_watcher(self):
        pass

    def _v136_schedule_prewarm(self):
        pass

class OfflineModels:
    """Replace only the remote transport. Keep dispatch, Tk events and SQLite real."""

    def __init__(self):
        self.prompts = []
        self.stall = False
        self.release = threading.Event()
        self.started = threading.Event()

    def generate_content_stream(self, **kwargs):
        self.prompts.append(kwargs["contents"])
        if self.stall:
            self.started.set()
            self.release.wait(8)
            yield SimpleNamespace(text="TRECHO ATRASADO")
            return
        yield SimpleNamespace(text="A luz viaja muito mais rápido que o som. ")
        time.sleep(.09)
        yield SimpleNamespace(text="Por isso vemos o relâmpago antes de ouvir o trovão.")


def pump(app, seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.root.update()
        time.sleep(0.006)
    app.root.update_idletasks()


def check(value, message):
    if not value:
        raise AssertionError(message)


def wait_for(app, predicate, label, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pump(app, .035)
        if predicate():
            return
    raise AssertionError(label + " - " + repr(app.logger.errors) + repr(app.chat_history[-2:]))


def send(app, text, enter=False, wait=True):
    app._composer_focus_in()
    app.text_input.delete("1.0", "end")
    app.text_input.insert("1.0", text)
    if enter:
        app.text_input._textbox.focus_force()
        pump(app, .05)
        app.text_input._textbox.event_generate("<Return>")
    else:
        app.send_button.invoke()
    if wait:
        wait_for(app, lambda: not app.is_processing, "turno preso")
        pump(app, .16)
        check(not app._composer_text().strip(), "compositor não esvaziou")
        check(app.streaming_label is None, "bolha órfã após o envio")


def capture(app, evidence, name):
    x, y = app.root.winfo_rootx(), app.root.winfo_rooty()
    w, h = app.root.winfo_width(), app.root.winfo_height()
    ImageGrab.grab(bbox=(x, y, x+w, y+h)).save(evidence / name)


def main():
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    check(unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful(), "regressões de chat e memória")
    evidence = ROOT / "validation"
    evidence.mkdir(exist_ok=True)
    old = {key: os.environ.get(key) for key in ("JARVIS_APP_DIR", "LOCALAPPDATA", "GEMINI_API_KEY")}
    logger = CaptureLogger()
    app = None
    with tempfile.TemporaryDirectory(prefix="jarvis-reference-ui-") as td:
        os.environ["JARVIS_APP_DIR"] = td
        os.environ["LOCALAPPDATA"] = td
        os.environ.pop("GEMINI_API_KEY", None)
        try:
            shutil.copytree(ROOT / "plugins", Path(td) / "plugins")
            with patch.object(JarvisCore, "_load_api_key"):
                core = JarvisCore(logger)
            models = OfflineModels()
            core.api_key = "offline-example"
            core._make_gemini_client = lambda: SimpleNamespace(models=models, close=lambda: None)
            actions = Mock()
            app = ReferenceTestApplication(logger, actions, core)
            callbacks = []
            app.root.report_callback_exception = lambda *exc: callbacks.append("".join(traceback.format_exception(*exc)))
            app.root.geometry("1360x820+0+0")
            pump(app, 1.0)

            check(app._reference_scene_source is not None, "scene 1440p real nao foi carregada")
            check(tuple(app._reference_scene_source.size) == (2560, 1440), "scene carregada com dimensao incorreta")
            check(app._reference_chat_panel is not None, "painel real do chat nao existe")
            check(app._reference_chat_panel.winfo_viewable(), "chat de producao nao esta visivel ao abrir")

            # Production 1.3.12 intentionally keeps the real transcript surface
            # mounted at all times. Even a request to collapse it must not hide
            # chat, otherwise new/empty conversations can look broken.
            app._set_reference_chat_visible(False)
            pump(app, 0.12)
            check(app._reference_chat_panel.winfo_viewable(), "chat foi ocultado por transicao de home")

            question = "Qual a diferença entre som e luz?"
            answer = "A luz viaja muito mais rápido que o som. Por isso vemos o relâmpago antes de ouvir o trovão."
            stopped = []
            app._antonio_tts = SimpleNamespace(stop=lambda clear_queue: stopped.append(clear_queue))
            app._chat_tts_var.set(False)
            app._toggle_text_speech()
            check(stopped == [True], "silenciar chat não parou a voz secundária")
            send(app, question)
            check(stopped == [True, True], "novo texto não cancelou a fila da voz secundária")
            check(app.chat_history[-1]["message"] == answer, "resposta não chegou ao controlador")
            check(len(models.prompts) == 1 and question in models.prompts[0], "prompt não chegou ao modelo")
            conversation_id = app.active_conversation_id
            rows = app.memory_store.load_messages(conversation_id)
            for value in (question, answer):
                check(sum(row["message"] == value for row in rows) == 1, "persistência incorreta de " + value)
            check(any(isinstance(w, MessageText) and w.winfo_viewable() and answer == w.get("1.0", "end-1c")
                      and w.winfo_height() > 25 for w in walk(app.chat_scroll)), "resposta invisível")
            metrics = {}
            for width, height in ((1360, 820), (1024, 680), (800, 600), (620, 440), (1180, 740)):
                app.root.geometry(f"{width}x{height}+0+0")
                pump(app, .55)
                canvas = app.chat_scroll._parent_canvas
                capture(app, evidence, f"chat-{width}.png")
                row = int(canvas.grid_info()["row"])
                messages = [w for w in walk(app.chat_scroll) if isinstance(w, MessageText)]
                last = messages[-1]
                metrics[width] = {
                    "area": canvas.winfo_geometry(), "scroll": canvas.yview(),
                    "frame": app.chat_scroll.winfo_geometry(), "panel": app._reference_chat_panel.winfo_geometry(),
                    "text": [(m.winfo_width(), m.winfo_height(), m.winfo_rootx() - canvas.winfo_rootx(),
                              m.winfo_rooty() - canvas.winfo_rooty()) for m in messages],
                }
                (evidence / "chat-layout.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
                check(int(canvas.master.grid_rowconfigure(row)["weight"]) > 0,
                      "canvas deslocado da linha de expansão")
                check(canvas.winfo_viewable() and canvas.winfo_width() > 320 and canvas.winfo_height() >= 120,
                      f"área de leitura insuficiente em {width}x{height}: {canvas.winfo_geometry()}")
                check(canvas.winfo_height() >= app._reference_chat_panel.winfo_height() - 100,
                      "o painel visível não contém a conversa")
                for control in (app.text_input, app.send_button, app.history_button, app._reference_settings_button):
                    check(control.winfo_viewable(), "controle oculto " + str(control))
                check(last.winfo_width() > 200 and last.winfo_rooty() < canvas.winfo_rooty() + canvas.winfo_height()
                      and last.winfo_rooty() + last.winfo_height() > canvas.winfo_rooty(),
                      f"resposta fora da área de leitura em {width}: {metrics[width]}")

            app.history_button.invoke()
            pump(app)
            check(not app.side_panel.winfo_viewable() and app.history_button.winfo_viewable(), "histórico sem retorno")
            app.history_button.invoke()
            pump(app)
            check(app.side_panel.winfo_viewable(), "histórico não reabriu")
            app._new_conversation()
            pump(app)
            check(app._reference_chat_panel.winfo_viewable(), "nova conversa ocultou o chat")
            app.reference_search_entry.insert(0, "relâmpago")
            app._open_first_match()
            pump(app, .45)
            check(app.active_conversation_id == conversation_id and
                  any(row["message"] == answer for row in app.chat_history), "busca ou restauração falhou")
            app._clear_filter()
            send(app, "bom dia", enter=True)
            check("Bom dia" in app.chat_history[-1]["message"], "Enter ou saudação falhou")
            with patch("observer_engine.ObserverEngine.start"):
                app._setup_learning_runtime()
                app._setup_advanced_modules()
            for service in ("workflow_engine", "media_context", "audio_device_manager", "operational_context",
                            "performance_tracer", "experience_engine", "observer_engine"):
                check(getattr(app, service, None) is not None, service + " não iniciou " + repr(logger.warnings))
            send(app, "teste plugin")
            check("plugins" in app.chat_history[-1]["message"], "plugin deixou de responder")
            send(app, "me lembre de beber água em 10 minutos")
            check("salvo" in app.chat_history[-1]["message"], "lembrete não foi criado")
            send(app, "quais são meus lembretes?")
            check("beber água" in app.chat_history[-1]["message"], "lembrete não foi listado")
            send(app, "Meu nome é João")
            send(app, "Qual é o meu nome?")
            check("João" in app.chat_history[-1]["message"], "nome não recuperado localmente")
            send(app, "não abra o chrome")
            check("Não vou executar" in app.chat_history[-1]["message"], "negação não respeitada")
            actions.open_application.assert_not_called()
            check(len(models.prompts) == 1, "comando local enviado para a IA")

            models.stall = True
            send(app, "Me conte uma curiosidade sobre planetas", wait=False)
            wait_for(app, models.started.is_set, "stream não iniciou")
            check(app.stop_response_button.winfo_viewable(), "botão Parar não apareceu")
            app.stop_response_button.invoke()
            models.stall = False
            models.release.set()
            pump(app)
            check(not app.is_processing and app.streaming_label is None, "cancelamento não liberou o chat")
            send(app, "aprender rotina horário")
            send(app, "que horas são?")
            send(app, "terminar rotina")
            send(app, "execute rotina horário")
            check("concluída" in app.chat_history[-1]["message"], "rotina após interrupção " + repr(app.chat_history[-2:]))
            core.api_key = None
            retry_question = "Explique a fotossíntese de maneira simples"
            send(app, retry_question)
            check("clique em API" in app.chat_history[-1]["message"], "chave ausente sem orientação")
            core.api_key = "offline-example"
            send(app, "tenta de novo")
            check(retry_question in models.prompts[-1] and not app._last_failed_request, "repetição incorreta")
            check(not any("TRECHO ATRASADO" in str(row) for row in app.chat_history), "resposta cancelada reapareceu")
            check(not callbacks, "falha de callback Tk: " + repr(callbacks))

            check(not logger.errors, "erros de controller/Tk: " + repr(logger.errors))
            print("JARVIS REFERENCE UI SMOKE: PASS")
        finally:
            if app is not None:
                models.release.set()
                try:
                    app._orb_worker.close()
                except Exception:
                    pass
                try:
                    app.root.destroy()
                except Exception:
                    pass
                for name in ('experience_engine', 'behavior_memory', 'memory_store'):
                    service = getattr(app, name, None)
                    if service is not None:
                        service.close()
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    main()
