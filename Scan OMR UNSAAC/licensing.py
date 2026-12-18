"""
Módulo de Verificación de Licencias Offline (Ed25519) para Scan OMR UNSAAC.

La aplicación contiene ÚNICAMENTE la llave pública del autor.
Ningún tercero puede generar ni alterar licencias sin la llave privada.
"""

import base64
import ctypes
from datetime import date, timedelta
import hashlib
import json
import os
import platform
import re
from typing import Optional
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from version import APP_NAME, get_app_base_dir, get_data_dir

# Llave pública Ed25519 del autor (32 bytes en Base64). Nunca incluir aquí la llave privada.
AUTHOR_PUBLIC_KEY_B64 = "R+yskV3frpl8hOjO/NpT86HIoSjRyd6kAyfR8mOeG20="
TOKEN_PREFIX = "OMRLIC1"

_HWID_CACHE: Optional[str] = None


def _b64u_decode(data: str) -> bytes:
    pad = "=" * ((4 - (len(data) % 4)) % 4)
    return base64.urlsafe_b64decode((data + pad).encode("ascii"))


def _read_windows_machine_guid() -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg

        access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            access,
        ) as key:
            val, _ = winreg.QueryValueEx(key, "MachineGuid")
            return str(val or "").strip()
    except Exception:
        return ""


def _read_windows_volume_serial() -> str:
    if os.name != "nt":
        return ""
    try:
        sys_drive = (os.environ.get("SystemDrive") or "C:").rstrip("\\/") + "\\"
        vol_serial = ctypes.c_ulong(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(sys_drive),
            None,
            0,
            ctypes.byref(vol_serial),
            None,
            None,
            None,
            0,
        )
        if ok:
            return f"{vol_serial.value:08X}"
    except Exception:
        pass
    return ""


def get_hardware_id(force_refresh: bool = False) -> str:
    """
    Calcula un identificador estable del equipo actual en formato OMR-XXXX-XXXX-XXXX.
    """
    global _HWID_CACHE
    if _HWID_CACHE and not force_refresh:
        return _HWID_CACHE

    mach_guid = _read_windows_machine_guid()
    vol_ser = _read_windows_volume_serial()

    parts = [p for p in (mach_guid, vol_ser) if p]
    if not parts:
        parts = [platform.node() or "HOST", f"{uuid.getnode():012X}"]

    raw_seed = f"SCAN_OMR_UNSAAC|{'|'.join(parts)}".encode("utf-8")
    hex_hash = hashlib.sha256(raw_seed).hexdigest().upper()[:12]
    _HWID_CACHE = f"OMR-{hex_hash[0:4]}-{hex_hash[4:8]}-{hex_hash[8:12]}"
    return _HWID_CACHE


def _normalize_hwid(hwid: str) -> str:
    cleaned = str(hwid or "").strip().upper()
    if cleaned == "*":
        return "*"
    return re.sub(r"[^A-Z0-9]", "", cleaned)


def extract_token_from_text(raw_text: str) -> str:
    """Acepta una cadena OMRLIC1 directa o el contenido JSON de un archivo .lic."""
    txt = str(raw_text or "").strip()
    if not txt:
        return ""
    if txt.startswith("{"):
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict) and obj.get("token"):
                txt = str(obj["token"]).strip()
        except Exception:
            pass
    # Limpiar saltos de línea o espacios accidentales al copiar desde WhatsApp/correo
    return re.sub(r"\s+", "", txt)


def _get_clock_state_path() -> str:
    return os.path.join(get_data_dir(), ".lic_clock.dat")


def _clock_tag(max_date_str: str) -> str:
    return hashlib.sha256(
        f"OMR-CLK|{max_date_str}|{AUTHOR_PUBLIC_KEY_B64}".encode("utf-8")
    ).hexdigest()[:16]


def _check_and_update_clock(today: date, state_path: Optional[str] = None) -> bool:
    """
    Protección básica contra retroceso intencional del reloj del sistema para
    evadir vencimiento de licencias temporales. Permite ±2 días por zona/BIOS.
    """
    path = state_path or _get_clock_state_path()
    last_max: Optional[date] = None

    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                st = json.load(f)
            d_str = str(st.get("max_date", ""))
            tag = str(st.get("tag", ""))
            if d_str and tag == _clock_tag(d_str):
                last_max = date.fromisoformat(d_str)
        except Exception:
            last_max = None

    if last_max is not None and today < (last_max - timedelta(days=2)):
        return False

    new_max = today if (last_max is None or today > last_max) else last_max
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        d_str = new_max.isoformat()
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"max_date": d_str, "tag": _clock_tag(d_str)}, f)
    except Exception:
        pass
    return True


