"""
Infraestrutura de aplicação (P0):
- Armazenamento seguro em %APPDATA%\\PCBoost (compatível com .exe em Program Files)
- Migração automática de arquivos legados da pasta local
- Instância única via Win32 Mutex
- Logging estruturado com rotação + Crash Handler global
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import shutil
import sys
import threading
import traceback
from typing import Callable, Optional

APP_NAME = "PC Boost"
APP_VERSION = "4.0.0"
MUTEX_NAME = "Local\\PCBoost_SingleInstance_Mutex_v3"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_install_dir() -> Path:
    """Pasta onde o executável ou script está localizado (somente leitura em Program Files)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_resource_dir() -> Path:
    """Pasta de recursos empacotados (suporta PyInstaller _MEIPASS)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return get_install_dir()


def get_data_dir() -> Path:
    """Pasta gravável de dados do usuário (%APPDATA%\\PCBoost)."""
    override = os.environ.get("PCBOOST_DATA_DIR")
    if override:
        p = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        if appdata:
            p = Path(appdata) / "PCBoost"
        else:
            p = Path.home() / ".pcboost"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_logs_dir() -> Path:
    d = get_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def migrate_legacy_state() -> None:
    """Migra backups antigos salvos ao lado dos scripts .py para %APPDATA%\\PCBoost."""
    install_dir = get_install_dir()
    data_dir = get_data_dir()
    if install_dir == data_dir:
        return

    for fname in ("backup_config.json", "startup_disabled.json", "closed_work_apps.json"):
        src = install_dir / fname
        dst = data_dir / fname
        if src.exists() and not dst.exists():
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass

    src_dir = install_dir / "disabled_startup_files"
    dst_dir = data_dir / "disabled_startup_files"
    if src_dir.exists() and src_dir.is_dir():
        dst_dir.mkdir(parents=True, exist_ok=True)
        for item in src_dir.iterdir():
            target = dst_dir / item.name
            if item.is_file() and not target.exists():
                try:
                    shutil.copy2(item, target)
                except OSError:
                    pass


def setup_logging() -> logging.Logger:
    """Configura logger com rotação automática (1 MB x 3 arquivos)."""
    logger = logging.getLogger("pc_boost")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    log_file = get_logs_dir() / "pc_boost.log"
    try:
        handler = RotatingFileHandler(
            log_file, maxBytes=1_048_576, backupCount=3, encoding="utf-8"
        )
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
        handler.setFormatter(fmt)
        logger.addHandler(handler)
    except OSError:
        pass
    return logger


def install_crash_handler(
    logger: logging.Logger,
    on_crash: Optional[Callable[[str], None]] = None,
) -> None:
    """Captura exceções não tratadas na thread principal e em threads secundárias."""

    def _handle(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logger.critical("Exceção não tratada:\n%s", tb_text)
        if on_crash:
            try:
                on_crash(f"{exc_type.__name__}: {exc_value}")
            except Exception:
                pass

    sys.excepthook = _handle

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        _handle(args.exc_type, args.exc_value, args.exc_traceback)

    threading.excepthook = _thread_hook


class SingleInstanceGuard:
    """Garante apenas uma instância do PC Boost em execução via Win32 Mutex."""

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, mutex_name: str = MUTEX_NAME) -> None:
        self.mutex_name = mutex_name
        self._handle: Optional[int] = None
        self.already_running = False

    def acquire(self) -> bool:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_err = kernel32.GetLastError()
        self._handle = handle
        if last_err == self.ERROR_ALREADY_EXISTS:
            self.already_running = True
            return False
        return True

    def focus_existing_window(self, window_title: str = APP_NAME) -> None:
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd:
                SW_RESTORE = 9
                user32.ShowWindow(hwnd, SW_RESTORE)
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def release(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
