"""
Pruebas de v1.2.0:
  1. Procesamiento paralelo multinúcleo sobre PDF multipágina (1 sola apertura de PDF).
  2. Guardado ligero de recortes de auditoría en JPEG escala de grises (~15x menor tamaño).
  3. Historial persistente processed_files (cantidad de archivos y páginas).
  4. Detección de archivos duplicados por nombre y por contenido idéntico (SHA-256 en copia renombrada).
  5. Cancelación limpia mediante stop_event.
"""

import os
import shutil
import sys
import threading

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from batch_processor import OMRBatchProcessor
from generate_batch_sheets import generate_mass_omr_sheets


def run_batch_history_and_perf_tests():
    db = "test_v12_perf.db"
    pdf1 = "test_v12_aula01.pdf"
    pdf_renamed = "test_v12_aula01_COPIA.pdf"

    for f in (db, pdf1, pdf_renamed):
        if os.path.exists(f):
            os.remove(f)

    # 1. Generar PDF multipágina (6 hojas)
    generate_mass_omr_sheets(output_pdf=pdf1, prefix="OMR-2026", start_num=501, quantity=6)
    shutil.copy2(pdf1, pdf_renamed)

    proc = OMRBatchProcessor(db_path=db)

    # 2. Procesar en paralelo (doc único + ThreadPoolExecutor + JPEG ligero)
    prog_calls = []
    info = proc.process_scanned_pdf(
        pdf1,
        progress_callback=lambda cur, tot: prog_calls.append((cur, tot)),
        expected_kind="full",
    )
    assert info["processed_pages"] == 6 and info["total_pages"] == 6 and not info["cancelled"], info
    assert prog_calls[-1] == (6, 6), prog_calls

    # Verificar que los recortes se guardaron en .jpg ligeros (< 500 KB c/u)
    jpg_ans = os.path.join("scanned_alignments", "OMR-2026-0501.jpg")
    jpg_id = os.path.join("scanned_alignments", "OMR-2026-0501_id.jpg")
    assert os.path.exists(jpg_ans) and os.path.exists(jpg_id), "No se generaron recortes JPEG"
    sz_ans_kb = os.path.getsize(jpg_ans) / 1024.0
    sz_id_kb = os.path.getsize(jpg_id) / 1024.0
    assert sz_ans_kb < 500 and sz_id_kb < 300, f"JPEG demasiado pesado: {sz_ans_kb:.1f}KB / {sz_id_kb:.1f}KB"
    print(f"[OK] 1. Procesamiento paralelo 6 págs + JPEG ligero ({sz_ans_kb:.0f} KB resp, {sz_id_kb:.0f} KB id)")

    # 3. Verificar historial processed_files
    cnt, total_pgs = proc.get_processed_files_summary()
    assert cnt == 1 and total_pgs == 6, (cnt, total_pgs)
    hist = proc.get_processed_files()
    assert len(hist) == 1 and hist[0]["file_name"] == os.path.basename(pdf1)
    print(f"[OK] 2. Historial processed_files: {cnt} archivo(s), {total_pgs} págs.")

    # 4. Detección de duplicados: mismo archivo y copia renombrada (SHA-256)
    dup_same = proc.check_file_already_processed(pdf1)
    assert dup_same is not None and dup_same["match_reason"] == "contenido_identico", dup_same

    dup_renamed = proc.check_file_already_processed(pdf_renamed)
    assert dup_renamed is not None and dup_renamed["match_reason"] == "contenido_identico", dup_renamed
    assert dup_renamed["file_name"] == os.path.basename(pdf1)
    print("[OK] 3. Detección de duplicado por nombre y copia renombrada (SHA-256) verificada.")

    # 5. Cancelación limpia vía stop_event
    ev = threading.Event()
    ev.set()
    cancel_info = proc.process_scanned_pdf(pdf1, expected_kind="full", stop_event=ev)
    assert cancel_info["cancelled"] is True and cancel_info["processed_pages"] == 0, cancel_info
    print("[OK] 4. Detención segura (stop_event) verificada.")

    # 6. Limpieza de lote limpia también processed_files
    proc.reset_database()
    assert proc.get_processed_files_summary() == (0, 0)
    assert proc.check_file_already_processed(pdf1) is None
    print("[OK] 5. Limpieza de lote reinicia processed_files correctamente.")

    for f in (db, pdf1, pdf_renamed):
        if os.path.exists(f):
            os.remove(f)

    print("\n[OK] TODAS LAS PRUEBAS DE HISTORIAL PDF, DUPLICADOS SHA-256 Y RENDIMIENTO PASARON AL 100%!")


if __name__ == "__main__":
    run_batch_history_and_perf_tests()
