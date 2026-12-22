"""JARVIS Nova: original Qt frontend over a bounded compatibility adapter."""
from html import escape
import sys
from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QTextBrowser, QPlainTextEdit,
    QFrame, QComboBox, QLineEdit, QMessageBox, QSizePolicy
)
from nova_bridge import RuntimeBridge

STYLE = """
QWidget { background:#0B101A; color:#E9EFF7; font-family:'Segoe UI'; font-size:14px; }
QFrame#rail { background:#101827; border:1px solid #243146; border-radius:15px; }
QFrame#card { background:#111B2A; border:1px solid #26364B; border-radius:14px; }
QLabel#brand {font-size:24px;font-weight:700;letter-spacing:2px;color:#F2F6FC;}
QLabel#caption {color:#93A5BC;font-size:12px;}
QLabel#title {font-size:23px;font-weight:600;}
QLabel#section {font-size:13px;font-weight:600;color:#A5B6CA;}
QLabel#status {color:#79E3D5;font-weight:600;}
QPushButton {border:1px solid #30445D;border-radius:9px;background:#18263A;padding:10px 13px;text-align:left;}
QPushButton:hover {background:#253A52;border-color:#73D8E9;}
QPushButton:disabled {color:#64748B;background:#101827;border-color:#203044;}
QPushButton#primary {background:#63D9D2;color:#08212C;font-weight:700;border:0;text-align:center;}
QPushButton#primary:hover {background:#9CF4EC;}
QListWidget {border:0;background:transparent;outline:0;}
QListWidget::item {padding:10px 6px;border-radius:7px;color:#A9B9CC;}
QListWidget::item:selected {background:#22354B;color:#FFFFFF;}
QListWidget::item:hover {background:#1B2A3B;}
QTextBrowser {border:0;background:#101827;padding:12px;}
QPlainTextEdit,QLineEdit,QComboBox {border:1px solid #30445D;border-radius:8px;background:#0B1422;padding:8px;selection-background-color:#367489;}
QComboBox QAbstractItemView {background:#172637;color:#E9EFF7;selection-background-color:#367489;}
QScrollBar:vertical {width:9px;background:#111B2A;}
QScrollBar::handle:vertical {min-height:24px;background:#3A526A;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;}
"""

class Composer(QPlainTextEdit):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.callback()
            return
        super().keyPressEvent(event)

def label(text, name=""):
    result = QLabel(text)
    if name: result.setObjectName(name)
    result.setWordWrap(True)
    return result

def button(text, callback, primary=False):
    b = QPushButton(text)
    if primary: b.setObjectName("primary")
    b.clicked.connect(callback)
    return b

def card():
    frame=QFrame()
    frame.setObjectName("card")
    layout=QVBoxLayout(frame)
    layout.setContentsMargins(16,16,16,16)
    layout.setSpacing(10)
    return frame,layout

