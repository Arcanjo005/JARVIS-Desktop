"""Qt smoke test for Windows CI. Offline runtime fixture; no network or hardware actions."""
import os
import unittest
from unittest.mock import Mock
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PySide6.QtWidgets import QApplication
    from nova_ui import NovaWindow
except ImportError:
    QApplication=None

@unittest.skipIf(QApplication is None,"PySide6 não instalado")
class NovaQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        r=self.r=Mock()
        r.active_conversation_id=1
        r.chat_history=[{"sender":"Você","message":"<unsafe>","is_user":True}]
        r.streaming_buffer=""
        r.streaming_label=None
        r.is_processing=False
        r.is_listening=False
        r.COMPOSER_MAX_CHARS=16000
        r.memory_store.list_conversations.return_value=[{"id":1,"title":"Teste"}]
        self.window=NovaWindow(r)
        self.window.timer.stop()
        self.window.show()
        self.app.processEvents()
    def tearDown(self):
        self.window.timer.stop()
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()
    def test_initial_ui_and_history(self):
        self.assertIn("<unsafe>",self.window.chat.toPlainText())
        self.assertEqual(self.window.conversations.count(),1)
        self.assertTrue(self.window.composer.isVisible())
    def test_send_and_stream(self):
        self.window.composer.setPlainText("olá")
        self.window.submit()
        self.r.send_message.assert_called_once()
        self.assertEqual(self.window.composer.toPlainText(),"")
        self.r.streaming_label=object()
        self.r.streaming_buffer="Resposta parcial"
        self.r.is_processing=True
        self.window.tick()
        self.assertIn("Resposta parcial",self.window.chat.toPlainText())
        self.assertTrue(self.window.stop_button.isEnabled())
        self.assertFalse(self.window.new_button.isEnabled())
    def test_provider(self):
        self.window.provider.setCurrentIndex(1)
        self.window.model.setText("qwen2.5:3b")
        self.window.apply_provider()
        self.r.core.select_provider.assert_called_with("ollama","qwen2.5:3b")
