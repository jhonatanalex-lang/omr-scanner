"""
Pruebas unitarias para version.py y updater.py:
  - Comparación de versiones semánticas (v1.0.0 vs v1.0.1, v1.1.0, v2.0.0).
  - Selección prioritaria de instalador Setup (.exe) en assets de GitHub Release.
  - Manejo de actualización disponible, versión al día y fallback a tags sin red real (mock).
"""

import io
import json
import os
import sys
import urllib.error
from unittest.mock import patch

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

import updater
from version import APP_VERSION, get_resource_path


class _FakeHTTPResponse:
    def __init__(self, payload_obj):
        self._raw = json.dumps(payload_obj).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def run_updater_tests():
    # 1. Comparación de versiones
    assert updater.parse_version("v1.0.0") == (1, 0, 0)
    assert updater.parse_version("1.2") == (1, 2, 0)
    assert updater.is_newer_version("v1.0.1", "1.0.0") is True
    assert updater.is_newer_version("1.1.0", "1.0.9") is True
    assert updater.is_newer_version("v2.0.0", "1.9.9") is True
    assert updater.is_newer_version("v1.0.0", "1.0.0") is False
    assert updater.is_newer_version("0.9.9", "1.0.0") is False

    # 2. Detección de Release con instalador .exe
    fake_release = {
        "tag_name": "v1.1.0",
        "name": "Scan OMR UNSAAC v1.1.0",
        "body": "- Mejora de contraste\n- Nuevo reporte",
        "html_url": "https://github.com/jhonatanalex-lang/omr-scanner/releases/tag/v1.1.0",
        "assets": [
            {"name": "source.zip", "browser_download_url": "https://example.com/source.zip", "size": 100},
            {"name": "Scan_OMR_UNSAAC_Setup_v1.1.0.exe", "browser_download_url": "https://example.com/Setup.exe", "size": 52428800},
        ],
    }
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(fake_release)):
        res = updater.check_for_updates(current_version="1.0.0")
        assert res["ok"] is True
        assert res["update_available"] is True
        assert res["latest_version"] == "1.1.0"
        assert res["installer_name"] == "Scan_OMR_UNSAAC_Setup_v1.1.0.exe"
        assert res["installer_url"] == "https://example.com/Setup.exe"

    # 3. Fallback a tags cuando /releases/latest devuelve 404
    fake_tags = [{"name": "v1.0.0"}, {"name": "v1.0.2"}]

    def _side_effect(req, timeout=5.0):
        if "releases/latest" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))
        return _FakeHTTPResponse(fake_tags)

    with patch("urllib.request.urlopen", side_effect=_side_effect):
        res_tags = updater.check_for_updates(current_version="1.0.0")
        assert res_tags["ok"] is True
        assert res_tags["source"] == "tags"
        assert res_tags["update_available"] is True
        assert res_tags["latest_version"] == "1.0.2"

    # 4. Modo offline (sin internet no debe romper)
    with patch("urllib.request.urlopen", side_effect=OSError("No internet")):
        res_off = updater.check_for_updates(current_version=APP_VERSION)
        assert res_off["ok"] is False
        assert res_off["update_available"] is False
        assert res_off["error"]

    # 5. Resolución de recursos esenciales
    for fname in ("unsaac_logo.png", "unsaac_schools.json", "template_coords.json", "omr_sheet_master.pdf"):
        assert os.path.exists(get_resource_path(fname)), f"Falta recurso: {fname}"

    print("[OK] TODAS LAS PRUEBAS DE VERSION Y AUTO-ACTUALIZADOR PASARON AL 100%!")


if __name__ == "__main__":
    run_updater_tests()
