"""
Script oficial de compilación y generación del instalador Windows para Scan OMR UNSAAC.

Uso:
    python build_installer.py

Qué genera:
    dist/Scan_OMR_UNSAAC_Setup_v<APP_VERSION>.exe  (Instalador oficial Windows en Español)

Cada vez que se publique una nueva versión:
    1. Actualizar APP_VERSION en version.py (ej. "1.0.1" o "1.1.0").
    2. Ejecutar: python build_installer.py
    3. Crear commit, tag vX.Y.Z y subir el .exe de dist/ a GitHub Releases.
"""

import glob
import os
import shutil
import subprocess
import sys

from PIL import Image
from version import APP_NAME, APP_VERSION

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
BUILD_DIR = os.path.join(ROOT_DIR, "build")
PYI_DIST_DIR = os.path.join(BUILD_DIR, "pyinstaller_dist")
PYI_WORK_DIR = os.path.join(BUILD_DIR, "pyinstaller_work")
DIST_DIR = os.path.join(ROOT_DIR, "dist")
ICON_PATH = os.path.join(BUILD_DIR, "app_icon.ico")
ISS_PATH = os.path.join(ROOT_DIR, "installer.iss")


def generate_app_icon() -> str:
    """Convierte unsaac_logo.png en un icono Windows multi-resolución (.ico)."""
    os.makedirs(BUILD_DIR, exist_ok=True)
    logo_path = os.path.join(ROOT_DIR, "unsaac_logo.png")
    if not os.path.exists(logo_path):
        raise FileNotFoundError(f"No se encontró el logo institucional: {logo_path}")

    img = Image.open(logo_path).convert("RGBA")
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (255, 255, 255, 0))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2), img)
    square.save(ICON_PATH, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"[OK] Icono generado: {ICON_PATH}")
    return ICON_PATH


def find_pyzbar_dlls() -> list:
    """Ubica las DLL nativas de pyzbar (libzbar-64.dll, libiconv.dll) para empaquetarlas."""
    import pyzbar

    pkg_dir = os.path.dirname(pyzbar.__file__)
    dlls = sorted(glob.glob(os.path.join(pkg_dir, "*.dll")))
    if not dlls:
        raise RuntimeError(f"No se encontraron DLLs de pyzbar en {pkg_dir}")
    print(f"[OK] DLLs de pyzbar detectadas: {[os.path.basename(d) for d in dlls]}")
    return dlls


def find_inno_setup() -> str:
    """Busca ISCC.exe (Inno Setup 6) en rutas estándar de Windows o PATH."""
    from_path = shutil.which("ISCC") or shutil.which("iscc")
    if from_path:
        return from_path

    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return ""


def build_pyinstaller_bundle():
    """Compila la aplicación de escritorio en un paquete autocontenido con PyInstaller."""
    if os.path.exists(PYI_DIST_DIR):
        shutil.rmtree(PYI_DIST_DIR)
    if os.path.exists(PYI_WORK_DIR):
        shutil.rmtree(PYI_WORK_DIR)

    icon = generate_app_icon()
    pyzbar_dlls = find_pyzbar_dlls()

    data_files = [
        "unsaac_logo.png",
        "unsaac_schools.json",
        "template_coords.json",
        "template_500001.json",
        "omr_sheet_master.pdf",
        "EULA_Licencia.txt",
    ]

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "Scan_OMR_UNSAAC",
        "--icon",
        icon,
        "--distpath",
        PYI_DIST_DIR,
        "--workpath",
        PYI_WORK_DIR,
        "--specpath",
        BUILD_DIR,
        "--hidden-import",
        "openpyxl.cell._writer",
        "--hidden-import",
        "reportlab.graphics.barcode.code128",
        "--hidden-import",
        "reportlab.graphics.barcode.code39",
        "--hidden-import",
        "reportlab.graphics.barcode.common",
        "--hidden-import",
        "reportlab.graphics.barcode.usps",
        "--hidden-import",
        "reportlab.graphics.barcode.usps4s",
        "--hidden-import",
        "reportlab.graphics.barcode.ecc200datamatrix",
        "--hidden-import",
        "PIL._tkinter_finder",
        "--hidden-import",
        "cryptography.hazmat.primitives.asymmetric.ed25519",
    ]

    for rel in data_files:
        src = os.path.join(ROOT_DIR, rel)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Recurso requerido faltante: {src}")
        cmd.extend(["--add-data", f"{src};."])

    for dll in pyzbar_dlls:
        cmd.extend(["--add-binary", f"{dll};pyzbar"])
        cmd.extend(["--add-binary", f"{dll};."])

    cmd.append(os.path.join(ROOT_DIR, "app_gui.py"))

    print(f"\n=== 1/2 Compilando ejecutable con PyInstaller ({APP_NAME} v{APP_VERSION}) ===")
    subprocess.run(cmd, cwd=ROOT_DIR, check=True)
    exe_out = os.path.join(PYI_DIST_DIR, "Scan_OMR_UNSAAC", "Scan_OMR_UNSAAC.exe")
    if not os.path.exists(exe_out):
        raise RuntimeError(f"PyInstaller terminó sin generar {exe_out}")
    print(f"[OK] Paquete ejecutable listo: {exe_out}")


def build_windows_installer():
    """Compila el instalador oficial .exe en dist/ usando Inno Setup 6."""
    os.makedirs(DIST_DIR, exist_ok=True)
    iscc = find_inno_setup()
    if not iscc:
        raise RuntimeError(
            "No se encontró Inno Setup 6 (ISCC.exe). Instálalo con:\n"
            "  winget install --id JRSoftware.InnoSetup --exact --scope user"
        )

    print(f"\n=== 2/2 Generando Instalador Windows con Inno Setup ({iscc}) ===")
    cmd = [iscc, f"/DMyAppVersion={APP_VERSION}", ISS_PATH]
    subprocess.run(cmd, cwd=ROOT_DIR, check=True)

    setup_exe = os.path.join(DIST_DIR, f"Scan_OMR_UNSAAC_Setup_v{APP_VERSION}.exe")
    if not os.path.exists(setup_exe):
        raise RuntimeError(f"No se generó el instalador esperado: {setup_exe}")
    size_mb = os.path.getsize(setup_exe) / (1024 * 1024)
    print(f"\n[OK] INSTALADOR GENERADO EXITOSAMENTE:")
    print(f"     {setup_exe} ({size_mb:.1f} MB)")
    return setup_exe


def main():
    build_pyinstaller_bundle()
    build_windows_installer()


if __name__ == "__main__":
    main()
