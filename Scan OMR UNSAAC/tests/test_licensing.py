"""
Pruebas automatizadas del sistema de licencias offline Ed25519 (licensing.py).
"""

import base64
from datetime import date
import json
import os
import re
import sys
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from licensing import (
    AUTHOR_PUBLIC_KEY_B64,
    TOKEN_PREFIX,
    get_hardware_id,
    load_eula_text,
    verify_license_token,
)


def _b64u_encode(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _sign_with(priv_key, payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = priv_key.sign(raw)
    return f"{TOKEN_PREFIX}.{_b64u_encode(raw)}.{_b64u_encode(sig)}"


def run_tests():
    # 1. Hardware ID estable y con formato correcto
    h1 = get_hardware_id()
    h2 = get_hardware_id(force_refresh=True)
    assert h1 == h2, f"HWID inconsistente: {h1} != {h2}"
    assert re.match(r"^OMR-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$", h1), f"Formato HWID inválido: {h1}"
    print(f"[OK] 1. Hardware ID estable: {h1}")

    # 2. Llave pública embebida decodifica exactamente a 32 bytes Ed25519
    pub_bytes = base64.b64decode(AUTHOR_PUBLIC_KEY_B64)
    assert len(pub_bytes) == 32, f"Tamaño inválido de llave pública: {len(pub_bytes)}"
    ed25519.Ed25519PublicKey.from_public_bytes(pub_bytes)
    print("[OK] 2. Llave pública Ed25519 embebida válida (32 bytes).")

    # 3. Par efímero para probar firma, adulteración, HWID, expiración y reloj
    priv = ed25519.Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")

    # 3a. Licencia perpetua válida con saltos de línea tipo WhatsApp y contenedor .lic JSON
    tok_perp = _sign_with(
        priv,
        {
            "v": 1,
            "license_id": "LIC-TEST-01",
            "holder": "Oficina Admisión Filial Espinar",
            "author": "Jhonatan Alex",
            "hardware_id": "OMR-AAAA-BBBB-CCCC",
            "expires": "PERPETUAL",
            "issued_at": "2026-12-18",
        },
    )
    wrapped = tok_perp[:20] + "\n  " + tok_perp[20:]
    res = verify_license_token(wrapped, current_hwid="omr-aaaa-bbbb-cccc", public_key_b64=pub_b64)
    assert res["valid"] and res["is_perpetual"] and res["holder"] == "Oficina Admisión Filial Espinar"

    lic_json = json.dumps({"product": "Scan OMR UNSAAC", "token": tok_perp})
    res_json = verify_license_token(lic_json, current_hwid="OMR-AAAA-BBBB-CCCC", public_key_b64=pub_b64)
    assert res_json["valid"]
    print("[OK] 3. Verificación Ed25519 perpetua + formato JSON .lic OK.")

    # 3b. Rechazo ante otro equipo
    res_wrong_pc = verify_license_token(tok_perp, current_hwid="OMR-1111-2222-3333", public_key_b64=pub_b64)
    assert not res_wrong_pc["valid"] and "otro equipo" in res_wrong_pc["reason"]

    # 3c. Rechazo por adulteración del payload (cambiar 1 letra manteniendo la firma)
    parts = tok_perp.split(".")
    pad = "=" * ((4 - len(parts[1]) % 4) % 4)
    tampered_obj = json.loads(base64.urlsafe_b64decode(parts[1] + pad))
    tampered_obj["holder"] = "Oficina Pirata"
    tampered_b64 = _b64u_encode(json.dumps(tampered_obj, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    tampered_tok = f"{parts[0]}.{tampered_b64}.{parts[2]}"
    res_tamper = verify_license_token(tampered_tok, current_hwid="OMR-AAAA-BBBB-CCCC", public_key_b64=pub_b64)
    assert not res_tamper["valid"] and "Firma criptográfica inválida" in res_tamper["reason"]
    print("[OK] 4. Bloqueo por HWID distinto y detección de adulteración OK.")

    # 3d. Licencia temporal, vencimiento y anti-retroceso de reloj
    tok_dated = _sign_with(
        priv,
        {
            "v": 1,
            "license_id": "LIC-TEST-02",
            "holder": "Comisión Temporal",
            "hardware_id": "*",
            "expires": "2026-12-31",
            "issued_at": "2026-12-01",
        },
    )
    with tempfile.TemporaryDirectory() as tmpd:
        clk_path = os.path.join(tmpd, ".lic_clock.dat")
        r_ok = verify_license_token(
            tok_dated, today=date(2026, 12, 20), public_key_b64=pub_b64, check_clock=True, clock_state_path=clk_path
        )
        assert r_ok["valid"] and r_ok["days_remaining"] == 11

        # Simular retroceso de reloj de Windows 10 días atrás
        r_back = verify_license_token(
            tok_dated, today=date(2026, 12, 10), public_key_b64=pub_b64, check_clock=True, clock_state_path=clk_path
        )
        assert not r_back["valid"] and "retroceso" in r_back["reason"].lower()

        # Simular vencimiento pasado el 2026-12-31
        r_exp = verify_license_token(
            tok_dated, today=date(2027, 1, 1), public_key_b64=pub_b64, check_clock=True, clock_state_path=clk_path
        )
        assert not r_exp["valid"] and "expiró" in r_exp["reason"].lower()
    print("[OK] 5. Control de expiración y detección de retroceso de reloj OK.")

    # 4. Texto EULA presente
    eula = load_eula_text()
    assert "PROPIEDAD INTELECTUAL" in eula and "Scan OMR UNSAAC" in eula
    print("[OK] 6. Texto EULA verificado correctamente.")
    print("[OK] TODAS LAS PRUEBAS DE LICENCIAMIENTO PASARON AL 100%!")


if __name__ == "__main__":
    run_tests()
