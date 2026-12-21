"""
Aplicación de Escritorio OMR (Desktop GUI) - Versión Completa
Pestañas:
  1. Calificador de Lotes:
     - Selección de clave y pesos.
     - Carga de PDF escaneado con barra de progreso.
     - Tabla interactiva de resultados y conciliación.
     - Exportación a Excel.
  2. Generador Masivo para Impresión:
     - Configuración de prefijo (ej: OMR-2026).
     - Número de inicio (ej: 1).
     - Cantidad de hojas a imprimir (ej: 100, 300, 500).
     - Generación instantánea de PDF multipágina listo para imprenta.
"""

import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext
import threading
import os
import sys
import json
import webbrowser
from datetime import datetime
import cv2
import numpy as np
from batch_processor import OMRBatchProcessor
from generate_batch_sheets import generate_mass_omr_sheets
from version import APP_NAME, APP_VERSION, get_data_dir, get_resource_path, is_frozen
from updater import check_for_updates, download_installer, launch_installer
from licensing import (
    get_hardware_id,
    install_license_token,
    load_active_license,
    load_eula_text,
)
from win_dnd import enable_file_drop
from ui_notifications import (
    ModernMessageBox,
    SplashScreen,
    ToastManager,
    center_window,
    load_resized_logo,
)

messagebox = ModernMessageBox()


def show_eula_dialog(parent):
    """Muestra el Acuerdo de Licencia de Uso y Propiedad Intelectual (EULA)."""
    dlg = tk.Toplevel(parent)
    dlg.title(f"Acuerdo de Licencia (EULA) — {APP_NAME}")
    dlg.configure(bg="#F8FAFC")
    dlg.resizable(True, True)
    try:
        if parent is not None and parent.winfo_exists() and parent.winfo_viewable():
            dlg.transient(parent)
        dlg.grab_set()
    except Exception:
        pass
    center_window(dlg, 620, 460, parent=parent)
    dlg.deiconify()
    dlg.lift()

    hdr = tk.Frame(dlg, bg="#0F2942", height=48)
    hdr.pack(fill=tk.X)
    tk.Label(
        hdr,
        text="📜 Acuerdo de Licencia y Propiedad Intelectual",
        fg="#FFFFFF",
        bg="#0F2942",
        font=("Segoe UI", 11, "bold"),
        padx=16,
        pady=11,
    ).pack(anchor="w")

    txt = scrolledtext.ScrolledText(dlg, font=("Consolas", 9), wrap=tk.WORD, bg="#FFFFFF", fg="#0F172A")
    txt.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)
    txt.insert("1.0", load_eula_text())
    txt.config(state=tk.DISABLED)

    ttk.Button(dlg, text="Cerrar", command=dlg.destroy).pack(pady=(0, 12))
    dlg.wait_window()


def show_license_activation_dialog(parent, initial_info=None, allow_continue_only=False):
    """
    Ventana modal profesional para activar o renovar la licencia offline (Ed25519).
    Retorna el dict de licencia válida activada, o None si el usuario cierra sin activar.
    """
    info = initial_info or load_active_license()
    hwid = info.get("local_hwid") or get_hardware_id()
    result_holder = {"license": None}

    dlg = tk.Toplevel(parent)
    dlg.title(f"Activación de Licencia — {APP_NAME}")
    dlg.configure(bg="#F8FAFC")
    dlg.resizable(False, False)
    _lic_icon = load_resized_logo(get_resource_path("unsaac_logo.png"), size=(64, 64))
    if _lic_icon is not None:
        try:
            dlg._lic_icon = _lic_icon
            dlg.iconphoto(False, _lic_icon)
        except Exception:
            pass
    parent_visible = bool(parent is not None and parent.winfo_exists() and parent.winfo_viewable())
    try:
        if parent_visible:
            dlg.transient(parent)
        dlg.grab_set()
    except Exception:
        pass
    center_window(dlg, 650, 520, parent=parent if parent_visible else None)
    dlg.deiconify()
    dlg.lift()
    dlg.focus_force()
    try:
        dlg.attributes("-topmost", True)
        dlg.after(180, lambda: dlg.winfo_exists() and dlg.attributes("-topmost", False))
    except Exception:
        pass

    hdr = tk.Frame(dlg, bg="#0F2942", height=62)
    hdr.pack(fill=tk.X)
    tk.Label(
        hdr,
        text=f"🔑 Activación de Licencia — {APP_NAME}",
        fg="#FFFFFF",
        bg="#0F2942",
        font=("Segoe UI", 12, "bold"),
        padx=18,
        pady=6,
    ).pack(anchor="w", pady=(8, 0))
    tk.Label(
        hdr,
        text="Protección de propiedad intelectual y autorización por equipo/oficina",
        fg="#CBD5E1",
        bg="#0F2942",
        font=("Segoe UI", 8),
        padx=18,
    ).pack(anchor="w", pady=(0, 8))

    body = tk.Frame(dlg, bg="#F8FAFC", padx=18, pady=14)
    body.pack(fill=tk.BOTH, expand=True)

    # Banner de estado actual
    reason = info.get("reason") or "Se requiere una licencia válida para continuar."
    status_bg = "#ECFDF5" if info.get("valid") else "#FEF3C7"
    status_fg = "#065F46" if info.get("valid") else "#92400E"
    status_bd = "#A7F3D0" if info.get("valid") else "#FCD34D"
    st_box = tk.Frame(body, bg=status_bg, highlightbackground=status_bd, highlightthickness=1, padx=10, pady=8)
    st_box.pack(fill=tk.X, pady=(0, 10))
    tk.Label(
        st_box,
        text=reason,
        bg=status_bg,
        fg=status_fg,
        font=("Segoe UI", 9, "bold"),
        wraplength=580,
        justify="left",
    ).pack(anchor="w")

    # Hardware ID del equipo
    hw_frame = ttk.LabelFrame(body, text=" 1. Envía este ID de Equipo al Autor para obtener tu clave ", padding=10)
    hw_frame.pack(fill=tk.X, pady=(0, 10))
    hw_row = tk.Frame(hw_frame)
    hw_row.pack(fill=tk.X)

    hw_var = tk.StringVar(value=hwid)
    hw_entry = tk.Entry(
        hw_row,
        textvariable=hw_var,
        font=("Consolas", 12, "bold"),
        fg="#0F2942",
        bg="#EFF6FF",
        readonlybackground="#EFF6FF",
        relief="solid",
        bd=1,
        state="readonly",
    )
    hw_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8), ipady=4)

    def _copy_hwid():
        dlg.clipboard_clear()
        dlg.clipboard_append(hwid)
        messagebox.showinfo("ID Copiado", f"ID de equipo copiado al portapapeles:\n{hwid}", parent=dlg)

    ttk.Button(hw_row, text="📋 Copiar ID de Equipo", command=_copy_hwid).pack(side=tk.RIGHT)

    # Ingreso de clave o archivo .lic
    key_frame = ttk.LabelFrame(body, text=" 2. Pega tu Clave de Licencia (OMRLIC1...) o carga un archivo .lic ", padding=10)
    key_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

    token_txt = scrolledtext.ScrolledText(key_frame, height=7, font=("Consolas", 9), wrap=tk.WORD)
    token_txt.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

    def _load_lic_file():
        fpath = filedialog.askopenfilename(
            parent=dlg,
            title="Seleccionar archivo de licencia (.lic)",
            filetypes=[("Archivo de Licencia OMR", "*.lic *.txt"), ("Todos los archivos", "*.*")],
        )
        if not fpath:
            return
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            token_txt.delete("1.0", tk.END)
            token_txt.insert("1.0", content)
        except Exception as exc:
            messagebox.showerror("Error", f"No se pudo leer el archivo:\n{exc}", parent=dlg)

    def _activate():
        raw = token_txt.get("1.0", tk.END).strip()
        if not raw:
            messagebox.showwarning("Falta clave", "Pega una clave OMRLIC1 o carga un archivo .lic.", parent=dlg)
            return
        res = install_license_token(raw)
        if not res.get("valid"):
            messagebox.showerror("Licencia Inválida", res.get("reason", "Clave rechazada."), parent=dlg)
            return
        result_holder["license"] = res
        vig = "Perpetua" if res.get("is_perpetual") else f"Hasta {res.get('expires')}"
        messagebox.showinfo(
            "Licencia Activada",
            f"✅ ¡Licencia verificada y activada!\n\n"
            f"Oficina / Titular: {res.get('holder')}\n"
            f"ID de Licencia: {res.get('license_id') or '-'}\n"
            f"Vigencia: {vig}",
            parent=dlg,
        )
        dlg.destroy()

    mid_btns = tk.Frame(key_frame)
    mid_btns.pack(fill=tk.X)
    ttk.Button(mid_btns, text="📂 Cargar archivo .lic...", command=_load_lic_file).pack(side=tk.LEFT)
    ttk.Button(mid_btns, text="📜 Ver Acuerdo (EULA)", command=lambda: show_eula_dialog(dlg)).pack(side=tk.RIGHT)

    # Barra inferior
    bottom = tk.Frame(body, bg="#F8FAFC")
    bottom.pack(fill=tk.X)
    tk.Button(
        bottom,
        text="✅ Activar Licencia",
        command=_activate,
        bg="#059669",
        fg="#FFFFFF",
        font=("Segoe UI", 10, "bold"),
        relief="flat",
        padx=18,
        pady=7,
        cursor="hand2",
    ).pack(side=tk.LEFT)

    cancel_txt = "Cerrar" if allow_continue_only else "Salir"
    ttk.Button(bottom, text=cancel_txt, command=dlg.destroy).pack(side=tk.RIGHT)

    dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
    dlg.wait_window()
    return result_holder["license"]


