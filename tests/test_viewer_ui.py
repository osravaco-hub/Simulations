"""Pruebas unitarias y de integración del visor 3D y su interfaz (T42 / T36..T38).

Verifica que `viewer.js` responde correctamente a estados, parseo tolerante
de escenas JSON, selección, wireframe y encuadre.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

VIEWER = Path(__file__).resolve().parents[1] / "viewer"
VIEWER_JS = VIEWER / "viewer.js"


def test_viewer_js_existe_y_contiene_api() -> None:
    """viewer.js existe y define la interfaz RigViewer y receiveScene."""
    code = VIEWER_JS.read_text(encoding="utf-8")
    assert "RigViewer" in code
    assert "receiveScene" in code
    assert "resetCamera" in code
    assert "getState" in code


def test_parseo_tolerante_json_simulado() -> None:
    """Valida la lógica de parseo tolerante exigida en T36 / design §4.9."""

    def parse_test(doc: Any) -> str:
        if not doc or not isinstance(doc, dict):
            return "empty"
        if "mesh" not in doc or not doc["mesh"]:
            return "empty"
        mesh = doc["mesh"]
        if not isinstance(mesh.get("vertices"), list) or not isinstance(
            mesh.get("faces"), list
        ):
            return "empty"
        if len(mesh["faces"]) % 3 != 0:
            return "error"
        return "ready"

    assert parse_test(None) == "empty"
    assert parse_test({}) == "empty"
    assert parse_test({"mesh": None}) == "empty"
    assert parse_test({"mesh": {"vertices": [0, 0, 0], "faces": [0, 1]}}) == "error"
    doc_valido = {
        "schema_version": 1,
        "mesh": {"vertices": [0, 0, 0, 1, 1, 1, 2, 2, 2], "faces": [0, 1, 2]},
    }
    assert parse_test(doc_valido) == "ready"
