"""
Módulo de verificación y descarga de actualizaciones desde GitHub Releases / Tags.
Diseñado para operar de forma asíncrona y tolerante a entornos sin internet (offline).
"""

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from typing import Callable, Optional

from version import APP_NAME, APP_VERSION, GITHUB_RELEASES_URL, GITHUB_REPO_SLUG

GITHUB_API_LATEST_RELEASE = f"https://api.github.com/repos/{GITHUB_REPO_SLUG}/releases/latest"
GITHUB_API_TAGS = f"https://api.github.com/repos/{GITHUB_REPO_SLUG}/tags?per_page=15"


def normalize_version_str(ver: str) -> str:
    """Limpia prefijos como 'v' o espacios y retorna la versión semántica (ej. '1.2.0')."""
    if not ver:
        return "0.0.0"
    cleaned = str(ver).strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:].strip()
    match = re.search(r"(\d+(?:\.\d+)*)", cleaned)
    return match.group(1) if match else "0.0.0"


def parse_version(ver: str) -> tuple:
    """Convierte 'v1.2.3' en tupla comparable (1, 2, 3)."""
    norm = normalize_version_str(ver)
    parts = [int(p) for p in norm.split(".") if p.isdigit()]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(remote_ver: str, current_ver: str = APP_VERSION) -> bool:
    """Retorna True estrictamente si remote_ver > current_ver."""
    return parse_version(remote_ver) > parse_version(current_ver)