class OMRApp:
    def __init__(self, root, splash=None, license_info=None):
        self.root = root
        messagebox.default_parent = root
        self.toast = ToastManager(root)
        self.license_info = license_info or load_active_license()

        if is_frozen():
            os.chdir(get_data_dir())
        self.root.title(f"{APP_NAME} v{APP_VERSION} — Admisión UNSAAC")
        self.root.geometry("1180x720")
        self.root.minsize(920, 620)

        # Ícono oficial UNSAAC en barra de título y barra de tareas
        self._window_icon_img = load_resized_logo(get_resource_path("unsaac_logo.png"), size=(64, 64))
        if self._window_icon_img is not None:
            try:
                self.root.iconphoto(True, self._window_icon_img)
            except Exception:
                pass

        if splash:
            splash.set_progress(25, "Iniciando motor óptico y catálogo UNSAAC...")
        self.processor = OMRBatchProcessor(db_path="omr_production.db")

        if splash:
            splash.set_progress(55, "Conectando base de datos y restaurando claves...")
        saved_keys = self.processor.load_answer_keys()
        self.multitheme_keys = saved_keys if saved_keys else {}
        self.teacher_key = self.multitheme_keys
        self.using_sample_keys = False

        if splash:
            splash.set_progress(80, "Construyendo interfaz de trabajo...")
        self.setup_ui()

        if splash:
            splash.set_progress(100, "¡Sistema listo!")
        days_rem = self.license_info.get("days_remaining")
        if self.license_info.get("valid") and days_rem is not None and days_rem <= 15:
            self.root.after(
                1200,
                lambda d=days_rem: self.toast.show(
                    "Licencia próxima a vencer",
                    f"Tu licencia vence en {d} día(s). Solicita renovación al autor.",
                    kind="warn",
                ),
            )
        # Verificar actualizaciones en segundo plano sin bloquear el arranque (tolerante a modo offline)
        self.root.after(1500, lambda: self.check_updates_async(silent_if_latest=True))

    def setup_ui(self):
        self.colors = {
            "bg": "#F4F6F9",
            "surface": "#FFFFFF",
            "surface_alt": "#F8FAFC",
            "border": "#CBD5E1",
            "navy": "#0F2942",
            "primary": "#1D4ED8",
            "primary_hover": "#1E40AF",
            "success": "#059669",
            "success_hover": "#047857",
            "text": "#0F172A",
            "muted": "#475569",
        }
        self.root.configure(bg=self.colors["bg"])

        style = ttk.Style()
        style.theme_use("clam")

        style.configure(".", font=("Segoe UI", 9), background=self.colors["bg"], foreground=self.colors["text"])
        style.configure("TFrame", background=self.colors["bg"])
        style.configure("Card.TFrame", background=self.colors["surface"])
        style.configure("TLabel", background=self.colors["bg"], foreground=self.colors["text"])
        style.configure("Card.TLabel", background=self.colors["surface"], foreground=self.colors["text"])
        style.configure("Muted.TLabel", background=self.colors["surface"], foreground=self.colors["muted"])

        style.configure("TLabelframe", background=self.colors["surface"], bordercolor=self.colors["border"], relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=self.colors["surface"], foreground=self.colors["navy"], font=("Segoe UI", 9, "bold"))

        style.configure("TNotebook", background=self.colors["bg"], borderwidth=0)
        style.configure("TNotebook.Tab", background="#E2E8F0", foreground="#334155", padding=[16, 7], font=("Segoe UI", 9, "bold"), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", self.colors["surface"])], foreground=[("selected", self.colors["navy"])])

        style.configure("TButton", padding=[12, 6], font=("Segoe UI", 9), background="#FFFFFF", foreground=self.colors["text"], bordercolor=self.colors["border"], relief="solid")
        style.map("TButton", background=[("active", "#F1F5F9"), ("disabled", "#E2E8F0")], foreground=[("disabled", "#94A3B8")])

        style.configure("Primary.TButton", padding=[14, 6], font=("Segoe UI", 9, "bold"), background=self.colors["primary"], foreground="#FFFFFF", bordercolor=self.colors["primary"])
        style.map("Primary.TButton", background=[("active", self.colors["primary_hover"]), ("disabled", "#93C5FD")], foreground=[("disabled", "#FFFFFF")])

        style.configure("Success.TButton", padding=[14, 6], font=("Segoe UI", 9, "bold"), background=self.colors["success"], foreground="#FFFFFF", bordercolor=self.colors["success"])
        style.map("Success.TButton", background=[("active", self.colors["success_hover"]), ("disabled", "#6EE7B7")], foreground=[("disabled", "#FFFFFF")])

        style.configure("TEntry", fieldbackground="#FFFFFF", bordercolor=self.colors["border"], padding=4)
        style.configure("TCombobox", fieldbackground="#FFFFFF", bordercolor=self.colors["border"], padding=4)
        style.configure("Horizontal.TProgressbar", troughcolor="#E2E8F0", background=self.colors["primary"], bordercolor="#E2E8F0", thickness=10)

        style.configure("Treeview", background="#FFFFFF", fieldbackground="#FFFFFF", foreground=self.colors["text"], rowheight=26, bordercolor=self.colors["border"], font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background="#F1F5F9", foreground=self.colors["navy"], font=("Segoe UI", 9, "bold"), relief="flat", padding=[6, 6])
        style.map("Treeview.Heading", background=[("active", "#E2E8F0")])
        style.map("Treeview", background=[("selected", "#DBEAFE")], foreground=[("selected", "#1E3A8A")])

        # Header banner institucional UNSAAC
        header = tk.Frame(self.root, bg=self.colors["navy"], height=66)
        header.pack(fill=tk.X, side=tk.TOP)
        header_inner = tk.Frame(header, bg=self.colors["navy"])
        header_inner.pack(fill=tk.X, padx=20, pady=9)
        tk.Frame(header, bg="#7A1C24", height=3).pack(fill=tk.X, side=tk.BOTTOM)

        header_left = tk.Frame(header_inner, bg=self.colors["navy"])
        header_left.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._header_logo_img = load_resized_logo(get_resource_path("unsaac_logo.png"), size=(40, 40))
        if self._header_logo_img is not None:
            tk.Label(header_left, image=self._header_logo_img, bg=self.colors["navy"]).pack(side=tk.LEFT, padx=(0, 12))

        header_titles = tk.Frame(header_left, bg=self.colors["navy"])
        header_titles.pack(side=tk.LEFT, fill=tk.X, expand=True)

        header_title = tk.Label(
            header_titles, text=APP_NAME,
            fg="#FFFFFF", bg=self.colors["navy"], font=("Segoe UI", 14, "bold")
        )
        header_title.pack(anchor="w")
        header_sub = tk.Label(
            header_titles, text="Universidad Nacional de San Antonio Abad del Cusco  •  Dirección de Admisión",
            fg="#CBD5E1", bg=self.colors["navy"], font=("Segoe UI", 9)
        )
        header_sub.pack(anchor="w", pady=(1, 0))

        header_right = tk.Frame(header_inner, bg=self.colors["navy"])
        header_right.pack(side=tk.RIGHT, anchor="e")

        self.version_badge_lbl = tk.Label(
            header_right,
            text=f"v{APP_VERSION}",
            fg="#E2E8F0",
            bg="#1E3A5F",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=3,
        )
        self.version_badge_lbl.pack(side=tk.LEFT, padx=(0, 8))

        lic_holder = (self.license_info.get("holder") or "Sin licencia").strip()
        if len(lic_holder) > 22:
            lic_holder = lic_holder[:20].rstrip() + "…"
        self.license_btn = tk.Button(
            header_right,
            text=f"🔑 {lic_holder}",
            command=self.open_license_info_dialog,
            bg="#065F46" if self.license_info.get("valid") else "#B45309",
            fg="#FFFFFF",
            activebackground="#047857",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=9,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.license_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.open_data_btn = tk.Button(
            header_right,
            text="📂 Datos",
            command=self.open_data_folder_action,
            bg="#1E3A5F",
            fg="#FFFFFF",
            activebackground="#2563EB",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=9,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.open_data_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.new_exam_btn = tk.Button(
            header_right,
            text="🧹 Nuevo Examen",
            command=self.reset_all_exam_action,
            bg="#991B1B",
            fg="#FFFFFF",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=9,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.new_exam_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.update_btn = tk.Button(
            header_right,
            text="🔄 Buscar actualización",
            command=lambda: self.check_updates_async(silent_if_latest=False),
            bg="#1E3A5F",
            fg="#FFFFFF",
            activebackground="#2563EB",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.update_btn.pack(side=tk.LEFT)

        # Notebook (Pestañas)
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill=tk.BOTH, expand=True, padx=14, pady=(10, 12))

        # Tab 1: Calificación
        tab_grade = ttk.Frame(notebook, padding=12)
        notebook.add(tab_grade, text=" 📊 Calificar Exámenes ")

        # Tab 2: Generador Masivo
        tab_generate = ttk.Frame(notebook, padding=14)
        notebook.add(tab_generate, text=" 🖨️ Generar Hojas para Imprenta ")

        self._setup_grading_tab(tab_grade)
        self._setup_generator_tab(tab_generate)

    def _setup_grading_tab(self, parent):
        self.current_step = 1
        self.last_results = []
        self.selected_files = []

        # === BARRA DE PROGRESO GUIADO (STEPPER 4 PASOS) ===
        self.stepper_bar = ttk.Frame(parent)
        self.stepper_bar.pack(fill=tk.X, pady=(0, 8))

        self.step_buttons = {}
        step_defs = [
            (1, "Paso 1: Reglas y Claves"),
            (2, "Paso 2: Padrón"),
            (3, "Paso 3: Vacantes"),
            (4, "Paso 4: Escaneo y Resultados"),
        ]
        for s_num, s_label in step_defs:
            btn = tk.Button(
                self.stepper_bar,
                text=s_label,
                font=("Segoe UI", 9, "bold"),
                relief=tk.FLAT,
                bd=0,
                highlightthickness=1,
                highlightbackground=self.colors["border"],
                padx=12,
                pady=8,
                cursor="hand2",
                command=lambda n=s_num: self._go_to_step(n),
            )
            btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)
            self.step_buttons[s_num] = btn

        # Barra resumen compacta (visible en Paso 4 para no invadir resultados)
        self.summary_bar = tk.Frame(
            parent,
            bg=self.colors["surface"],
            highlightbackground=self.colors["border"],
            highlightthickness=1,
            padx=12,
            pady=6,
        )
        self.summary_summary_var = tk.StringVar(value="")
        tk.Label(
            self.summary_bar,
            textvariable=self.summary_summary_var,
            font=("Segoe UI", 9, "bold"),
            bg=self.colors["surface"],
            fg=self.colors["navy"],
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, anchor="w")
        ttk.Button(
            self.summary_bar,
            text="⚙️ Configurar Pasos 1-3",
            command=lambda: self._go_to_step(1),
        ).pack(side=tk.RIGHT)

        # Contenedor dinámico de pasos
        self.step_container = ttk.Frame(parent)
        self.step_container.pack(fill=tk.BOTH, expand=True)

        self.step_frames = {}
        for s_num in (1, 2, 3, 4):
            self.step_frames[s_num] = ttk.Frame(self.step_container)

        # Variables compartidas
        self.correct_score_var = tk.StringVar(value="5.0")
        self.incorrect_score_var = tk.StringVar(value="0.0")
        self.blank_score_var = tk.StringVar(value="1.0")
        self.multiple_score_var = tk.StringVar(value="0.0")
        self.key_status_var = tk.StringVar()
        self.roster_status_var = tk.StringVar()
        self.vacancies_status_var = tk.StringVar()
        self.file_path_var = tk.StringVar(value="")
        self.batch_area_var = tk.StringVar(value="AUTO (Padrón)")
        self.key_omr_sources = {}
        self.selected_key_preview = ("A", "P")

        self._build_step1_frame(self.step_frames[1])
        self._build_step2_frame(self.step_frames[2])
        self._build_step3_frame(self.step_frames[3])
        self._build_step4_frame(self.step_frames[4])

        self._refresh_key_status_label()
        self._refresh_roster_status_label()
        self._refresh_vacancies_status_label()
        # Restaurar automáticamente los resultados guardados del último examen en Paso 4
        saved_results = self.processor.load_saved_results()
        if saved_results:
            self._update_table(saved_results, show_incident_alert=False)
            self.root.after(
                800,
                lambda n=len(saved_results): self.toast.show(
                    "Sesión restaurada",
                    f"Se cargaron automáticamente {n} registros guardados del último examen.",
                    kind="info",
                ),
            )
        else:
            self.last_results = []
            inc_count = len(self.processor.get_scan_incidents())
            audit_count = len(self.processor.get_audit_log())
            self.incidents_btn.config(text=f"⚠️ Incidencias de Escaneo ({inc_count})")
            self.audit_log_btn.config(text=f"📜 Bitácora Cambios ({audit_count})")
        self._refresh_match_cards()
        self._go_to_step(1)

    def _build_step1_frame(self, frame):
        box = tk.Frame(frame, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=20, pady=14)
        box.pack(fill=tk.BOTH, expand=True, pady=(4, 6))

        # Barra inferior fija antes de expandir el contenido
        nav = tk.Frame(box, bg=self.colors["surface"])
        nav.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        ttk.Button(nav, text="⏭️ Ir directo al Paso 4 (Escanear)", command=lambda: self._go_to_step(4)).pack(side=tk.LEFT)
        ttk.Button(nav, text="Siguiente: Paso 2 (Padrón) ➡️", style="Primary.TButton", command=lambda: self._go_to_step(2)).pack(side=tk.RIGHT)

        tk.Label(box, text="Paso 1 de 4 · Puntuación Oficial y Claves de Respuestas", font=("Segoe UI", 12, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(anchor="w")
        tk.Label(
            box,
            text="Haz 1 clic en cualquier celda Área/Tema para previsualizar, o DOBLE CLIC para cargar directamente su PDF/imagen de Hoja Clave (arrastrando o buscando).",
            font=("Segoe UI", 9),
            bg=self.colors["surface"],
            fg=self.colors["muted"],
            justify="left",
        ).pack(anchor="w", pady=(2, 10))

        score_frame = ttk.LabelFrame(box, text=" Regla de Calificación ", padding=8)
        score_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(score_frame, text="Correcta:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Entry(score_frame, textvariable=self.correct_score_var, width=6).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(score_frame, text="Incorrecta:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Entry(score_frame, textvariable=self.incorrect_score_var, width=6).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(score_frame, text="En Blanco:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Entry(score_frame, textvariable=self.blank_score_var, width=6).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(score_frame, text="Doble Marca:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Entry(score_frame, textvariable=self.multiple_score_var, width=6).pack(side=tk.LEFT)

        keys_frame = ttk.LabelFrame(box, text=" Claves de Respuestas Oficiales (Estado y Vista Previa) ", padding=10)
        keys_frame.pack(fill=tk.BOTH, expand=True)

        top_k = tk.Frame(keys_frame, bg=self.colors["surface"])
        top_k.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(
            top_k,
            text="⚙️ Administrar / Importar Claves (Excel / OMR)...",
            style="Primary.TButton",
            command=self.open_multitheme_dialog,
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Label(
            top_k,
            textvariable=self.key_status_var,
            font=("Segoe UI", 9, "bold"),
            style="Card.TLabel",
            foreground=self.colors["navy"],
        ).pack(side=tk.LEFT)

        # Matriz visual Área (A-D) x Tema (P-U)
        matrix_wrap = tk.Frame(keys_frame, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=8, pady=6)
        matrix_wrap.pack(fill=tk.X, pady=(0, 8))

        self.key_matrix_buttons = {}
        for col_i, t_lbl in enumerate(["P", "Q", "R", "S", "T", "U"], start=1):
            tk.Label(matrix_wrap, text=f"Tema {t_lbl}", font=("Segoe UI", 8, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"]).grid(row=0, column=col_i, padx=3, pady=(0, 3))
        for row_i, ar in enumerate(["A", "B", "C", "D"], start=1):
            tk.Label(matrix_wrap, text=f"Área {ar}", font=("Segoe UI", 8, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"], width=7, anchor="w").grid(row=row_i, column=0, padx=(2, 6), pady=2)
            for col_i, tm in enumerate(["P", "Q", "R", "S", "T", "U"], start=1):
                b = tk.Button(
                    matrix_wrap,
                    text=f"{tm}: —",
                    font=("Segoe UI", 8, "bold"),
                    relief=tk.FLAT,
                    bd=0,
                    padx=6,
                    pady=3,
                    cursor="hand2",
                    command=lambda a=ar, t=tm: self._select_key_preview(a, t),
                )
                b.bind("<Double-Button-1>", lambda _e, a=ar, t=tm: self.open_quick_key_drop_modal(a, t))
                b.grid(row=row_i, column=col_i, padx=3, pady=2, sticky="ew")
                matrix_wrap.grid_columnconfigure(col_i, weight=1)
                self.key_matrix_buttons[(ar, tm)] = b

        # Zona inferior de Vista Previa (Texto + PDF condicional)
        self.key_preview_split = tk.Frame(keys_frame, bg=self.colors["surface"])
        self.key_preview_split.pack(fill=tk.BOTH, expand=True)

        text_prev_frame = tk.Frame(self.key_preview_split, bg=self.colors["surface"])
        text_prev_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.key_preview_title_var = tk.StringVar(value="Vista Previa: Área A · Tema P")
        tk.Label(text_prev_frame, textvariable=self.key_preview_title_var, font=("Segoe UI", 9, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(anchor="w", pady=(0, 4))

        self.key_preview_text = tk.Text(
            text_prev_frame,
            wrap=tk.NONE,
            font=("Consolas", 9),
            bg="#F8FAFC",
            fg=self.colors["text"],
            relief="solid",
            bd=1,
            height=10,
            padx=8,
            pady=6,
        )
        self.key_preview_text.pack(fill=tk.BOTH, expand=True)
        self.key_preview_text.config(state=tk.DISABLED)

        # Panel PDF condicional (SOLO visible cuando la clave seleccionada vino de PDF/Imagen OMR)
        self.key_pdf_frame = tk.Frame(self.key_preview_split, bg=self.colors["surface"], padx=10)
        self.key_pdf_frame.pack_propagate(False)
        pdf_hdr = tk.Frame(self.key_pdf_frame, bg=self.colors["surface"])
        pdf_hdr.pack(fill=tk.X, pady=(0, 4))
        tk.Label(pdf_hdr, text="Hoja Clave OMR (PDF)", font=("Segoe UI", 9, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(side=tk.LEFT)
        ttk.Button(pdf_hdr, text="🔍 Ampliar / Auditar con Veedores", style="Primary.TButton", command=self.open_selected_key_omr_auditor).pack(side=tk.RIGHT)

        self.key_pdf_img_lbl = tk.Label(self.key_pdf_frame, bg="#F8FAFC", relief="solid", bd=1, cursor="hand2")
        self.key_pdf_img_lbl.pack(fill=tk.BOTH, expand=True)
        self.key_pdf_img_lbl.bind("<Button-1>", lambda _e: self.open_selected_key_omr_auditor())
        self.key_pdf_name_var = tk.StringVar(value="")
        tk.Label(self.key_pdf_frame, textvariable=self.key_pdf_name_var, font=("Segoe UI", 8), bg=self.colors["surface"], fg=self.colors["muted"]).pack(anchor="w", pady=(4, 0))

    def _select_key_preview(self, area, theme):
        self.selected_key_preview = (area, theme)
        self._refresh_key_matrix_and_preview()

    def _refresh_key_matrix_and_preview(self):
        if not hasattr(self, "key_matrix_buttons"):
            return
        keys_map = getattr(self, "multitheme_keys", {}) or {}
        using_sample = getattr(self, "using_sample_keys", False)
        sel_a, sel_t = getattr(self, "selected_key_preview", ("A", "P"))

        for (ar, tm), btn in self.key_matrix_buttons.items():
            q_dict = keys_map.get(ar, {}).get(tm, {}) if isinstance(keys_map.get(ar, {}), dict) else {}
            cnt = len(q_dict)
            is_sel = (ar == sel_a and tm == sel_t)
            if cnt == 0:
                txt = f"{tm} · —"
                bg, fg = ("#CBD5E1", "#1E293B") if is_sel else ("#F1F5F9", "#64748B")
            elif using_sample:
                txt = f"{tm} · Ejem"
                bg, fg = ("#F59E0B", "#FFFFFF") if is_sel else ("#FEF3C7", "#92400E")
            else:
                has_pdf = (ar, tm) in getattr(self, "key_omr_sources", {})
                pdf_tag = " 📄" if has_pdf else ""
                txt = f"{tm} · {cnt}{pdf_tag}"
                bg, fg = ("#059669", "#FFFFFF") if is_sel else ("#DCFCE7", "#166534")
            btn.config(
                text=txt,
                bg=bg,
                fg=fg,
                highlightthickness=2 if is_sel else 1,
                highlightbackground=self.colors["navy"] if is_sel else self.colors["border"],
            )

        # Renderizar preview de texto en 4 columnas (Q01-Q20 | Q21-Q40 | Q41-Q60 | Q61-Q80)
        q_dict = keys_map.get(sel_a, {}).get(sel_t, {}) if isinstance(keys_map.get(sel_a, {}), dict) else {}
        src_pdf = getattr(self, "key_omr_sources", {}).get((sel_a, sel_t))
        src_label = "Ejemplo" if using_sample else ("Hoja OMR" if src_pdf else ("Excel / Manual" if q_dict else "Sin cargar"))
        self.key_preview_title_var.set(f"Vista Previa: Área {sel_a} · Tema {sel_t}  ({len(q_dict)}/80 — {src_label})")

        if q_dict:
            lines = []
            for r in range(1, 21):
                row_parts = []
                for c in range(4):
                    qn = r + c * 20
                    qkey = f"Q{qn:02d}"
                    ans = q_dict.get(qkey, "-")
                    row_parts.append(f"{qkey}:{ans}")
                lines.append("   ".join(row_parts))
            text_out = "\n".join(lines)
        else:
            text_out = f"No hay claves cargadas para Área {sel_a} · Tema {sel_t}.\nUsa '⚙️ Administrar / Importar Claves' para cargarlas desde Excel o PDF OMR."

        self.key_preview_text.config(state=tk.NORMAL)
        self.key_preview_text.delete("1.0", tk.END)
        self.key_preview_text.insert("1.0", text_out)
        self.key_preview_text.config(state=tk.DISABLED)

        # Mostrar preview del PDF SOLO si se subió por PDF/Imagen OMR (ocupando espacio amplio)
        text_prev_frame = self.key_preview_text.master
        if src_pdf and os.path.exists(src_pdf) and not using_sample:
            try:
                from PIL import Image, ImageTk
                if src_pdf.lower().endswith(".pdf"):
                    import fitz
                    with fitz.open(src_pdf) as doc:
                        pix = doc[0].get_pixmap(dpi=140)
                        mode = "RGBA" if pix.alpha else "RGB"
                        pil_img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                else:
                    pil_img = Image.open(src_pdf)

                # Dar ancho compacto al texto (~360px) para que el PDF crezca ampliamente
                text_prev_frame.pack_forget()
                text_prev_frame.configure(width=355)
                text_prev_frame.pack_propagate(False)
                text_prev_frame.pack(side=tk.LEFT, fill=tk.Y)

                self.key_pdf_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(10, 0))
                self.root.update_idletasks()
                pw = self.key_pdf_img_lbl.winfo_width()
                ph = self.key_pdf_img_lbl.winfo_height()
                max_w = max(340, pw - 16) if pw > 60 else 520
                max_h = max(240, ph - 16) if ph > 60 else 340
                pil_img.thumbnail((max_w, max_h))
                tk_img = ImageTk.PhotoImage(pil_img)
                self.key_pdf_img_lbl.img_ref = tk_img
                self.key_pdf_img_lbl.config(image=tk_img, text="")
                self.key_pdf_name_var.set(f"{os.path.basename(src_pdf)}  (Clic para ampliar y auditar)")
            except Exception:
                self.key_pdf_frame.pack_forget()
                text_prev_frame.pack_propagate(True)
                text_prev_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        else:
            self.key_pdf_img_lbl.img_ref = None
            self.key_pdf_frame.pack_forget()
            text_prev_frame.pack_propagate(True)
            text_prev_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def open_selected_key_omr_auditor(self):
        sel_a, sel_t = getattr(self, "selected_key_preview", ("A", "P"))
        src_pdf = getattr(self, "key_omr_sources", {}).get((sel_a, sel_t))
        if not src_pdf or not os.path.exists(src_pdf):
            return
        q_dict = (getattr(self, "multitheme_keys", {}) or {}).get(sel_a, {}).get(sel_t, {})
        self._open_key_omr_auditor_window(sel_a, sel_t, src_pdf, q_dict)

    def open_quick_key_drop_modal(self, area, theme):
        """
        Modal de carga directa por doble clic en la matriz (Área + Tema específico).
        Soporta arrastrar y soltar PDF/imagen o búsqueda desde el explorador,
        mostrando conteo de preguntas revisadas y vista previa antes de guardar.
        """
        self._select_key_preview(area, theme)

        win = tk.Toplevel(self.root)
        win.title(f"Cargar Clave OMR — Área {area} · Tema {theme}")
        win.geometry("760x600")
        win.minsize(660, 520)
        win.configure(bg=self.colors["bg"])
        win.transient(self.root)
        win.grab_set()

        state = {
            "file_path": None,
            "preview": None,
            "loading": False,
        }

        # Encabezado
        hdr = tk.Frame(win, bg=self.colors["navy"], padx=18, pady=12)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            hdr,
            text=f"📥 Cargar Hoja Clave OMR  •  Área {area}  •  Tema {theme}",
            font=("Segoe UI", 12, "bold"),
            bg=self.colors["navy"],
            fg="#FFFFFF",
        ).pack(anchor="w")
        tk.Label(
            hdr,
            text="Arrastra el PDF o imagen de la Hoja Clave sobre esta ventana, o haz clic en la caja para buscar el archivo.",
            font=("Segoe UI", 9),
            bg=self.colors["navy"],
            fg="#CBD5E1",
        ).pack(anchor="w", pady=(2, 0))

        # Barra inferior fija
        footer = tk.Frame(win, bg=self.colors["bg"], padx=16, pady=10)
        footer.pack(side=tk.BOTTOM, fill=tk.X)

        audit_btn = ttk.Button(footer, text="🔍 Auditar Hoja (Zoom / Rotar)", state=tk.DISABLED)
        audit_btn.pack(side=tk.LEFT)

        cancel_btn = ttk.Button(footer, text="Cancelar", command=win.destroy)
        cancel_btn.pack(side=tk.RIGHT)

        save_btn = ttk.Button(
            footer,
            text=f"✅ Confirmar y Guardar Clave (Área {area} · Tema {theme})",
            style="Success.TButton",
            state=tk.DISABLED,
        )
        save_btn.pack(side=tk.RIGHT, padx=(0, 8))

        # Contenido principal
        body = tk.Frame(win, bg=self.colors["bg"], padx=16, pady=12)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Caja de carga (Drop Zone)
        drop_box = tk.Frame(
            body,
            bg="#EFF6FF",
            highlightbackground="#2563EB",
            highlightthickness=2,
            padx=16,
            pady=14,
            cursor="hand2",
        )
        drop_box.pack(fill=tk.X, pady=(0, 10))

        drop_title_var = tk.StringVar(
            value=f"📄 Arrastra aquí el PDF o imagen para Área {area} · Tema {theme}"
        )
        drop_sub_var = tk.StringVar(
            value="O haz clic en esta caja / botón para seleccionar el archivo (.pdf, .png, .jpg, .tiff)"
        )

        lbl_dt = tk.Label(
            drop_box,
            textvariable=drop_title_var,
            font=("Segoe UI", 10, "bold"),
            bg="#EFF6FF",
            fg="#1E3A8A",
            cursor="hand2",
        )
        lbl_dt.pack()
        lbl_ds = tk.Label(
            drop_box,
            textvariable=drop_sub_var,
            font=("Segoe UI", 8),
            bg="#EFF6FF",
            fg="#475569",
            cursor="hand2",
        )
        lbl_ds.pack(pady=(3, 8))

        browse_btn = ttk.Button(drop_box, text="📂 Buscar archivo PDF / Imagen...", style="Primary.TButton")
        browse_btn.pack()

        # Tarjeta de resumen de preguntas revisadas
        summary_frame = tk.Frame(
            body,
            bg=self.colors["surface"],
            highlightbackground=self.colors["border"],
            highlightthickness=1,
            padx=12,
            pady=8,
        )
        summary_frame.pack(fill=tk.X, pady=(0, 8))

        summary_main_var = tk.StringVar(value="Esperando archivo de Hoja Clave OMR...")
        summary_detail_var = tk.StringVar(value="Aquí verás el conteo de preguntas revisadas (0/80), tema detectado y distribución A-E.")
        summary_main_lbl = tk.Label(
            summary_frame,
            textvariable=summary_main_var,
            font=("Segoe UI", 10, "bold"),
            bg=self.colors["surface"],
            fg=self.colors["navy"],
            anchor="w",
        )
        summary_main_lbl.pack(fill=tk.X)
        summary_detail_lbl = tk.Label(
            summary_frame,
            textvariable=summary_detail_var,
            font=("Segoe UI", 8),
            bg=self.colors["surface"],
            fg=self.colors["muted"],
            anchor="w",
            justify="left",
            wraplength=700,
        )
        summary_detail_lbl.pack(fill=tk.X, pady=(2, 0))

        warn_lbl = tk.Label(
            body,
            text="",
            font=("Segoe UI", 8, "bold"),
            bg="#FEF3C7",
            fg="#92400E",
            anchor="w",
            justify="left",
            padx=10,
            pady=6,
            wraplength=700,
        )

        # Vista previa de las 80 respuestas reconocidas
        prev_box = ttk.LabelFrame(body, text=" Vista Previa de Preguntas Revisadas (Q01 - Q80) ", padding=8)
        prev_box.pack(fill=tk.BOTH, expand=True)

        prev_txt = tk.Text(
            prev_box,
            font=("Consolas", 9, "bold"),
            bg="#F8FAFC",
            fg=self.colors["text"],
            relief="flat",
            padx=10,
            pady=6,
        )
        prev_txt.pack(fill=tk.BOTH, expand=True)
        prev_txt.insert("1.0", "Selecciona o arrastra un PDF/imagen para analizar y previsualizar las 80 preguntas.")
        prev_txt.config(state=tk.DISABLED)

        def _render_preview(file_path, prev):
            state["loading"] = False
            state["file_path"] = file_path
            state["preview"] = prev
            browse_btn.config(state=tk.NORMAL)

            fname = os.path.basename(file_path)
            valid_cnt = prev.get("valid_count", 0)
            total_q = prev.get("total_questions", 80)
            blanks = prev.get("blank_questions", [])
            mults = prev.get("multiple_questions", [])
            det_theme = prev.get("detected_theme", "?")
            ans_map = prev.get("answers", {})
            warnings = prev.get("warnings", [])

            drop_title_var.set(f"📄 Archivo cargado: {fname}  (Pág. {prev.get('page_num', 1)}/{prev.get('total_pages', 1)})")
            drop_sub_var.set("Arrastra otro archivo o haz clic aquí si deseas reemplazarlo.")

            if prev.get("ok"):
                counts = {opt: sum(1 for v in ans_map.values() if v == opt) for opt in ("A", "B", "C", "D", "E")}
                dist_str = "  |  ".join(f"{k}: {v}" for k, v in counts.items())
                theme_ok = (det_theme == theme)
                theme_badge = f"Tema hoja: {det_theme} ✅" if theme_ok else f"Tema hoja: {det_theme} ⚠️ (se guardará en {theme})"
                summary_main_var.set(
                    f"✅ {valid_cnt} / {total_q} preguntas revisadas y reconocidas   •   {theme_badge}"
                )
                summary_main_lbl.config(fg="#065F46" if (valid_cnt == total_q and theme_ok) else "#B45309")
                summary_detail_var.set(
                    f"Válidas: {valid_cnt}   •   En blanco: {len(blanks)}   •   Doble marca: {len(mults)}   •   Distribución → {dist_str}"
                )
                save_btn.config(state=tk.NORMAL)
                audit_btn.config(state=tk.NORMAL)
            else:
                summary_main_var.set("❌ No se pudieron leer respuestas válidas de este archivo")
                summary_main_lbl.config(fg="#B91C1C")
                summary_detail_var.set("Verifica que el archivo sea una Hoja Clave OMR oficial con sus 4 marcadores de esquina visibles.")
                save_btn.config(state=tk.DISABLED)
                audit_btn.config(state=tk.NORMAL if os.path.exists(file_path) else tk.DISABLED)

            if warnings:
                warn_lbl.config(text="⚠️ " + "  |  ".join(warnings))
                warn_lbl.pack(fill=tk.X, pady=(0, 8), before=prev_box)
            else:
                warn_lbl.pack_forget()

            blank_set = set(blanks)
            mult_set = set(mults)
            lines = []
            for r in range(1, 21):
                parts = []
                for c in range(4):
                    qn = r + c * 20
                    qk = f"Q{qn:02d}"
                    if qk in ans_map:
                        val_disp = f" {ans_map[qk]} "
                    elif qk in mult_set:
                        val_disp = "DOB"
                    elif qk in blank_set:
                        val_disp = " — "
                    else:
                        val_disp = " — "
                    parts.append(f"{qk}:{val_disp}")
                lines.append("    ".join(parts))

            prev_txt.config(state=tk.NORMAL)
            prev_txt.delete("1.0", tk.END)
            prev_txt.insert("1.0", "\n".join(lines))
            prev_txt.config(state=tk.DISABLED)

        def _load_file(path):
            if not path or state["loading"]:
                return
            ext = os.path.splitext(path)[1].lower()
            if ext not in (".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif", ".webp"):
                messagebox.showwarning(
                    "Formato no soportado",
                    f"El archivo '{os.path.basename(path)}' no es un PDF ni imagen válida.",
                    parent=win,
                )
                return
            if not os.path.exists(path):
                return

            state["loading"] = True
            browse_btn.config(state=tk.DISABLED)
            save_btn.config(state=tk.DISABLED)
            audit_btn.config(state=tk.DISABLED)
            summary_main_var.set(f"⏳ Analizando Hoja Clave OMR: {os.path.basename(path)}...")
            summary_main_lbl.config(fg=self.colors["primary"])
            summary_detail_var.set("Leyendo marcadores fiduciarios, tema y las 80 burbujas...")
            warn_lbl.pack_forget()

            def _worker():
                try:
                    prev = self.processor.preview_single_key_from_omr(path, target_area=area, target_theme=theme)
                    win.after(0, lambda p=path, r=prev: _render_preview(p, r) if win.winfo_exists() else None)
                except Exception as exc:
                    err_s = str(exc)
                    def _on_err():
                        if not win.winfo_exists():
                            return
                        state["loading"] = False
                        browse_btn.config(state=tk.NORMAL)
                        summary_main_var.set("❌ Error al leer el archivo")
                        summary_main_lbl.config(fg="#B91C1C")
                        summary_detail_var.set(err_s)
                    win.after(0, _on_err)

            threading.Thread(target=_worker, daemon=True).start()

        def _browse():
            fpath = filedialog.askopenfilename(
                parent=win,
                title=f"Seleccionar Hoja Clave OMR (Área {area} · Tema {theme})",
                filetypes=[("PDF / Imágenes OMR", "*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tiff;*.tif")],
            )
            if fpath:
                _load_file(fpath)

        def _on_drop(paths):
            if paths and win.winfo_exists():
                _load_file(paths[0])

        def _open_audit():
            if state["file_path"] and os.path.exists(state["file_path"]):
                ans_map = (state["preview"] or {}).get("answers", {})
                self._open_key_omr_auditor_window(area, theme, state["file_path"], ans_map)

        def _confirm_save():
            prev = state.get("preview")
            fpath = state.get("file_path")
            if not prev or not prev.get("answers"):
                return
            if prev.get("theme_mismatch"):
                det = prev.get("detected_theme")
                if not messagebox.askyesno(
                    "Confirmar Tema Diferente",
                    f"La hoja física marca Tema '{det}', pero vas a guardarla en Área {area} · Tema {theme}.\n\n"
                    "¿Confirmas que deseas guardarla aquí?",
                    parent=win,
                ):
                    return
            existing = self.processor.load_answer_keys() or {}
            existing.setdefault(area, {})[theme] = dict(prev["answers"])
            self.processor.save_answer_keys(existing)
            self.multitheme_keys = existing
            self.teacher_key = self.multitheme_keys
            self.using_sample_keys = False
            self.key_omr_sources[(area, theme)] = fpath
            self.selected_key_preview = (area, theme)
            self._refresh_key_status_label()
            win.destroy()
            self.toast.show(
                "Clave guardada correctamente",
                f"Área {area} · Tema {theme} ({len(prev['answers'])}/80 preguntas reconocidas).",
                kind="success",
            )

        browse_btn.config(command=_browse)
        audit_btn.config(command=_open_audit)
        save_btn.config(command=_confirm_save)
        for w_click in (drop_box, lbl_dt, lbl_ds):
            w_click.bind("<Button-1>", lambda _e: _browse())

        # Habilitar Drag & Drop nativo de Windows sobre la ventana modal
        enable_file_drop(win, _on_drop)

    def _open_key_omr_auditor_window(self, sel_a, sel_t, src_pdf, q_dict):
        if not src_pdf or not os.path.exists(src_pdf):
            return

        win = tk.Toplevel(self.root)
        win.title(f"Auditoría Visual de Clave OMR — Área {sel_a} · Tema {sel_t}")
        win.geometry("1220x780")
        win.minsize(960, 620)
        win.configure(bg=self.colors["bg"])
        win.transient(self.root)

        # Barra superior
        hdr = tk.Frame(win, bg=self.colors["navy"], padx=16, pady=10)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            hdr,
            text=f"Verificación de Hoja Clave OMR  •  Área {sel_a}  •  Tema {sel_t}  ({len(q_dict)}/80 preguntas)",
            font=("Segoe UI", 11, "bold"),
            bg=self.colors["navy"],
            fg="#FFFFFF",
        ).pack(side=tk.LEFT)
        tk.Label(
            hdr,
            text=os.path.basename(src_pdf),
            font=("Segoe UI", 9),
            bg=self.colors["navy"],
            fg="#CBD5E1",
        ).pack(side=tk.RIGHT)

        # Barra inferior fija
        btns = tk.Frame(win, bg=self.colors["bg"], padx=14, pady=8)
        btns.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(btns, text="Cerrar", command=win.destroy).pack(side=tk.RIGHT)

        paned = ttk.PanedWindow(win, orient=tk.HORIZONTAL)
        paned.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=10)

        # Izquierda: Visor con Zoom y Scroll
        left_f = tk.Frame(paned, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=8, pady=8)
        right_f = tk.Frame(paned, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=12, pady=10)
        paned.add(left_f, weight=3)
        paned.add(right_f, weight=2)

        from PIL import Image, ImageTk
        if src_pdf.lower().endswith(".pdf"):
            import fitz
            with fitz.open(src_pdf) as doc:
                pix = doc[0].get_pixmap(dpi=200)
                mode = "RGBA" if pix.alpha else "RGB"
                base_img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
        else:
            base_img = Image.open(src_pdf)

        if not hasattr(self, "key_omr_rotations"):
            self.key_omr_rotations = {}

        view_state = {
            "scale": 0.65,
            "rot": self.key_omr_rotations.get((sel_a, sel_t), 0),
            "img": base_img,
        }

        def apply_rotation(delta_deg=0, set_deg=None):
            if set_deg is not None:
                view_state["rot"] = set_deg % 360
            else:
                view_state["rot"] = (view_state["rot"] + delta_deg) % 360
            self.key_omr_rotations[(sel_a, sel_t)] = view_state["rot"]
            rot = view_state["rot"]
            if rot == 90:
                view_state["img"] = base_img.transpose(Image.Transpose.ROTATE_270)
            elif rot == 180:
                view_state["img"] = base_img.transpose(Image.Transpose.ROTATE_180)
            elif rot == 270:
                view_state["img"] = base_img.transpose(Image.Transpose.ROTATE_90)
            else:
                view_state["img"] = base_img
            fit_width()

        z_bar = tk.Frame(left_f, bg=self.colors["surface"])
        z_bar.pack(fill=tk.X, pady=(0, 6))
        zoom_lbl_var = tk.StringVar(value="Zoom: 65% • 0°")

        canvas_wrap = tk.Frame(left_f, bg="#1E293B")
        canvas_wrap.pack(fill=tk.BOTH, expand=True)
        v_sb = ttk.Scrollbar(canvas_wrap, orient=tk.VERTICAL)
        h_sb = ttk.Scrollbar(canvas_wrap, orient=tk.HORIZONTAL)
        img_canvas = tk.Canvas(canvas_wrap, bg="#1E293B", yscrollcommand=v_sb.set, xscrollcommand=h_sb.set, highlightthickness=0)
        v_sb.config(command=img_canvas.yview)
        h_sb.config(command=img_canvas.xview)
        v_sb.pack(side=tk.RIGHT, fill=tk.Y)
        h_sb.pack(side=tk.BOTTOM, fill=tk.X)
        img_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        def render_zoom(new_scale=None):
            if new_scale is not None:
                view_state["scale"] = max(0.20, min(2.2, new_scale))
            cur_img = view_state["img"]
            sc = view_state["scale"]
            nw = max(100, int(cur_img.width * sc))
            nh = max(100, int(cur_img.height * sc))
            resized = cur_img.resize((nw, nh), Image.Resampling.LANCZOS)
            tk_im = ImageTk.PhotoImage(resized)
            img_canvas.img_ref = tk_im
            img_canvas.delete("all")
            img_canvas.create_image(0, 0, anchor="nw", image=tk_im)
            img_canvas.config(scrollregion=(0, 0, nw, nh))
            zoom_lbl_var.set(f"{int(sc * 100)}% • {view_state['rot']}°")

        def fit_width():
            win.update_idletasks()
            cw = max(400, img_canvas.winfo_width() - 18)
            render_zoom(cw / view_state["img"].width)

        ttk.Button(z_bar, text="↺ -90°", command=lambda: apply_rotation(-90)).pack(side=tk.LEFT, padx=(0, 3))
        ttk.Button(z_bar, text="↻ +90°", command=lambda: apply_rotation(90)).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(z_bar, text="🔍+", command=lambda: render_zoom(view_state["scale"] + 0.15)).pack(side=tk.LEFT, padx=(0, 3))
        ttk.Button(z_bar, text="🔍-", command=lambda: render_zoom(view_state["scale"] - 0.15)).pack(side=tk.LEFT, padx=(0, 3))
        ttk.Button(z_bar, text="📐 Ajustar", command=fit_width).pack(side=tk.LEFT, padx=(0, 3))
        ttk.Button(z_bar, text="100%", command=lambda: render_zoom(1.0)).pack(side=tk.LEFT, padx=(0, 8))
        tk.Label(z_bar, textvariable=zoom_lbl_var, font=("Segoe UI", 8, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(side=tk.RIGHT)

        img_canvas.bind("<MouseWheel>", lambda e: img_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))
        img_canvas.bind("<ButtonPress-1>", lambda e: img_canvas.scan_mark(e.x, e.y))
        img_canvas.bind("<B1-Motion>", lambda e: img_canvas.scan_dragto(e.x, e.y, gain=1))

        # Derecha: Respuestas Reconocidas en formato grande y claro para veedores
        tk.Label(right_f, text="Respuestas Reconocidas por el Sistema", font=("Segoe UI", 10, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(anchor="w")
        counts = {opt: sum(1 for v in q_dict.values() if v == opt) for opt in ("A", "B", "C", "D", "E")}
        dist_str = "   |   ".join(f"{k}: {v}" for k, v in counts.items())
        tk.Label(right_f, text=f"Distribución: {dist_str}", font=("Segoe UI", 8, "bold"), bg=self.colors["surface"], fg=self.colors["muted"]).pack(anchor="w", pady=(2, 8))

        cols_frame = tk.Frame(right_f, bg=self.colors["surface"])
        cols_frame.pack(fill=tk.BOTH, expand=True)

        ans_txt = tk.Text(
            cols_frame,
            font=("Consolas", 11, "bold"),
            bg="#F8FAFC",
            fg=self.colors["text"],
            relief="solid",
            bd=1,
            padx=12,
            pady=10,
        )
        ans_txt.pack(fill=tk.BOTH, expand=True)
        lines = []
        for r in range(1, 21):
            parts = []
            for c in range(4):
                qn = r + c * 20
                qk = f"Q{qn:02d}"
                parts.append(f"{qk}: {q_dict.get(qk, '-')}")
            lines.append("    ".join(parts))
        ans_txt.insert("1.0", "\n".join(lines))
        ans_txt.config(state=tk.DISABLED)

        apply_rotation(set_deg=view_state["rot"])

    def _build_step2_frame(self, frame):
        box = tk.Frame(frame, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=18, pady=12)
        box.pack(fill=tk.BOTH, expand=True, pady=(4, 6))

        # Barra inferior fija
        nav = tk.Frame(box, bg=self.colors["surface"])
        nav.pack(fill=tk.X, side=tk.BOTTOM, pady=(10, 0))
        ttk.Button(nav, text="⬅️ Anterior: Paso 1", command=lambda: self._go_to_step(1)).pack(side=tk.LEFT)
        ttk.Button(nav, text="Siguiente: Paso 3 (Vacantes) ➡️", style="Primary.TButton", command=lambda: self._go_to_step(3)).pack(side=tk.RIGHT)

        # Encabezado y acciones
        top_hdr = tk.Frame(box, bg=self.colors["surface"])
        top_hdr.pack(fill=tk.X, pady=(0, 8))
        tk.Label(top_hdr, text="Paso 2 de 4 · Padrón Oficial y Supervisión de Postulantes", font=("Segoe UI", 12, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(side=tk.LEFT)

        act_frame = tk.Frame(box, bg=self.colors["surface"])
        act_frame.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(act_frame, text="👥 Cargar Padrón (Excel/CSV)...", style="Primary.TButton", command=self.import_applicants_action).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(act_frame, text="📄 Plantilla Padrón", command=self.export_applicants_template_action).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(act_frame, text="📊 Estadísticas del Padrón", style="Success.TButton", command=self.open_roster_stats_modal).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(act_frame, text="🗑️ Limpiar Padrón", command=self.clear_applicants_action).pack(side=tk.LEFT)

        # Tarjeta resumen KPI rápido
        kpi_bar = tk.Frame(box, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=6)
        kpi_bar.pack(fill=tk.X, pady=(0, 8))
        tk.Label(kpi_bar, textvariable=self.roster_status_var, font=("Segoe UI", 9, "bold"), bg=self.colors["surface_alt"], fg="#065F46").pack(side=tk.LEFT)
        self.roster_kpi_extra_var = tk.StringVar(value="")
        tk.Label(kpi_bar, textvariable=self.roster_kpi_extra_var, font=("Segoe UI", 8, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"]).pack(side=tk.RIGHT)

        # Buscador y filtros en vivo
        filt_frame = tk.Frame(box, bg=self.colors["surface"])
        filt_frame.pack(fill=tk.X, pady=(0, 6))

        self.roster_search_var = tk.StringVar(value="")
        self.roster_area_filter_var = tk.StringVar(value="Todas")
        self.roster_school_filter_var = tk.StringVar(value="Todas")
        self.roster_filter_count_var = tk.StringVar(value="0 postulantes")

        tk.Label(filt_frame, text="🔍 Buscar:", font=("Segoe UI", 9, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(side=tk.LEFT, padx=(0, 4))
        search_ent = ttk.Entry(filt_frame, textvariable=self.roster_search_var, width=26)
        search_ent.pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(filt_frame, text="Área:", font=("Segoe UI", 9), bg=self.colors["surface"], fg=self.colors["text"]).pack(side=tk.LEFT, padx=(0, 4))
        self.roster_area_combo = ttk.Combobox(
            filt_frame,
            textvariable=self.roster_area_filter_var,
            values=["Todas", "A", "B", "C", "D"],
            state="readonly",
            width=8,
        )
        self.roster_area_combo.pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(filt_frame, text="Escuela:", font=("Segoe UI", 9), bg=self.colors["surface"], fg=self.colors["text"]).pack(side=tk.LEFT, padx=(0, 4))
        self.roster_school_combo = ttk.Combobox(
            filt_frame,
            textvariable=self.roster_school_filter_var,
            values=["Todas"],
            state="readonly",
            width=30,
        )
        self.roster_school_combo.pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(filt_frame, text="✕ Limpiar", command=self._reset_roster_filters).pack(side=tk.LEFT)
        tk.Label(filt_frame, textvariable=self.roster_filter_count_var, font=("Segoe UI", 8, "bold"), bg=self.colors["surface"], fg=self.colors["muted"]).pack(side=tk.RIGHT)

        self.roster_search_var.trace_add("write", lambda *_: self._apply_roster_filters())
        self.roster_area_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_roster_filters())
        self.roster_school_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_roster_filters())

        # Tabla completa de Postulantes
        tbl_wrap = tk.Frame(box, bg=self.colors["surface"])
        tbl_wrap.pack(fill=tk.BOTH, expand=True)

        r_cols = ("num", "dni", "name", "area", "c1", "school1", "c2", "school2", "room")
        self.roster_tree = ttk.Treeview(tbl_wrap, columns=r_cols, show="headings")
        col_defs = [
            ("num", "#", 45, "center"),
            ("dni", "DNI", 85, "center"),
            ("name", "Apellidos y Nombres", 230, "w"),
            ("area", "Área", 50, "center"),
            ("c1", "Cód. 1.ª", 65, "center"),
            ("school1", "Escuela (1.ª Opción)", 215, "w"),
            ("c2", "Cód. 2.ª", 65, "center"),
            ("school2", "Escuela (2.ª Opción)", 190, "w"),
            ("room", "Aula", 70, "center"),
        ]
        for cid, title, width, anch in col_defs:
            self.roster_tree.heading(cid, text=title)
            self.roster_tree.column(cid, width=width, anchor=anch, stretch=(cid in ("name", "school1")))

        self.roster_tree.tag_configure("odd", background="#FFFFFF")
        self.roster_tree.tag_configure("even", background="#F8FAFC")

        r_vsb = ttk.Scrollbar(tbl_wrap, orient="vertical", command=self.roster_tree.yview)
        r_hsb = ttk.Scrollbar(tbl_wrap, orient="horizontal", command=self.roster_tree.xview)
        self.roster_tree.configure(yscrollcommand=r_vsb.set, xscrollcommand=r_hsb.set)
        self.roster_tree.grid(row=0, column=0, sticky="nsew")
        r_vsb.grid(row=0, column=1, sticky="ns")
        r_hsb.grid(row=1, column=0, sticky="ew")
        tbl_wrap.grid_rowconfigure(0, weight=1)
        tbl_wrap.grid_columnconfigure(0, weight=1)

        self._roster_all_rows = []

    def _reset_roster_filters(self):
        self.roster_search_var.set("")
        self.roster_area_filter_var.set("Todas")
        self.roster_school_filter_var.set("Todas")
        self._apply_roster_filters()

    def _refresh_roster_table(self):
        if not hasattr(self, "roster_tree"):
            return
        rows = self.processor.get_all_applicants()
        self._roster_all_rows = rows
        stats = self.processor.get_applicants_statistics()

        if stats["total"] > 0:
            by_a = stats["by_area"]
            self.roster_kpi_extra_var.set(
                f"Escuelas: {stats['schools_count']}  •  "
                f"A:{by_a['A']}  B:{by_a['B']}  C:{by_a['C']}  D:{by_a['D']}  •  "
                f"Con 2.ª Opción: {stats['with_second_option']}"
            )
        else:
            self.roster_kpi_extra_var.set("Carga un Excel o CSV para supervisar postulantes")

        schools = sorted({r["career"] for r in rows if r.get("career")})
        cur_sel = self.roster_school_filter_var.get()
        self.roster_school_combo["values"] = ["Todas"] + schools
        if cur_sel not in self.roster_school_combo["values"]:
            self.roster_school_filter_var.set("Todas")

        self._apply_roster_filters()

    def _apply_roster_filters(self):
        if not hasattr(self, "roster_tree"):
            return
        q = (self.roster_search_var.get() or "").strip().lower()
        area_f = self.roster_area_filter_var.get()
        school_f = self.roster_school_filter_var.get()

        all_rows = getattr(self, "_roster_all_rows", [])
        filtered = []
        for r in all_rows:
            if area_f and area_f != "Todas" and (r.get("area") or "").upper() != area_f:
                continue
            if school_f and school_f != "Todas" and r.get("career") != school_f:
                continue
            if q:
                haystack = " ".join([
                    r.get("dni", ""),
                    r.get("full_name", ""),
                    r.get("career_code", ""),
                    r.get("career", ""),
                    r.get("career_code_2", ""),
                    r.get("career_2", ""),
                    r.get("classroom", ""),
                ]).lower()
                if q not in haystack:
                    continue
            filtered.append(r)

        for item in self.roster_tree.get_children():
            self.roster_tree.delete(item)

        for idx, r in enumerate(filtered, start=1):
            tag = "even" if idx % 2 == 0 else "odd"
            self.roster_tree.insert(
                "",
                tk.END,
                values=(
                    idx,
                    r["dni"],
                    r["full_name"],
                    r["area"],
                    r["career_code"],
                    r["career"],
                    r["career_code_2"],
                    r["career_2"],
                    r["classroom"],
                ),
                tags=(tag,),
            )
        self.roster_filter_count_var.set(f"Mostrando {len(filtered)} de {len(all_rows)} postulantes")

    def open_roster_stats_modal(self):
        """Muestra estadísticas detalladas del padrón: total, por Área y por Escuela Profesional."""
        stats = self.processor.get_applicants_statistics()
        if stats["total"] == 0:
            messagebox.showinfo("Sin Datos de Padrón", "Aún no hay postulantes cargados en el Padrón Oficial.")
            return

        win = tk.Toplevel(self.root)
        win.title("Estadísticas del Padrón Oficial de Postulantes")
        win.geometry("860x600")
        win.minsize(720, 500)
        win.configure(bg=self.colors["bg"])
        win.transient(self.root)

        hdr = tk.Frame(win, bg=self.colors["navy"], padx=18, pady=12)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            hdr,
            text="📊 Estadísticas del Padrón de Postulantes",
            font=("Segoe UI", 12, "bold"),
            bg=self.colors["navy"],
            fg="#FFFFFF",
        ).pack(anchor="w")
        tk.Label(
            hdr,
            text=f"Total de postulantes registrados: {stats['total']}   •   Escuelas con postulantes: {stats['schools_count']}",
            font=("Segoe UI", 9),
            bg=self.colors["navy"],
            fg="#CBD5E1",
        ).pack(anchor="w", pady=(2, 0))

        footer = tk.Frame(win, bg=self.colors["bg"], padx=16, pady=10)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(footer, text="Cerrar", command=win.destroy).pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=self.colors["bg"], padx=16, pady=12)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Tarjetas KPI generales
        cards_row = tk.Frame(body, bg=self.colors["bg"])
        cards_row.pack(fill=tk.X, pady=(0, 10))
        kpi_items = [
            ("Total Postulantes", str(stats["total"]), "#1D4ED8"),
            ("Escuelas Activas", str(stats["schools_count"]), "#0F766E"),
            ("Con 2.ª Opción", f"{stats['with_second_option']} ({(stats['with_second_option']*100/stats['total']):.1f}%)", "#059669"),
            ("Solo 1.ª Opción", str(stats["without_second_option"]), "#475569"),
        ]
        for title, val, accent in kpi_items:
            c = tk.Frame(cards_row, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=12, pady=8)
            c.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
            tk.Label(c, text=title, font=("Segoe UI", 8, "bold"), bg=self.colors["surface"], fg=self.colors["muted"]).pack(anchor="w")
            tk.Label(c, text=val, font=("Segoe UI", 13, "bold"), bg=self.colors["surface"], fg=accent).pack(anchor="w")

        # Desglose por Área (A, B, C, D)
        area_box = ttk.LabelFrame(body, text=" Distribución por Área Académica ", padding=10)
        area_box.pack(fill=tk.X, pady=(0, 10))
        area_row = tk.Frame(area_box, bg=self.colors["surface"])
        area_row.pack(fill=tk.X)
        for ar in ("A", "B", "C", "D"):
            cnt = stats["by_area"].get(ar, 0)
            pct = (cnt * 100.0 / stats["total"]) if stats["total"] else 0.0
            pill = tk.Frame(area_row, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=12, pady=6)
            pill.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
            tk.Label(pill, text=f"Área {ar}", font=("Segoe UI", 9, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"]).pack(anchor="w")
            tk.Label(pill, text=f"{cnt} postulantes ({pct:.1f}%)", font=("Segoe UI", 9), bg=self.colors["surface_alt"], fg="#0F172A").pack(anchor="w")

        # Desglose por Escuela Profesional con filtro de Área
        sch_box = ttk.LabelFrame(body, text=" Postulantes por Escuela Profesional ", padding=8)
        sch_box.pack(fill=tk.BOTH, expand=True)

        f_bar = tk.Frame(sch_box, bg=self.colors["surface"])
        f_bar.pack(fill=tk.X, pady=(0, 6))
        tk.Label(f_bar, text="Filtrar Área:", font=("Segoe UI", 9), bg=self.colors["surface"]).pack(side=tk.LEFT, padx=(0, 6))
        st_area_var = tk.StringVar(value="Todas")
        st_area_cb = ttk.Combobox(f_bar, textvariable=st_area_var, values=["Todas", "A", "B", "C", "D"], state="readonly", width=10)
        st_area_cb.pack(side=tk.LEFT)

        s_wrap = tk.Frame(sch_box, bg=self.colors["surface"])
        s_wrap.pack(fill=tk.BOTH, expand=True)
        scols = ("area", "code", "school", "opt1", "opt2", "pct")
        stree = ttk.Treeview(s_wrap, columns=scols, show="headings")
        for cid, txt, w, anch in [
            ("area", "Área", 55, "center"),
            ("code", "Código", 75, "center"),
            ("school", "Escuela Profesional", 340, "w"),
            ("opt1", "1.ª Opción", 95, "center"),
            ("opt2", "2.ª Opción", 95, "center"),
            ("pct", "% Total", 85, "center"),
        ]:
            stree.heading(cid, text=txt)
            stree.column(cid, width=w, anchor=anch, stretch=(cid == "school"))
        svsb = ttk.Scrollbar(s_wrap, orient="vertical", command=stree.yview)
        stree.configure(yscrollcommand=svsb.set)
        stree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        svsb.pack(side=tk.RIGHT, fill=tk.Y)

        def _populate_schools(_e=None):
            for it in stree.get_children():
                stree.delete(it)
            af = st_area_var.get()
            for row in stats["by_school"]:
                if af != "Todas" and row["area"] != af:
                    continue
                pct = (row["count_opt1"] * 100.0 / stats["total"]) if stats["total"] else 0.0
                stree.insert(
                    "",
                    tk.END,
                    values=(row["area"], row["career_code"], row["career"], row["count_opt1"], row["count_opt2"], f"{pct:.1f}%"),
                )

        st_area_cb.bind("<<ComboboxSelected>>", _populate_schools)
        _populate_schools()

    def _build_step3_frame(self, frame):
        box = tk.Frame(frame, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=18, pady=12)
        box.pack(fill=tk.BOTH, expand=True, pady=(4, 6))

        # Barra inferior fija
        nav = tk.Frame(box, bg=self.colors["surface"])
        nav.pack(fill=tk.X, side=tk.BOTTOM, pady=(10, 0))
        ttk.Button(nav, text="⬅️ Anterior: Paso 2", command=lambda: self._go_to_step(2)).pack(side=tk.LEFT)
        ttk.Button(nav, text="Siguiente: Paso 4 (Escanear y Calificar) ➡️", style="Primary.TButton", command=lambda: self._go_to_step(4)).pack(side=tk.RIGHT)

        tk.Label(box, text="Paso 3 de 4 · Cuadro de Vacantes (Vista Previa Permanente)", font=("Segoe UI", 12, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(anchor="w")

        act_frame = tk.Frame(box, bg=self.colors["surface"])
        act_frame.pack(fill=tk.X, pady=(6, 8))
        ttk.Button(act_frame, text="🏛️ Cargar Vacantes (Excel/CSV)...", style="Primary.TButton", command=self.import_vacancies_action).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(act_frame, text="📄 Plantilla Vacantes", command=self.export_vacancies_template_action).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(act_frame, text="🗑️ Limpiar Vacantes", command=self.clear_vacancies_action).pack(side=tk.LEFT)

        status_bar = tk.Frame(box, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=6)
        status_bar.pack(fill=tk.X, pady=(0, 8))
        tk.Label(status_bar, textvariable=self.vacancies_status_var, font=("Segoe UI", 9, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"]).pack(side=tk.LEFT)
        self.vacancies_kpi_extra_var = tk.StringVar(value="")
        tk.Label(status_bar, textvariable=self.vacancies_kpi_extra_var, font=("Segoe UI", 8, "bold"), bg=self.colors["surface_alt"], fg="#065F46").pack(side=tk.RIGHT)

        # Filtro rápido de vacantes
        vfilt = tk.Frame(box, bg=self.colors["surface"])
        vfilt.pack(fill=tk.X, pady=(0, 6))
        self.vac_search_var = tk.StringVar(value="")
        self.vac_area_filter_var = tk.StringVar(value="Todas")
        self.vac_filter_count_var = tk.StringVar(value="0 escuelas · 0 vacantes")

        tk.Label(vfilt, text="🔍 Buscar:", font=("Segoe UI", 9, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Entry(vfilt, textvariable=self.vac_search_var, width=28).pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(vfilt, text="Área:", font=("Segoe UI", 9), bg=self.colors["surface"]).pack(side=tk.LEFT, padx=(0, 4))
        self.vac_area_combo = ttk.Combobox(vfilt, textvariable=self.vac_area_filter_var, values=["Todas", "A", "B", "C", "D"], state="readonly", width=8)
        self.vac_area_combo.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(vfilt, text="✕ Limpiar", command=self._reset_vacancies_filters).pack(side=tk.LEFT)
        tk.Label(vfilt, textvariable=self.vac_filter_count_var, font=("Segoe UI", 8, "bold"), bg=self.colors["surface"], fg=self.colors["muted"]).pack(side=tk.RIGHT)

        self.vac_search_var.trace_add("write", lambda *_: self._apply_vacancies_filters())
        self.vac_area_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_vacancies_filters())

        # Tabla permanente de vacantes cargadas
        vtbl_wrap = tk.Frame(box, bg=self.colors["surface"])
        vtbl_wrap.pack(fill=tk.BOTH, expand=True)

        vcols = ("num", "area", "code", "abbr", "school", "seats", "min_score")
        self.vacancies_tree = ttk.Treeview(vtbl_wrap, columns=vcols, show="headings")
        for cid, title, width, anch in [
            ("num", "#", 45, "center"),
            ("area", "Área", 55, "center"),
            ("code", "Código", 80, "center"),
            ("abbr", "Siglas", 95, "center"),
            ("school", "Escuela Profesional", 380, "w"),
            ("seats", "Vacantes", 90, "center"),
            ("min_score", "Nota Mín.", 90, "center"),
        ]:
            self.vacancies_tree.heading(cid, text=title)
            self.vacancies_tree.column(cid, width=width, anchor=anch, stretch=(cid == "school"))

        self.vacancies_tree.tag_configure("odd", background="#FFFFFF")
        self.vacancies_tree.tag_configure("even", background="#F8FAFC")

        v_vsb = ttk.Scrollbar(vtbl_wrap, orient="vertical", command=self.vacancies_tree.yview)
        self.vacancies_tree.configure(yscrollcommand=v_vsb.set)
        self.vacancies_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        v_vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self._vacancies_all_rows = []

    def _reset_vacancies_filters(self):
        self.vac_search_var.set("")
        self.vac_area_filter_var.set("Todas")
        self._apply_vacancies_filters()

    def _refresh_vacancies_table(self):
        if not hasattr(self, "vacancies_tree"):
            return
        rows = self.processor.get_all_vacancies()
        self._vacancies_all_rows = rows
        if rows:
            by_a = {"A": 0, "B": 0, "C": 0, "D": 0}
            for r in rows:
                ar = (r.get("area") or "").upper()
                if ar in by_a:
                    by_a[ar] += r["seats"]
            self.vacancies_kpi_extra_var.set(
                f"Vacantes por Área → A:{by_a['A']}  B:{by_a['B']}  C:{by_a['C']}  D:{by_a['D']}  •  Nota Mín.: {self.processor.REGULATORY_MIN_SCORE:.1f}"
            )
        else:
            self.vacancies_kpi_extra_var.set("Carga el Excel de vacantes para previsualizar el cuadro aquí")
        self._apply_vacancies_filters()

    def _apply_vacancies_filters(self):
        if not hasattr(self, "vacancies_tree"):
            return
        q = (self.vac_search_var.get() or "").strip().lower()
        area_f = self.vac_area_filter_var.get()
        all_rows = getattr(self, "_vacancies_all_rows", [])

        filtered = []
        for r in all_rows:
            if area_f and area_f != "Todas" and (r.get("area") or "").upper() != area_f:
                continue
            if q:
                haystack = f"{r.get('career_code', '')} {r.get('career_abbr', '')} {r.get('career', '')} {r.get('area', '')}".lower()
                if q not in haystack:
                    continue
            filtered.append(r)

        for item in self.vacancies_tree.get_children():
            self.vacancies_tree.delete(item)

        seats_sum = 0
        for idx, r in enumerate(filtered, start=1):
            seats_sum += r["seats"]
            tag = "even" if idx % 2 == 0 else "odd"
            self.vacancies_tree.insert(
                "",
                tk.END,
                values=(idx, r["area"], r["career_code"], r["career_abbr"], r["career"], r["seats"], f"{r['min_score']:.1f}"),
                tags=(tag,),
            )
        self.vac_filter_count_var.set(f"Mostrando {len(filtered)} escuelas · {seats_sum} vacantes")

    def _build_step4_frame(self, frame):
        # Panel Ingesta en 3 Bloques: Identificación, Respuestas y Match/A4 Completa
        batch_frame = ttk.LabelFrame(frame, text=" Paso 4 de 4: Escaneo por Tipo de Ficha, Match y Calificación ", padding=8)
        batch_frame.pack(fill=tk.X, pady=(0, 8))

        self.id_card_stats_var = tk.StringVar(value="Leídas: 0  •  En Padrón: 0  •  DNI Dudoso: 0")
        self.ans_card_stats_var = tk.StringVar(value="Leídas: 0  •  Sin Tema: 0")
        self.match_card_stats_var = tk.StringVar(value="Match: 0  •  Solo ID: 0  •  Solo Resp.: 0  •  Fraude: 0")

        cards_row = tk.Frame(batch_frame, bg=self.colors["surface"])
        cards_row.pack(fill=tk.X, pady=(0, 6))
        for col_i in range(3):
            cards_row.grid_columnconfigure(col_i, weight=1, uniform="step4cards")

        # Bloque 1: Identificación (30%)
        c1 = tk.Frame(cards_row, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=8)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(c1, text="1. 🪪 Fichas de Identificación", font=("Segoe UI", 9, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"]).pack(anchor="w")
        tk.Label(c1, textvariable=self.id_card_stats_var, font=("Segoe UI", 8), bg=self.colors["surface_alt"], fg=self.colors["muted"]).pack(anchor="w", pady=(2, 6))
        self.btn_load_id = ttk.Button(
            c1,
            text="🪪 Cargar PDF Identificación...",
            style="Primary.TButton",
            command=lambda: self.open_pdf_queue_modal(scan_mode="id"),
        )
        self.btn_load_id.pack(anchor="w")

        # Bloque 2: Respuestas (70%)
        c2 = tk.Frame(cards_row, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=8)
        c2.grid(row=0, column=1, sticky="nsew", padx=3)
        tk.Label(c2, text="2. 📝 Fichas de Respuestas", font=("Segoe UI", 9, "bold"), bg=self.colors["surface_alt"], fg=self.colors["navy"]).pack(anchor="w")
        tk.Label(c2, textvariable=self.ans_card_stats_var, font=("Segoe UI", 8), bg=self.colors["surface_alt"], fg=self.colors["muted"]).pack(anchor="w", pady=(2, 6))
        self.btn_load_ans = ttk.Button(
            c2,
            text="📝 Cargar PDF Respuestas...",
            style="Primary.TButton",
            command=lambda: self.open_pdf_queue_modal(scan_mode="answers"),
        )
        self.btn_load_ans.pack(anchor="w")

        # Bloque 3: Match, Hoja A4 Completa y Calificación
        c3 = tk.Frame(cards_row, bg=self.colors["surface_alt"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=8)
        c3.grid(row=0, column=2, sticky="nsew", padx=(6, 0))
        tk.Label(c3, text="3. 🔗 Match / Hoja A4 Completa", font=("Segoe UI", 9, "bold"), bg=self.colors["surface_alt"], fg="#065F46").pack(anchor="w")
        self.match_stats_lbl = tk.Label(
            c3,
            textvariable=self.match_card_stats_var,
            font=("Segoe UI", 8, "bold"),
            bg=self.colors["surface_alt"],
            fg=self.colors["navy"],
            cursor="hand2",
        )
        self.match_stats_lbl.pack(anchor="w", pady=(2, 6))
        self.match_stats_lbl.bind("<Button-1>", lambda _e: self.open_search_filter_modal(initial_status="Sin Match (Solo ID / Resp.)"))

        c3_btns = tk.Frame(c3, bg=self.colors["surface_alt"])
        c3_btns.pack(fill=tk.X)
        self.btn_load_full = ttk.Button(
            c3_btns,
            text="📄 Hoja A4 Completa...",
            command=lambda: self.open_pdf_queue_modal(scan_mode="full"),
        )
        self.btn_load_full.pack(side=tk.LEFT, padx=(0, 5))
        self.process_btn = ttk.Button(
            c3_btns,
            text="⚡ Calificar",
            style="Success.TButton",
            command=self.recalculate_or_process_action,
        )
        self.process_btn.pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(c3_btns, text="🗑️ Lote", command=self.clear_batch_only_action).pack(side=tk.LEFT)

        # Fila inferior de control: Área + Progreso + Estado
        ctrl_row = tk.Frame(batch_frame, bg=self.colors["surface"])
        ctrl_row.pack(fill=tk.X, pady=(2, 0))
        tk.Label(ctrl_row, text="Área Lote:", font=("Segoe UI", 8, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(side=tk.LEFT, padx=(0, 4))
        area_combo = ttk.Combobox(
            ctrl_row,
            textvariable=self.batch_area_var,
            values=["AUTO (Padrón)", "Área A", "Área B", "Área C", "Área D"],
            state="readonly",
            width=14,
        )
        area_combo.pack(side=tk.LEFT, padx=(0, 10))
        self.progress_bar = ttk.Progressbar(ctrl_row, mode="determinate")
        self.progress_bar.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.stop_batch_btn = ttk.Button(ctrl_row, text="⏹ Detener", command=self.stop_processing_action, state=tk.DISABLED)
        self.stop_batch_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.status_lbl = ttk.Label(ctrl_row, text="Listo para escanear Identificaciones, Respuestas o Hojas A4 Completas.", style="Card.TLabel")
        self.status_lbl.pack(side=tk.RIGHT)
        self._stop_processing_event = threading.Event()

        # Panel Resultados Consolidados
        results_frame = ttk.LabelFrame(frame, text=" Resultados Consolidados ", padding=8)
        results_frame.pack(fill=tk.BOTH, expand=True)

        columns = ("pos", "code", "dni", "name", "career", "area", "roster", "theme", "sync", "correct", "incorrect", "blank", "multiple", "raw", "score", "admission", "opt2", "source", "status")
        self.tree = ttk.Treeview(results_frame, columns=columns, show="headings", height=9)
        self.tree.heading("pos", text="#")
        self.tree.heading("code", text="Código Hoja")
        self.tree.heading("dni", text="DNI")
        self.tree.heading("name", text="Apellidos y Nombres")
        self.tree.heading("career", text="1.ª Opción (Cód.)")
        self.tree.heading("area", text="Área")
        self.tree.heading("roster", text="Padrón")
        self.tree.heading("theme", text="Tema")
        self.tree.heading("sync", text="🛡️ Antifraude")
        self.tree.heading("correct", text="Buenas")
        self.tree.heading("incorrect", text="Malas")
        self.tree.heading("blank", text="Blancas")
        self.tree.heading("multiple", text="Dobles")
        self.tree.heading("raw", text="Ptos Brutos")
        self.tree.heading("score", text="Nota (0-20)")
        self.tree.heading("admission", text="Resultado Admisión")
        self.tree.heading("opt2", text="2.ª Opción")
        self.tree.heading("source", text="Origen (Pág.)")
        self.tree.heading("status", text="Estado Conciliación")

        self.tree.column("pos", width=32, anchor="center")
        self.tree.column("code", width=105, anchor="center")
        self.tree.column("dni", width=72, anchor="center")
        self.tree.column("name", width=165, anchor="w")
        self.tree.column("career", width=155, anchor="w")
        self.tree.column("area", width=42, anchor="center")
        self.tree.column("roster", width=105, anchor="center")
        self.tree.column("theme", width=45, anchor="center")
        self.tree.column("sync", width=110, anchor="center")
        self.tree.column("correct", width=50, anchor="center")
        self.tree.column("incorrect", width=46, anchor="center")
        self.tree.column("blank", width=50, anchor="center")
        self.tree.column("multiple", width=46, anchor="center")
        self.tree.column("raw", width=65, anchor="center")
        self.tree.column("score", width=70, anchor="center")
        self.tree.column("admission", width=145, anchor="center")
        self.tree.column("opt2", width=120, anchor="w")
        self.tree.column("source", width=105, anchor="center")
        self.tree.column("status", width=140, anchor="center")

        self.tree.tag_configure("fraud", background="#FFC7CE", foreground="#9C0006")
        self.tree.tag_configure("ok", foreground="#006100")
        self.tree.tag_configure("admitted", background="#E2EFDA", foreground="#006100")
        self.tree.tag_configure("observed", foreground="#B25900")
        self.tree.tag_configure("roster_warn", background="#FFF2CC", foreground="#7F6000")
        self.tree.tag_configure("nsp", foreground="#666666")

        tree_scroll_y = ttk.Scrollbar(results_frame, orient=tk.VERTICAL, command=self.tree.yview)
        tree_scroll_x = ttk.Scrollbar(results_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=tree_scroll_y.set, xscrollcommand=tree_scroll_x.set)
        tree_scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        tree_scroll_x.pack(side=tk.BOTTOM, fill=tk.X)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.tree.bind("<Double-1>", self.open_visual_auditor)

        footer = ttk.Frame(frame)
        footer.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(footer, text="🔍 Buscar / Filtrar", command=self.open_search_filter_modal).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(footer, text="🔗 Sin Match", command=lambda: self.open_search_filter_modal(initial_status="Sin Match (Solo ID / Resp.)")).pack(side=tk.LEFT, padx=(0, 6))
        self.processed_pdfs_btn = ttk.Button(footer, text="📚 PDFs Procesados (0)", command=self.open_processed_files_dialog)
        self.processed_pdfs_btn.pack(side=tk.LEFT, padx=(0, 6))
        self.incidents_btn = ttk.Button(footer, text="⚠️ Incidencias de Escaneo (0)", command=self.open_incidents_dialog)
        self.incidents_btn.pack(side=tk.LEFT, padx=(0, 6))
        self.audit_log_btn = ttk.Button(footer, text="📜 Bitácora Cambios (0)", command=self.open_audit_log_dialog)
        self.audit_log_btn.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(footer, text="📈 Psicometría / Claves", command=self.open_psychometrics_dialog).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(footer, text="🔄 Recalcular", command=self.recalculate_batch_action).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(footer, text="💡 Doble clic para Auditar", font=("Segoe UI", 8, "italic"), foreground="#555555").pack(side=tk.LEFT)
        ttk.Button(footer, text="📥 Exportar Excel (.xlsx)", style="Success.TButton", command=self.export_excel).pack(side=tk.RIGHT)

    def _go_to_step(self, step_num):
        self.current_step = step_num
        for n, frm in self.step_frames.items():
            frm.pack_forget()
        if step_num == 4:
            self.summary_bar.pack(fill=tk.X, pady=(0, 6), before=self.step_container)
        else:
            self.summary_bar.pack_forget()
        self.step_frames[step_num].pack(fill=tk.BOTH, expand=True)
        self._refresh_wizard_indicators()
        self._refresh_key_matrix_and_preview()

    def _refresh_wizard_indicators(self):
        if not hasattr(self, "step_buttons"):
            return
        using_sample = getattr(self, "using_sample_keys", False)
        has_keys = hasattr(self, "multitheme_keys") and bool(self.multitheme_keys)
        s1_icon = "🟢" if (has_keys and not using_sample) else ("🟡" if using_sample else "🔴")

        roster_cnt = self.processor.get_applicants_count()
        s2_icon = "🟢" if roster_cnt > 0 else "🟡"

        vac_cnt = self.processor.get_vacancies_count()
        s3_icon = "🟢" if vac_cnt > 0 else "🟡"

        res_cnt = len(getattr(self, "last_results", []))
        s4_icon = "🟢" if res_cnt > 0 else "⚪"

        labels = {
            1: f"{s1_icon} Paso 1: Reglas y Claves",
            2: f"{s2_icon} Paso 2: Padrón ({roster_cnt})",
            3: f"{s3_icon} Paso 3: Vacantes ({vac_cnt})",
            4: f"{s4_icon} Paso 4: Escaneo y Resultados",
        }
        for n, btn in self.step_buttons.items():
            is_active = (n == self.current_step)
            btn.config(
                text=labels[n],
                bg=self.colors["navy"] if is_active else self.colors["surface"],
                fg="#FFFFFF" if is_active else self.colors["text"],
                highlightbackground=self.colors["navy"] if is_active else self.colors["border"],
                relief=tk.FLAT,
            )

        if hasattr(self, "summary_summary_var"):
            k_txt = "Ejemplo (⚠️)" if using_sample else self.key_status_var.get()
            r_txt = f"{roster_cnt} post." if roster_cnt > 0 else "Sin padrón"
            v_txt = f"{vac_cnt} esc." if vac_cnt > 0 else "Sin vacantes"
            self.summary_summary_var.set(f"Resumen Config: {k_txt}  |  Padrón: {r_txt}  |  Vacantes: {v_txt}")

    def _setup_generator_tab(self, parent):
        box = ttk.LabelFrame(parent, text=" Configuración de Serialización Masiva para Impresión ", padding=20)
        box.pack(fill=tk.BOTH, expand=True)

        info = ttk.Label(
            box, 
            text="Esta herramienta genera un único archivo PDF listo para enviar a la imprenta o fotocopiadora.\n"
                 "Cada página A4 tendrá su código correlativo único y sus dos códigos de barras Code128 correspondientes.",
            font=("Segoe UI", 9)
        )
        info.pack(anchor="w", pady=(0, 20))

        grid = ttk.Frame(box)
        grid.pack(fill=tk.X, pady=5)

        ttk.Label(grid, text="Prefijo del Examen:").grid(row=0, column=0, sticky="w", pady=6)
        self.prefix_var = tk.StringVar(value="OMR-2026")
        ttk.Entry(grid, textvariable=self.prefix_var, width=15).grid(row=0, column=1, sticky="w", padx=10, pady=6)

        ttk.Label(grid, text="Número Inicial:").grid(row=1, column=0, sticky="w", pady=6)
        self.start_num_var = tk.StringVar(value="1")
        ttk.Entry(grid, textvariable=self.start_num_var, width=15).grid(row=1, column=1, sticky="w", padx=10, pady=6)

        ttk.Label(grid, text="Cantidad de Hojas a Imprimir:").grid(row=2, column=0, sticky="w", pady=6)
        self.qty_var = tk.StringVar(value="100")
        ttk.Entry(grid, textvariable=self.qty_var, width=15).grid(row=2, column=1, sticky="w", padx=10, pady=6)

        self.gen_progress = ttk.Progressbar(box, mode="determinate")
        self.gen_progress.pack(fill=tk.X, pady=(20, 5))
        self.gen_status_lbl = ttk.Label(box, text="Listo para generar.")
        self.gen_status_lbl.pack(anchor="w", pady=(0, 15))

        btn_row = ttk.Frame(box)
        btn_row.pack(fill=tk.X)
        self.generate_btn = ttk.Button(btn_row, text="📄 Generar Lote PDF para Impresión", command=self.start_mass_generation)
        self.generate_btn.pack(side=tk.LEFT)

    def _refresh_key_status_label(self):
        if not hasattr(self, "multitheme_keys") or not self.multitheme_keys:
            self.key_status_var.set("Sin claves cargadas")
        elif getattr(self, "using_sample_keys", False):
            self.key_status_var.set("Claves de ejemplo (cargar claves reales por Área A-D)")
        else:
            parts = []
            for ar in sorted(self.multitheme_keys.keys()):
                t_map = self.multitheme_keys.get(ar, {})
                if isinstance(t_map, dict) and t_map:
                    parts.append(f"Área {ar}({','.join(sorted(t_map.keys()))})")
            self.key_status_var.set("Claves: " + (" | ".join(parts) if parts else "Vacías"))
        self._refresh_wizard_indicators()
        self._refresh_key_matrix_and_preview()

    def _refresh_roster_status_label(self):
        cnt = self.processor.get_applicants_count()
        if cnt > 0:
            by_area = self.processor.get_applicants_summary_by_area()
            area_str = ", ".join(f"{a}:{n}" for a, n in sorted(by_area.items()))
            self.roster_status_var.set(f"✅ Padrón activo: {cnt} postulantes ({area_str})")
        else:
            self.roster_status_var.set("Sin padrón cargado (opcional, permite mostrar Nombres y Carrera)")
        self._refresh_roster_table()
        self._refresh_wizard_indicators()
        self._refresh_key_matrix_and_preview()

    def import_applicants_action(self):
        path = filedialog.askopenfilename(
            title="Seleccionar Padrón de Postulantes",
            filetypes=[("Excel / CSV", "*.xlsx;*.xls;*.csv")]
        )
        if not path:
            return
        try:
            preview = self.processor.preview_applicants_import(path, strict_codes=True)
            self._open_roster_preview_modal(path, preview)
        except Exception as e:
            messagebox.showerror("Error al Leer Padrón", str(e))

    def _open_roster_preview_modal(self, file_path, preview):
        win = tk.Toplevel(self.root)
        win.title("Vista Previa e Inspección de Padrón")
        win.geometry("920x580")
        win.transient(self.root)
        win.grab_set()

        summary = preview["summary"]
        errors = preview["errors"]
        warnings = preview["warnings"]
        records = preview["records"]
        dups = preview["duplicates"]
        all_errors = list(errors) + [d for d in dups if d not in errors]

        hdr = ttk.Frame(win, padding=10)
        hdr.pack(fill=tk.X)
        ttk.Label(hdr, text=f"Archivo: {os.path.basename(file_path)}", font=("Segoe UI", 10, "bold")).pack(anchor="w")

        area_str = " | ".join(f"Área {k}: {v}" for k, v in sorted(summary["by_area"].items())) or "Ninguna"
        ttk.Label(
            hdr,
            text=f"Registros válidos: {summary['total']}   |   Con 2.ª Opción: {summary['with_opt2']}   |   {area_str}",
            font=("Segoe UI", 9),
            foreground="#1F4E79",
        ).pack(anchor="w", pady=(3, 6))

        if all_errors:
            banner_txt = f"❌ SE DETECTARON {len(all_errors)} ERROR(ES) CRÍTICOS (incl. {len(dups)} DNI duplicado(s)). Cancela y corrige tu Excel/CSV antes de importar."
            banner_bg, banner_fg = "#FFC7CE", "#9C0006"
        elif warnings:
            banner_txt = f"⚠️ Sin errores críticos. Hay {len(warnings)} advertencia(s) (revisa la pestaña Advertencias)."
            banner_bg, banner_fg = "#FFF2CC", "#7F6000"
        else:
            banner_txt = "✅ Validación exitosa: sin duplicados ni códigos de carrera inválidos."
            banner_bg, banner_fg = "#E2EFDA", "#006100"

        tk.Label(hdr, text=banner_txt, bg=banner_bg, fg=banner_fg, font=("Segoe UI", 9, "bold"), padx=10, pady=6, anchor="w").pack(fill=tk.X)

        nb = ttk.Notebook(win)
        nb.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        # Tab 1: Vista Previa de Postulantes
        tab_prev = ttk.Frame(nb)
        nb.add(tab_prev, text=f"Vista Previa ({min(len(records), 100)} de {len(records)})")
        cols = ("dni", "name", "c1", "car1", "area", "c2", "car2")
        tv = ttk.Treeview(tab_prev, columns=cols, show="headings")
        for c, t, w in [
            ("dni", "DNI", 80),
            ("name", "Apellidos y Nombres", 240),
            ("c1", "Cód. 1ª", 65),
            ("car1", "1.ª Opción", 190),
            ("area", "Área", 45),
            ("c2", "Cód. 2ª", 65),
            ("car2", "2.ª Opción", 170),
        ]:
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="center" if c in ("dni", "c1", "area", "c2") else "w")
        sb = ttk.Scrollbar(tab_prev, orient=tk.VERTICAL, command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        tv.pack(fill=tk.BOTH, expand=True)
        for rec in records[:100]:
            # (dni, full_name, career, career_code, career_abbr, career_2, career_code_2, career_abbr_2, area, classroom)
            tv.insert("", tk.END, values=(
                rec[0], rec[1], rec[3], rec[2],
                rec[8], rec[6], rec[5]
            ))

        # Tab 2: Errores / Duplicados
        tab_err = ttk.Frame(nb)
        nb.add(tab_err, text=f"Errores / Duplicados ({len(all_errors)})")
        err_txt = tk.Text(tab_err, wrap=tk.WORD, font=("Consolas", 9))
        err_txt.pack(fill=tk.BOTH, expand=True)
        err_txt.insert("1.0", "\n".join(all_errors) if all_errors else "No se encontraron errores ni DNIs duplicados.")
        err_txt.config(state=tk.DISABLED)

        # Tab 3: Advertencias
        tab_warn = ttk.Frame(nb)
        nb.add(tab_warn, text=f"Advertencias ({len(warnings)})")
        warn_txt = tk.Text(tab_warn, wrap=tk.WORD, font=("Consolas", 9))
        warn_txt.pack(fill=tk.BOTH, expand=True)
        warn_txt.insert("1.0", "\n".join(warnings) if warnings else "Sin advertencias.")
        warn_txt.config(state=tk.DISABLED)

        if all_errors:
            nb.select(tab_err)

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X)

        def confirm_import():
            count = self.processor.commit_applicants_records(records, replace_existing=True)
            self._refresh_roster_status_label()
            win.destroy()
            messagebox.showinfo("Padrón Cargado", f"Se importaron {count} postulantes al padrón oficial.")

        ttk.Button(btns, text="❌ Cancelar y Revisar Archivo", command=win.destroy).pack(side=tk.LEFT)
        confirm_btn = ttk.Button(btns, text="✅ Confirmar e Importar Padrón", command=confirm_import)
        confirm_btn.pack(side=tk.RIGHT)
        if all_errors or not records:
            confirm_btn.config(state=tk.DISABLED)

    def export_applicants_template_action(self):
        save_path = filedialog.asksaveasfilename(
            title="Guardar Plantilla de Padrón",
            defaultextension=".xlsx",
            initialfile="plantilla_padron_postulantes.xlsx",
            filetypes=[("Excel", "*.xlsx")]
        )
        if not save_path:
            return
        try:
            self.processor.export_applicants_template_excel(save_path)
            messagebox.showinfo("Plantilla Generada", f"Plantilla guardada en:\n{save_path}")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def clear_applicants_action(self):
        if messagebox.askyesno("Confirmar", "¿Deseas limpiar el padrón de postulantes cargado?"):
            self.processor.clear_applicants()
            self._refresh_roster_status_label()

    def _refresh_vacancies_status_label(self):
        cnt, total_seats = self.processor.get_vacancies_summary()
        if cnt > 0:
            self.vacancies_status_var.set(f"✅ Cuadro activo: {cnt} escuelas ({total_seats} vacantes)")
        else:
            self.vacancies_status_var.set("Sin cuadro de vacantes (opcional, asigna Ingresó / Arrastre)")
        self._refresh_vacancies_table()
        self._refresh_wizard_indicators()
        self._refresh_key_matrix_and_preview()

    def import_vacancies_action(self):
        path = filedialog.askopenfilename(
            title="Seleccionar Cuadro de Vacantes",
            filetypes=[("Excel / CSV", "*.xlsx;*.xls;*.csv")]
        )
        if not path:
            return
        try:
            preview = self.processor.preview_vacancies_import(path, strict_codes=True)
            self._open_vacancies_preview_modal(path, preview)
        except Exception as e:
            messagebox.showerror("Error al Leer Vacantes", str(e))

    def _open_vacancies_preview_modal(self, file_path, preview):
        win = tk.Toplevel(self.root)
        win.title("Vista Previa de Cuadro de Vacantes")
        win.geometry("860x540")
        win.transient(self.root)
        win.grab_set()

        summary = preview["summary"]
        errors = preview["errors"]
        warnings = preview["warnings"]
        records = preview["records"]

        dups = preview.get("duplicates", [])
        all_errors = list(errors) + [d for d in dups if d not in errors]

        hdr = ttk.Frame(win, padding=10)
        hdr.pack(fill=tk.X)
        ttk.Label(hdr, text=f"Archivo: {os.path.basename(file_path)}", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        area_str = " | ".join(f"Área {k}: {v} vac." for k, v in sorted(summary["by_area"].items())) or "Ninguna"
        ttk.Label(
            hdr,
            text=f"Escuelas válidas: {summary['schools']}   |   Total Vacantes: {summary['total_seats']}   |   {area_str}",
            font=("Segoe UI", 9),
            foreground="#1F4E79",
        ).pack(anchor="w", pady=(3, 6))

        if all_errors:
            banner_txt = f"❌ SE DETECTARON {len(all_errors)} ERROR(ES) CRÍTICOS (códigos inválidos o duplicados). Cancela y corrige el archivo."
            banner_bg, banner_fg = "#FFC7CE", "#9C0006"
        elif warnings:
            banner_txt = f"⚠️ Sin errores críticos. Hay {len(warnings)} advertencia(s)."
            banner_bg, banner_fg = "#FFF2CC", "#7F6000"
        else:
            banner_txt = "✅ Validación exitosa: códigos de escuela verificados."
            banner_bg, banner_fg = "#E2EFDA", "#006100"

        tk.Label(hdr, text=banner_txt, bg=banner_bg, fg=banner_fg, font=("Segoe UI", 9, "bold"), padx=10, pady=6, anchor="w").pack(fill=tk.X)

        nb = ttk.Notebook(win)
        nb.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        tab_prev = ttk.Frame(nb)
        nb.add(tab_prev, text=f"Escuelas ({len(records)})")
        cols = ("code", "abbr", "name", "area", "vac")
        tv = ttk.Treeview(tab_prev, columns=cols, show="headings")
        for c, t, w in [
            ("code", "Código", 75),
            ("abbr", "Siglas", 95),
            ("name", "Escuela Profesional", 340),
            ("area", "Área", 55),
            ("vac", "Vacantes", 80),
        ]:
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="center" if c in ("code", "area", "vac") else "w")
        sb = ttk.Scrollbar(tab_prev, orient=tk.VERTICAL, command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        tv.pack(fill=tk.BOTH, expand=True)
        for rec in records:
            # (career, career_code, career_abbr, area, seats, min_score)
            tv.insert("", tk.END, values=(rec[1], rec[2], rec[0], rec[3], rec[4]))

        tab_err = ttk.Frame(nb)
        nb.add(tab_err, text=f"Errores ({len(all_errors)})")
        err_txt = tk.Text(tab_err, wrap=tk.WORD, font=("Consolas", 9))
        err_txt.pack(fill=tk.BOTH, expand=True)
        err_txt.insert("1.0", "\n".join(all_errors) if all_errors else "Sin errores.")
        err_txt.config(state=tk.DISABLED)

        tab_warn = ttk.Frame(nb)
        nb.add(tab_warn, text=f"Advertencias ({len(warnings)})")
        warn_txt = tk.Text(tab_warn, wrap=tk.WORD, font=("Consolas", 9))
        warn_txt.pack(fill=tk.BOTH, expand=True)
        warn_txt.insert("1.0", "\n".join(warnings) if warnings else "Sin advertencias.")
        warn_txt.config(state=tk.DISABLED)

        if all_errors:
            nb.select(tab_err)

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X)

        def confirm_vacancies():
            count = self.processor.commit_vacancies_records(records, replace_existing=True)
            self._refresh_vacancies_status_label()
            win.destroy()
            messagebox.showinfo("Vacantes Cargadas", f"Se cargaron vacantes para {count} escuela(s) profesional(es).")

        ttk.Button(btns, text="❌ Cancelar y Revisar Archivo", command=win.destroy).pack(side=tk.LEFT)
        confirm_btn = ttk.Button(btns, text="✅ Confirmar e Importar Vacantes", command=confirm_vacancies)
        confirm_btn.pack(side=tk.RIGHT)
        if all_errors or not records:
            confirm_btn.config(state=tk.DISABLED)

    def export_vacancies_template_action(self):
        save_path = filedialog.asksaveasfilename(
            title="Guardar Plantilla de Cuadro de Vacantes",
            defaultextension=".xlsx",
            initialfile="plantilla_cuadro_vacantes.xlsx",
            filetypes=[("Excel", "*.xlsx")]
        )
        if not save_path:
            return
        try:
            self.processor.export_vacancies_template_excel(save_path)
            messagebox.showinfo("Plantilla Generada", f"Plantilla guardada en:\n{save_path}")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def clear_vacancies_action(self):
        if messagebox.askyesno("Confirmar", "¿Deseas limpiar el cuadro de vacantes cargado?"):
            self.processor.clear_vacancies()
            self._refresh_vacancies_status_label()

    def recalculate_batch_action(self):
        try:
            res = self._regrade_current_batch(show_incident_alert=False)
            messagebox.showinfo("Recálculo Completo", f"Se recalificaron {len(res)} registros sin volver a escanear.")
        except Exception as e:
            messagebox.showerror("Error al Recalcular", str(e))

    def open_multitheme_dialog(self):
        if not hasattr(self, "multitheme_keys") or self.multitheme_keys is None:
            self.multitheme_keys = {}
            self.teacher_key = self.multitheme_keys

        dialog = tk.Toplevel(self.root)
        dialog.title("Administrador de Claves por Área (A-D) y Tema (P-U)")
        dialog.geometry("670x520")
        dialog.transient(self.root)
        dialog.grab_set()

        top_info = ttk.Label(
            dialog, 
            text="Selecciona el Área (A, B, C, D) y el Tema (P-U), importa desde Excel/CSV o escanea Hojas Clave OMR.\n"
                 "Las claves quedan guardadas en la base de datos por combinación (Área + Tema).",
            font=("Segoe UI", 9)
        )
        top_info.pack(padx=15, pady=(10, 6), anchor="w")

        selector_frame = ttk.Frame(dialog)
        selector_frame.pack(fill=tk.X, padx=15, pady=5)

        ttk.Label(selector_frame, text="Área:", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(0, 6))
        area_combo = ttk.Combobox(selector_frame, values=['A', 'B', 'C', 'D'], state="readonly", width=5)
        area_combo.set('A')
        area_combo.pack(side=tk.LEFT, padx=(0, 18))

        ttk.Label(selector_frame, text="Tema:", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(0, 6))
        theme_combo = ttk.Combobox(selector_frame, values=['P', 'Q', 'R', 'S', 'T', 'U'], state="readonly", width=5)
        theme_combo.set('P')
        theme_combo.pack(side=tk.LEFT)

        # Barra de importación de claves reales
        imp_frame = ttk.LabelFrame(dialog, text=" Carga Rápida de Claves Oficiales ", padding=8)
        imp_frame.pack(fill=tk.X, padx=15, pady=(4, 8))

        def import_excel_keys():
            fpath = filedialog.askopenfilename(
                title="Seleccionar Archivo de Claves",
                filetypes=[("Excel / CSV", "*.xlsx;*.xls;*.csv")],
                parent=dialog
            )
            if not fpath:
                return
            try:
                cur_area = area_combo.get()
                updated, summary = self.processor.import_keys_from_excel(fpath, default_area=cur_area)
                self.multitheme_keys = updated
                self.teacher_key = updated
                self.using_sample_keys = False
                for t_imp in updated.get(cur_area, {}).keys():
                    self.key_omr_sources.pop((cur_area, t_imp), None)
                self.selected_key_preview = (cur_area, sorted(updated.get(cur_area, {"P": {}}).keys())[0] if updated.get(cur_area) else "P")
                self._refresh_key_status_label()
                display_theme_keys()
                messagebox.showinfo("Claves Importadas", f"Claves importadas y guardadas:\n{summary}", parent=dialog)
            except Exception as err:
                messagebox.showerror("Error al Importar Claves", str(err), parent=dialog)

        def export_excel_template():
            spath = filedialog.asksaveasfilename(
                title="Guardar Plantilla de Claves (Áreas A-D)",
                defaultextension=".xlsx",
                initialfile="plantilla_claves_unsaac.xlsx",
                filetypes=[("Excel", "*.xlsx")],
                parent=dialog
            )
            if not spath:
                return
            try:
                self.processor.export_keys_template_excel(spath)
                messagebox.showinfo(
                    "Plantilla Creada",
                    f"Plantilla multipestaña (Area A, B, C, D) guardada en:\n{spath}",
                    parent=dialog
                )
            except Exception as err:
                messagebox.showerror("Error", str(err), parent=dialog)

        def scan_omr_key_sheet():
            target_area = area_combo.get()
            fpath = filedialog.askopenfilename(
                title=f"Seleccionar Hoja(s) Clave OMR para Área {target_area}",
                filetypes=[("PDF o Imágenes", "*.pdf;*.png;*.jpg;*.jpeg")],
                parent=dialog
            )
            if not fpath:
                return
            try:
                dialog.config(cursor="watch")
                dialog.update()
                updated, imported, warnings = self.processor.import_keys_from_omr(fpath, target_area=target_area)
                if imported:
                    self.multitheme_keys = updated
                    self.teacher_key = updated
                    self.using_sample_keys = False
                    for t_imp in imported.keys():
                        self.key_omr_sources[(target_area, t_imp)] = fpath
                    first_t = sorted(imported.keys())[0]
                    self.selected_key_preview = (target_area, first_t)
                    self._refresh_key_status_label()
                    theme_combo.set(first_t)
                    display_theme_keys()
                    summary = f"Área {target_area}:\n" + "\n".join(
                        f"• Tema {t}: {len(v)} preguntas leídas" for t, v in sorted(imported.items())
                    )
                    if warnings:
                        summary += "\n\nAdvertencias:\n" + "\n".join(warnings)
                    messagebox.showinfo("Hoja(s) Clave Leídas", summary, parent=dialog)
                else:
                    msg = "\n".join(warnings) if warnings else "No se pudieron extraer claves válidas."
                    messagebox.showwarning("Sin Claves Leídas", msg, parent=dialog)
            except Exception as err:
                messagebox.showerror("Error al Escanear Clave", str(err), parent=dialog)
            finally:
                dialog.config(cursor="")

        ttk.Button(imp_frame, text="📥 Importar Excel/CSV (4 Áreas)", command=import_excel_keys).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(imp_frame, text="📷 Escanear Hoja Clave (Área sel.)", command=scan_omr_key_sheet).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(imp_frame, text="📄 Plantilla Excel (A-D)", command=export_excel_template).pack(side=tk.LEFT)

        text_frame = ttk.Frame(dialog)
        text_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=8)

        txt_keys = tk.Text(text_frame, wrap="none", font=("Consolas", 10))
        txt_scroll = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=txt_keys.yview)
        txt_keys.configure(yscrollcommand=txt_scroll.set)
        txt_keys.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        txt_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        def display_theme_keys(event=None):
            ar = area_combo.get()
            t = theme_combo.get()
            k_dict = self.multitheme_keys.get(ar, {}).get(t, {})
            lines = [f"{q}={opt}" for q, opt in sorted(k_dict.items())]
            txt_keys.delete("1.0", tk.END)
            txt_keys.insert(tk.END, "\n".join(lines))

        area_combo.bind("<<ComboboxSelected>>", display_theme_keys)
        theme_combo.bind("<<ComboboxSelected>>", display_theme_keys)
        display_theme_keys()

        def save_current_theme():
            ar = area_combo.get()
            t = theme_combo.get()
            content = txt_keys.get("1.0", tk.END).strip().splitlines()
            new_dict = {}
            for line in content:
                if "=" in line:
                    q, opt = line.split("=", 1)
                    q = q.strip().upper()
                    opt = opt.strip().upper()
                    if opt in ['A', 'B', 'C', 'D', 'E']:
                        new_dict[q] = opt
            if len(new_dict) > 0:
                self.multitheme_keys.setdefault(ar, {})[t] = new_dict
                self.teacher_key = self.multitheme_keys
                self.processor.save_answer_keys(self.multitheme_keys)
                self.using_sample_keys = False
                self._refresh_key_status_label()
                messagebox.showinfo(
                    "Guardado",
                    f"Clave para Área {ar} - Tema {t} guardada en BD ({len(new_dict)} preguntas).",
                    parent=dialog
                )

        btn_row = ttk.Frame(dialog)
        btn_row.pack(fill=tk.X, padx=15, pady=(0, 15))
        ttk.Button(btn_row, text="💾 Guardar Cambios (Área + Tema)", command=save_current_theme).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Cerrar", command=dialog.destroy).pack(side=tk.RIGHT)

    def _sync_file_path_display(self):
        if not self.selected_files:
            self.file_path_var.set("")
        elif len(self.selected_files) == 1:
            self.file_path_var.set(self.selected_files[0])
        else:
            names_preview = ", ".join(os.path.basename(p) for p in self.selected_files[:3])
            if len(self.selected_files) > 3:
                names_preview += f" (+{len(self.selected_files) - 3} más)"
            self.file_path_var.set(f"[{len(self.selected_files)} archivos] {names_preview}")

    def browse_pdf(self):
        self.open_pdf_queue_modal(scan_mode="full")

    def _refresh_match_cards(self):
        if not hasattr(self, "id_card_stats_var"):
            return
        try:
            s = self.processor.get_batch_match_summary()
        except Exception:
            return
        if s["has_roster"]:
            self.id_card_stats_var.set(
                f"Leídas: {s['id_count']}  •  En Padrón: {s['id_in_roster']}  •  DNI Dudoso: {s['id_dni_issues']}"
            )
        else:
            self.id_card_stats_var.set(
                f"Leídas: {s['id_count']}  •  DNI Dudoso: {s['id_dni_issues']}  (Sin Padrón)"
            )
        self.ans_card_stats_var.set(
            f"Leídas: {s['ans_count']}  •  Sin Tema / Doble: {s['ans_no_theme']}"
        )
        self.match_card_stats_var.set(
            f"✅ Match: {s['matched_count']}  •  Solo ID: {s['only_id_count']}  •  Solo Resp.: {s['only_ans_count']}  •  Fraude: {s['fraud_count']}"
        )
        if hasattr(self, "match_stats_lbl"):
            self.match_stats_lbl.config(
                fg="#B91C1C" if s["fraud_count"] > 0 else ("#065F46" if s["matched_count"] > 0 else self.colors["navy"])
            )
        if hasattr(self, "processed_pdfs_btn"):
            pf_cnt, pf_pgs = self.processor.get_processed_files_summary()
            self.processed_pdfs_btn.config(
                text=f"📚 PDFs Procesados ({pf_cnt} · {pf_pgs} pág.)" if pf_cnt > 0 else "📚 PDFs Procesados (0)"
            )

    def stop_processing_action(self):
        """Solicita detener limpiamente el procesamiento masivo al concluir el bloque actual."""
        if hasattr(self, "_stop_processing_event"):
            self._stop_processing_event.set()
            self.stop_batch_btn.config(state=tk.DISABLED)
            self.status_lbl.config(text="⏹ Deteniendo al terminar las páginas en curso (se conservará lo ya guardado)...")

    def open_processed_files_dialog(self):
        """Muestra el historial completo de PDFs/imágenes ya procesados en el lote actual."""
        files = self.processor.get_processed_files()
        cnt, total_pgs = self.processor.get_processed_files_summary()

        win = tk.Toplevel(self.root)
        win.title(f"Historial de Archivos Procesados ({cnt} archivos · {total_pgs} páginas)")
        win.geometry("860x480")
        win.minsize(720, 380)
        win.configure(bg=self.colors["bg"])
        win.transient(self.root)

        hdr = tk.Frame(win, bg=self.colors["navy"], padx=16, pady=10)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            hdr,
            text=f"📚 Archivos PDF / Imágenes Ya Procesados  ({cnt} archivo(s) • {total_pgs} página(s))",
            font=("Segoe UI", 11, "bold"),
            bg=self.colors["navy"],
            fg="#FFFFFF",
        ).pack(anchor="w")
        tk.Label(
            hdr,
            text="El sistema usa este registro (nombre + huella SHA-256) para avisarte si intentas volver a subir un PDF ya procesado.",
            font=("Segoe UI", 8),
            bg=self.colors["navy"],
            fg="#CBD5E1",
        ).pack(anchor="w", pady=(2, 0))

        footer = tk.Frame(win, bg=self.colors["bg"], padx=14, pady=8)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(footer, text="Cerrar", command=win.destroy).pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=self.colors["surface"], padx=12, pady=10)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=10)

        if not files:
            tk.Label(
                body,
                text="Aún no se ha procesado ningún archivo PDF o imagen en el lote actual.",
                font=("Segoe UI", 10),
                bg=self.colors["surface"],
                fg=self.colors["muted"],
            ).pack(pady=60)
            return

        mode_names = {"id": "Identificación", "answers": "Respuestas", "full": "Hoja A4 Completa", "auto": "Automático"}
        cols = ("num", "name", "mode", "pages", "sheets", "date", "hash")
        ptree = ttk.Treeview(body, columns=cols, show="headings")
        for cid, txt, w, anch in [
            ("num", "#", 40, "center"),
            ("name", "Archivo", 250, "w"),
            ("mode", "Tipo", 120, "center"),
            ("pages", "Págs.", 60, "center"),
            ("sheets", "Fichas", 65, "center"),
            ("date", "Fecha / Hora", 145, "center"),
            ("hash", "Huella SHA-256", 120, "center"),
        ]:
            ptree.heading(cid, text=txt)
            ptree.column(cid, width=w, anchor=anch, stretch=(cid == "name"))

        sb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=ptree.yview)
        ptree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        ptree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        for idx, pf in enumerate(files, start=1):
            ptree.insert(
                "",
                tk.END,
                values=(
                    idx,
                    pf["file_name"],
                    mode_names.get(pf["scan_mode"], pf["scan_mode"]),
                    pf["total_pages"],
                    pf["sheets_registered"],
                    pf["processed_at"],
                    (pf["file_hash"][:12] + "…") if pf["file_hash"] else "-",
                ),
            )

    def clear_batch_only_action(self):
        """Reinicia únicamente el lote del Paso 4 conservando Claves, Padrón y Vacantes."""
        if not messagebox.askyesno(
            "Limpiar Lote del Paso 4",
            "Se borrarán las fichas escaneadas (Identificaciones, Respuestas), resultados, incidencias y bitácora del lote actual.\n\n"
            "Se CONSERVARÁN intactos tus Claves (Paso 1), Padrón (Paso 2) y Vacantes (Paso 3).\n\n"
            "¿Deseas limpiar el lote actual?"
        ):
            return
        self.processor.reset_database()
        self.last_results = []
        self.selected_files = []
        self.file_path_var.set("")
        self.progress_bar["value"] = 0
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.incidents_btn.config(text="⚠️ Incidencias de Escaneo (0)")
        self.audit_log_btn.config(text="📜 Bitácora Cambios (0)")
        self.status_lbl.config(text="Lote limpiado. Claves, Padrón y Vacantes conservados.")
        self._refresh_match_cards()
        self._refresh_wizard_indicators()
        self.toast.show("Lote limpiado", "Claves, Padrón y Vacantes se conservaron intactos.", kind="info")

    def recalculate_or_process_action(self):
        """Concilia y califica el lote acumulado (Identificaciones + Respuestas) con las claves vigentes."""
        summary = self.processor.get_batch_match_summary()
        if summary["id_count"] == 0 and summary["ans_count"] == 0:
            messagebox.showinfo(
                "Sin Fichas Escaneadas",
                "Aún no has cargado fichas.\n\n"
                "Usa los botones:\n"
                "• '1. Cargar PDF Identificación' + '2. Cargar PDF Respuestas' (fichas desglosadas), o\n"
                "• '3. Hoja A4 Completa' (fichas sin cortar)."
            )
            return
        if summary["ans_count"] > 0 and (not hasattr(self, "teacher_key") or not self.teacher_key):
            messagebox.showwarning(
                "Sin Claves de Respuesta (Paso 1)",
                "Hay fichas de Respuestas cargadas pero aún no hay Claves oficiales en el Paso 1.\n"
                "Ve al Paso 1 para cargar las claves antes de calificar."
            )
            self._go_to_step(1)
            return
        self.recalculate_batch_action()

    def open_pdf_queue_modal(self, scan_mode="full"):
        mode_meta = {
            "id": (
                "Cargar Fichas de Identificación (PDF / Imágenes)",
                "🪪 Cola de Fichas de Identificación (30%)",
                "Arrastra o agrega uno o más PDFs de Identificación. Se acumularán y cruzarán contra el Padrón Oficial sin borrar Respuestas.",
                "▶ Procesar Identificaciones",
            ),
            "answers": (
                "Cargar Fichas de Respuestas (PDF / Imágenes)",
                "📝 Cola de Fichas de Respuestas (70%)",
                "Arrastra o agrega uno o más PDFs de Respuestas. Se emparejarán automáticamente con las Identificaciones y se calificarán.",
                "▶ Procesar y Calificar Respuestas",
            ),
            "full": (
                "Cargar Hojas A4 Completas sin Desglosar (PDF / Imágenes)",
                "📄 Cola de Hojas A4 Completas (Identificación + Respuestas juntas)",
                "Arrastra o agrega PDFs de hojas enteras sin cortar (o tandas mixtas). El sistema detectará ambas mitades y conciliará al instante.",
                "▶ Procesar y Calificar Lote A4",
            ),
        }
        win_title, hdr_title, hdr_sub, action_lbl = mode_meta.get(scan_mode, mode_meta["full"])

        win = tk.Toplevel(self.root)
        win.title(win_title)
        win.geometry("960x640")
        win.minsize(860, 560)
        win.configure(bg=self.colors["bg"])
        win.transient(self.root)
        win.grab_set()

        queue_files = []
        meta_cache = {}

        def get_file_meta(fpath):
            if fpath in meta_cache:
                return meta_cache[fpath]
            pages = 1
            size_kb = os.path.getsize(fpath) / 1024.0 if os.path.exists(fpath) else 0.0
            if fpath.lower().endswith(".pdf"):
                try:
                    import fitz
                    with fitz.open(fpath) as doc:
                        pages = len(doc)
                except Exception:
                    pages = 1
            meta_cache[fpath] = (pages, size_kb)
            return pages, size_kb

        hdr = tk.Frame(win, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=14, pady=10)
        hdr.pack(side=tk.TOP, fill=tk.X, padx=12, pady=(12, 8))
        tk.Label(hdr, text=hdr_title, font=("Segoe UI", 11, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(anchor="w")
        tk.Label(hdr, text=hdr_sub, font=("Segoe UI", 8), bg=self.colors["surface"], fg=self.colors["muted"]).pack(anchor="w", pady=(2, 2))
        summary_var = tk.StringVar(value="")
        tk.Label(hdr, textvariable=summary_var, font=("Segoe UI", 9, "bold"), bg=self.colors["surface"], fg="#065F46").pack(anchor="w", pady=(2, 0))

        # Empacar barra inferior ANTES del PanedWindow para que los botones nunca se oculten
        btns = tk.Frame(win, bg=self.colors["bg"], padx=12, pady=10)
        btns.pack(side=tk.BOTTOM, fill=tk.X)

        paned = ttk.PanedWindow(win, orient=tk.HORIZONTAL)
        paned.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=12, pady=(0, 4))

        left_f = tk.Frame(paned, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=10)
        right_f = tk.Frame(paned, bg=self.colors["surface"], highlightbackground=self.colors["border"], highlightthickness=1, padx=10, pady=10)
        paned.add(left_f, weight=3)
        paned.add(right_f, weight=2)

        # Barra de acciones sobre la cola
        tb = tk.Frame(left_f, bg=self.colors["surface"])
        tb.pack(fill=tk.X, pady=(0, 8))

        cols = ("idx", "name", "pages", "size", "dup")
        q_wrap = tk.Frame(left_f, bg=self.colors["surface"])
        q_wrap.pack(fill=tk.BOTH, expand=True)

        q_tree = ttk.Treeview(q_wrap, columns=cols, show="headings")
        q_tree.heading("idx", text="#")
        q_tree.heading("name", text="Archivo")
        q_tree.heading("pages", text="Págs.")
        q_tree.heading("size", text="Tamaño")
        q_tree.heading("dup", text="Estado")
        q_tree.column("idx", width=34, anchor="center")
        q_tree.column("name", width=220, anchor="w")
        q_tree.column("pages", width=48, anchor="center")
        q_tree.column("size", width=68, anchor="e")
        q_tree.column("dup", width=115, anchor="center")
        q_tree.tag_configure("dup_warn", background="#FEF3C7", foreground="#92400E")
        q_tree.tag_configure("fresh", background="#FFFFFF", foreground="#0F172A")

        sb = ttk.Scrollbar(q_wrap, orient=tk.VERTICAL, command=q_tree.yview)
        q_tree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        q_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Sección compacta inferior: Historial de archivos YA procesados en este lote
        prev_processed = self.processor.get_processed_files()
        pf_cnt, pf_pgs = self.processor.get_processed_files_summary()
        hist_box = ttk.LabelFrame(
            left_f,
            text=f" 📚 Ya procesados en este lote ({pf_cnt} archivo(s) • {pf_pgs} pág.) ",
            padding=6,
        )
        hist_box.pack(fill=tk.X, pady=(8, 0))
        if prev_processed:
            mode_short = {"id": "ID", "answers": "Resp.", "full": "A4 Comp.", "auto": "Auto"}
            h_tree = ttk.Treeview(hist_box, columns=("name", "mode", "pgs", "dt"), show="headings", height=min(4, max(2, len(prev_processed))))
            h_tree.heading("name", text="Archivo ya cargado")
            h_tree.heading("mode", text="Tipo")
            h_tree.heading("pgs", text="Págs.")
            h_tree.heading("dt", text="Procesado")
            h_tree.column("name", width=220, anchor="w")
            h_tree.column("mode", width=68, anchor="center")
            h_tree.column("pgs", width=48, anchor="center")
            h_tree.column("dt", width=125, anchor="center")
            h_sb = ttk.Scrollbar(hist_box, orient=tk.VERTICAL, command=h_tree.yview)
            h_tree.configure(yscrollcommand=h_sb.set)
            h_sb.pack(side=tk.RIGHT, fill=tk.Y)
            h_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            for pf in prev_processed:
                h_tree.insert("", tk.END, values=(pf["file_name"], mode_short.get(pf["scan_mode"], pf["scan_mode"]), pf["total_pages"], pf["processed_at"]))
        else:
            tk.Label(
                hist_box,
                text="Ningún archivo procesado aún en este lote.",
                font=("Segoe UI", 8),
                bg=self.colors["surface"],
                fg=self.colors["muted"],
            ).pack(anchor="w")

        # Panel derecho: Vista Previa página 1
        tk.Label(right_f, text="Vista Previa (Página 1)", font=("Segoe UI", 9, "bold"), bg=self.colors["surface"], fg=self.colors["navy"]).pack(anchor="w", pady=(0, 6))
        prev_info_var = tk.StringVar(value="")
        tk.Label(right_f, textvariable=prev_info_var, font=("Segoe UI", 8), bg=self.colors["surface"], fg=self.colors["muted"]).pack(side=tk.BOTTOM, anchor="w", pady=(6, 0))
        prev_box = tk.Frame(right_f, bg="#F8FAFC", relief="solid", bd=1)
        prev_box.pack(fill=tk.BOTH, expand=True)
        prev_box.pack_propagate(False)
        prev_lbl = tk.Label(prev_box, text="Agrega o selecciona un archivo\npara ver la primera página.", bg="#F8FAFC", fg=self.colors["muted"], anchor="center")
        prev_lbl.pack(fill=tk.BOTH, expand=True)

        iid_to_path = {}
        dup_cache = {}

        def get_dup_info(fp):
            if fp not in dup_cache:
                dup_cache[fp] = self.processor.check_file_already_processed(fp)
            return dup_cache[fp]

        def refresh_queue(select_last=False):
            for iid in q_tree.get_children():
                q_tree.delete(iid)
            iid_to_path.clear()
            total_pages = 0
            dup_count = 0
            for idx, fp in enumerate(queue_files, start=1):
                pgs, kb = get_file_meta(fp)
                total_pages += pgs
                dinfo = get_dup_info(fp)
                if dinfo:
                    dup_count += 1
                    st_lbl = "⚠️ YA PROCESADO"
                    tag = "dup_warn"
                else:
                    st_lbl = "Nuevo"
                    tag = "fresh"
                iid = q_tree.insert("", tk.END, values=(idx, os.path.basename(fp), pgs, f"{kb:,.0f} KB", st_lbl), tags=(tag,))
                iid_to_path[iid] = fp
            dup_txt = f"   •   ⚠️ {dup_count} repetido(s)" if dup_count else ""
            summary_var.set(f"En cola nueva: {len(queue_files)} archivo(s) • {total_pages} pág.{dup_txt}   |   Ya procesados: {pf_cnt} archivo(s) ({pf_pgs} pág.)")
            children = q_tree.get_children()
            if children:
                target = children[-1] if select_last else children[0]
                q_tree.selection_set(target)
                q_tree.focus(target)
                show_preview()
            else:
                prev_lbl.config(image="", text="Agrega o arrastra uno o más archivos PDF o imágenes.")
                prev_lbl.img_ref = None
                prev_info_var.set("")

        def show_preview(_event=None):
            sel = q_tree.focus()
            fp = iid_to_path.get(sel)
            if not fp or not os.path.exists(fp):
                return
            try:
                from PIL import Image, ImageTk
                if fp.lower().endswith(".pdf"):
                    import fitz
                    with fitz.open(fp) as doc:
                        pix = doc[0].get_pixmap(dpi=100)
                        mode = "RGBA" if pix.alpha else "RGB"
                        pil_img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                else:
                    pil_img = Image.open(fp)
                bw = prev_box.winfo_width()
                bh = prev_box.winfo_height()
                box_w = max(220, bw - 14) if bw > 50 else 280
                box_h = max(240, bh - 14) if bh > 50 else 340
                pil_img.thumbnail((box_w, box_h))
                tk_img = ImageTk.PhotoImage(pil_img)
                prev_lbl.img_ref = tk_img
                prev_lbl.config(image=tk_img, text="")
                pgs, kb = get_file_meta(fp)
                prev_info_var.set(f"{os.path.basename(fp)}  ({pgs} pág. • {kb:,.0f} KB)")
            except Exception as err:
                prev_lbl.config(image="", text=f"No se pudo renderizar vista previa:\n{err}")
                prev_lbl.img_ref = None

        def _enqueue_with_dup_check(paths):
            valid_exts = (".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif")
            candidates = [
                f for f in paths
                if f and os.path.exists(f) and os.path.splitext(f)[1].lower() in valid_exts and f not in queue_files
            ]
            if not candidates:
                return

            new_files = []
            dup_files = []
            for fp in candidates:
                dinfo = get_dup_info(fp)
                if dinfo:
                    dup_files.append((fp, dinfo))
                else:
                    new_files.append(fp)

            added = False
            for fp in new_files:
                queue_files.append(fp)
                added = True

            if dup_files:
                lines = []
                for fp, di in dup_files[:6]:
                    reason_txt = "contenido idéntico (SHA-256)" if di["match_reason"] == "contenido_identico" else "mismo nombre"
                    lines.append(
                        f"• {os.path.basename(fp)}  ← ya procesado como '{di['file_name']}' "
                        f"({di['total_pages']} pág., {di['processed_at']}, {reason_txt})"
                    )
                if len(dup_files) > 6:
                    lines.append(f"... y {len(dup_files) - 6} archivo(s) repetido(s) más.")

                skip_dups = messagebox.askyesno(
                    "Archivo(s) Ya Procesado(s) Anteriormente",
                    "Se detectaron archivo(s) que YA fueron procesados en este lote:\n\n"
                    + "\n".join(lines)
                    + "\n\n¿Deseas OMITIR los archivos repetidos? (Recomendado)\n"
                    "(Sí = Omitir repetidos / No = Agregarlos de todos modos)",
                    parent=win,
                )
                if not skip_dups:
                    for fp, _di in dup_files:
                        queue_files.append(fp)
                        added = True

            if added:
                refresh_queue(select_last=True)

        def add_files():
            fnames = filedialog.askopenfilenames(
                title="Agregar PDF(s) o Imágenes Escaneadas",
                filetypes=[("PDF e Imágenes", "*.pdf;*.png;*.jpg;*.jpeg"), ("Archivos PDF", "*.pdf"), ("Imágenes", "*.png;*.jpg;*.jpeg")],
                parent=win,
            )
            if fnames:
                _enqueue_with_dup_check(fnames)

        def remove_selected():
            sel_items = q_tree.selection()
            if not sel_items:
                return
            to_remove = {iid_to_path.get(i) for i in sel_items}
            queue_files[:] = [p for p in queue_files if p not in to_remove]
            refresh_queue()

        def clear_queue():
            queue_files.clear()
            refresh_queue()

        ttk.Button(tb, text="➕ Agregar PDFs / Imágenes...", style="Primary.TButton", command=add_files).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(tb, text="➖ Quitar", command=remove_selected).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(tb, text="🗑️ Limpiar", command=clear_queue).pack(side=tk.LEFT)

        q_tree.bind("<<TreeviewSelect>>", show_preview)
        prev_box.bind("<Configure>", show_preview)

        def _add_paths(paths):
            _enqueue_with_dup_check(paths)

        def confirm_and_grade():
            if not queue_files:
                messagebox.showwarning("Cola Vacía", "Agrega o arrastra al menos un archivo PDF o imagen antes de procesar.", parent=win)
                return
            chosen = list(queue_files)
            self.selected_files = chosen
            self._sync_file_path_display()
            win.destroy()
            # En modo ID o Respuestas se acumula automáticamente para emparejar con la otra mitad
            reset_flag = False if scan_mode in ("id", "answers") else None
            self.start_processing(reset_batch=reset_flag, scan_mode=scan_mode, explicit_files=chosen)

        ttk.Button(btns, text="Cancelar", command=win.destroy).pack(side=tk.LEFT)
        ttk.Button(btns, text=action_lbl, style="Primary.TButton", command=confirm_and_grade).pack(side=tk.RIGHT)

        enable_file_drop(win, _add_paths)
        refresh_queue()

    def start_processing(self, reset_batch=None, scan_mode="auto", explicit_files=None):
        if explicit_files is not None:
            file_paths = list(explicit_files)
        else:
            raw_text = self.file_path_var.get().strip()
            if self.selected_files and (raw_text.startswith("[") or raw_text == self.selected_files[0]):
                file_paths = list(self.selected_files)
            elif raw_text:
                file_paths = [raw_text]
            else:
                file_paths = []

        valid_paths = [p for p in file_paths if p and os.path.exists(p)]
        if not valid_paths or len(valid_paths) != len(file_paths):
            messagebox.showwarning("Archivo no encontrado", "Por favor selecciona uno o más archivos PDF/imagen válidos.")
            return

        # Solo exigir Claves si se van a procesar Respuestas o Hoja Completa (para Identificación sola NO se requieren claves aún)
        if scan_mode != "id" and (not hasattr(self, "teacher_key") or not self.teacher_key):
            messagebox.showwarning(
                "Sin Claves de Respuesta (Paso 1)",
                "No hay claves de respuesta cargadas.\n\n"
                "Ve al Paso 1 para importar claves desde Excel/CSV o escanear Hojas Clave OMR antes de calificar."
            )
            self._go_to_step(1)
            return

        if scan_mode != "id" and self._get_batch_area_code() == "AUTO" and self.processor.get_applicants_count() == 0:
            if not messagebox.askyesno(
                "Área AUTO sin Padrón (Paso 2)",
                "El Área Lote está en 'AUTO (Padrón)' pero no hay Padrón cargado; el sistema usará Área A por defecto.\n"
                "¿Deseas continuar así o ir al Paso 2 para cargar el Padrón?"
            ):
                self._go_to_step(2)
                return

        if reset_batch is None:
            summary = self.processor.get_batch_match_summary()
            has_existing = (summary["id_count"] > 0 or summary["ans_count"] > 0 or bool(getattr(self, "last_results", [])))
            if has_existing:
                ans = messagebox.askyesnocancel(
                    "Lote Existente",
                    "Ya hay fichas escaneadas en el lote actual.\n\n"
                    "• Sí = AGREGAR estos archivos como una nueva tanda al lote actual\n"
                    "• No = Iniciar un LOTE NUEVO (reemplaza lo anterior)\n"
                    "• Cancelar = No procesar"
                )
                if ans is None:
                    return
                reset_batch = (not ans)
            else:
                reset_batch = True

        for b_name in ("process_btn", "btn_load_id", "btn_load_ans", "btn_load_full"):
            if hasattr(self, b_name):
                getattr(self, b_name).config(state=tk.DISABLED)
        if hasattr(self, "_stop_processing_event"):
            self._stop_processing_event.clear()
        if hasattr(self, "stop_batch_btn"):
            self.stop_batch_btn.config(state=tk.NORMAL)

        mode_labels = {"id": "Identificaciones", "answers": "Respuestas", "full": "Hojas A4 Completas", "auto": "Fichas OMR"}
        mode_lbl = mode_labels.get(scan_mode, "Fichas OMR")
        action_txt = "Nuevo Lote" if reset_batch else f"Agregando {mode_lbl}"
        self.status_lbl.config(text=f"{action_txt}: procesando {len(valid_paths)} archivo(s)...")
        self.progress_bar["value"] = 5

        threading.Thread(target=self._process_worker, args=(valid_paths, reset_batch, scan_mode), daemon=True).start()

    def _get_batch_area_code(self):
        area_sel = self.batch_area_var.get()
        return "AUTO" if "AUTO" in area_sel else area_sel.replace("Área", "").strip()

    def _regrade_current_batch(self, show_incident_alert=False):
        results = self.processor.reconcile_and_grade(
            self.teacher_key or {},
            score_correct=float(self.correct_score_var.get()),
            score_incorrect=float(self.incorrect_score_var.get()),
            score_blank=float(self.blank_score_var.get()),
            score_multiple=float(self.multiple_score_var.get()),
            batch_area=self._get_batch_area_code()
        )
        self._update_table(results, show_incident_alert=show_incident_alert)
        return results

    def _process_worker(self, file_paths, reset_batch=True, scan_mode="auto"):
        try:
            if reset_batch:
                self.processor.reset_database()

            total_files = len(file_paths)
            stop_ev = getattr(self, "_stop_processing_event", None)
            was_cancelled = False
            for f_idx, fpath in enumerate(file_paths, start=1):
                if stop_ev is not None and stop_ev.is_set():
                    was_cancelled = True
                    break
                fname = os.path.basename(fpath)
                last_ui = {"pct": -1, "cur": -1}

                def update_progress(cur, total, _fi=f_idx, _fn=fname, _lu=last_ui):
                    base_pct = ((_fi - 1) / total_files) * 80.0
                    span_pct = (cur / max(total, 1)) * (80.0 / total_files)
                    pct = int(base_pct + span_pct)
                    # En lotes grandes (>50 págs.), actualizar la UI sin saturar Tkinter
                    if total <= 50 or cur == total or pct != _lu["pct"] or (cur - _lu["cur"]) >= 5:
                        _lu["pct"] = pct
                        _lu["cur"] = cur
                        self.root.after(0, lambda p=pct: self.progress_bar.configure(value=p))
                        self.root.after(
                            0,
                            lambda c=cur, t=total, fi=_fi, fn=_fn: self.status_lbl.configure(
                                text=f"Archivo {fi}/{total_files} ({fn}): pág. {c}/{t}..."
                            ),
                        )

                run_info = self.processor.process_scanned_pdf(
                    fpath,
                    progress_callback=update_progress,
                    expected_kind=scan_mode,
                    stop_event=stop_ev,
                )
                if isinstance(run_info, dict) and run_info.get("cancelled"):
                    was_cancelled = True
                    break

            # Conciliar y Calificar todo el lote acumulado (incluso lo procesado antes de detener)
            self.root.after(0, lambda: self.status_lbl.configure(text="Conciliando identificaciones, Match y calificando..."))
            self.root.after(0, lambda: self.progress_bar.configure(value=90))

            results = self.processor.reconcile_and_grade(
                self.teacher_key or {},
                score_correct=float(self.correct_score_var.get()),
                score_incorrect=float(self.incorrect_score_var.get()),
                score_blank=float(self.blank_score_var.get()),
                score_multiple=float(self.multiple_score_var.get()),
                batch_area=self._get_batch_area_code()
            )
            self.root.after(0, lambda res=results: self._update_table(res, show_incident_alert=True))
            if was_cancelled:
                self.root.after(
                    0,
                    lambda: self.toast.show(
                        "Procesamiento detenido",
                        "Se conservaron y conciliaron todas las fichas leídas hasta el momento.",
                        kind="warning",
                    ),
                )
        except Exception as err:
            err_msg = str(err)
            self.root.after(0, lambda: messagebox.showerror("Error al Procesar", err_msg))
        finally:
            def _reenable():
                for b_name in ("process_btn", "btn_load_id", "btn_load_ans", "btn_load_full"):
                    if hasattr(self, b_name):
                        getattr(self, b_name).config(state=tk.NORMAL)
                if hasattr(self, "stop_batch_btn"):
                    self.stop_batch_btn.config(state=tk.DISABLED)
            self.root.after(0, _reenable)

    def _update_table(self, results, show_incident_alert=False):
        self.last_results = list(results or [])
        self.progress_bar["value"] = 100
        incidents = self.processor.get_scan_incidents()
        inc_count = len(incidents)
        audit_count = len(self.processor.get_audit_log())
        self.incidents_btn.config(text=f"⚠️ Incidencias de Escaneo ({inc_count})")
        self.audit_log_btn.config(text=f"📜 Bitácora Cambios ({audit_count})")
        self._refresh_match_cards()
        self.status_lbl.config(
            text=f"Finalizado. {len(results)} registros consolidados | {inc_count} incidencia(s) | {audit_count} corrección(es) auditada(s)."
        )
        self._refresh_wizard_indicators()
        self._refresh_key_matrix_and_preview()

        for item in self.tree.get_children():
            self.tree.delete(item)
            
        for idx, r in enumerate(results, start=1):
            sync_st = r.get("sync_status", "SIN_TIRA")
            status_txt = r.get("status", "")
            app_st = r.get("applicant_status", "")
            adm_res = r.get("admission_result", "")
            
            tag = "normal"
            if "FRAUDE" in sync_st or "FRAUDE" in status_txt:
                tag = "fraud"
            elif status_txt.startswith("NSP"):
                tag = "nsp"
            elif "OBSERVADO" in status_txt:
                tag = "observed"
            elif "INGRESÓ" in adm_res:
                tag = "admitted"
            elif app_st.startswith(("SUGERENCIA_DNI", "DNI_DUDOSO", "DNI_ILEGIBLE", "NO_EN_PADRON", "DNI_DUPLICADO")):
                tag = "roster_warn"
            elif "VERIFICADO_OK" in sync_st:
                tag = "ok"

            car1_disp = f"[{r['career_code']}] {r.get('career', '')}" if r.get("career_code") else r.get("career", "")
            car2_disp = f"[{r['career_code_2']}] {r.get('career_2', '')}" if r.get("career_code_2") else r.get("career_2", "")

            self.tree.insert("", tk.END, values=(
                idx,
                r["sheet_code"],
                r["student_id"],
                r.get("student_name", ""),
                car1_disp,
                r.get("area", ""),
                app_st,
                r.get("theme", "N/A"),
                sync_st,
                r["correct"], r["incorrect"], r["blank"], r.get("multiple", 0),
                f"{r.get('raw_score', 0):.1f}", f"{r['final_score']:.2f}",
                adm_res, car2_disp, r.get("source_info", ""), status_txt
            ), tags=(tag,))

        if show_incident_alert and inc_count > 0:
            messagebox.showwarning(
                "Incidencias de Escaneo Detectadas",
                f"Se detectaron {inc_count} página(s) o sección(es) que no pudieron leerse correctamente.\n"
                "Haz clic en '⚠️ Incidencias de Escaneo' en la parte inferior para revisarlas."
            )

    def open_audit_log_dialog(self):
        entries = self.processor.get_audit_log()
        win = tk.Toplevel(self.root)
        win.title(f"Bitácora Legal de Auditoría ({len(entries)} cambios)")
        win.geometry("920x460")
        win.transient(self.root)

        if not entries:
            ttk.Label(win, text="No se han realizado correcciones manuales en el lote actual.", font=("Segoe UI", 10)).pack(pady=40)
            return

        cols = ("id", "sheet", "field", "old", "new", "reason", "operator", "date")
        log_tree = ttk.Treeview(win, columns=cols, show="headings")
        for c, title, w in [
            ("id", "#", 40), ("sheet", "Código Hoja", 115), ("field", "Campo", 70),
            ("old", "Original", 100), ("new", "Corregido", 100),
            ("reason", "Motivo", 220), ("operator", "Responsable", 130), ("date", "Fecha/Hora", 130)
        ]:
            log_tree.heading(c, text=title)
            log_tree.column(c, width=w, anchor="w" if c == "reason" else "center")

        scroll = ttk.Scrollbar(win, orient=tk.VERTICAL, command=log_tree.yview)
        log_tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        log_tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        for e in entries:
            log_tree.insert("", tk.END, values=(
                e["id"], e["sheet_code"], e["field_name"], e["old_value"],
                e["new_value"], e["reason"], e["operator"], e["created_at"]
            ))

    def open_psychometrics_dialog(self):
        report = self.processor.compute_psychometrics(self.teacher_key, batch_area=self._get_batch_area_code())
        win = tk.Toplevel(self.root)
        win.title("Análisis Psicométrico y Detector de Claves Erróneas")
        win.geometry("1020x540")
        win.transient(self.root)

        if not report:
            ttk.Label(win, text="No hay fichas de respuestas escaneadas para analizar.", font=("Segoe UI", 10)).pack(pady=40)
            return

        alerts_cnt = sum(1 for r in report if r["alert"] != "OK")
        banner = ttk.Label(
            win,
            text=f"Total ítems analizados: {len(report)}  |  Alertas de posible clave errónea / 0% aciertos: {alerts_cnt}",
            font=("Segoe UI", 10, "bold"),
            foreground="#9C0006" if alerts_cnt > 0 else "#006100"
        )
        banner.pack(anchor="w", padx=12, pady=(10, 6))

        cols = ("area", "theme", "q", "key", "n", "pct_ok", "a", "b", "c", "d", "e", "bl", "dbl", "alert")
        ptree = ttk.Treeview(win, columns=cols, show="headings")
        for c, title, w in [
            ("area", "Área", 45), ("theme", "Tema", 45), ("q", "Preg.", 52), ("key", "Clave", 45),
            ("n", "Eval.", 45), ("pct_ok", "% Acierto", 70), ("a", "%A", 50), ("b", "%B", 50),
            ("c", "%C", 50), ("d", "%D", 50), ("e", "%E", 50), ("bl", "%Blanco", 60),
            ("dbl", "%Doble", 55), ("alert", "Diagnóstico", 270)
        ]:
            ptree.heading(c, text=title)
            ptree.column(c, width=w, anchor="w" if c == "alert" else "center")

        ptree.tag_configure("warn", background="#FFC7CE", foreground="#9C0006")
        ptree.tag_configure("ok", foreground="#1A1A1A")

        sc = ttk.Scrollbar(win, orient=tk.VERTICAL, command=ptree.yview)
        ptree.configure(yscrollcommand=sc.set)
        sc.pack(side=tk.RIGHT, fill=tk.Y)
        ptree.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        for item in report:
            tag = "warn" if item["alert"] != "OK" else "ok"
            ptree.insert("", tk.END, values=(
                item["area"], item["theme"], item["question"], item["key"], item["n_sheets"],
                f"{item['pct_correct']:.1f}%", f"{item['pct_A']:.0f}%", f"{item['pct_B']:.0f}%",
                f"{item['pct_C']:.0f}%", f"{item['pct_D']:.0f}%", f"{item['pct_E']:.0f}%",
                f"{item['pct_blank']:.0f}%", f"{item['pct_multiple']:.0f}%", item["alert"]
            ), tags=(tag,))

    def open_incidents_dialog(self):
        incidents = self.processor.get_scan_incidents()
        win = tk.Toplevel(self.root)
        win.title(f"Reporte de Incidencias de Escaneo ({len(incidents)})")
        win.geometry("950x560")
        win.transient(self.root)

        if not incidents:
            ttk.Label(win, text="✅ No se registraron páginas con error en el último lote.", font=("Segoe UI", 11)).pack(pady=40)
            return

        paned = ttk.PanedWindow(win, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        left_f = ttk.Frame(paned)
        right_f = ttk.LabelFrame(paned, text=" Vista Previa de Página Problemática ", padding=6)
        paned.add(left_f, weight=1)
        paned.add(right_f, weight=1)

        cols = ("pag", "sec", "reason")
        inc_tree = ttk.Treeview(left_f, columns=cols, show="headings")
        inc_tree.heading("pag", text="Pág.")
        inc_tree.heading("sec", text="Sección")
        inc_tree.heading("reason", text="Motivo del Error")
        inc_tree.column("pag", width=45, anchor="center")
        inc_tree.column("sec", width=130, anchor="center")
        inc_tree.column("reason", width=260, anchor="w")
        inc_tree.pack(fill=tk.BOTH, expand=True)

        preview_lbl = ttk.Label(right_f, text="Selecciona una incidencia para ver la hoja escaneada.", anchor="center")
        preview_lbl.pack(fill=tk.BOTH, expand=True)

        inc_map = {}
        for inc in incidents:
            iid = inc_tree.insert("", tk.END, values=(inc["page_num"], inc["section"], inc["reason"]))
            inc_map[iid] = inc

        def on_select(event=None):
            sel = inc_tree.focus()
            inc = inc_map.get(sel)
            if not inc:
                return
            ppath = inc.get("preview_path", "")
            if ppath and os.path.exists(ppath):
                from PIL import Image, ImageTk
                pil_img = Image.open(ppath)
                pil_img.thumbnail((440, 480))
                tk_img = ImageTk.PhotoImage(pil_img)
                preview_lbl.img_ref = tk_img
                preview_lbl.config(image=tk_img, text="")
            else:
                preview_lbl.config(image="", text="Sin vista previa disponible.")

        inc_tree.bind("<<TreeviewSelect>>", on_select)
        first_id = inc_tree.get_children()[0]
        inc_tree.selection_set(first_id)
        inc_tree.focus(first_id)
        on_select()

    def open_search_filter_modal(self, initial_status="Todos"):
        results = getattr(self, "last_results", [])
        win = tk.Toplevel(self.root)
        win.title("Buscar y Filtrar Resultados")
        win.geometry("1040x580")
        win.transient(self.root)

        if not results:
            ttk.Label(win, text="Aún no hay resultados calificados en el lote actual.", font=("Segoe UI", 10)).pack(pady=40)
            return

        filt = ttk.Frame(win, padding=10)
        filt.pack(fill=tk.X)

        ttk.Label(filt, text="Buscar (DNI / Nombre / Código / Carrera):").pack(side=tk.LEFT, padx=(0, 6))
        q_var = tk.StringVar()
        q_entry = ttk.Entry(filt, textvariable=q_var, width=28)
        q_entry.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Label(filt, text="Área:").pack(side=tk.LEFT, padx=(0, 4))
        area_var = tk.StringVar(value="Todas")
        area_cb = ttk.Combobox(filt, textvariable=area_var, values=["Todas", "A", "B", "C", "D"], state="readonly", width=7)
        area_cb.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Label(filt, text="Estado:").pack(side=tk.LEFT, padx=(0, 4))
        valid_statuses = [
            "Todos",
            "Ingresó",
            "No Ingresó",
            "Sin Match (Solo ID / Resp.)",
            "DNI Duplicado",
            "Observado / Fraude",
            "Padrón c/ Alerta",
            "NSP",
        ]
        st_var = tk.StringVar(value=initial_status if initial_status in valid_statuses else "Todos")
        st_cb = ttk.Combobox(
            filt,
            textvariable=st_var,
            values=valid_statuses,
            state="readonly",
            width=24,
        )
        st_cb.pack(side=tk.LEFT, padx=(0, 10))

        count_lbl = ttk.Label(filt, text="", font=("Segoe UI", 9, "bold"), foreground="#1F4E79")
        count_lbl.pack(side=tk.RIGHT)

        cols = ("pos", "code", "dni", "name", "career", "area", "roster", "theme", "sync", "score", "admission", "status")
        ftree = ttk.Treeview(win, columns=cols, show="headings")
        for c, t, w in [
            ("pos", "#", 35),
            ("code", "Código Hoja", 110),
            ("dni", "DNI", 75),
            ("name", "Apellidos y Nombres", 200),
            ("career", "1.ª Opción", 175),
            ("area", "Área", 45),
            ("roster", "Padrón", 105),
            ("theme", "Tema", 45),
            ("sync", "Antifraude", 105),
            ("score", "Nota", 65),
            ("admission", "Admisión", 140),
            ("status", "Conciliación", 130),
        ]:
            ftree.heading(c, text=t)
            ftree.column(c, width=w, anchor="center" if c in ("pos", "code", "dni", "area", "theme", "score") else "w")

        sb_y = ttk.Scrollbar(win, orient=tk.VERTICAL, command=ftree.yview)
        ftree.configure(yscrollcommand=sb_y.set)
        sb_y.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 10), pady=(0, 10))
        ftree.pack(fill=tk.BOTH, expand=True, padx=(10, 0), pady=(0, 6))

        ttk.Label(win, text="💡 Doble clic en un postulante para abrir Auditoría Visual", font=("Segoe UI", 8, "italic"), foreground="#555555").pack(anchor="w", padx=12, pady=(0, 8))

        row_map = {}

        def refresh_list(*_args):
            for iid in ftree.get_children():
                ftree.delete(iid)
            row_map.clear()

            q = q_var.get().strip().lower()
            ar = area_var.get()
            st = st_var.get()

            shown = 0
            for idx, r in enumerate(results, start=1):
                if ar != "Todas" and r.get("area", "") != ar:
                    continue

                adm = r.get("admission_result", "")
                sync_s = r.get("sync_status", "")
                conc = r.get("status", "")
                app_s = r.get("applicant_status", "")

                if st == "Ingresó" and "INGRESÓ" not in adm:
                    continue
                elif st == "No Ingresó" and "NO INGRESÓ" not in adm and "NO ALCANZÓ" not in adm:
                    continue
                elif st == "Sin Match (Solo ID / Resp.)" and not conc.startswith(("ORPHAN_IDENTIFICATION", "ORPHAN_ANSWERS")):
                    continue
                elif st == "DNI Duplicado" and not app_s.startswith("DNI_DUPLICADO"):
                    continue
                elif st == "Observado / Fraude" and ("FRAUDE" not in sync_s and "OBSERVADO" not in conc):
                    continue
                elif st == "Padrón c/ Alerta" and not app_s.startswith(("SUGERENCIA_DNI", "DNI_DUDOSO", "DNI_ILEGIBLE", "NO_EN_PADRON", "DNI_DUPLICADO")):
                    continue
                elif st == "NSP" and not conc.startswith("NSP"):
                    continue

                haystack = " ".join([
                    str(r.get("sheet_code", "")),
                    str(r.get("student_id", "")),
                    str(r.get("student_name", "")),
                    str(r.get("career_code", "")),
                    str(r.get("career", "")),
                    str(r.get("career_code_2", "")),
                    str(r.get("career_2", "")),
                ]).lower()
                if q and q not in haystack:
                    continue

                car1 = f"[{r['career_code']}] {r.get('career', '')}" if r.get("career_code") else r.get("career", "")
                iid = ftree.insert("", tk.END, values=(
                    idx, r["sheet_code"], r["student_id"], r.get("student_name", ""),
                    car1, r.get("area", ""), app_s, r.get("theme", "N/A"),
                    sync_s, f"{r['final_score']:.2f}", adm, conc
                ))
                row_map[iid] = r
                shown += 1

            count_lbl.config(text=f"Mostrando {shown} de {len(results)}")

        def on_double_click(_event=None):
            sel = ftree.focus()
            r = row_map.get(sel)
            if not r:
                return
            self.open_visual_auditor(row_values=(
                0, r["sheet_code"], r["student_id"], r.get("student_name", ""),
                "", r.get("area", ""), r.get("applicant_status", ""), r.get("theme", "N/A"),
                r.get("sync_status", ""), 0, 0, 0, 0, 0, f"{r['final_score']:.2f}"
            ))

        ftree.bind("<Double-1>", on_double_click)
        q_var.trace_add("write", refresh_list)
        area_cb.bind("<<ComboboxSelected>>", refresh_list)
        st_cb.bind("<<ComboboxSelected>>", refresh_list)
        refresh_list()
        q_entry.focus_set()

    def open_visual_auditor(self, event=None, row_values=None):
        if row_values is not None:
            values = row_values
        else:
            selected_item = self.tree.focus()
            if not selected_item:
                return
            values = self.tree.item(selected_item, "values")
            if not values:
                return
            
        sheet_code = values[1]
        student_id = values[2]
        student_name = values[3]
        area = values[5]
        roster_status = values[6]
        theme = values[7]
        sync_status = values[8]
        score = values[14]
        
        # Abrir ventana de auditoría visual interactiva
        win = tk.Toplevel(self.root)
        win.title(f"Auditor Visual Interactivo OMR - Ficha: {sheet_code} (DNI: {student_id})")
        win.geometry("1200x760")
        win.minsize(950, 620)
        
        top_bar = tk.Frame(win, bg="#1F4E79", height=40)
        top_bar.pack(fill=tk.X, side=tk.TOP)

        info_var = tk.StringVar()
        def set_top_info(cur_dni, cur_name, cur_area, cur_theme, cur_score):
            name_part = f" - {cur_name}" if cur_name else ""
            area_part = f"  |  Área: {cur_area}" if cur_area else ""
            info_var.set(f"Hoja: {sheet_code}  |  DNI: {cur_dni}{name_part}{area_part}  |  Tema: {cur_theme}  |  Nota: {cur_score} pts  |  Seguridad: {sync_status}")

        set_top_info(student_id, student_name, area, theme, score)
        tk.Label(top_bar, textvariable=info_var, fg="white", bg="#1F4E79", font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=15, pady=8)
        
        if "FRAUDE" in sync_status:
            fraud_banner = tk.Frame(win, bg="#CC0000", height=28)
            fraud_banner.pack(fill=tk.X, side=tk.TOP)
            tk.Label(fraud_banner, text="⚠️ ALERTA DE SEGURIDAD CRÍTICA: HOJA DE RESPUESTAS INTERCAMBIADA (FRAUDE DETECTADO)", fg="white", bg="#CC0000", font=("Segoe UI", 10, "bold")).pack(pady=4)
        
        # Leyenda de Colores
        leg_frame = ttk.Frame(win, padding=6)
        leg_frame.pack(fill=tk.X)
        ttk.Label(leg_frame, text="Leyenda: ", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(10, 5))
        ttk.Label(leg_frame, text="● Opción Correcta Marcada", foreground="green", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=8)
        ttk.Label(leg_frame, text="● Opción Incorrecta Marcada", foreground="red", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=8)
        ttk.Label(leg_frame, text="● Respuesta Correcta No Marcada", foreground="#0070C0", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=8)
        ttk.Label(leg_frame, text="● Doble Marca / Dudosa", foreground="orange", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=8)

        paned = ttk.PanedWindow(win, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        left_container = ttk.Frame(paned)
        right_panel = ttk.LabelFrame(paned, text=" 🛠️ Resolución y Corrección Auditada ", padding=10)
        paned.add(left_container, weight=3)
        paned.add(right_panel, weight=1)

        # Barra de herramientas de Zoom y Navegación para el Auditor Visual
        zoom_bar = ttk.Frame(left_container)
        zoom_bar.pack(fill=tk.X, pady=(0, 4))
        zoom_lbl_var = tk.StringVar(value="Zoom: Ajustado")
        auditor_state = {
            "pil_ans": None,
            "pil_id": None,
            "zoom_ans": 0.56,
            "zoom_id": 0.68,
        }

        left_nb = ttk.Notebook(left_container)
        left_nb.pack(fill=tk.BOTH, expand=True)

        # Tab 1: Hoja de Respuestas
        tab_ans = ttk.Frame(left_nb)
        left_nb.add(tab_ans, text=" 📝 Hoja de Respuestas (Auditada) ")
        cv = tk.Canvas(tab_ans, bg="#EAEAEA", cursor="fleur")
        v_bar = ttk.Scrollbar(tab_ans, orient=tk.VERTICAL, command=cv.yview)
        h_bar = ttk.Scrollbar(tab_ans, orient=tk.HORIZONTAL, command=cv.xview)
        cv.configure(xscrollcommand=h_bar.set, yscrollcommand=v_bar.set)
        v_bar.pack(side=tk.RIGHT, fill=tk.Y)
        h_bar.pack(side=tk.BOTTOM, fill=tk.X)
        cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Tab 2: Hoja de Identificación (DNI y Firma manuscrita)
        tab_id = ttk.Frame(left_nb)
        left_nb.add(tab_id, text=" 🪪 Hoja de Identificación (DNI / Firma) ")
        cv_id = tk.Canvas(tab_id, bg="#EAEAEA", cursor="fleur")
        v_bar_id = ttk.Scrollbar(tab_id, orient=tk.VERTICAL, command=cv_id.yview)
        h_bar_id = ttk.Scrollbar(tab_id, orient=tk.HORIZONTAL, command=cv_id.xview)
        cv_id.configure(xscrollcommand=h_bar_id.set, yscrollcommand=v_bar_id.set)
        v_bar_id.pack(side=tk.RIGHT, fill=tk.Y)
        h_bar_id.pack(side=tk.BOTTOM, fill=tk.X)
        cv_id.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        audit_data = self.processor.get_sheet_audit_data(sheet_code)

        def _redraw_canvases():
            from PIL import Image, ImageTk

            pil_ans = auditor_state["pil_ans"]
            if pil_ans is not None:
                sc_a = max(0.25, min(2.0, auditor_state["zoom_ans"]))
                auditor_state["zoom_ans"] = sc_a
                dw = max(200, int(pil_ans.width * sc_a))
                dh = max(200, int(pil_ans.height * sc_a))
                tk_img = ImageTk.PhotoImage(pil_ans.resize((dw, dh), Image.Resampling.LANCZOS))
                cv.delete("all")
                cv.image_ref = tk_img
                cv.create_image(15, 15, anchor="nw", image=tk_img)
                cv.config(scrollregion=(0, 0, dw + 30, dh + 30))

            pil_id = auditor_state["pil_id"]
            cv_id.delete("all")
            if pil_id is not None:
                sc_i = max(0.25, min(2.2, auditor_state["zoom_id"]))
                auditor_state["zoom_id"] = sc_i
                idw = max(180, int(pil_id.width * sc_i))
                idh = max(250, int(pil_id.height * sc_i))
                tk_id_img = ImageTk.PhotoImage(pil_id.resize((idw, idh), Image.Resampling.LANCZOS))
                cv_id.image_ref = tk_id_img
                cv_id.create_image(15, 15, anchor="nw", image=tk_id_img)
                cv_id.config(scrollregion=(0, 0, idw + 30, idh + 30))
            else:
                cv_id.create_text(220, 120, text="Imagen de Identificación no disponible para este registro.", fill="#555555", font=("Segoe UI", 10))

            cur_tab = left_nb.index(left_nb.select())
            cur_sc = auditor_state["zoom_ans"] if cur_tab == 0 else auditor_state["zoom_id"]
            zoom_lbl_var.set(f"Zoom: {int(cur_sc * 100)}%")

        def _change_zoom(delta=None, set_val=None, fit_width=False):
            cur_tab = left_nb.index(left_nb.select())
            key = "zoom_ans" if cur_tab == 0 else "zoom_id"
            pil_cur = auditor_state["pil_ans"] if cur_tab == 0 else auditor_state["pil_id"]
            c_cur = cv if cur_tab == 0 else cv_id
            if fit_width and pil_cur is not None:
                c_cur.update_idletasks()
                avail = max(350, c_cur.winfo_width() - 36)
                auditor_state[key] = max(0.25, min(1.8, avail / max(1, pil_cur.width)))
            elif set_val is not None:
                auditor_state[key] = set_val
            elif delta is not None:
                auditor_state[key] += delta
            _redraw_canvases()

        ttk.Button(zoom_bar, text="🔍+", width=5, command=lambda: _change_zoom(delta=0.12)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(zoom_bar, text="🔍-", width=5, command=lambda: _change_zoom(delta=-0.12)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(zoom_bar, text="📐 Ajustar al ancho", command=lambda: _change_zoom(fit_width=True)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(zoom_bar, text="100%", width=6, command=lambda: _change_zoom(set_val=1.0)).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(zoom_bar, textvariable=zoom_lbl_var, font=("Segoe UI", 8, "bold"), foreground="#0F2942").pack(side=tk.LEFT)
        ttk.Label(zoom_bar, text="💡 Rueda: desplazar  •  Ctrl+Rueda: zoom  •  Arrastrar: mover", font=("Segoe UI", 8), foreground="#64748B").pack(side=tk.RIGHT)

        for target_cv in (cv, cv_id):
            target_cv.bind("<MouseWheel>", lambda e, c=target_cv: c.yview_scroll(int(-1 * (e.delta / 120)), "units"))
            target_cv.bind("<Control-MouseWheel>", lambda e: _change_zoom(delta=(0.10 if e.delta > 0 else -0.10)))
            target_cv.bind("<ButtonPress-1>", lambda e, c=target_cv: c.scan_mark(e.x, e.y))
            target_cv.bind("<B1-Motion>", lambda e, c=target_cv: c.scan_dragto(e.x, e.y, gain=1))
        left_nb.bind("<<NotebookTabChanged>>", lambda _e: _redraw_canvases())

        def render_images(cur_area, cur_theme):
            from PIL import Image
            data = self.processor.get_sheet_audit_data(sheet_code)
            st_answers = data.get("answers_dict", {})
            real_img_path = data.get("ans_image_path", "")
            id_img_path = data.get("id_image_path", "")

            t_key, _ = self.processor._resolve_target_key(self.teacher_key, cur_area, cur_theme)
            if not t_key:
                t_key = {}

            engine = self.processor.engine
            if real_img_path and os.path.exists(real_img_path):
                base_img = cv2.imread(real_img_path)
            else:
                base_img = np.ones((1500, 1500, 3), dtype=np.uint8) * 255

            sheet_fmt = data.get("sheet_format", "standard")
            audit_overlay = engine.generate_audit_overlay(base_img, st_answers, t_key, sheet_format=sheet_fmt)
            os.makedirs("temp_preview", exist_ok=True)
            temp_overlay_path = os.path.join("temp_preview", f"audit_{sheet_code}.png")
            cv2.imwrite(temp_overlay_path, audit_overlay)

            auditor_state["pil_ans"] = Image.open(temp_overlay_path).copy()
            if id_img_path and os.path.exists(id_img_path):
                auditor_state["pil_id"] = Image.open(id_img_path).copy()
            else:
                auditor_state["pil_id"] = None
            _redraw_canvases()

        try:
            render_images(area, theme)
            win.after(80, lambda: _change_zoom(fit_width=True))
        except Exception as err:
            cv.create_text(200, 100, text=f"No se pudo cargar la vista de imagen:\n{str(err)}", fill="red", font=("Segoe UI", 10))

        # --- Panel Derecho: Controles de Corrección Supervisada ---
        ttk.Label(right_panel, text="DNI del Postulante:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        dni_row = ttk.Frame(right_panel)
        dni_row.pack(fill=tk.X, pady=(2, 6))
        dni_var = tk.StringVar(value=audit_data.get("student_id") or student_id)
        ttk.Entry(dni_row, textvariable=dni_var, width=15, font=("Consolas", 10)).pack(side=tk.LEFT, padx=(0, 6))

        if roster_status.startswith("SUGERENCIA_DNI ("):
            sug = roster_status.split("(", 1)[1].rstrip(")")
            ttk.Button(dni_row, text=f"Usar {sug}", command=lambda s=sug: dni_var.set(s)).pack(side=tk.LEFT)

        ttk.Label(right_panel, text="Tema de Examen:", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(4, 0))
        theme_var = tk.StringVar(value=theme if theme in ["P", "Q", "R", "S", "T", "U"] else "")
        ttk.Combobox(right_panel, textvariable=theme_var, values=["P", "Q", "R", "S", "T", "U"], state="readonly", width=8).pack(anchor="w", pady=(2, 8))

        # Corrección de Preguntas
        q_box = ttk.LabelFrame(right_panel, text=" Corregir Pregunta Puntual ", padding=6)
        q_box.pack(fill=tk.X, pady=(0, 8))

        cur_answers = audit_data.get("answers_dict", {})
        flagged_qs = [f"Q{i:02d}" for i in range(1, 81) if cur_answers.get(f"Q{i:02d}") in ("MULTIPLE_MARK", "BLANK")]
        all_qs = [f"Q{i:02d}" for i in range(1, 81)]

        q_select_row = ttk.Frame(q_box)
        q_select_row.pack(fill=tk.X, pady=2)
        ttk.Label(q_select_row, text="Pregunta:").pack(side=tk.LEFT)
        q_var = tk.StringVar(value=flagged_qs[0] if flagged_qs else "Q01")
        q_combo = ttk.Combobox(q_select_row, textvariable=q_var, values=all_qs, state="readonly", width=7)
        q_combo.pack(side=tk.LEFT, padx=4)
        q_cur_lbl = ttk.Label(q_select_row, text="", font=("Segoe UI", 8, "italic"), foreground="#555555")
        q_cur_lbl.pack(side=tk.LEFT)

        q_val_row = ttk.Frame(q_box)
        q_val_row.pack(fill=tk.X, pady=4)
        ttk.Label(q_val_row, text="Nuevo valor:").pack(side=tk.LEFT)
        new_q_val_var = tk.StringVar(value="A")
        ttk.Combobox(q_val_row, textvariable=new_q_val_var, values=["A", "B", "C", "D", "E", "BLANK"], state="readonly", width=8).pack(side=tk.LEFT, padx=4)

        pending_q_updates = {}
        pending_lbl = ttk.Label(q_box, text="Cambios en cola: ninguno", font=("Segoe UI", 8), foreground="#1F4E79", wraplength=240)
        pending_lbl.pack(anchor="w", pady=(2, 0))

        def on_q_change(event=None):
            qk = q_var.get()
            cur_v = pending_q_updates.get(qk, cur_answers.get(qk, "BLANK"))
            q_cur_lbl.config(text=f"(Actual: {cur_v})")

        q_combo.bind("<<ComboboxSelected>>", on_q_change)
        on_q_change()

        def queue_question_edit():
            qk = q_var.get()
            nv = new_q_val_var.get()
            pending_q_updates[qk] = nv
            pending_lbl.config(text="En cola: " + ", ".join(f"{k}→{v}" for k, v in sorted(pending_q_updates.items())))
            on_q_change()

        ttk.Button(q_val_row, text="+ Encolar", command=queue_question_edit).pack(side=tk.LEFT, padx=2)

        if flagged_qs:
            obs_count = sum(1 for i in range(1, 81) if cur_answers.get(f"Q{i:02d}") == "MULTIPLE_MARK")
            ttk.Label(q_box, text=f"Dobles marcas detectadas: {obs_count}", font=("Segoe UI", 8, "bold"), foreground="#B25900").pack(anchor="w", pady=(2, 0))

        # Responsable y Motivo
        ttk.Label(right_panel, text="Responsable:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        op_var = tk.StringVar(value="Comisión Admisión")
        ttk.Entry(right_panel, textvariable=op_var).pack(fill=tk.X, pady=(2, 6))

        ttk.Label(right_panel, text="Motivo / Sustento:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        reason_var = tk.StringVar(value="Revisión visual de ficha escaneada")
        ttk.Entry(right_panel, textvariable=reason_var).pack(fill=tk.X, pady=(2, 10))

        # Historial de cambios de esta ficha
        hist_frame = ttk.LabelFrame(right_panel, text=" Historial de esta ficha ", padding=4)
        hist_txt = tk.Text(hist_frame, height=6, font=("Consolas", 8), state=tk.DISABLED, wrap="word")
        hist_txt.pack(fill=tk.BOTH, expand=True)

        def refresh_sheet_history():
            logs = self.processor.get_audit_log(sheet_code)
            hist_txt.config(state=tk.NORMAL)
            hist_txt.delete("1.0", tk.END)
            if not logs:
                hist_txt.insert(tk.END, "Sin correcciones manuales.")
            else:
                for lg in logs:
                    hist_txt.insert(tk.END, f"[{lg['field_name']}] {lg['old_value']} → {lg['new_value']} ({lg['operator']})\n")
            hist_txt.config(state=tk.DISABLED)

        def save_audit_changes():
            if "FRAUDE" in sync_status:
                if not messagebox.askyesno("Ficha con Alerta de Fraude", "Esta ficha tiene alerta de FRAUDE por tiras ópticas dispares.\n¿Deseas aplicar cambios de todas formas?", parent=win):
                    return
            n_changes = self.processor.apply_audit_correction(
                sheet_code=sheet_code,
                new_dni=dni_var.get().strip(),
                new_theme=theme_var.get().strip() or None,
                question_updates=pending_q_updates,
                reason=reason_var.get().strip(),
                operator=op_var.get().strip()
            )
            if n_changes == 0:
                messagebox.showinfo("Sin Cambios", "No hay modificaciones pendientes para aplicar.", parent=win)
                return

            pending_q_updates.clear()
            pending_lbl.config(text="Cambios en cola: ninguno")
            new_results = self._regrade_current_batch(show_incident_alert=False)
            updated_row = next((r for r in new_results if r["sheet_code"] == sheet_code), None)
            if updated_row:
                set_top_info(
                    updated_row["student_id"],
                    updated_row.get("student_name", ""),
                    updated_row.get("area", ""),
                    updated_row.get("theme", "N/A"),
                    f"{updated_row['final_score']:.2f}"
                )
                cur_answers.clear()
                cur_answers.update(self.processor.get_sheet_audit_data(sheet_code).get("answers_dict", {}))
                on_q_change()
                render_images(updated_row.get("area", ""), updated_row.get("theme", ""))
            refresh_sheet_history()
            messagebox.showinfo("Corrección Aplicada", f"Se guardaron {n_changes} cambio(s) en bitácora y se recalculó la nota.", parent=win)

        ttk.Button(right_panel, text="💾 Aplicar Corrección y Recalcular", command=save_audit_changes).pack(fill=tk.X, pady=(0, 8))
        hist_frame.pack(fill=tk.BOTH, expand=True)
        refresh_sheet_history()

    def export_excel(self):
        default_dir = getattr(self, "_last_export_dir", None)
        if not default_dir or not os.path.isdir(default_dir):
            desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
            docs_dir = os.path.join(os.path.expanduser("~"), "Documents")
            default_dir = desktop_dir if os.path.isdir(desktop_dir) else (docs_dir if os.path.isdir(docs_dir) else os.getcwd())

        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        save_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Exportar Resultados Oficiales a Excel",
            initialdir=default_dir,
            initialfile=f"resultados_examen_unsaac_{stamp}.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Libro de Excel (*.xlsx)", "*.xlsx")],
        )
        if not save_path:
            return
        self._last_export_dir = os.path.dirname(os.path.abspath(save_path))
        try:
            path = self.processor.export_to_excel(save_path)
            abs_path = os.path.abspath(path)
            self.toast.show("Excel exportado", os.path.basename(abs_path), kind="success")
            if messagebox.askyesno(
                "Exportación Exitosa",
                f"El archivo Excel multipestaña se guardó en:\n{abs_path}\n\n"
                "Incluye: Resultados por Área, Resumen por Escuela, NSP, Incidencias y Auditoría.\n\n"
                "¿Deseas abrir el archivo Excel ahora?"
            ):
                if os.name == "nt":
                    os.startfile(abs_path)
                else:
                    webbrowser.open(f"file://{abs_path}")
        except Exception as e:
            messagebox.showerror("Error al Exportar", str(e))

    def start_mass_generation(self):
        try:
            prefix = self.prefix_var.get().strip()
            start_num = int(self.start_num_var.get())
            qty = int(self.qty_var.get())
        except ValueError:
            messagebox.showerror("Datos inválidos", "Número inicial y cantidad deben ser números enteros.")
            return

        save_path = filedialog.asksaveasfilename(
            title="Guardar PDF de Lote",
            defaultextension=".pdf",
            initialfile=f"lote_impresion_{qty}_fichas.pdf",
            filetypes=[("Archivos PDF", "*.pdf")]
        )
        if not save_path:
            return

        self.generate_btn.config(state=tk.DISABLED)
        self.gen_status_lbl.config(text=f"Generando {qty} páginas vectoriales en PDF...")
        self.gen_progress["value"] = 0

        def _worker():
            try:
                def prog(cur, total):
                    pct = int((cur / total) * 100)
                    self.root.after(0, lambda: self.gen_progress.configure(value=pct))
                    self.root.after(0, lambda: self.gen_status_lbl.configure(text=f"Generando página {cur} de {total}..."))

                generate_mass_omr_sheets(
                    output_pdf=save_path,
                    prefix=prefix,
                    start_num=start_num,
                    quantity=qty,
                    progress_callback=prog
                )
                self.root.after(0, lambda: messagebox.showinfo(
                    "Lote Generado con Éxito", 
                    f"Se ha generado el archivo PDF con {qty} páginas correlativas:\n{os.path.abspath(save_path)}"
                ))
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("Error", str(e)))
            finally:
                self.root.after(0, lambda: self.generate_btn.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.gen_status_lbl.config(text="Listo."))

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # GESTIÓN DE LICENCIA Y PROPIEDAD INTELECTUAL
    # =========================================================================
    def open_license_info_dialog(self):
        """Muestra el estado detallado de la licencia actual y permite renovarla o ver el EULA."""
        info = load_active_license()
        self.license_info = info
        vig = "Perpetua" if info.get("is_perpetual") else (
            f"{info.get('expires')} ({info.get('days_remaining')} día(s) restante(s))"
            if info.get("valid") else (info.get("expires") or "-")
        )
        dlg = tk.Toplevel(self.root)
        dlg.title(f"Información de Licencia — {APP_NAME}")
        dlg.configure(bg="#F8FAFC")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()
        center_window(dlg, 560, 390, parent=self.root)

        hdr = tk.Frame(dlg, bg="#0F2942", height=52)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text=f"🔑 Licencia y Propiedad Intelectual — {APP_NAME}",
            fg="#FFFFFF",
            bg="#0F2942",
            font=("Segoe UI", 11, "bold"),
            padx=16,
            pady=13,
        ).pack(anchor="w")

        body = tk.Frame(dlg, bg="#F8FAFC", padx=18, pady=14)
        body.pack(fill=tk.BOTH, expand=True)

        rows = [
            ("Estado:", "ACTIVA Y VERIFICADA" if info.get("valid") else f"NO VÁLIDA ({info.get('reason')})"),
            ("Oficina / Titular:", info.get("holder") or "-"),
            ("Autor / Titular IP:", info.get("author") or "Jhonatan Alex"),
            ("N.º Licencia:", info.get("license_id") or "-"),
            ("ID de este Equipo:", info.get("local_hwid") or get_hardware_id()),
            ("Equipo Autorizado:", "Cualquier equipo (*)" if info.get("hardware_id") == "*" else (info.get("hardware_id") or "-")),
            ("Vigencia:", vig),
        ]
        card = tk.Frame(body, bg="#FFFFFF", highlightbackground="#CBD5E1", highlightthickness=1, padx=14, pady=12)
        card.pack(fill=tk.X, pady=(0, 14))
        for r_idx, (lbl_k, lbl_v) in enumerate(rows):
            tk.Label(card, text=lbl_k, bg="#FFFFFF", fg="#475569", font=("Segoe UI", 9, "bold")).grid(row=r_idx, column=0, sticky="w", pady=3, padx=(0, 10))
            tk.Label(card, text=lbl_v, bg="#FFFFFF", fg="#0F172A", font=("Segoe UI", 9), wraplength=350, justify="left").grid(row=r_idx, column=1, sticky="w", pady=3)

        btns = tk.Frame(body, bg="#F8FAFC")
        btns.pack(fill=tk.X)

        def _renew():
            new_lic = show_license_activation_dialog(dlg, initial_info=info, allow_continue_only=True)
            if new_lic and new_lic.get("valid"):
                self.license_info = new_lic
                holder = (new_lic.get("holder") or "Licenciada").strip()
                if len(holder) > 22:
                    holder = holder[:20].rstrip() + "…"
                if hasattr(self, "license_btn"):
                    self.license_btn.config(text=f"🔑 {holder}", bg="#065F46")
                dlg.destroy()

        ttk.Button(btns, text="🔄 Cambiar / Renovar Licencia", command=_renew).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btns, text="📜 Ver EULA", command=lambda: show_eula_dialog(dlg)).pack(side=tk.LEFT)
        ttk.Button(btns, text="Cerrar", command=dlg.destroy).pack(side=tk.RIGHT)

    # =========================================================================
    # GESTIÓN DE SESIÓN: CARPETA DE DATOS Y NUEVO EXAMEN (LIMPIAR TODO)
    # =========================================================================
    def open_data_folder_action(self):
        """Abre en el Explorador la carpeta donde se guardan omr_production.db y backups/."""
        data_dir = os.path.dirname(os.path.abspath(self.processor.db_path))
        os.makedirs(data_dir, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(data_dir)
            else:
                webbrowser.open(f"file://{data_dir}")
        except Exception as exc:
            messagebox.showinfo("Carpeta de Datos", f"Ubicación de la base de datos:\n{data_dir}\n\n({exc})")

    def reset_all_exam_action(self):
        """Limpia por completo el examen actual (con respaldo automático previo y doble confirmación)."""
        if not messagebox.askyesno(
            "Iniciar Nuevo Examen (Limpiar Todo)",
            "Esta acción borrará TODOS los datos del examen actual:\n"
            "• Claves de respuesta cargadas\n"
            "• Padrón oficial de postulantes\n"
            "• Cuadro de vacantes\n"
            "• Fichas escaneadas, resultados, incidencias y bitácora\n\n"
            "Antes de borrar, se guardará un respaldo automático en la carpeta 'backups/'.\n\n"
            "¿Deseas continuar?"
        ):
            return

        if not messagebox.askyesno(
            "Confirmación Final",
            "CONFIRMACIÓN FINAL:\n"
            "El sistema quedará completamente en blanco para iniciar un nuevo examen.\n\n"
            "¿Confirmas limpiar todo ahora?"
        ):
            return

        try:
            backup_path = self.processor.reset_all_exam_data(create_backup=True)
            self.multitheme_keys = {}
            self.teacher_key = self.multitheme_keys
            self.using_sample_keys = False
            self.key_omr_sources = {}
            self.last_results = []
            self.file_path_var.set("")
            if hasattr(self, "pdf_queue_paths"):
                self.pdf_queue_paths = []
            if hasattr(self, "progress_bar"):
                self.progress_bar["value"] = 0
            if hasattr(self, "tree"):
                for item in self.tree.get_children():
                    self.tree.delete(item)
            if hasattr(self, "incidents_btn"):
                self.incidents_btn.config(text="⚠️ Incidencias de Escaneo (0)")
            if hasattr(self, "audit_log_btn"):
                self.audit_log_btn.config(text="📜 Bitácora Cambios (0)")
            if hasattr(self, "status_lbl"):
                self.status_lbl.config(text="Sistema en blanco. Listo para iniciar un nuevo examen.")

            self._refresh_key_status_label()
            self._refresh_roster_status_label()
            self._refresh_vacancies_status_label()
            self._refresh_match_cards()
            self._go_to_step(1)

            backup_msg = f"\n\nRespaldo guardado en:\n{backup_path}" if backup_path else ""
            messagebox.showinfo(
                "Nuevo Examen Listo",
                f"Se limpiaron todos los datos. El sistema quedó completamente en blanco.{backup_msg}"
            )
        except Exception as exc:
            messagebox.showerror("Error al Limpiar", f"No se pudo completar la limpieza:\n{exc}")

    # =========================================================================
    # AUTO-ACTUALIZADOR VIA GITHUB RELEASES
    # =========================================================================
    def check_updates_async(self, silent_if_latest=True):
        """Consulta GitHub en segundo plano para detectar versiones nuevas publicadas."""
        if getattr(self, "_checking_updates", False):
            return
        self._checking_updates = True
        if not silent_if_latest and hasattr(self, "update_btn"):
            self.update_btn.config(state=tk.DISABLED, text="⏳ Verificando...")

        def _worker():
            info = check_for_updates(current_version=APP_VERSION, timeout=5.0)
            self.root.after(0, lambda: self._on_update_check_done(info, silent_if_latest))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_check_done(self, info, silent_if_latest):
        self._checking_updates = False
        if hasattr(self, "update_btn"):
            self.update_btn.config(state=tk.NORMAL, text="🔄 Buscar actualización")

        if not info.get("ok"):
            if not silent_if_latest:
                messagebox.showwarning(
                    "Sin conexión a GitHub",
                    f"No se pudo verificar actualizaciones en GitHub.\n\nDetalle: {info.get('error') or 'Error de red'}\n\n"
                    "El sistema funciona normalmente en modo local (sin internet)."
                )
            return

        if info.get("update_available"):
            if hasattr(self, "version_badge_lbl"):
                self.version_badge_lbl.config(
                    text=f"v{APP_VERSION} → v{info['latest_version']} disponible",
                    bg="#D97706",
                    fg="#FFFFFF",
                )
            self.show_update_dialog(info)
        elif not silent_if_latest:
            self.toast.show(
                "Sistema actualizado",
                f"Ya cuentas con la última versión de {APP_NAME} (v{APP_VERSION}).",
                kind="success",
            )

    def show_update_dialog(self, info):
        """Muestra una ventana modal ofreciendo descargar e instalar la nueva versión."""
        dlg = tk.Toplevel(self.root)
        dlg.title(f"Nueva versión disponible — {APP_NAME}")
        dlg.geometry("540x390")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.configure(bg=self.colors["bg"])

        top = tk.Frame(dlg, bg=self.colors["navy"], padx=18, pady=14)
        top.pack(fill=tk.X)
        tk.Label(
            top,
            text=f"🚀 Actualización disponible: v{info['latest_version']}",
            fg="#FFFFFF",
            bg=self.colors["navy"],
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")
        tk.Label(
            top,
            text=f"Versión instalada actualmente: v{info['current_version']}   •   Publicado en GitHub",
            fg="#CBD5E1",
            bg=self.colors["navy"],
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 0))

        body = tk.Frame(dlg, bg=self.colors["bg"], padx=18, pady=12)
        body.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            body,
            text="Novedades de esta versión:",
            bg=self.colors["bg"],
            fg=self.colors["navy"],
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        notes_box = tk.Text(
            body,
            height=9,
            wrap=tk.WORD,
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            fg=self.colors["text"],
            relief="solid",
            bd=1,
            padx=8,
            pady=6,
        )
        notes_text = info.get("release_notes") or f"Se publicó la versión {info['tag_name']} en GitHub."
        notes_box.insert("1.0", notes_text)
        notes_box.config(state=tk.DISABLED)
        notes_box.pack(fill=tk.BOTH, expand=True)

        status_lbl = tk.Label(
            body,
            text="Puedes actualizar ahora o continuar trabajando y actualizar más tarde.",
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            font=("Segoe UI", 8),
        )
        status_lbl.pack(anchor="w", pady=(8, 4))

        progress = ttk.Progressbar(body, mode="determinate", maximum=100)
        progress.pack(fill=tk.X, pady=(0, 10))

        btns = tk.Frame(body, bg=self.colors["bg"])
        btns.pack(fill=tk.X)

        later_btn = ttk.Button(btns, text="Más tarde", command=dlg.destroy)
        later_btn.pack(side=tk.RIGHT)

        web_btn = ttk.Button(
            btns,
            text="🌐 Ver en GitHub",
            command=lambda: webbrowser.open(info.get("html_url")),
        )
        web_btn.pack(side=tk.RIGHT, padx=(0, 8))

        if info.get("installer_url"):
            size_mb = info.get("installer_size", 0) / (1024 * 1024)
            size_txt = f" ({size_mb:.1f} MB)" if size_mb > 0.1 else ""

            def _start_download():
                install_btn.config(state=tk.DISABLED)
                later_btn.config(state=tk.DISABLED)
                status_lbl.config(text=f"Descargando {info.get('installer_name')}...")

                def _dl_worker():
                    try:
                        last_pct = {"v": -1}

                        def _on_prog(done, total):
                            if total > 0:
                                pct = min(100, int(done * 100 / total))
                                if pct != last_pct["v"]:
                                    last_pct["v"] = pct
                                    self.root.after(0, lambda p=pct: progress.configure(value=p))
                                    self.root.after(
                                        0,
                                        lambda d=done, t=total, p=pct: status_lbl.config(
                                            text=f"Descargando... {d/(1024*1024):.1f} / {t/(1024*1024):.1f} MB ({p}%)"
                                        ),
                                    )

                        exe_path = download_installer(
                            info["installer_url"],
                            info.get("installer_name") or f"Scan_OMR_UNSAAC_Setup_v{info['latest_version']}.exe",
                            progress_callback=_on_prog,
                        )

                        def _finish():
                            progress.configure(value=100)
                            status_lbl.config(text="Descarga completa. Cerrando para actualizar automáticamente...")
                            self.root.update_idletasks()
                            launch_installer(exe_path, silent=True, current_pid=os.getpid())

                            def _exit_now():
                                try:
                                    dlg.destroy()
                                    self.root.destroy()
                                finally:
                                    os._exit(0)

                            self.root.after(200, _exit_now)

                        self.root.after(0, _finish)
                    except Exception as exc:
                        def _err():
                            install_btn.config(state=tk.NORMAL)
                            later_btn.config(state=tk.NORMAL)
                            status_lbl.config(text="Error en la descarga.")
                            messagebox.showerror(
                                "Error al descargar",
                                f"No se pudo descargar el instalador:\n{exc}\n\n"
                                "Puedes descargarlo manualmente usando el botón 'Ver en GitHub'."
                            )
                        self.root.after(0, _err)

                threading.Thread(target=_dl_worker, daemon=True).start()

            install_btn = ttk.Button(
                btns,
                text=f"⬇️ Descargar e Instalar{size_txt}",
                style="Primary.TButton",
                command=_start_download,
            )
            install_btn.pack(side=tk.LEFT)
        else:
            open_btn = ttk.Button(
                btns,
                text="⬇️ Ir a descargar en GitHub",
                style="Primary.TButton",
                command=lambda: webbrowser.open(info.get("html_url")),
            )
            open_btn.pack(side=tk.LEFT)

if __name__ == "__main__":
    try:
        root = tk.Tk()
        root.withdraw()
        splash = SplashScreen(
            root,
            app_name=APP_NAME,
            version_str=APP_VERSION,
            logo_path=get_resource_path("unsaac_logo.png"),
        )
        splash.set_progress(10, "Verificando licencia del sistema...")
        active_lic = load_active_license()
        if not active_lic.get("valid"):
            splash.close()
            splash = None
            activated = show_license_activation_dialog(root, initial_info=active_lic, allow_continue_only=False)
            if not activated or not activated.get("valid"):
                try:
                    root.destroy()
                except Exception:
                    pass
                sys.exit(0)
            active_lic = activated

        app = OMRApp(root, splash=splash, license_info=active_lic)
        center_window(root, 1180, 720, parent=None)
        if splash is not None:
            root.after(240, lambda: (splash.close(), root.deiconify(), root.lift()))
        else:
            root.after(60, lambda: (root.deiconify(), root.lift()))
        root.mainloop()
    except Exception as _fatal_exc:
        import traceback
        _tb = traceback.format_exc()
        _log_path = os.path.join(get_data_dir(), "startup_error.log")
        try:
            with open(_log_path, "w", encoding="utf-8") as _lf:
                _lf.write(_tb)
        except Exception:
            pass
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"No se pudo iniciar {APP_NAME}:\n\n{_fatal_exc}\n\nDetalle guardado en:\n{_log_path}",
                    f"Error de inicio — {APP_NAME}",
                    0x10,
                )
            except Exception:
                pass
        raise
