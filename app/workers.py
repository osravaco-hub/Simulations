"""Gestión de tareas asíncronas en segundo plano (`app/workers.py`, T39).

Responsabilidades:
- Proporcionar `TaskRunner` y `CancellableTask` sobre `QThreadPool` (máx. 2 hilos)
  para evitar el bloqueo del hilo de UI durante operaciones pesadas (RF-24, RF-25).
- Ofrecer cancelación cooperativa thread-safe (`WorkerContext.check_cancelled`).
- Definir operaciones puras: `load_example_scene`, `compute_mesh_stats`,
  `prepare_document`, `load_mesh_statistics`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from py_bridge import Scene, scene_from_numpy


class CancelledError(Exception):
    """Excepción lanzada cuando una tarea cooperativa es cancelada."""


class WorkerSignals(QObject):
    """Señales emitidas por el ciclo de vida de una `CancellableTask`."""

    started = Signal()
    finished = Signal(object)
    cancelled = Signal()
    failed = Signal(str)
    progress = Signal(float)  # 0.0 .. 1.0
    status = Signal(str)
    done = Signal()


class WorkerContext:
    """Contexto cooperativo pasado a la función ejecutada en segundo plano."""

    def __init__(self, cancel_event: threading.Event, signals: WorkerSignals) -> None:
        self._cancel_event = cancel_event
        self._signals = signals
        self._last_progress = -1.0

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def check_cancelled(self) -> None:
        """Comprueba si se solicitó cancelación y lanza `CancelledError`."""
        if self._cancel_event.is_set():
            raise CancelledError("Operación cancelada por el usuario")

    def progress(self, value: float) -> None:
        """Emite progreso en `[0.0, 1.0]`, limitando a 100 emisiones para evitar saturar la UI."""
        self.check_cancelled()
        clamped = max(0.0, min(1.0, float(value)))
        if abs(clamped - self._last_progress) >= 0.01 or clamped in (0.0, 1.0):
            self._last_progress = clamped
            self._signals.progress.emit(clamped)

    def indeterminate(self) -> None:
        """Emite estado indeterminado (-1.0)."""
        self.check_cancelled()
        self._signals.progress.emit(-1.0)

    def status(self, message: str) -> None:
        """Emite mensaje informativo de estado."""
        self.check_cancelled()
        self._signals.status.emit(message)


class CancellableTask(QRunnable):
    """Encapsula una función cancelable para su ejecución en `QThreadPool`."""

    def __init__(self, fn: Callable[[WorkerContext], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = WorkerSignals()
        self._cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        """Solicita la cancelación thread-safe de la tarea."""
        self._cancel_event.set()

    def run(self) -> None:
        """Ejecuta la tarea y emite señales sin propagar excepciones al hilo principal."""
        self.signals.started.emit()
        ctx = WorkerContext(self._cancel_event, self.signals)

        try:
            if ctx.is_cancelled:
                raise CancelledError("Cancelado antes de iniciar")

            result = self.fn(ctx)

            if ctx.is_cancelled:
                raise CancelledError("Cancelado durante el procesamiento")

            self.signals.finished.emit(result)
        except CancelledError:
            self.signals.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(str(exc))
        finally:
            self.signals.done.emit()


class TaskRunner(QObject):
    """Gestor de tareas en segundo plano sobre `QThreadPool` con capacidad de cancelación."""

    busyChanged = Signal(bool)

    def __init__(self, parent: QObject | None = None, max_threads: int = 2) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max_threads)
        self._current_task: CancellableTask | None = None
        self._active_tasks: int = 0

    @property
    def is_busy(self) -> bool:
        return self._active_tasks > 0

    def run_task(self, fn: Callable[[WorkerContext], Any]) -> CancellableTask:
        """Crea y ejecuta una tarea en el pool."""
        task = CancellableTask(fn)
        self._current_task = task

        self._active_tasks += 1
        if self._active_tasks == 1:
            self.busyChanged.emit(True)

        def _on_done() -> None:
            self._active_tasks = max(0, self._active_tasks - 1)
            if self._active_tasks == 0:
                self.busyChanged.emit(False)
            if self._current_task is task:
                self._current_task = None

        task.signals.done.connect(_on_done)
        self._pool.start(task)
        return task

    def cancel_current(self) -> None:
        """Cancela la tarea actual si existe."""
        if self._current_task is not None:
            self._current_task.cancel()


# ---------------------------------------------------------------- Operaciones puras

def load_example_scene(ctx: WorkerContext) -> Scene:
    """Genera y devuelve la escena de cubo de ejemplo."""
    ctx.status("Generando cubo de ejemplo...")
    ctx.progress(0.1)
    vertices = [
        [-1.0, -1.0, -1.0],
        [1.0, -1.0, -1.0],
        [1.0, 1.0, -1.0],
        [-1.0, 1.0, -1.0],
        [-1.0, -1.0, 1.0],
        [1.0, -1.0, 1.0],
        [1.0, 1.0, 1.0],
        [-1.0, 1.0, 1.0],
    ]
    faces = [
        [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
        [0, 1, 5], [0, 5, 4], [2, 3, 7], [2, 7, 6],
        [0, 7, 3], [0, 4, 7], [1, 2, 6], [1, 6, 5],
    ]

    ctx.check_cancelled()
    ctx.progress(0.5)
    scene = scene_from_numpy("Cubo de ejemplo", vertices, faces)

    ctx.progress(1.0)
    ctx.status("Cubo generado con éxito")
    return scene


def compute_mesh_stats(scene: Scene, ctx: WorkerContext) -> Any:
    """Calcula estadísticas de la malla liberando el GIL en Rust."""
    from py_bridge.geometry import mesh_stats

    ctx.status("Calculando estadísticas de la malla...")
    ctx.progress(0.2)
    ctx.check_cancelled()

    if scene.mesh is None:
        raise ValueError("La escena no contiene malla geométrica")

    ctx.progress(0.5)
    stats = mesh_stats(scene.mesh.vertices, scene.mesh.faces)

    ctx.check_cancelled()
    ctx.progress(1.0)
    ctx.status("Estadísticas calculadas")
    return stats


def prepare_document(scene: Scene, ctx: WorkerContext) -> str:
    """Serializa la escena a JSON v1 pasando el callback de cancelación/progreso."""
    ctx.status("Serializando escena a JSON...")
    ctx.progress(0.0)

    def _cb(p: float) -> None:
        ctx.progress(p)

    doc_json = scene.to_json(progress=_cb)
    ctx.status("Documento serializado")
    return doc_json


def load_mesh_statistics(scene: Scene, ctx: WorkerContext) -> Any:
    """Alias/wrapper para el cálculo de estadísticas de malla."""
    return compute_mesh_stats(scene, ctx)
