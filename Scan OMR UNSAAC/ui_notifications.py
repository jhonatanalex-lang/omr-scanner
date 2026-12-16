"""
Componentes estéticos institucionales para Scan OMR UNSAAC:
  - SplashScreen: pantalla de carga al iniciar con escudo UNSAAC y progreso real.
  - ToastManager: notificaciones flotantes modernas (éxito, info, advertencia, error).
  - ModernMessageBox: reemplazo estilizado para messagebox (showinfo, showwarning,
    showerror, askyesno, askyesnocancel) con identidad visual UNSAAC.
"""

import os
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageTk


PALETTE = {
    "navy": "#0F2942",
    "wine": "#7A1C24",
    "bg": "#F4F6F9",
    "surface": "#FFFFFF",
    "border": "#CBD5E1",
    "text": "#0F172A",
    "muted": "#475569",
    "info": "#1D4ED8",
    "info_bg": "#EFF6FF",
    "success": "#059669",
    "success_bg": "#ECFDF5",
    "warning": "#D97706",
    "warning_bg": "#FFFBEB",
    "error": "#DC2626",
    "error_bg": "#FEF2F2",
}


def center_window(win, width, height, parent=None):
    """Centra una ventana respecto a su ventana padre o a la pantalla."""
    win.update_idletasks()
    if parent is not None and parent.winfo_exists() and parent.winfo_viewable():
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        x = px + max(0, (pw - width) // 2)
        y = py + max(0, (ph - height) // 2)
    else:
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2)
    win.geometry(f"{width}x{height}+{x}+{y}")


def load_resized_logo(logo_path, size=(48, 48)):
    """Carga y redimensiona unsaac_logo.png preservando transparencia y nitidez."""
    if not logo_path or not os.path.exists(logo_path):
        return None
    try:
        img = Image.open(logo_path).convert("RGBA")
        img.thumbnail(size, Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(img)
    except Exception:
        return None


class SplashScreen:
    """Pantalla de carga institucional mostrada durante el arranque del sistema."""

    def __init__(self, root, app_name, version_str, logo_path=None):
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=PALETTE["navy"])

        w, h = 470, 265
        center_window(self.win, w, h, parent=None)

        outer = tk.Frame(
            self.win,
            bg=PALETTE["navy"],
            highlightbackground="#334155",
            highlightthickness=1,
        )
        outer.pack(fill=tk.BOTH, expand=True)

        # Franja superior guinda institucional UNSAAC
        tk.Frame(outer, bg=PALETTE["wine"], height=5).pack(fill=tk.X, side=tk.TOP)

        body = tk.Frame(outer, bg=PALETTE["navy"], padx=28, pady=22)
        body.pack(fill=tk.BOTH, expand=True)

        top_row = tk.Frame(body, bg=PALETTE["navy"])
        top_row.pack(fill=tk.X, pady=(4, 14))

        self._logo_img = load_resized_logo(logo_path, size=(66, 66))
        if self._logo_img is not None:
            tk.Label(top_row, image=self._logo_img, bg=PALETTE["navy"]).pack(side=tk.LEFT, padx=(0, 16))

        txt_col = tk.Frame(top_row, bg=PALETTE["navy"])
        txt_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        title_row = tk.Frame(txt_col, bg=PALETTE["navy"])
        title_row.pack(anchor="w")
        tk.Label(
            title_row,
            text=app_name,
            font=("Segoe UI", 17, "bold"),
            fg="#FFFFFF",
            bg=PALETTE["navy"],
        ).pack(side=tk.LEFT)
        tk.Label(
            title_row,
            text=f"v{version_str}",
            font=("Segoe UI", 8, "bold"),
            fg="#E2E8F0",
            bg="#1E3A5F",
            padx=8,
            pady=2,
        ).pack(side=tk.LEFT, padx=(10, 0), pady=(3, 0))

        tk.Label(
            txt_col,
            text="Universidad Nacional de San Antonio Abad del Cusco",
            font=("Segoe UI", 9, "bold"),
            fg="#E2E8F0",
            bg=PALETTE["navy"],
        ).pack(anchor="w", pady=(4, 1))
        tk.Label(
            txt_col,
            text="Dirección de Admisión  •  Calificación Óptica OMR",
            font=("Segoe UI", 8),
            fg="#94A3B8",
            bg=PALETTE["navy"],
        ).pack(anchor="w")

        # Barra de progreso institucional
        self.status_var = tk.StringVar(value="Iniciando sistema...")
        self.pct_var = tk.StringVar(value="0%")

        status_row = tk.Frame(body, bg=PALETTE["navy"])
        status_row.pack(fill=tk.X, pady=(16, 6))
        tk.Label(
            status_row,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg=PALETTE["navy"],
        ).pack(side=tk.LEFT)
        tk.Label(
            status_row,
            textvariable=self.pct_var,
            font=("Segoe UI", 9, "bold"),
            fg="#93C5FD",
            bg=PALETTE["navy"],
        ).pack(side=tk.RIGHT)

        style = ttk.Style(self.win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Splash.Horizontal.TProgressbar",
            troughcolor="#1E293B",
            background="#3B82F6",
            bordercolor="#1E293B",
            lightcolor="#60A5FA",
            darkcolor="#2563EB",
            thickness=8,
        )
        self.progress = ttk.Progressbar(
            body,
            style="Splash.Horizontal.TProgressbar",
            mode="determinate",
            maximum=100,
        )
        self.progress.pack(fill=tk.X)

        tk.Label(
            body,
            text="Preparando módulos de lectura y validación...",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg=PALETTE["navy"],
        ).pack(anchor="w", pady=(14, 0))

        self.win.update()

    def set_progress(self, pct: int, message: str):
        if not self.win.winfo_exists():
            return
        pct_clamped = max(0, min(100, int(pct)))
        self.progress["value"] = pct_clamped
        self.status_var.set(message)
        self.pct_var.set(f"{pct_clamped}%")
        self.win.update()

    def close(self):
        try:
            if self.win.winfo_exists():
                self.win.destroy()
        except Exception:
            pass


class ToastManager:
    """Notificaciones flotantes no intrusivas en la esquina inferior derecha."""

    _STYLES = {
        "success": (PALETTE["success"], PALETTE["success_bg"], "✅"),
        "info": (PALETTE["info"], PALETTE["info_bg"], "ℹ️"),
        "warning": (PALETTE["warning"], PALETTE["warning_bg"], "⚠️"),
        "error": (PALETTE["error"], PALETTE["error_bg"], "❌"),
    }

    def __init__(self, root):
        self.root = root
        self._active = []

    def show(self, title: str, message: str = "", kind: str = "info", duration_ms: int = 3800):
        if not self.root or not self.root.winfo_exists():
            return
        accent, bg_tint, icon = self._STYLES.get(kind, self._STYLES["info"])

        toast = tk.Frame(
            self.root,
            bg=PALETTE["surface"],
            highlightbackground=accent,
            highlightthickness=1,
        )

        # Barra de acento izquierda
        tk.Frame(toast, bg=accent, width=5).pack(side=tk.LEFT, fill=tk.Y)

        content = tk.Frame(toast, bg=PALETTE["surface"], padx=12, pady=10)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        top = tk.Frame(content, bg=PALETTE["surface"])
        top.pack(fill=tk.X)
        tk.Label(
            top,
            text=f"{icon}  {title}",
            font=("Segoe UI", 9, "bold"),
            fg=PALETTE["text"],
            bg=PALETTE["surface"],
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        close_lbl = tk.Label(
            top,
            text="✕",
            font=("Segoe UI", 8, "bold"),
            fg=PALETTE["muted"],
            bg=PALETTE["surface"],
            cursor="hand2",
            padx=4,
        )
        close_lbl.pack(side=tk.RIGHT)

        if message:
            tk.Label(
                content,
                text=message,
                font=("Segoe UI", 8),
                fg=PALETTE["muted"],
                bg=PALETTE["surface"],
                anchor="w",
                justify="left",
                wraplength=310,
            ).pack(fill=tk.X, pady=(3, 0))

        def _dismiss(_e=None):
            if toast in self._active:
                self._active.remove(toast)
            try:
                if toast.winfo_exists():
                    toast.destroy()
            except Exception:
                pass
            self._relayout()

        close_lbl.bind("<Button-1>", _dismiss)
        self._active.append(toast)
        self._relayout()
        toast.lift()

        if duration_ms and duration_ms > 0:
            self.root.after(duration_ms, _dismiss)

    def _relayout(self):
        y_offset = 18
        for toast in reversed(self._active):
            if not toast.winfo_exists():
                continue
            toast.update_idletasks()
            h = max(56, toast.winfo_reqheight())
            toast.place(relx=1.0, rely=1.0, x=-18, y=-y_offset, anchor="se", width=360)
            y_offset += h + 10


class ModernMessageBox:
    """
    Reemplazo moderno y elegante para tkinter.messagebox con la misma firma de métodos.
    """

    def __init__(self, default_parent=None):
        self.default_parent = default_parent

    def _resolve_parent(self, parent):
        if parent is not None and parent.winfo_exists():
            return parent
        if self.default_parent is not None and self.default_parent.winfo_exists():
            return self.default_parent
        return tk._default_root

    def _show_dialog(self, title, message, kind="info", buttons=None, parent=None):
        parent_win = self._resolve_parent(parent)
        styles = {
            "info": (PALETTE["info"], "ℹ️", "Información"),
            "success": (PALETTE["success"], "✅", "Completado"),
            "warning": (PALETTE["warning"], "⚠️", "Atención"),
            "error": (PALETTE["error"], "❌", "Error"),
            "question": (PALETTE["navy"], "❓", "Confirmación"),
        }
        accent, icon, _ = styles.get(kind, styles["info"])

        dlg = tk.Toplevel(parent_win) if parent_win is not None else tk.Toplevel()
        dlg.title(title)
        dlg.configure(bg=PALETTE["bg"])
        dlg.resizable(False, False)
        if parent_win is not None and parent_win.winfo_viewable():
            dlg.transient(parent_win)

        # Franja superior de color
        hdr = tk.Frame(dlg, bg=accent, padx=16, pady=10)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text=f"{icon}  {title}",
            font=("Segoe UI", 10, "bold"),
            fg="#FFFFFF",
            bg=accent,
            anchor="w",
        ).pack(fill=tk.X)

        body = tk.Frame(dlg, bg=PALETTE["surface"], padx=20, pady=16)
        body.pack(fill=tk.BOTH, expand=True)

        msg_lbl = tk.Label(
            body,
            text=str(message),
            font=("Segoe UI", 9),
            fg=PALETTE["text"],
            bg=PALETTE["surface"],
            justify="left",
            anchor="w",
            wraplength=430,
        )
        msg_lbl.pack(fill=tk.BOTH, expand=True)

        sep = tk.Frame(dlg, bg=PALETTE["border"], height=1)
        sep.pack(fill=tk.X)

        btn_bar = tk.Frame(dlg, bg=PALETTE["bg"], padx=16, pady=10)
        btn_bar.pack(fill=tk.X)

        result = {"value": None}

        def _choose(val):
            result["value"] = val
            try:
                dlg.destroy()
            except Exception:
                pass

        for label, val, is_primary, is_danger in (buttons or [("Aceptar", True, True, False)]):
            if is_danger:
                bg_c, active_c, fg_c = PALETTE["error"], "#B91C1C", "#FFFFFF"
            elif is_primary:
                bg_c, active_c, fg_c = PALETTE["info"], "#1E40AF", "#FFFFFF"
            else:
                bg_c, active_c, fg_c = "#FFFFFF", "#E2E8F0", PALETTE["text"]

            btn = tk.Button(
                btn_bar,
                text=label,
                command=lambda v=val: _choose(v),
                bg=bg_c,
                fg=fg_c,
                activebackground=active_c,
                activeforeground=fg_c,
                font=("Segoe UI", 9, "bold" if (is_primary or is_danger) else "normal"),
                relief="solid" if not (is_primary or is_danger) else "flat",
                bd=1 if not (is_primary or is_danger) else 0,
                padx=16,
                pady=5,
                cursor="hand2",
            )
            btn.pack(side=tk.RIGHT, padx=(8, 0))

        dlg.protocol("WM_DELETE_WINDOW", lambda: _choose(None if len(buttons or []) == 3 else False))
        dlg.bind("<Escape>", lambda _e: _choose(None if len(buttons or []) == 3 else False))
        if buttons:
            dlg.bind("<Return>", lambda _e: _choose(buttons[0][1]))

        dlg.update_idletasks()
        req_w = max(430, min(520, dlg.winfo_reqwidth() + 20))
        req_h = max(165, min(480, dlg.winfo_reqheight() + 10))
        center_window(dlg, req_w, req_h, parent=parent_win)

        dlg.grab_set()
        dlg.focus_force()
        dlg.wait_window()
        return result["value"]

    def showinfo(self, title, message, parent=None):
        kind = "success" if any(
            k in f"{title} {message}".lower()
            for k in ("éxito", "exito", "listo", "guardad", "completo", "actualizado", "generad")
        ) else "info"
        return self._show_dialog(title, message, kind=kind, buttons=[("Aceptar", True, True, False)], parent=parent)

    def showwarning(self, title, message, parent=None):
        return self._show_dialog(title, message, kind="warning", buttons=[("Entendido", True, True, False)], parent=parent)

    def showerror(self, title, message, parent=None):
        return self._show_dialog(title, message, kind="error", buttons=[("Cerrar", True, False, True)], parent=parent)

    def askyesno(self, title, message, parent=None):
        is_danger = any(w in f"{title} {message}".lower() for w in ("limpiar", "borrar", "eliminar", "confirmación final"))
        val = self._show_dialog(
            title,
            message,
            kind="question",
            buttons=[
                ("Sí, continuar", True, not is_danger, is_danger),
                ("No", False, False, False),
            ],
            parent=parent,
        )
        return bool(val)

    def askyesnocancel(self, title, message, parent=None):
        return self._show_dialog(
            title,
            message,
            kind="question",
            buttons=[
                ("Sí", True, True, False),
                ("No", False, False, False),
                ("Cancelar", None, False, False),
            ],
            parent=parent,
        )
