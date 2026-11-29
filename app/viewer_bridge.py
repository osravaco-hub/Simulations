"""Puente de comunicación entre la UI de PySide6 y el visor HTML/JS

(`app/viewer_bridge.py`, T33).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

if TYPE_CHECKING:
    from PySide6.QtWebEngineWidgets import QWebEngineView

#: Tiempo límite para esperar el `reportReady` del visor antes de pasar a fallback.
HANDSHAKE_TIMEOUT_MS = 1500

#: Límite de tamaño de documento (32 MiB) antes de emitir un aviso no fatal.
MAX_DOCUMENT_BYTES = 32 * 1024 * 1024


class ViewerBridge(QObject):
    """Objeto publicado en `QWebChannel` y gestor de comunicación con el visor."""

    #: Señales hacia la UI o pruebas
    sceneChanged = Signal(str)          # Documento JSON listo para publicar
    scenePublished = Signal(str)        # Documento efectivamente enviado al visor
    sceneAcknowledged = Signal(str)     # Acuse de recibo del visor con id/hash
    channelReady = Signal(bool)  # True si el canal Qt está activo, False si en fallback
    viewerState = Signal(str, str)  # (estado, mensaje) - estados: empty/loading/ready/error/warning
    viewerWarning = Signal(str)  # Aviso no fatal (p. ej. schema_version mayor o límite de tamaño)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._view: QWebEngineView | None = None
        self._channel: Any | None = None
        self._js_runner: Callable[[str], None] | None = None
        self._is_ready: bool = False
        self._is_fallback: bool = False
        self._pending_document: str = ""
        self._last_published: str = ""
        self._viewer_version: str = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_handshake_timeout)

    @property
    def is_channel_ready(self) -> bool:
        return self._is_ready

    @property
    def is_fallback(self) -> bool:
        return self._is_fallback

    @property
    def viewer_version(self) -> str:
        return self._viewer_version

    def set_js_runner(self, runner: Callable[[str], None] | None) -> None:
        """Establece un inyector de JS personalizado (usado en pruebas unitarias con dobles)."""
        self._js_runner = runner

    def attach(self, view: QWebEngineView | None) -> None:
        """Conecta el puente a un `QWebEngineView` o activa el fallback inmediato si es `None`."""
        self.detach()
        self._view = view

        if view is None:
            self._enter_fallback("vista no disponible (fallback inmediato)")
            return

        try:
            from PySide6.QtWebChannel import QWebChannel

            self._channel = QWebChannel(view.page())
            view.page().setWebChannel(self._channel)
            self._channel.registerObject("bridge", self)
        except (ImportError, RuntimeError):
            self._enter_fallback("QWebChannel no disponible en este entorno")
            return

        self._is_ready = False
        self._is_fallback = False
        self._timer.start(HANDSHAKE_TIMEOUT_MS)

    def detach(self) -> None:
        """Limpia el canal y detiene temporizadores."""
        self._timer.stop()
        if self._channel is not None and self._view is not None:
            try:
                self._view.page().setWebChannel(None)
            except RuntimeError:
                pass
        self._channel = None
        self._view = None
        self._is_ready = False
        self._is_fallback = False

    def publish_document(self, json_doc: str) -> None:
        """Publica un documento JSON de escena al visor.

        Si el documento supera `MAX_DOCUMENT_BYTES`, emite un aviso no fatal.
        Si el canal está en fallback o listo, envía el documento inmediatamente.
        Si el visor aún está en handshake, lo guarda como pendiente.
        """
        if not json_doc:
            self.clear_scene()
            return

        if len(json_doc.encode("utf-8")) > MAX_DOCUMENT_BYTES:
            self.viewerWarning.emit(
                f"El documento supera el tamaño recomendado ({len(json_doc) // 1024 // 1024} MiB)"
            )

        self._pending_document = json_doc
        self.sceneChanged.emit(json_doc)

        if self._is_ready or self._is_fallback:
            self._flush_pending()

    def publish_scene(self, scene: Any) -> None:
        """Publica un objeto `Scene` serializándolo a JSON."""
        if hasattr(scene, "to_json"):
            self.publish_document(scene.to_json())
        else:
            raise TypeError("Se esperaba un objeto Scene con método to_json()")

    def clear_scene(self) -> None:
        """Limpia la escena del visor."""
        self._pending_document = "{}"
        self.sceneChanged.emit("{}")
        if self._is_ready or self._is_fallback:
            self._flush_pending()

    def _flush_pending(self) -> None:
        doc = self._pending_document
        if not doc:
            doc = "{}"
        self._last_published = doc
        self._pending_document = ""

        # Envío seguro: escapar el JSON como cadena literal de JavaScript
        # para que window.RigViewer.receiveScene(jsonString) lo reciba íntegro.
        safe_literal = json.dumps(doc)
        script = (
            "(function(){"
            "var v=window.RigViewer;"
            "if(v&&v.receiveScene){v.receiveScene("
            f"{safe_literal}"
            ");}"
            "})();"
        )

        self._run_js(script)
        self.scenePublished.emit(doc)

    def _run_js(self, script: str) -> None:
        if self._js_runner is not None:
            self._js_runner(script)
        elif self._view is not None:
            try:
                self._view.page().runJavaScript(script)
            except RuntimeError:
                pass

    def _enter_fallback(self, motivo: str) -> None:
        self._timer.stop()
        self._is_fallback = True
        self._is_ready = True
        self.channelReady.emit(False)
        self.viewerWarning.emit(f"canal Qt no disponible ({motivo}): usando inyección directa")
        if self._pending_document:
            self._flush_pending()

    def _on_handshake_timeout(self) -> None:
        if not self._is_ready:
            self._enter_fallback("timeout de handshake (reportReady no recibido)")

    # Slots expuestos al visor por QWebChannel (y utilizables en Python)
    @Slot(result=str)
    def requestScene(self) -> str:
        """El visor solicita la escena actual tras el handshake."""
        return self._last_published or self._pending_document

    @Slot(str)
    def reportReady(self, version: str = "viewer-v1") -> str:
        """El visor notifica que está cargado y listo (handshake)."""
        self._timer.stop()
        self._viewer_version = version
        self._is_ready = True
        self._is_fallback = False
        self.channelReady.emit(True)
        self.viewerState.emit("ready", f"Visor conectado ({version})")
        if self._pending_document:
            self._flush_pending()
        return "OK"

    @Slot(str, str)
    def reportState(self, state: str, message: str) -> None:
        """El visor notifica cambio de estado interno."""
        self.viewerState.emit(state, message)

    @Slot(str)
    def reportWarning(self, message: str) -> None:
        """El visor emite un aviso no fatal."""
        self.viewerWarning.emit(message)

    @Slot(str)
    def acknowledgeScene(self, scene_id: str) -> None:
        """El visor acusa recibo de la escena renderizada."""
        self.sceneAcknowledged.emit(scene_id)
