import io
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from nova_bridge import RuntimeBridge
from nova_provider import local_chat, validate_model, OLLAMA_URL

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.r=Mock()
        self.r.active_conversation_id=3
        self.r.chat_history=[{"sender":"Você","message":"oi","is_user":True}]
        self.r.streaming_buffer="resposta"
        self.r.is_processing=True
        self.r.is_listening=False
        self.r.COMPOSER_MAX_CHARS=30
        self.b=RuntimeBridge(self.r)
    def test_snapshot(self):
        s=self.b.snapshot()
        self.assertEqual(s.conversation,3)
        self.assertEqual(s.streaming,"resposta")
        self.assertTrue(s.messages[0].mine)
    def test_no_orphan_stream(self):
        self.r.streaming_label=None
        self.assertEqual(self.b.snapshot().streaming,"")
    def test_submit(self):
        self.assertTrue(self.b.send("  olá\x00  "))
        self.r.text_input.insert.assert_called_once_with("1.0","olá")
        self.r.send_message.assert_called_once()
    def test_blank_and_limit(self):
        self.assertFalse(self.b.send("  "))
        with self.assertRaises(ValueError): self.b.send("a"*31)
        self.r.send_message.assert_not_called()
    def test_cancel(self): self.b.cancel(); self.r._on_voice_interrupt.assert_called_once()
    def test_switch(self): self.b.switch("5"); self.r._switch_conversation.assert_called_once_with(5)
    def test_shutdown(self):
        self.b.close()
        self.assertTrue(self.r._exit_requested)
        self.r._on_closing.assert_called_once()

class OllamaTests(unittest.TestCase):
    def opener(self, rows):
        return Mock(return_value=io.BytesIO(b"".join(json.dumps(r).encode()+b"\n" for r in rows)))
    def test_stream(self):
        open_=self.opener([{"message":{"content":"Olá "}},{"message":{"content":"mundo"},"done":True}])
        seen=[]
        answer=local_chat("qwen2.5:3b","oi",[],[],seen.append,opener=open_)
        self.assertEqual(answer,"Olá mundo")
        self.assertEqual(seen,["Olá ","mundo"])
        req=open_.call_args.args[0]
        self.assertEqual(req.full_url,OLLAMA_URL)
        self.assertEqual(json.loads(req.data)["messages"][-1]["content"],"oi")
    def test_history_no_duplicate(self):
        open_=self.opener([{"message":{"content":"ok"},"done":True}])
        local_chat("a","oi",[{"message":"oi","is_user":True}],[],opener=open_)
        self.assertEqual(sum(x["content"]=="oi" for x in json.loads(open_.call_args.args[0].data)["messages"]),1)
    def test_cancellation(self):
        stop=threading.Event();stop.set()
        self.assertEqual(local_chat("a","oi",[],[],stop=stop,opener=self.opener([{"message":{"content":"x"}}])),"")
    def test_missing_done(self):
        with self.assertRaises(RuntimeError): local_chat("a","oi",[],[],opener=self.opener([{"message":{"content":"x"}}]))
    def test_provider_error(self):
        with self.assertRaises(RuntimeError): local_chat("a","oi",[],[],opener=self.opener([{"error":"missing model"}]))
    def test_model_validation(self):
        for name in ["","a b","a\n","x"*161]:
            with self.assertRaises(ValueError):validate_model(name)
        self.assertEqual(validate_model("qwen2.5:3b"),"qwen2.5:3b")

if __name__=="__main__": unittest.main()
