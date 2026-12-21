"""
Pruebas automatizadas del soporte híbrido FORMATO OMR: 500001 (Timing Tracks + Tira Litográfica).
No depende de PDFs externos para ejecutarse también en GitHub Actions CI.
"""

import json
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from batch_processor import OMRBatchProcessor


def build_synthetic_500001_sheet(
    tpl_500001: dict,
    dni: str = "71234568",
    theme: str = "Q",
    answers_map: dict = None,
    litho_bits_inner: int = 0b10110010101101010110100110101011010,
):
    """
    Construye una hoja A4 apaisada sintética (2481x3508 BGR) con la geometría real
    de FORMATO OMR: 500001: 45 barras negras izquierda/derecha, tiras litográficas
    gemelas centrales, burbujas en tinta salmón y marcas 2B en grafito oscuro.
    """
    h, w = 2481, 3508
    img = np.full((h, w, 3), 255, dtype=np.uint8)
    salmon = (175, 195, 240)  # BGR salmón claro (claro en canal Rojo)

    # 1. Timing tracks izquierdo (x=115) y derecho (x=3455): 45 barras de y=106..2313
    y0, y44 = 106.0, 2313.0
    step_y = (y44 - y0) / 44.0
    for k in range(45):
        cy = int(round(y0 + k * step_y))
        cv2.rectangle(img, (115 - 26, cy - 9), (115 + 26, cy + 9), (25, 25, 25), -1)
        cv2.rectangle(img, (3455 - 26, cy - 9), (3455 + 26, cy + 9), (25, 25, 25), -1)

    # 2. Tiras litográficas gemelas centrales (filas 0..34 = barras 10..44)
    # ID: inner=1161, outer=1214 | ANS: outer=1459, inner=1507
    fixed_outer_rows = {0, 1, 3, 31, 33, 34}
    for k in range(35):
        cy = int(round(y0 + (10 + k) * step_y))
        bit_on = bool((litho_bits_inner >> (34 - k)) & 1)
        for cx_in, cx_out in [(1161, 1214), (1507, 1459)]:
            if bit_on:
                cv2.rectangle(img, (cx_in - 16, cy - 16), (cx_in + 16, cy + 16), (25, 25, 25), -1)
            else:
                cv2.circle(img, (cx_in, cy), 14, salmon, 2)
            if k in fixed_outer_rows:
                cv2.rectangle(img, (cx_out - 16, cy - 16), (cx_out + 16, cy + 16), (25, 25, 25), -1)
            else:
                cv2.circle(img, (cx_out, cy), 14, salmon, 2)

    # Funciones inversas exactas del warp canónico (inset mx=20, my=15)
    def id_norm_to_raw(nx, ny):
        # Canónico ID: x in [20..779] -> raw x in [115..1214]; y in [15..1484] -> raw y in [106..2313]
        u = ((nx * 800.0) - 20.0) / 759.0
        v = (((1.0 - ny) * 1500.0) - 15.0) / 1469.0
        return int(round(115.0 + u * (1214.0 - 115.0))), int(round(106.0 + v * (2313.0 - 106.0)))

    def ans_norm_to_raw(nx, ny):
        # Canónico ANS: x in [20..1479] -> raw x in [1459..3455]; y in [15..1484] -> raw y in [106..2313]
        u = ((nx * 1500.0) - 20.0) / 1459.0
        v = (((1.0 - ny) * 1500.0) - 15.0) / 1469.0
        return int(round(1459.0 + u * (3455.0 - 1459.0))), int(round(106.0 + v * (2313.0 - 106.0)))

    # 3. Burbujas DNI (salmón) + marcas lápiz 2B
    for b in tpl_500001["sections"]["identification"]["bubbles"]:
        rx, ry = id_norm_to_raw(b["norm_x"], b["norm_y"])
        cv2.circle(img, (rx, ry), 20, salmon, 2)
        if b["digit_index"] < len(dni) and str(b["value"]) == dni[b["digit_index"]]:
            cv2.circle(img, (rx, ry), 16, (55, 55, 55), -1)

    # 4. Burbujas Tema (P-U)
    for tb in tpl_500001["sections"]["answers"]["theme_bubbles"]:
        rx, ry = ans_norm_to_raw(tb["norm_x"], tb["norm_y"])
        cv2.circle(img, (rx, ry), 18, salmon, 2)
        if tb["theme"] == theme:
            cv2.circle(img, (rx, ry), 14, (55, 55, 55), -1)

    # 5. Burbujas Q01..Q80
    ans_map = answers_map or {f"Q{q:02d}": "ABCDE"[(q - 1) % 5] for q in range(1, 81)}
    for b in tpl_500001["sections"]["answers"]["bubbles"]:
        rx, ry = ans_norm_to_raw(b["norm_x"], b["norm_y"])
        cv2.circle(img, (rx, ry), 18, salmon, 2)
        qk = f"Q{b['question']:02d}"
        if ans_map.get(qk) == b["option"]:
            cv2.circle(img, (rx, ry), 14, (55, 55, 55), -1)

    return img