def verify_license_token(
    raw_text: str,
    current_hwid: Optional[str] = None,
    today: Optional[date] = None,
    public_key_b64: Optional[str] = None,
    check_clock: bool = False,
    clock_state_path: Optional[str] = None,
) -> dict:
    """
    Verifica firma criptográfica Ed25519, vínculo con Hardware ID y vigencia.
    """
    local_hwid = current_hwid or get_hardware_id()
    ref_today = today or date.today()

    base_invalid = {
        "valid": False,
        "reason": "Licencia no válida.",
        "holder": "",
        "author": "",
        "hardware_id": "",
        "expires": "",
        "is_perpetual": False,
        "days_remaining": None,
        "license_id": "",
        "issued_at": "",
        "local_hwid": local_hwid,
        "token": "",
    }

    token = extract_token_from_text(raw_text)
    if not token:
        base_invalid["reason"] = "No se ingresó ninguna clave o archivo de licencia."
        return base_invalid

    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        base_invalid["reason"] = "Formato de licencia inválido (debe iniciar con OMRLIC1.)."
        return base_invalid

    try:
        payload_bytes = _b64u_decode(parts[1])
        sig_bytes = _b64u_decode(parts[2])
        pub_raw = base64.b64decode(public_key_b64 or AUTHOR_PUBLIC_KEY_B64)
        pub_key = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub_key.verify(sig_bytes, payload_bytes)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (InvalidSignature, Exception):
        base_invalid["reason"] = "Firma criptográfica inválida o licencia adulterada."
        return base_invalid

    if not isinstance(payload, dict) or payload.get("v") != 1:
        base_invalid["reason"] = "Versión de licencia no compatible."
        return base_invalid

    holder = str(payload.get("holder", "")).strip()
    lic_hwid = str(payload.get("hardware_id", "")).strip().upper()
    expires = str(payload.get("expires", "")).strip().upper()
    license_id = str(payload.get("license_id", "")).strip()
    author = str(payload.get("author", "")).strip() or "Autor Scan OMR UNSAAC"
    issued_at = str(payload.get("issued_at", "")).strip()

    result = {
        **base_invalid,
        "holder": holder,
        "author": author,
        "hardware_id": lic_hwid,
        "expires": expires,
        "license_id": license_id,
        "issued_at": issued_at,
        "token": token,
    }

    if not holder or not lic_hwid:
        result["reason"] = "La licencia está incompleta (falta titular o ID de equipo)."
        return result

    if lic_hwid != "*" and _normalize_hwid(lic_hwid) != _normalize_hwid(local_hwid):
        result["reason"] = (
            f"Esta licencia pertenece a otro equipo ({lic_hwid}) "
            f"y no corresponde a este equipo ({local_hwid})."
        )
        return result

    if expires == "PERPETUAL":
        result["valid"] = True
        result["is_perpetual"] = True
        result["reason"] = "Licencia perpetua activa y verificada."
        return result

    try:
        exp_date = date.fromisoformat(expires)
    except ValueError:
        result["reason"] = f"Fecha de expiración inválida en licencia ({expires})."
        return result

    if check_clock and not _check_and_update_clock(ref_today, clock_state_path):
        result["reason"] = (
            "Se detectó un retroceso en la fecha del sistema. "
            "Ajusta el reloj de Windows a la fecha actual para validar la licencia."
        )
        return result

    if ref_today > exp_date:
        result["reason"] = f"La licencia expiró el {exp_date.isoformat()}. Solicita renovación al autor."
        return result

    days_rem = (exp_date - ref_today).days
    result["valid"] = True
    result["is_perpetual"] = False
    result["days_remaining"] = days_rem
    result["reason"] = f"Licencia activa (vigente hasta {exp_date.isoformat()}, {days_rem} día(s) restante(s))."
    return result


def get_license_file_path() -> str:
    """Ruta persistente de licencia dentro de %LOCALAPPDATA% (sobrevive a actualizaciones)."""
    return os.path.join(get_data_dir(), "license.lic")


def _candidate_license_paths() -> list:
    paths = [get_license_file_path()]
    fallback = os.path.join(get_app_base_dir(), "license.lic")
    if fallback not in paths:
        paths.append(fallback)
    return paths


def load_active_license() -> dict:
    """Busca y valida la licencia instalada en disco."""
    last_invalid = None
    for path in _candidate_license_paths():
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    res = verify_license_token(f.read(), check_clock=True)
                res["license_path"] = path
                if res["valid"]:
                    return res
                last_invalid = res
            except Exception as exc:
                last_invalid = {
                    **verify_license_token(""),
                    "reason": f"No se pudo leer el archivo de licencia ({path}): {exc}",
                    "license_path": path,
                }

    if last_invalid is not None:
        return last_invalid

    empty = verify_license_token("")
    empty["reason"] = f"{APP_NAME} no cuenta con una licencia activada en este equipo."
    return empty


def install_license_token(raw_text: str) -> dict:
    """
    Valida una clave o archivo de licencia y, si es válido para este equipo,
    lo persiste en %LOCALAPPDATA%\\Scan OMR UNSAAC\\data\\license.lic.
    """
    res = verify_license_token(raw_text, check_clock=True)
    if not res["valid"]:
        return res

    target_path = get_license_file_path()
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    doc = {
        "product": APP_NAME,
        "holder": res["holder"],
        "hardware_id": res["hardware_id"],
        "expires": res["expires"],
        "license_id": res["license_id"],
        "token": res["token"],
    }
    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    res["license_path"] = target_path
    return res


def load_eula_text() -> str:
    """Lee el texto de licencia EULA empaquetado si existe."""
    eula_path = os.path.join(get_app_base_dir(), "EULA_Licencia.txt")
    if os.path.exists(eula_path):
        try:
            with open(eula_path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            pass
    return (
        "ACUERDO DE LICENCIA DE USO DE SOFTWARE — SCAN OMR UNSAAC\n\n"
        "Software protegido por derechos de propiedad intelectual del autor.\n"
        "Uso autorizado únicamente para la sede/equipo con licencia válida vigente.\n"
        "Prohibida su copia no autorizada, redistribución, sublicenciamiento o ingeniería inversa."
    )
