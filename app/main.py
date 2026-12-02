"""Rig Studio — ventana principal de tres paneles y punto de entrada.

Distribución:

    ┌────────────┬──────────────────────────┬──────────────────┐
    │ Jerarquía  │ Visor 3D (QWebEngineView)│ Rig / Simulación │
    │ (QTree)    │ viewer/index.html        │ (QTabWidget)     │
    └────────────┴──────────────────────────┴──────────────────┘

Uso:
    python -m app.main
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QMainWindow,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from py_bridge import core_status

VIEWER_DIR = Path(__file__).resolve().parents[1] / "viewer"
VIEWER_HTML = VIEWER_DIR / "index.html"

try:  # QtWebEngine vive en PySide6-Addons; si falta, la app sigue arrancando.
    from PySide6.QtWebEngineWidgets import QWebEngineView

    HAS_WEBENGINE = True
except ImportError:  # pragma: no cover - depende de la instalación
    QWebEngineView = None  # type: ignore[assignment]
    HAS_WEBENGINE = False


_STYLE = """
/* Blender 4.x Dark Theme aesthetic: flat headers, subtle slate panels, sharp borders */
QMainWindow {
    background: #1e1e1e;
}
QWidget {
    color: #dfdfdf;
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 11px;
}
/* Panels & Group Boxes (Blender Header style) */
QWidget#panel {
    background: #232323;
    border: 1px solid #181818;
    border-radius: 4px;
}
QLabel#panelTitle {
    color: #aaaaaa;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
    background: #2b2b2b;
    padding: 6px 10px;
    border-top-left-radius: 3px;
    border-top-right-radius: 3px;
    border-bottom: 1px solid #181818;
}
/* Tree view (Outliner style) */
QTreeWidget {
    background: #1d1d1d;
    border: none;
    alternate-background-color: #202020;
    selection-background-color: #385078;
    selection-color: #ffffff;
}
QTreeWidget::item {
    padding: 4px 6px;
    border-bottom: 1px solid #252525;
}
QTreeWidget::item:selected {
    background: #385078;
}
/* Tabs (Blender Editor Tabs style) */
QTabWidget::pane {
    background: #232323;
    border: 1px solid #181818;
    border-radius: 4px;
}
QTabBar::tab {
    background: #2b2b2b;
    color: #8c8c8c;
    padding: 7px 14px;
    border-top: 2px solid transparent;
    border-right: 1px solid #181818;
}
QTabBar::tab:selected {
    background: #232323;
    color: #ffffff;
    border-top: 2px solid #e78c45; /* Blender orange accent */
}
QTabBar::tab:hover {
    color: #bcbcbc;
}
/* Buttons (Blender UI Button style) */
QPushButton {
    background: #323232;
    color: #dfdfdf;
    border: 1px solid #1a1a1a;
    border-radius: 3px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background: #3d3d3d;
    border-color: #555555;
}
QPushButton:pressed {
    background: #e78c45;
    color: #1e1e1e;
    border-color: #d07a35;
}
QPushButton:checked {
    background: #e78c45;
    color: #1e1e1e;
}
/* Inputs & ComboBox */
QComboBox {
    background: #2b2b2b;
    color: #dfdfdf;
    border: 1px solid #1a1a1a;
    border-radius: 3px;
    padding: 4px 8px;
}
QComboBox:hover {
    border-color: #444444;
}
QComboBox QAbstractItemView {
    background: #2b2b2b;
    color: #dfdfdf;
    border: 1px solid #1a1a1a;
    selection-background-color: #385078;
}
/* Headers */
QHeaderView {
    background: #2b2b2b;
}
QHeaderView::section {
    background: #2b2b2b;
    color: #aaaaaa;
    border: none;
    border-right: 1px solid #181818;
    border-bottom: 1px solid #181818;
    padding: 5px 8px;
    font-weight: 600;
}
/* Scrollbars & Splitters */
QSplitter::handle {
    background: #181818;
}
QStatusBar {
    background: #181818;
    color: #8c8c8c;
    border-top: 1px solid #252525;
}
QToolTip {
    background: #2b2b2b;
    color: #dfdfdf;
    border: 1px solid #444444;
    padding: 4px;
}
"""


def _make_panel() -> QWidget:
    """Panel lateral con tarjeta y borde visibles (evita confusión con fondos planos)."""
    panel = QWidget()
    panel.setObjectName("panel")
    return panel


class RigStudioWindow(QMainWindow):
    """Ventana principal con jerarquía, visor 3D y pestañas Rig/Simulación."""

    def __init__(self) -> None:
        super().__init__()
        # El estilo se aplica aquí (no en main()) para que la ventana se vea igual
        # cuando se instancia desde tests, sondas o el shim app/main_window.py.
        self.setStyleSheet(_STYLE)
        self.setWindowTitle("Rig Studio — Rigging & Simulation")
        self.resize(1440, 860)
        self._build_ui()

    # ------------------------------------------------------------------ montaje
    def _build_ui(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_hierarchy_panel())
        splitter.addWidget(self._build_viewport_panel())
        splitter.addWidget(self._build_inspector_panel())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([260, 900, 330])
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)

        # `core_status()` nunca lanza: la ventana arranca aunque falte el núcleo y,
        # si la versión compilada no coincide con el proyecto, el texto ya trae la
        # orden para recompilar (RF-07 / CA-08).
        estado = core_status()
        visor = "WebEngine" if HAS_WEBENGINE else "no disponible"
        self.statusBar().showMessage(f"{estado.detail} · visor: {visor}")
        if estado.stale:
            self.statusBar().setStyleSheet("color: #f7b32b;")

    # 1) Panel izquierdo -------------------------------------------------------
    def _build_hierarchy_panel(self) -> QWidget:
        panel = _make_panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("OUTLINER / JERARQUÍA")
        title.setObjectName("panelTitle")

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Elemento", "Tipo"])
        self._tree.setColumnWidth(0, 150)
        self._tree.setAlternatingRowColors(True)

        scene = QTreeWidgetItem(self._tree, ["Escena", "scene"])
        QTreeWidgetItem(scene, ["Cubo", "mesh"])
        skeleton = QTreeWidgetItem(scene, ["Esqueleto", "skeleton"])
        QTreeWidgetItem(skeleton, ["(sin joints)", "—"])
        scene.setExpanded(True)
        skeleton.setExpanded(True)

        layout.addWidget(title)
        layout.addWidget(self._tree, 1)
        return panel

    # 2) Panel central ---------------------------------------------------------
    def _build_viewport_panel(self) -> QWidget:
        panel = _make_panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel("VISOR 3D VIEWPORT")
        title.setObjectName("panelTitle")

        self._view = self._make_viewer_widget()
        layout.addWidget(title)
        layout.addWidget(self._view, 1)
        return panel

    def _make_viewer_widget(self) -> QWidget:
        if not HAS_WEBENGINE:
            fallback = QTextBrowser()
            fallback.setHtml(
                "<h3>QtWebEngine no está disponible</h3>"
                "<p>Instala los addons de PySide6 para ver el visor:</p>"
                "<pre>pip install PySide6-Addons</pre>"
                f"<p>Mientras tanto puedes abrir <code>{VIEWER_HTML}</code> "
                "en un navegador (el visor no necesita servidor).</p>"
            )
            return fallback

        view = QWebEngineView()
        view.load(QUrl.fromLocalFile(str(VIEWER_HTML)))
        return view

    # 3) Panel derecho ---------------------------------------------------------
    def _build_inspector_panel(self) -> QWidget:
        panel = _make_panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        tabs = QTabWidget()
        tabs.addTab(self._build_rig_tab(), "Rig")
        tabs.addTab(self._build_sim_tab(), "Simulación")
        layout.addWidget(tabs)
        return panel

    def _build_rig_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 14, 12, 14)
        layout.setSpacing(10)

        preset = QComboBox()
        preset.addItems(["Bípedo simple", "Cuadrúpedo", "Caja (box)"])
        preset.setToolTip("Preset de esqueleto objetivo (placeholder)")

        generate = QPushButton("Generar esqueleto")
        generate.setDefault(True)
        # La conexión: señal clicked -> método Python que imprime en consola.
        generate.clicked.connect(self.on_generate_skeleton)

        frame = QPushButton("Encuadrar visor")
        frame.setToolTip("Llama a window.RigViewer.resetCamera() dentro del visor")
        frame.clicked.connect(self.on_frame_viewer)

        layout.addWidget(QLabel("Preset de esqueleto:"))
        layout.addWidget(preset)
        layout.addWidget(generate)
        layout.addWidget(frame)
        layout.addStretch(1)
        layout.addWidget(QLabel("Fase actual: esqueleto sin lógica de rigging."))
        return tab

    def _build_sim_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 14, 12, 14)
        layout.setSpacing(10)

        start = QPushButton("▶ Iniciar simulación")
        start.clicked.connect(self.on_start_simulation)

        self._pause_button = QPushButton("⏸ Pausar visor")
        self._pause_button.setCheckable(True)
        # Signal clicked(bool checked) -> slot con parámetro bool.
        self._pause_button.clicked.connect(self.on_pause_toggled)

        layout.addWidget(start)
        layout.addWidget(self._pause_button)
        layout.addStretch(1)
        layout.addWidget(
            QLabel("Δt = 1/60 s · gravedad = −9.81 m/s²\n(placeholder: sin solver todavía)")
        )
        return tab

    # ------------------------------------------------------------------- slots
    @Slot()
    def on_generate_skeleton(self) -> None:
        """Demo mínima: solo imprime en la consola del proceso."""
        print("[rig] Generar esqueleto solicitado (demo, sin lógica todavía)")
        self.statusBar().showMessage("Rig · generar esqueleto (demo)")

    @Slot()
    def on_start_simulation(self) -> None:
        print("[sim] Iniciar simulación solicitado (demo, sin lógica todavía)")
        self.statusBar().showMessage("Simulación · iniciar (demo)")

    @Slot(bool)
    def on_pause_toggled(self, checked: bool) -> None:
        print(f"[sim] visor pausado = {checked}")
        valor_js = str(checked).lower()
        self._run_in_viewer(f"window.RigViewer && window.RigViewer.setPaused({valor_js});")
        self.statusBar().showMessage("Visor pausado" if checked else "Visor reanudado")

    @Slot()
    def on_frame_viewer(self) -> None:
        print("[viewer] resetCamera()")
        self._run_in_viewer("window.RigViewer && window.RigViewer.resetCamera();")

    # ------------------------------------------------------- Python -> JavaScript
    def _run_in_viewer(self, script: str) -> None:
        """Ejecuta JS en el visor (vía QtWebEngine). No-op si no hay WebEngine."""
        if not HAS_WEBENGINE:
            return
        page = self._view.page()
        page.runJavaScript(script, lambda result: None)


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Rig Studio")
    app.setOrganizationName("RigStudio")

    window = RigStudioWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
