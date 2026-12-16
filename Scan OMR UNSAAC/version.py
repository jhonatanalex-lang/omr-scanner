"""
Metadatos oficiales de versión y resolución de rutas para Scan OMR UNSAAC.
Fuente única de verdad usada por la interfaz, el auto-actualizador y el generador de instalador.
"""

import os
import sys

APP_NAME = "Scan OMR UNSAAC"
APP_VERSION = "1.0.0"
APP_PUBLISHER = "Admisión UNSAAC"
GITHUB_OWNER = "jhonatanalex-lang"
GITHUB_REPO = "omr-scanner"
GITHUB_REPO_SLUG = f"{GITHUB_OWNER}/{GITHUB_REPO}"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO_SLUG}/releases"


def is_frozen() -> bool:
    """Retorna True si la aplicación se está ejecutando empaquetada (.exe PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def get_app_base_dir() -> str:
    """Directorio base donde residen los recursos empaquetados o los archivos fuente."""
    if is_frozen():
        if hasattr(sys, "_MEIPASS"):
            return sys._MEIPASS
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_path(relative_path: str) -> str:
    """
    Resuelve la ruta absoluta a un recurso de solo lectura (logo, catálogo, coordenadas).
    Si ya existe como ruta relativa o absoluta válida, la respeta.
    """
    if os.path.isabs(relative_path) and os.path.exists(relative_path):
        return relative_path
    candidate = os.path.join(get_app_base_dir(), relative_path)
    if os.path.exists(candidate):
        return candidate
    if os.path.exists(relative_path):
        return os.path.abspath(relative_path)
    return candidate


def get_data_dir() -> str:
    """
    Directorio con permisos de escritura para base de datos SQLite y archivos temporales.
    - En desarrollo (.py / .bat): usa la carpeta del programa.
    - En instalación (.exe): usa %LOCALAPPDATA%\\Scan OMR UNSAAC\\data para preservar
      datos entre actualizaciones y evitar errores de permisos en Program Files.
    """
    if not is_frozen():
        return get_app_base_dir()

    local_app_data = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    data_dir = os.path.join(local_app_data, APP_NAME, "data")
    os.makedirs(data_dir, exist_ok=True)
    return data_dir
