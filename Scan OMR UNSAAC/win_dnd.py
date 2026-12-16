"""
Soporte nativo de Arrastrar y Soltar (Drag & Drop de archivos desde el Explorador de Windows)
para ventanas Tkinter sin dependencias externas, usando Win32 API (shell32 + user32).
"""

import ctypes
import os
import sys
from ctypes import wintypes

_ACTIVE_HOOKS = {}

if os.name == "nt":
    _PTR_SIZE = ctypes.sizeof(ctypes.c_void_p)
    _LONG_PTR = ctypes.c_longlong if _PTR_SIZE == 8 else ctypes.c_long
    _WNDPROC = ctypes.WINFUNCTYPE(_LONG_PTR, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    _user32 = ctypes.windll.user32
    _shell32 = ctypes.windll.shell32

    _GWL_WNDPROC = -4
    _GA_ROOT = 2
    _WM_DROPFILES = 0x0233

    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND

    if _PTR_SIZE == 8:
        _SetWindowLongPtr = _user32.SetWindowLongPtrW
    else:
        _SetWindowLongPtr = _user32.SetWindowLongW
    _SetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int, _LONG_PTR]
    _SetWindowLongPtr.restype = _LONG_PTR

    _user32.CallWindowProcW.argtypes = [_LONG_PTR, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.CallWindowProcW.restype = _LONG_PTR

    _shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    _shell32.DragAcceptFiles.restype = None

    _shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    _shell32.DragQueryFileW.restype = wintypes.UINT

    _shell32.DragFinish.argtypes = [wintypes.HANDLE]
    _shell32.DragFinish.restype = None


def enable_file_drop(toplevel_win, on_files_dropped) -> bool:
    """
    Habilita arrastrar y soltar archivos del Explorador de Windows sobre un tk.Toplevel.
    Llama a on_files_dropped(lista_de_rutas) de forma segura en el hilo de Tkinter.
    Retorna True si se habilitó correctamente.
    """
    if os.name != "nt":
        return False

    try:
        toplevel_win.update_idletasks()
        inner_hwnd = int(toplevel_win.winfo_id())
        hwnd = _user32.GetAncestor(inner_hwnd, _GA_ROOT) or inner_hwnd
        if not hwnd or hwnd in _ACTIVE_HOOKS:
            return hwnd in _ACTIVE_HOOKS

        _shell32.DragAcceptFiles(hwnd, True)

        state = {"old_proc": 0}

        def _wnd_proc(h, msg, wparam, lparam):
            if msg == _WM_DROPFILES:
                hdrop = wintypes.HANDLE(wparam)
                try:
                    count = _shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                    paths = []
                    for idx in range(count):
                        length = _shell32.DragQueryFileW(hdrop, idx, None, 0)
                        buf = ctypes.create_unicode_buffer(length + 1)
                        _shell32.DragQueryFileW(hdrop, idx, buf, length + 1)
                        if buf.value:
                            paths.append(buf.value)
                    if paths:
                        toplevel_win.after(10, lambda p=paths: on_files_dropped(p))
                finally:
                    _shell32.DragFinish(hdrop)
                return 0
            return _user32.CallWindowProcW(state["old_proc"], h, msg, wparam, lparam)

        cb = _WNDPROC(_wnd_proc)
        cb_ptr = ctypes.cast(cb, ctypes.c_void_p).value
        old_proc = _SetWindowLongPtr(hwnd, _GWL_WNDPROC, cb_ptr)
        state["old_proc"] = old_proc
        _ACTIVE_HOOKS[hwnd] = (cb, old_proc)

        def _cleanup(event=None):
            if event is not None and event.widget is not toplevel_win:
                return
            info = _ACTIVE_HOOKS.pop(hwnd, None)
            if info:
                try:
                    _SetWindowLongPtr(hwnd, _GWL_WNDPROC, info[1])
                    _shell32.DragAcceptFiles(hwnd, False)
                except Exception:
                    pass

        toplevel_win.bind("<Destroy>", _cleanup, add="+")
        return True
    except Exception:
        return False
