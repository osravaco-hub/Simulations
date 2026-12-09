"""Pruebas unitarias y de integración de `app/workers.py` (T40 / CA-25..CA-28).

Verifica que las tareas asíncronas no bloquean el hilo de UI, se repinta la ventana,
se cancelan en menos de 500 ms y los fallos se comunican mediante señales sin excepción.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

pytest.importorskip("pytestqt", reason="pytest-qt no está instalado")
pytest.importorskip("PySide6.QtWidgets", reason="PySide6 no está instalado")

from PySide6.QtCore import QTimer

from app.workers import (
    TaskRunner,
    WorkerContext,
    compute_mesh_stats,
    load_example_scene,
)
from py_bridge import MeshStats, Scene


class _DummyCtx(WorkerContext):
    def __init__(self) -> None:
        pass

    def status(self, message: str) -> None:
        pass

    def progress(self, value: float) -> None:
        pass

    def check_cancelled(self) -> None:
        pass


def test_task_runner_inicial(qtbot: Any) -> None:
    """TaskRunner arranca inactivo (`is_busy == False`)."""
    runner = TaskRunner()
    assert runner.is_busy is False


def test_operacion_asincrona_ejecuta_y_termina(qtbot: Any) -> None:
    """Una tarea asíncrona emite started, finished, done y cambia busyChanged (CA-25)."""
    runner = TaskRunner()
    resultados: list[Any] = []
    estados_busy: list[bool] = []

    runner.busyChanged.connect(estados_busy.append)
    task = runner.run_task(load_example_scene)
    task.signals.finished.connect(resultados.append)

    qtbot.waitUntil(lambda: len(resultados) > 0, timeout=5000)

    assert len(resultados) == 1
    assert isinstance(resultados[0], Scene)
    assert estados_busy == [True, False]


def test_compute_mesh_stats_worker(qtbot: Any) -> None:
    """Calcula estadísticas de malla en worker thread de forma segura."""
    runner = TaskRunner()
    scene = load_example_scene(_DummyCtx())

    resultados: list[Any] = []
    task = runner.run_task(lambda ctx: compute_mesh_stats(scene, ctx))
    task.signals.finished.connect(resultados.append)

    qtbot.waitUntil(lambda: len(resultados) > 0, timeout=5000)

    assert len(resultados) == 1
    assert isinstance(resultados[0], MeshStats)
    assert resultados[0].vertex_count == 8
    assert resultados[0].face_count == 12


def test_operacion_falla_emite_failed(qtbot: Any) -> None:
    """CA-28: una función que lanza excepción emite `failed` con mensaje y `done`."""
    runner = TaskRunner()
    errores: list[str] = []

    def tarea_rota(ctx: Any) -> None:
        raise ValueError("error simulado de prueba")

    task = runner.run_task(tarea_rota)
    task.signals.failed.connect(errores.append)

    qtbot.waitUntil(lambda: len(errores) > 0, timeout=5000)

    assert len(errores) == 1
    assert "error simulado" in errores[0]
    assert runner.is_busy is False


def test_cancelacion_en_menos_de_500_ms(qtbot: Any) -> None:
    """CA-27: cancelar una tarea cooperativa emite `cancelled` rápidamente."""
    runner = TaskRunner()
    cancelados: list[bool] = []

    def tarea_larga(ctx: Any) -> None:
        for _ in range(50):
            ctx.check_cancelled()
            time.sleep(0.05)

    task = runner.run_task(tarea_larga)
    task.signals.cancelled.connect(lambda: cancelados.append(True))

    QTimer.singleShot(50, runner.cancel_current)

    start_time = time.time()
    qtbot.waitUntil(lambda: len(cancelados) > 0, timeout=3000)
    elapsed = time.time() - start_time

    assert len(cancelados) == 1
    assert elapsed < 0.5, f"La cancelación tardó {elapsed:.3f}s (> 500 ms)"
    assert runner.is_busy is False


def test_no_bloqueo_hilo_ui_heartbeat(qtbot: Any) -> None:
    """CA-25: un QTimer de 10ms sigue disparando mientras la tarea pesada corre."""
    runner = TaskRunner()
    ticks = 0

    def heartbeat() -> None:
        nonlocal ticks
        ticks += 1

    timer = QTimer()
    timer.timeout.connect(heartbeat)
    timer.start(10)

    def tarea_pesada(ctx: Any) -> None:
        time.sleep(0.15)
        return "ok"

    runner.run_task(tarea_pesada)
    qtbot.waitUntil(lambda: not runner.is_busy, timeout=5000)
    timer.stop()

    assert ticks >= 2, f"El hilo de UI se bloqueó (solo {ticks} ticks de QTimer)"
