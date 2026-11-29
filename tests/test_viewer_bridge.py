"""Pruebas unitarias de `app/viewer_bridge.py` con dobles (T34 / CA-14).

Verifica el ciclo de vida del puente, el canal de comunicación, el mecanismo de
*handshake*, la vía alternativa de inyección directa y la seguridad del escape de JSON
sin necesidad de PySide6.QtWebEngineWidgets ni servidor gráfico.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.viewer_bridge import MAX_DOCUMENT_BYTES, ViewerBridge
from py_bridge import Scene


@pytest.fixture
def bridge(qapp: Any) -> ViewerBridge:
    """Fixture que proporciona una instancia limpia de `ViewerBridge` con QApplication activo."""
    return ViewerBridge()


def test_estado_inicial(bridge: ViewerBridge) -> None:
    """El puente arranca inactivo y sin versión de visor."""
    assert bridge.is_channel_ready is False
    assert bridge.is_fallback is False
    assert bridge.viewer_version == ""
    assert bridge.requestScene() == ""


def test_attach_none_activa_fallback(bridge: ViewerBridge) -> None:
    """`attach(None)` pasa inmediatamente a modo fallback sin fallar (riesgo T6)."""
    avisos: list[str] = []
    estados: list[bool] = []
    bridge.viewerWarning.connect(avisos.append)
    bridge.channelReady.connect(estados.append)

    bridge.attach(None)

    assert bridge.is_fallback is True
    assert bridge.is_channel_ready is True
    assert estados == [False]
    assert any("canal Qt no disponible" in a for a in avisos)


def test_js_runner_recibe_script_escapado(bridge: ViewerBridge) -> None:
    """El script inyectado contiene `v.receiveScene(` y la cadena JSON escapada."""
    scripts: list[str] = []
    bridge.set_js_runner(scripts.append)
    bridge.attach(None)  # Activa modo listo (fallback)

    doc = json.dumps({"schema_version": 1, "mesh": None, "skeleton": None})
    bridge.publish_document(doc)

    assert len(scripts) == 1
    script = scripts[0]
    assert "window.RigViewer" in script
    assert "receiveScene(" in script
    # Afirmar que el JSON va dentro de comillas (cadena literal, no objeto interpolado)
    assert json.dumps(doc) in script


def test_fallback_publica_el_mismo_documento(bridge: ViewerBridge) -> None:
    """CA-14: la vía alternativa de inyección publica exactamente el mismo documento."""
    publicados: list[str] = []
    scripts: list[str] = []
    bridge.scenePublished.connect(publicados.append)
    bridge.set_js_runner(scripts.append)

    # Simular attach sin respuesta de reportReady
    bridge.attach(None)

    doc = json.dumps({"schema_version": 1, "custom_field": "test_ca14"})
    bridge.publish_document(doc)

    assert publicados == [doc]
    assert len(scripts) == 1
    assert json.dumps(doc) in scripts[0]
    assert bridge.requestScene() == doc


def test_handshake_report_ready_vacia_pendiente(bridge: ViewerBridge) -> None:
    """El `reportReady` completa el handshake y envía el documento pendiente."""
    scripts: list[str] = []
    estados: list[tuple[str, str]] = []
    bridge.set_js_runner(scripts.append)
    bridge.viewerState.connect(lambda s, m: estados.append((s, m)))

    # Publicar estando aún desconectado
    doc = json.dumps({"schema_version": 1, "mesh": None})
    bridge.publish_document(doc)
    assert len(scripts) == 0  # No se ha enviado aún
    assert bridge.requestScene() == doc

    # El visor llama a reportReady
    respuesta = bridge.reportReady("viewer-v1.0")

    assert respuesta == "OK"
    assert bridge.is_channel_ready is True
    assert bridge.is_fallback is False
    assert bridge.viewer_version == "viewer-v1.0"
    assert len(scripts) == 1
    assert ("ready", "Visor conectado (viewer-v1.0)") in estados


def test_superar_max_document_bytes_emite_aviso(bridge: ViewerBridge) -> None:
    """Superar 32 MiB emite `viewerWarning` pero publica el documento igual."""
    avisos: list[str] = []
    bridge.viewerWarning.connect(avisos.append)
    bridge.attach(None)

    # Crear un JSON simulado de más de MAX_DOCUMENT_BYTES
    doc_grande = json.dumps({"data": "x" * (MAX_DOCUMENT_BYTES + 100)})
    bridge.publish_document(doc_grande)

    assert any("supera el tamaño recomendado" in a for a in avisos)
    assert bridge.requestScene() == doc_grande


def test_publish_scene_acepta_objeto_scene(bridge: ViewerBridge, escena: Scene) -> None:
    """`publish_scene` serializa el objeto `Scene` y lo transmite."""
    publicados: list[str] = []
    bridge.scenePublished.connect(publicados.append)
    bridge.attach(None)

    bridge.publish_scene(escena)

    assert len(publicados) == 1
    doc_enviado = publicados[0]
    recuperada = Scene.from_json(doc_enviado)
    assert recuperada.to_dict()["schema_version"] == 1


def test_clear_scene_envia_documento_vacio(bridge: ViewerBridge) -> None:
    """`clear_scene` publica `{}` y actualiza `requestScene`."""
    publicados: list[str] = []
    bridge.scenePublished.connect(publicados.append)
    bridge.attach(None)

    bridge.publish_document(json.dumps({"schema_version": 1}))
    bridge.clear_scene()

    assert publicados[-1] == "{}"
    assert bridge.requestScene() == "{}"


def test_slots_de_reporte_y_acuse(bridge: ViewerBridge) -> None:
    """Los slots `reportState`, `reportWarning` y `acknowledgeScene` emiten señales."""
    estados: list[tuple[str, str]] = []
    avisos: list[str] = []
    acuses: list[str] = []

    bridge.viewerState.connect(lambda s, m: estados.append((s, m)))
    bridge.viewerWarning.connect(avisos.append)
    bridge.sceneAcknowledged.connect(acuses.append)

    bridge.reportState("loading", "Cargando vértices")
    bridge.reportWarning("Versión de esquema 2 desconocida")
    bridge.acknowledgeScene("scene_hash_123")

    assert estados == [("loading", "Cargando vértices")]
    assert avisos == ["Versión de esquema 2 desconocida"]
    assert acuses == ["scene_hash_123"]