def _github_get_json(url: str, timeout: float = 5.0):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Scan-OMR-UNSAAC/{APP_VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _pick_installer_asset(assets: list) -> Optional[dict]:
    """Selecciona el mejor instalador Windows (.exe) entre los assets de un Release."""
    if not assets:
        return None
    exe_assets = [
        a for a in assets
        if str(a.get("name", "")).lower().endswith(".exe") and a.get("browser_download_url")
    ]
    if not exe_assets:
        return None
    # Priorizar instalador oficial (Setup / Installer)
    for a in exe_assets:
        name_l = a["name"].lower()
        if "setup" in name_l or "instalador" in name_l or "installer" in name_l:
            return a
    return exe_assets[0]


def check_for_updates(current_version: str = APP_VERSION, timeout: float = 5.0) -> dict:
    """
    Consulta GitHub para verificar si existe una versión pública más reciente.
    1. Consulta /releases/latest (incluye notas e instalador .exe descargable).
    2. Si aún no existe ningún Release publicado (HTTP 404), consulta /tags como respaldo.
    Nunca lanza excepciones: retorna diccionario estructurado con clave 'error' si falla.
    """
    result = {
        "ok": False,
        "update_available": False,
        "current_version": normalize_version_str(current_version),
        "latest_version": normalize_version_str(current_version),
        "tag_name": f"v{normalize_version_str(current_version)}",
        "release_name": "",
        "release_notes": "",
        "html_url": GITHUB_RELEASES_URL,
        "installer_url": None,
        "installer_name": None,
        "installer_size": 0,
        "source": None,
        "error": None,
    }

    try:
        data = _github_get_json(GITHUB_API_LATEST_RELEASE, timeout=timeout)
        tag = data.get("tag_name") or data.get("name") or ""
        latest = normalize_version_str(tag)
        asset = _pick_installer_asset(data.get("assets") or [])

        result.update({
            "ok": True,
            "latest_version": latest,
            "tag_name": tag or f"v{latest}",
            "release_name": data.get("name") or f"{APP_NAME} v{latest}",
            "release_notes": (data.get("body") or "").strip(),
            "html_url": data.get("html_url") or GITHUB_RELEASES_URL,
            "installer_url": asset.get("browser_download_url") if asset else None,
            "installer_name": asset.get("name") if asset else None,
            "installer_size": int(asset.get("size") or 0) if asset else 0,
            "update_available": is_newer_version(latest, current_version),
            "source": "release",
        })
        return result

    except urllib.error.HTTPError as http_err:
        if http_err.code != 404:
            result["error"] = f"GitHub respondió HTTP {http_err.code}."
            return result
        # Fallback: no hay Release creado todavía, consultar tags públicos
    except Exception as exc:
        result["error"] = f"No se pudo conectar con GitHub ({exc})."
        return result

    try:
        tags = _github_get_json(GITHUB_API_TAGS, timeout=timeout)
        if not isinstance(tags, list) or not tags:
            result.update({"ok": True, "source": "tags"})
            return result

        best_tag = max(tags, key=lambda t: parse_version(t.get("name", "")))
        tag_name = best_tag.get("name", "")
        latest = normalize_version_str(tag_name)
        result.update({
            "ok": True,
            "latest_version": latest,
            "tag_name": tag_name,
            "release_name": f"{APP_NAME} {tag_name}",
            "release_notes": "Nueva etiqueta publicada en GitHub (sin instalador adjunto aún).",
            "html_url": f"{GITHUB_RELEASES_URL}/tag/{tag_name}",
            "update_available": is_newer_version(latest, current_version),
            "source": "tags",
        })
        return result
    except Exception as exc:
        result["error"] = f"No se pudo consultar etiquetas de GitHub ({exc})."
        return result


def download_installer(
    url: str,
    filename: str,
    progress_callback: Optional[Callable[[int, int], None]] = None,
    timeout: float = 30.0,
) -> str:
    """
    Descarga el instalador .exe a una carpeta temporal segura y retorna su ruta local.
    """
    safe_name = os.path.basename(filename or "Scan_OMR_UNSAAC_Setup.exe")
    if not safe_name.lower().endswith(".exe"):
        safe_name += ".exe"

    target_dir = os.path.join(tempfile.gettempdir(), "Scan_OMR_UNSAAC_Updates")
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, safe_name)

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"Scan-OMR-UNSAAC/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        total_size = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        chunk_size = 64 * 1024
        with open(target_path, "wb") as out_fh:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out_fh.write(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    progress_callback(downloaded, total_size)

    if not os.path.exists(target_path) or os.path.getsize(target_path) == 0:
        raise RuntimeError("El archivo del instalador descargado está vacío.")
    return target_path


def launch_installer(installer_path: str, silent: bool = True, current_pid: Optional[int] = None) -> None:
    """
    Ejecuta el instalador descargado en un proceso totalmente independiente.
    En Windows con silent=True:
      1. Genera un pequeño script PowerShell (run_update.ps1) oculto que espera con
         Wait-Process a que la app actual (current_pid) termine y libere todas las DLLs.
      2. Ejecuta Inno Setup con Start-Process en modo /SILENT (barra de progreso breve,
         cero clics) y /LOG de diagnóstico.
      3. Al finalizar, Inno Setup abre automáticamente la nueva versión de Scan OMR UNSAAC.
    """
    if not os.path.exists(installer_path):
        raise FileNotFoundError(f"Instalador no encontrado: {installer_path}")
    if os.name == "nt":
        if silent:
            pid = int(current_pid or os.getpid())
            abs_installer = os.path.abspath(installer_path)
            upd_dir = os.path.dirname(abs_installer)
            os.makedirs(upd_dir, exist_ok=True)
            log_path = os.path.join(upd_dir, "inno_update.log")
            launcher_log = os.path.join(upd_dir, "launcher.log")
            ps1_path = os.path.join(upd_dir, "run_update.ps1")

            def _ps_escape(val: str) -> str:
                return val.replace("'", "''")

            ps1_content = (
                "$ErrorActionPreference = 'Continue'\n"
                f"$launcherLog = '{_ps_escape(launcher_log)}'\n"
                f"$installer = '{_ps_escape(abs_installer)}'\n"
                f"$innoLog = '{_ps_escape(log_path)}'\n"
                f"'[1] Esperando cierre de PID {pid}...' | Out-File -FilePath $launcherLog -Encoding utf8\n"
                f"Wait-Process -Id {pid} -Timeout 15 -ErrorAction SilentlyContinue\n"
                "Start-Sleep -Seconds 1\n"
                "'[2] Iniciando instalador silencioso...' | Out-File -FilePath $launcherLog -Append -Encoding utf8\n"
                "$argList = @('/SILENT', '/NORESTART', '/CLOSEAPPLICATIONS', '/FORCECLOSEAPPLICATIONS', '/SUPPRESSMSGBOXES', '/SP-', \"/LOG=`\"$innoLog`\"\")\n"
                "Start-Process -FilePath $installer -ArgumentList $argList\n"
                "'[3] Instalador lanzado correctamente.' | Out-File -FilePath $launcherLog -Append -Encoding utf8\n"
            )
            with open(ps1_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(ps1_content)

            flags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-WindowStyle",
                    "Hidden",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    ps1_path,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                close_fds=True,
            )
        else:
            os.startfile(installer_path)
    else:
        subprocess.Popen([installer_path], start_new_session=True)
