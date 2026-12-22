"""Límite de intentos fallidos de ingreso, por nombre de usuario.

Con LOGIN_MAX_INTENTOS fallos dentro de LOGIN_VENTANA_MINUTOS, ese usuario no puede ingresar (ni con la contraseña
correcta) hasta que el fallo más viejo salga de la ventana. Un ingreso correcto borra los fallos.
Se guarda en la memoria de cada proceso: con varios workers de uvicorn el límite real es ese número por worker, y se
reinicia al reiniciar el backend. El límite por IP lo pone nginx (ver DESPLIEGUE.md §11).
"""
import threading
import time
from collections import deque

from app.infraestructura.config import get_settings

_fallos: dict[str, deque[float]] = {}
_lock = threading.Lock()


def _clave(username: str) -> str:
    return username.strip().lower()


def _limpiar(clave: str, ahora: float, ventana: float) -> deque[float] | None:
    fallos = _fallos.get(clave)
    while fallos and fallos[0] <= ahora - ventana:
        fallos.popleft()
    if fallos is not None and not fallos:
        del _fallos[clave]
        return None
    return fallos


def segundos_de_bloqueo(username: str) -> int:
    """0 si puede intentar; si no, los segundos que faltan para que vuelva a poder."""
    s = get_settings()
    ventana = s.login_ventana_minutos * 60
    ahora = time.monotonic()
    with _lock:
        fallos = _limpiar(_clave(username), ahora, ventana)
        if not fallos or len(fallos) < s.login_max_intentos:
            return 0
        return int(fallos[-s.login_max_intentos] + ventana - ahora) + 1


def registrar_fallo(username: str) -> None:
    s = get_settings()
    ventana = s.login_ventana_minutos * 60
    ahora = time.monotonic()
    with _lock:
        if len(_fallos) > 10_000:  # muchos usuarios inventados: se descartan los vencidos
            for c in list(_fallos):
                _limpiar(c, ahora, ventana)
        clave = _clave(username)
        _limpiar(clave, ahora, ventana)
        _fallos.setdefault(clave, deque()).append(ahora)


def registrar_exito(username: str) -> None:
    with _lock:
        _fallos.pop(_clave(username), None)


def reiniciar() -> None:
    with _lock:
        _fallos.clear()