def run_tests():
    with tempfile.TemporaryDirectory() as tmpd:
        db_path = os.path.join(tmpd, "test_500001.db")
        bp = OMRBatchProcessor(
            db_path=db_path,
            template_json=os.path.join(ROOT_DIR, "template_coords.json"),
            schools_json=os.path.join(ROOT_DIR, "unsaac_schools.json"),
        )
        assert bp.engine.template_500001 is not None, "template_500001.json no fue cargado"

        expected_ans = {f"Q{q:02d}": "ABCDE"[(q * 3) % 5] for q in range(1, 81)}
        sheet = build_synthetic_500001_sheet(
            bp.engine.template_500001,
            dni="71234568",
            theme="Q",
            answers_map=expected_ans,
        )

        rotations = [
            (0, lambda i: i),
            (90, lambda i: cv2.rotate(i, cv2.ROTATE_90_CLOCKWISE)),
            (180, lambda i: cv2.rotate(i, cv2.ROTATE_180)),
            (270, lambda i: cv2.rotate(i, cv2.ROTATE_90_COUNTERCLOCKWISE)),
        ]

        # 1. Hoja completa 500001 en 0°, 90°, 180°, 270°
        for deg, fn in rotations:
            ori, st = bp.auto_orient_page(fn(sheet), expected_kind="auto")
            assert st == "full_sheet_500001", f"Falló hoja completa {deg}°: {st}"
            cut_x = int(ori.shape[1] * 0.382)
            al_id, _ = bp.engine.align_500001_half(ori[:, :cut_x], is_id=True)
            al_ans, _ = bp.engine.align_500001_half(ori[:, cut_x:], is_id=False)
            assert al_id is not None and al_ans is not None
            dni = bp.engine.read_identification_section(al_id, sheet_format="500001")
            ans = bp.engine.read_answers_section(al_ans, sheet_format="500001")
            s_id, c_id = bp.engine.read_500001_litho_strip(al_id, "identification")
            s_ans, c_ans = bp.engine.read_500001_litho_strip(al_ans, "answers")
            assert dni == "71234568", f"DNI erróneo en {deg}°: {dni}"
            assert ans["_THEME_"] == "Q", f"Tema erróneo en {deg}°: {ans['_THEME_']}"
            assert s_id is not None and s_id == s_ans and c_id == c_ans
            for qk, val in expected_ans.items():
                assert ans[qk] == val, f"Mismatch {qk} en {deg}°: {ans[qk]} != {val}"
        print("[OK] 1. Hoja completa Formato 500001 en 0°/90°/180°/270° (DNI + Tema + 80/80 + Litografía gemela).")

        # 2. Mitades desglosadas (Identificación y Respuestas) en 0°/90°/180°/270°
        cut_x = int(sheet.shape[1] * 0.382)
        id_half = sheet[:, :cut_x]
        ans_half = sheet[:, cut_x:]
        for deg, fn in rotations:
            ori_i, st_i = bp.auto_orient_page(fn(id_half), expected_kind="id")
            assert st_i == "single_id_500001", f"Falló ID desglosada {deg}°: {st_i}"
            al_i, _ = bp.engine.align_500001_half(ori_i, is_id=True)
            assert bp.engine.read_identification_section(al_i, sheet_format="500001") == "71234568"

            ori_a, st_a = bp.auto_orient_page(fn(ans_half), expected_kind="answers")
            assert st_a == "single_ans_500001", f"Falló ANS desglosada {deg}°: {st_a}"
            al_a, _ = bp.engine.align_500001_half(ori_a, is_id=False)
            assert bp.engine.read_answers_section(al_a, sheet_format="500001")["_THEME_"] == "Q"
        print("[OK] 2. Mitades desglosadas 500001 (ID y Respuestas) en 0°/90°/180°/270°.")

        # 3. Carga de Clave OMR en Paso 1 usando ficha Formato 500001 + flujo completo process_scanned_pdf + Auditor Visual
        key_img_path = os.path.join(tmpd, "clave_500001.png")
        cv2.imwrite(key_img_path, cv2.rotate(sheet, cv2.ROTATE_90_COUNTERCLOCKWISE))

        prev = bp.preview_single_key_from_omr(key_img_path, target_area="A", target_theme="Q")
        assert prev["ok"] and prev["detected_theme"] == "Q" and prev["valid_count"] == 80, prev
        all_keys, imported, warns = bp.import_keys_from_omr(key_img_path, target_area="A")
        assert "Q" in imported and len(imported["Q"]) == 80
        print("[OK] 3. Carga y vista previa de Clave OMR desde Formato 500001 (80/80).")

        # Procesar como examen real y verificar auditoría + overlay
        old_cwd = os.getcwd()
        try:
            os.chdir(tmpd)
            bp.process_scanned_pdf(key_img_path, expected_kind="auto")
            res = bp.reconcile_and_grade(all_keys, batch_area="A")
            assert len(res) == 1 and res[0]["student_id"] == "71234568" and res[0]["correct"] == 80 and res[0]["final_score"] == 20.0, res
            audit = bp.get_sheet_audit_data(res[0]["sheet_code"])
            assert audit["sheet_format"] == "500001"
            base = cv2.imread(audit["ans_image_path"])
            ov = bp.engine.generate_audit_overlay(base, audit["answers_dict"], imported["Q"], sheet_format=audit["sheet_format"])
            assert ov.shape == base.shape
        finally:
            os.chdir(old_cwd)
        print("[OK] 4. Pipeline completo (BD + Conciliación + Calificación 20.0 + Auditor Visual 500001).")

    print("[OK] TODAS LAS PRUEBAS DEL FORMATO HÍBRIDO 500001 PASARON AL 100%!")


if __name__ == "__main__":
    run_tests()
