"""
Pruebas exhaustivas de Auto-Orientación en los 4 ángulos (0°, 90°, 180°, 270°):
  1. Hoja completa A4 (30/70) marcada con DNI + Tema + 80 respuestas en 0°, 90°, 180°, 270°.
  2. Mitad de Identificación desglosada (con firma manuscrita simulada) en 0°, 90°, 180°, 270°.
  3. Mitad de Respuestas desglosada (80 respuestas + Tema) en 0°, 90°, 180°, 270°.
Verifica que en los 12 escenarios el motor enderece la hoja y lea al 100%.
"""

import json
import os
import sys
import cv2
import numpy as np

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from batch_processor import OMRBatchProcessor
from omr_core import OMREngine


def _build_marked_sheet(proc):
    img = proc.rasterize_pdf_page("omr_sheet_master.pdf", page_num=0, dpi=300)
    h, w = img.shape[:2]
    with open("template_coords.json", "r", encoding="utf-8") as f:
        tpl = json.load(f)

    # 1. Marcar DNI '72910483'
    student_dni = "72910483"
    left_x0 = ((8.0 + 3.75) / 297.0) * w
    left_y0 = ((8.0 + 3.75) / 210.0) * h
    left_ref_w = ((91.0 - 3.75 - 8.0 - 3.75) / 297.0) * w
    left_ref_h = ((202.0 - 3.75 - 8.0 - 3.75) / 210.0) * h
    for b in tpl["sections"]["identification"]["bubbles"]:
        if str(b["value"]) == student_dni[b["digit_index"]]:
            px_x = int(left_x0 + b["norm_x"] * left_ref_w)
            px_y = int(h - (left_y0 + b["norm_y"] * left_ref_h))
            cv2.circle(img, (px_x, px_y), int(w * 0.0055), (25, 25, 25), -1)

    # Simular firma manuscrita oscura en la parte inferior de Identificación
    cv2.line(img, (int(w * 0.05), int(h * 0.87)), (int(w * 0.25), int(h * 0.85)), (25, 25, 25), 5)
    cv2.line(img, (int(w * 0.08), int(h * 0.84)), (int(w * 0.22), int(h * 0.89)), (25, 25, 25), 4)

    # 2. Marcar Tema 'R' y 80 respuestas
    target_theme = "R"
    opts = ["A", "B", "C", "D", "E"]
    expected_ans = {f"Q{q:02d}": opts[(q * 3) % 5] for q in range(1, 81)}
    right_x0 = ((99.0 + 3.75) / 297.0) * w
    right_y0 = ((8.0 + 3.75) / 210.0) * h
    right_ref_w = ((289.0 - 3.75 - 99.0 - 3.75) / 297.0) * w
    right_ref_h = ((202.0 - 3.75 - 8.0 - 3.75) / 210.0) * h

    for tb in tpl["sections"]["answers"]["theme_bubbles"]:
        if tb["theme"] == target_theme:
            px_x = int(right_x0 + tb["norm_x"] * right_ref_w)
            px_y = int(h - (right_y0 + tb["norm_y"] * right_ref_h))
            cv2.circle(img, (px_x, px_y), int(w * 0.0055), (25, 25, 25), -1)

    for b in tpl["sections"]["answers"]["bubbles"]:
        qk = f"Q{b['question']:02d}"
        if expected_ans[qk] == b["option"]:
            px_x = int(right_x0 + b["norm_x"] * right_ref_w)
            px_y = int(h - (right_y0 + b["norm_y"] * right_ref_h))
            cv2.circle(img, (px_x, px_y), int(w * 0.0055), (25, 25, 25), -1)

    return img, student_dni, target_theme, expected_ans


