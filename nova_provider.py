"""Optional localhost-only conversational provider. Tools remain in the old safety router."""
import json
import re
import threading
import urllib.request
import urllib.error

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
_MODEL = re.compile(r"[a-zA-Z0-9._:/-]{1,160}\Z")

def validate_model(model):
    model = str(model)
    if any(c in model for c in "\r\n\x00"):
        raise ValueError("Nome do modelo inválido.")
    model = model.strip()
    if not _MODEL.fullmatch(model):
        raise ValueError("Informe um nome de modelo Ollama válido.")
    return model

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def local_chat(model, message, history, memories, on_chunk=None, stop=None, opener=None):
    """NDJSON streaming without automatic cloud fallback or executable tool calls."""
    model = validate_model(model)
    rows = [{"role":"system","content":"Você é JARVIS, assistente pessoal em português do Brasil. Não afirme ter executado ações no computador. Responda ao usuário."}]
    if memories:
        rows.append({"role":"system","content":"Memórias locais relevantes:\n" + "\n".join(map(str,memories[:6]))[:5000]})
    for row in history[-10:]:
        text = str(row.get("message", row.get("content", "")))
        if text and not row.get("is_system"):
            rows.append({"role":"user" if row.get("is_user") else "assistant","content":text[:12000]})
    if not (rows[-1]["role"] == "user" and rows[-1]["content"] == message):
        rows.append({"role":"user","content":message})
    req = urllib.request.Request(OLLAMA_URL, data=json.dumps({"model":model,"messages":rows,"stream":True}).encode(), headers={"Content-Type":"application/json"}, method="POST")
    # Disable system proxies to ensure selected local conversations stay local.
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open
    chunks = []
    done = False
    with opener(req, timeout=30) as response:
        for line in response:
            if (stop and stop.is_set()) or (callable(getattr(on_chunk, "is_current", None)) and not on_chunk.is_current()):
                return ""
            if not line.strip(): continue
            item = json.loads(line)
            if item.get("error"): raise RuntimeError(str(item["error"])[:250])
            chunk = str((item.get("message") or {}).get("content") or "")
            if chunk:
                chunks.append(chunk)
                if on_chunk: on_chunk(chunk)
            if item.get("done"):
                done = True
                break
    if not done or not chunks:
        raise RuntimeError("Ollama encerrou a resposta antes de concluí-la.")
    return "".join(chunks)

def create_core(logger):
    from core import JarvisCore, ChatFailure
    class NovaCore(JarvisCore):
        def __init__(self, logger):
            super().__init__(logger)
            self.provider = "gemini"
            self.local_model = "qwen2.5:3b"
            self._local_stop = threading.Event()

        def select_provider(self, provider, model):
            if provider not in {"gemini","ollama"}: raise ValueError("Provedor inválido.")
            self.local_model = validate_model(model)
            self.provider = provider

        def is_available(self):
            return self.provider == "ollama" or super().is_available()

        def has_auth_error(self):
            return False if self.provider == "ollama" else super().has_auth_error()

        def cancel_active_response(self, reason="cancelado"):
            self._local_stop.set()
            return super().cancel_active_response(reason)

        def process_message_stream(self, message, conversation_history, memories,
                                   system_commands_info="", on_chunk=None, _remote_retry=False,
                                   speaker_name="", source="text"):
            if self.provider != "ollama":
                return super().process_message_stream(message, conversation_history, memories,
                    system_commands_info, on_chunk, _remote_retry, speaker_name, source)
            instant = self._instant_conversation_response(message, speaker_name, conversation_history)
            if instant:
                if on_chunk: on_chunk(instant)
                return instant
            if callable(getattr(on_chunk,"is_current",None)) and not on_chunk.is_current():
                return ""
            self._local_stop.set()
            stop = self._local_stop = threading.Event()
            try:
                return local_chat(self.local_model, message, conversation_history, memories, on_chunk, stop)
            except (OSError, RuntimeError, ValueError) as exc:
                if stop.is_set(): return ""
                return ChatFailure("Ollama local não respondeu. Confira se está aberto e se o modelo está instalado. " + str(exc)[:170])
    return NovaCore(logger)
