"""Boundary between the new desktop surface and the compatibility runtime."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Message:
    sender: str
    text: str
    mine: bool

@dataclass(frozen=True)
class Snapshot:
    conversation: int
    messages: tuple
    streaming: str
    busy: bool
    listening: bool

class RuntimeBridge:
    def __init__(self, runtime):
        self.runtime = runtime

    def snapshot(self):
        r = self.runtime
        return Snapshot(
            int(r.active_conversation_id),
            tuple(Message(str(m.get("sender", "JARVIS")), str(m.get("message", "")),
                          bool(m.get("is_user", False))) for m in r.chat_history),
            str(r.streaming_buffer or "") if r.streaming_label is not None else "",
            bool(r.is_processing), bool(r.is_listening))

    def send(self, text):
        text = str(text).replace("\x00", "").strip()
        if not text:
            return False
        if len(text) > self.runtime.COMPOSER_MAX_CHARS:
            raise ValueError("A mensagem excede o limite do JARVIS.")
        r = self.runtime
        r._composer_focus_in()
        r.text_input.delete("1.0", "end")
        r.text_input.insert("1.0", text)
        r.send_message()
        return True

    def cancel(self):
        self.runtime._on_voice_interrupt()

    def conversations(self):
        return self.runtime.memory_store.list_conversations(limit=100)

    def new(self):
        return self.runtime._new_conversation()

    def switch(self, conversation_id):
        return self.runtime._switch_conversation(int(conversation_id))

    def show_classic(self):
        self.runtime.root.deiconify()
        self.runtime.root.lift()
        self.runtime.root.focus_force()

    def voice(self):
        self.runtime._toggle_listening()

    def close(self):
        r = self.runtime
        r._exit_requested = True
        r._on_closing()