def run_auto_orientation_tests():
    db_path = "test_auto_orient.db"
    if os.path.exists(db_path):
        os.remove(db_path)

    proc = OMRBatchProcessor(db_path=db_path)
    engine = OMREngine("template_coords.json")
    full_img, expected_dni, expected_theme, expected_ans = _build_marked_sheet(proc)

    h, w = full_img.shape[:2]
    cut_x = int((95.0 / 297.0) * w)
    id_half = full_img[:, :cut_x].copy()
    ans_half = full_img[:, cut_x:].copy()

    rot_cases = [
        (0, None),
        (90, cv2.ROTATE_90_CLOCKWISE),
        (180, cv2.ROTATE_180),
        (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
    ]

    # 1. Hoja completa en 0°, 90°, 180°, 270°
    print("=== 1. Probando Hoja Completa A4 en 0°, 90°, 180°, 270° ===")
    for deg, rot in rot_cases:
        cand = cv2.rotate(full_img, rot) if rot is not None else full_img.copy()
        fixed, stype = proc.auto_orient_page(cand)
        assert stype == "full_sheet", f"Full {deg}° detectado como {stype}"
        fh, fw = fixed.shape[:2]
        cx = int((95.0 / 297.0) * fw)
        ml = engine.find_fiducial_markers(fixed[:, :cx])
        mr = engine.find_fiducial_markers(fixed[:, cx:])
        al_l, _ = engine.align_quad(fixed[:, :cx], [(m[0], m[1]) for m in ml], out_w=800, out_h=1500)
        al_r, _ = engine.align_quad(fixed[:, cx:], [(m[0], m[1]) for m in mr], out_w=1500, out_h=1500)
        dni = engine.read_identification_section(al_l)
        ans = engine.read_answers_section(al_r)
        exact = sum(1 for q, v in expected_ans.items() if ans.get(q) == v)
        assert dni == expected_dni, f"Full {deg}° DNI={dni} != {expected_dni}"
        assert ans.get("_THEME_") == expected_theme, f"Full {deg}° Tema={ans.get('_THEME_')}"
        assert exact == 80, f"Full {deg}° Respuestas={exact}/80"
        print(f"   [OK] Hoja Completa {deg:3d}° -> DNI={dni}, Tema={ans['_THEME_']}, {exact}/80")

    # 2. Mitad Identificación sola en 0°, 90°, 180°, 270°
    print("=== 2. Probando Mitad Identificación desglosada en 0°, 90°, 180°, 270° ===")
    for deg, rot in rot_cases:
        cand = cv2.rotate(id_half, rot) if rot is not None else id_half.copy()
        fixed, stype = proc.auto_orient_page(cand)
        assert stype == "single_half", f"ID {deg}° detectado como {stype}"
        ms = engine.find_fiducial_markers(fixed)
        bw, bh, pts = proc._markers_bbox(ms)
        assert bw < bh * 0.70, f"ID {deg}° no quedó vertical (bw={bw}, bh={bh})"
        al_l, _ = engine.align_quad(fixed, pts, out_w=800, out_h=1500)
        dni = engine.read_identification_section(al_l)
        assert dni == expected_dni, f"ID {deg}° DNI={dni} != {expected_dni}"
        print(f"   [OK] Identificación sola {deg:3d}° -> vertical + DNI={dni}")

    # 3. Mitad Respuestas sola en 0°, 90°, 180°, 270°
    print("=== 3. Probando Mitad Respuestas desglosada en 0°, 90°, 180°, 270° ===")
    for deg, rot in rot_cases:
        cand = cv2.rotate(ans_half, rot) if rot is not None else ans_half.copy()
        fixed, stype = proc.auto_orient_page(cand)
        assert stype == "single_half", f"ANS {deg}° detectado como {stype}"
        ms = engine.find_fiducial_markers(fixed)
        bw, bh, pts = proc._markers_bbox(ms)
        assert bw >= bh * 0.70, f"ANS {deg}° clasificada mal (bw={bw}, bh={bh})"
        al_r, _ = engine.align_quad(fixed, pts, out_w=1500, out_h=1500)
        ans = engine.read_answers_section(al_r)
        exact = sum(1 for q, v in expected_ans.items() if ans.get(q) == v)
        assert ans.get("_THEME_") == expected_theme, f"ANS {deg}° Tema={ans.get('_THEME_')}"
        assert exact == 80, f"ANS {deg}° Respuestas={exact}/80"
        print(f"   [OK] Respuestas sola {deg:3d}° -> Tema={ans['_THEME_']}, {exact}/80")

    if os.path.exists(db_path):
        os.remove(db_path)
    print("\n[OK] TODOS LOS 12 ESCENARIOS DE AUTO-ORIENTACIÓN (0°/90°/180°/270°) PASARON AL 100%!")


if __name__ == "__main__":
    run_auto_orientation_tests()