class NovaWindow(QMainWindow):
    def __init__(self, runtime):
        super().__init__()
        self.runtime=runtime
        self.bridge=RuntimeBridge(runtime)
        self.settings=QSettings("JARVIS Desktop", "Nova")
        self.last_snapshot=None
        self.last_conversations=None
        self.setWindowTitle("JARVIS Nova — assistente pessoal")
        self.setMinimumSize(860,590)
        self.resize(1190,760)
        self.setStyleSheet(STYLE)
        central=QWidget()
        self.setCentralWidget(central)
        base=QHBoxLayout(central)
        base.setContentsMargins(16,16,16,16)
        base.setSpacing(14)

        rail=QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(232)
        side=QVBoxLayout(rail)
        side.setContentsMargins(14,18,14,14)
        side.setSpacing(12)
        side.addWidget(label("JARVIS", "brand"))
        side.addWidget(label("Assistente pessoal", "caption"))
        self.new_button=button("+  Nova conversa", self.new, True)
        side.addWidget(self.new_button)
        side.addWidget(label("Conversas", "section"))
        self.search=QLineEdit()
        self.search.setPlaceholderText("Buscar conversas")
        self.search.textChanged.connect(self.filter_conversations)
        side.addWidget(self.search)
        self.conversations=QListWidget()
        self.conversations.itemClicked.connect(self.switch)
        side.addWidget(self.conversations, 1)
        side.addWidget(button("Configurações Gemini", lambda: self.classic_action("_open_api_settings")))
        side.addWidget(button("Diagnóstico", lambda: self.classic_action("_open_diagnostic_panel")))
        side.addWidget(button("Painel legado completo", self.bridge.show_classic))
        side.addWidget(label("v2.0 • compatibilidade", "caption"))
        base.addWidget(rail)

        middle=QVBoxLayout()
        middle.setSpacing(12)
        header=QHBoxLayout()
        titles=QVBoxLayout()
        titles.addWidget(label("Central de comando", "title"))
        titles.addWidget(label("Converse ou dê uma instrução", "caption"))
        header.addLayout(titles,1)
        self.status=label("●  Pronto", "status")
        header.addWidget(self.status)
        middle.addLayout(header)
        self.chat=QTextBrowser()
        self.chat.setOpenExternalLinks(False)
        self.chat.setOpenLinks(False)
        self.chat.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        middle.addWidget(self.chat, 1)

        quick=QHBoxLayout()
        for title, prompt in [("Sistema","Como está meu sistema?"),("Lembretes","Mostre meus lembretes"),("Rotinas","Liste minhas rotinas")]:
            quick.addWidget(button(title, lambda checked=False, p=prompt: self.submit(p)))
        middle.addLayout(quick)
        composer_box, composer_layout=card()
        self.composer=Composer(self.submit)
        self.composer.setPlaceholderText("Digite uma mensagem ao JARVIS…")
        self.composer.setFixedHeight(85)
        composer_layout.addWidget(self.composer)
        actions=QHBoxLayout()
        actions.addWidget(label("Enter para enviar  •  Shift+Enter para quebrar linha", "caption"),1)
        self.stop_button=button("Parar", self.bridge.cancel)
        self.mic_button=button("Microfone", self.bridge.voice)
        self.send_button=button("Enviar  →", self.submit, True)
        actions.addWidget(self.stop_button)
        actions.addWidget(self.mic_button)
        actions.addWidget(self.send_button)
        composer_layout.addLayout(actions)
        middle.addWidget(composer_box)
        base.addLayout(middle,1)

        right=QVBoxLayout()
        right.setSpacing(12)
        panel,p=card()
        panel.setFixedWidth(220)
        p.addWidget(label("Inteligência", "section"))
        self.provider=QComboBox()
        self.provider.addItem("Gemini (nuvem)","gemini")
        self.provider.addItem("Ollama (local)","ollama")
        self.provider.setCurrentIndex(1 if self.settings.value("provider","gemini")=="ollama" else 0)
        p.addWidget(self.provider)
        self.model=QLineEdit(str(self.settings.value("model","qwen2.5:3b")))
        self.model.setPlaceholderText("Modelo instalado")
        p.addWidget(self.model)
        self.apply_btn=button("Aplicar provedor", self.apply_provider)
        p.addWidget(self.apply_btn)
        self.provider_note=label("", "caption")
        p.addWidget(self.provider_note)
        right.addWidget(panel)
        panel,p=card()
        panel.setFixedWidth(220)
        p.addWidget(label("Acesso rápido", "section"))
        p.addWidget(button("Controle do PC", lambda: self.classic_action("_open_quick_control_panel", None)))
        p.addWidget(button("Modo voz visual", lambda: self.classic_action("_toggle_voice_visual_mode")))
        p.addWidget(button("Ajuda e recursos", self.bridge.show_classic))
        right.addWidget(panel)
        right.addStretch(1)
        base.addLayout(right)
        self.apply_provider(show_error=False)
        self.provider.currentIndexChanged.connect(self.provider_visibility)
        self.provider_visibility()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(90)
        self.tick()

    def provider_visibility(self):
        self.model.setEnabled(self.provider.currentData()=="ollama")

    def apply_provider(self, checked=False, show_error=True):
        try:
            if self.runtime.is_processing:
                raise ValueError("Aguarde ou interrompa o turno antes de trocar de provedor.")
            p=self.provider.currentData()
            self.runtime.core.select_provider(p, self.model.text())
            self.settings.setValue("provider",p)
            self.settings.setValue("model",self.model.text().strip())
            self.provider_note.setText("IA local • requer Ollama e o modelo instalado." if p=="ollama" else "IA na nuvem • requer chave Gemini.")
        except Exception as exc:
            self.provider_note.setText(str(exc))
            if show_error: QMessageBox.warning(self,"Provedor",str(exc))

    def classic_action(self, method, *args):
        self.bridge.show_classic()
        getattr(self.runtime,method)(*args)

    def submit(self, text=None):
        if not isinstance(text,str): text=self.composer.toPlainText()
        try:
            if self.bridge.send(text):
                self.composer.clear()
                self.composer.setFocus()
        except ValueError as exc:
            QMessageBox.warning(self,"Mensagem",str(exc))

    def new(self):
        if not self.runtime.is_processing:
            self.bridge.new()
            self.composer.setFocus()

    def switch(self, item):
        if not self.runtime.is_processing:
            self.bridge.switch(item.data(Qt.ItemDataRole.UserRole))
        else:
            self.last_conversations=None

    def filter_conversations(self):
        q=self.search.text().casefold()
        for i in range(self.conversations.count()):
            item=self.conversations.item(i)
            item.setHidden(q not in item.text().casefold())

    def tick(self):
        try:
            self.runtime.root.update()
            if not self.runtime.root.winfo_exists():
                self.timer.stop()
                QApplication.instance().quit()
                return
        except Exception:
            self.timer.stop()
            QApplication.instance().quit()
            return
        snapshot=self.bridge.snapshot()
        self.status.setText("●  Respondendo" if snapshot.busy else ("●  Ouvindo" if snapshot.listening else "●  Pronto"))
        self.stop_button.setEnabled(snapshot.busy or snapshot.listening)
        self.new_button.setEnabled(not snapshot.busy)
        self.apply_btn.setEnabled(not snapshot.busy)
        self.mic_button.setText("Parar microfone" if snapshot.listening else "Microfone")
        if snapshot != self.last_snapshot:
            scroll=self.chat.verticalScrollBar()
            old=scroll.value()
            follow=scroll.maximum()-old<60 or self.last_snapshot is None or self.last_snapshot.conversation!=snapshot.conversation
            rows=[]
            for m in snapshot.messages:
                rows.append(self.message_html(m.sender,m.text,m.mine))
            if snapshot.streaming:
                rows.append(self.message_html("JARVIS",snapshot.streaming,False))
            self.chat.setHtml("<body style='color:#E9EFF7;font-family:Segoe UI;font-size:14px'>"+"".join(rows)+"</body>")
            scroll.setValue(scroll.maximum() if follow else min(old,scroll.maximum()))
            self.last_snapshot=snapshot
        records=self.bridge.conversations()
        key=(snapshot.conversation,tuple((r["id"],r["title"]) for r in records))
        if key!=self.last_conversations:
            self.conversations.clear()
            for r in records:
                item=QListWidgetItem(str(r["title"]))
                item.setData(Qt.ItemDataRole.UserRole,int(r["id"]))
                self.conversations.addItem(item)
                if int(r["id"])==snapshot.conversation: self.conversations.setCurrentItem(item)
            self.filter_conversations()
            self.last_conversations=key

    @staticmethod
    def message_html(sender,text,mine):
        color="#79E3D5" if not mine else "#B9CAFF"
        background="#162B3F" if mine else "#182435"
        safe=escape(text).replace("\n","<br>")
        return f"<p style='color:{color};font-weight:600;margin:14px 0 4px'>{escape(sender)}</p><table cellspacing='0' cellpadding='13' width='100%' style='background-color:{background};color:#E9EFF7'><tr><td>{safe}</td></tr></table><br>"

    def closeEvent(self,event):
        self.timer.stop()
        self.bridge.close()
        try: exists=self.runtime.root.winfo_exists()
        except Exception: exists=False
        if exists:
            self.timer.start()
            event.ignore()
        else: event.accept()

def run_nova(runtime):
    app=QApplication.instance() or QApplication(sys.argv[:1])
    runtime.root.withdraw()
    window=NovaWindow(runtime)
    window.show()
    app.exec()
