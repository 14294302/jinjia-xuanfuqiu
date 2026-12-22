from __future__ import annotations

import ctypes
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gold_pet.app import main  # noqa: E402

_MUTEX_HANDLE: int | None = None


def _acquire_single_instance() -> bool:
    """登录自启和手动启动同时发生时只保留一个金宝实例。"""
    if sys.platform != "win32":
        return True
    global _MUTEX_HANDLE
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel32.CreateMutexW(None, False, "Local\\GoldPetFloatingBall")
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False
    _MUTEX_HANDLE = handle
    return True


if __name__ == "__main__":
    if not _acquire_single_instance():
        raise SystemExit(0)
    raise SystemExit(main())
