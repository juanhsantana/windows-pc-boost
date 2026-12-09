"""
Camada nativa Win32 (ctypes) sem subprocessos em loops quentes:
- PowerGetActiveScheme + PowerReadFriendlyName (powrprof.dll)
- CreateToolhelp32Snapshot + K32GetProcessMemoryInfo (kernel32/psapi)
- K32EmptyWorkingSet para enxugar RAM ociosa de processos em segundo plano
- SetPriorityClass para elevar prioridade de CPU de jogos
- FindFirstFileW para hiberfil.sys, QueryFullProcessImageNameW, SHFileOperationW
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from typing import List, Set, Tuple

CREATE_NO_WINDOW = 0x08000000

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_SET_QUOTA = 0x0100
PROCESS_SET_INFORMATION = 0x0200

HIGH_PRIORITY_CLASS = 0x00000080
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
NORMAL_PRIORITY_CLASS = 0x00000020


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class WIN32_FIND_DATAW(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", FILETIME),
        ("ftLastAccessTime", FILETIME),
        ("ftLastWriteTime", FILETIME),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("dwReserved0", wintypes.DWORD),
        ("dwReserved1", wintypes.DWORD),
        ("cFileName", wintypes.WCHAR * 260),
        ("cAlternateFileName", wintypes.WCHAR * 14),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def to_str(self) -> str:
        d4 = bytes(self.Data4)
        return (
            f"{self.Data1:08x}-{self.Data2:04x}-{self.Data3:04x}-"
            f"{d4[0]:02x}{d4[1]:02x}-{d4[2]:02x}{d4[3]:02x}{d4[4]:02x}{d4[5]:02x}{d4[6]:02x}{d4[7]:02x}"
        )


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_kernel32 = ctypes.windll.kernel32
_powrprof = ctypes.windll.powrprof
_psapi = ctypes.windll.psapi

# Assinaturas explícitas para segurança em 64-bit
_kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_kernel32.Process32FirstW.restype = wintypes.BOOL
_kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_kernel32.Process32NextW.restype = wintypes.BOOL
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
_kernel32.LocalFree.restype = wintypes.HLOCAL
_kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.SetPriorityClass.restype = wintypes.BOOL
_kernel32.FindFirstFileW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(WIN32_FIND_DATAW)]
_kernel32.FindFirstFileW.restype = wintypes.HANDLE
_kernel32.FindClose.argtypes = [wintypes.HANDLE]
_kernel32.FindClose.restype = wintypes.BOOL

_psapi.GetProcessMemoryInfo.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
    wintypes.DWORD,
]
_psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
_psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
_psapi.EmptyWorkingSet.restype = wintypes.BOOL

_powrprof.PowerGetActiveScheme.argtypes = [wintypes.HKEY, ctypes.POINTER(ctypes.POINTER(GUID))]
_powrprof.PowerGetActiveScheme.restype = wintypes.DWORD
_powrprof.PowerReadFriendlyName.argtypes = [
    wintypes.HKEY,
    ctypes.POINTER(GUID),
    ctypes.POINTER(GUID),
    ctypes.POINTER(GUID),
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.DWORD),
]
_powrprof.PowerReadFriendlyName.restype = wintypes.DWORD


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_ram_bytes() -> Tuple[int, int, float]:
    """Retorna (total_bytes, used_bytes, percent)."""
    mem = MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        return 0, 0, 0.0
    used = mem.ullTotalPhys - mem.ullAvailPhys
    return int(mem.ullTotalPhys), int(used), float(mem.dwMemoryLoad)


def get_hibernation_status() -> Tuple[bool, int]:
    drive = os.environ.get("SystemDrive", "C:")
    path = f"{drive}\\hiberfil.sys"
    data = WIN32_FIND_DATAW()
    handle = _kernel32.FindFirstFileW(path, ctypes.byref(data))
    if handle == INVALID_HANDLE_VALUE or not handle:
        return False, 0
    _kernel32.FindClose(handle)
    size = (data.nFileSizeHigh << 32) | data.nFileSizeLow
    return True, int(size)


def get_active_power_scheme_native() -> Tuple[str, str]:
    """Obtém (guid, nome_amigavel) do plano de energia ativo direto via powrprof.dll (0 subprocessos)."""
    guid_ptr = ctypes.POINTER(GUID)()
    err = _powrprof.PowerGetActiveScheme(None, ctypes.byref(guid_ptr))
    if err != 0 or not guid_ptr:
        return "", "Desconhecido"
    try:
        guid_str = guid_ptr.contents.to_str()
        buf_size = wintypes.DWORD(0)
        _powrprof.PowerReadFriendlyName(None, guid_ptr, None, None, None, ctypes.byref(buf_size))
        name = "Plano Ativo"
        if buf_size.value > 0:
            buf = ctypes.create_string_buffer(buf_size.value)
            err2 = _powrprof.PowerReadFriendlyName(
                None, guid_ptr, None, None, buf, ctypes.byref(buf_size)
            )
            if err2 == 0:
                name = buf.raw[: buf_size.value].decode("utf-16-le", errors="ignore").rstrip("\x00")
        return guid_str, name or "Desconhecido"
    finally:
        _kernel32.LocalFree(guid_ptr)


def enumerate_processes_native() -> List[Tuple[str, int, float]]:
    """Lista (nome_exe, pid, working_set_mb) via API Win32 nativa (~5ms, independente de idioma)."""
    snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return []

    results: List[Tuple[str, int, float]] = []
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)

    try:
        ok = _kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            pid = int(entry.th32ProcessID)
            name = entry.szExeFile
            mem_mb = 0.0
            if pid > 0:
                hproc = _kernel32.OpenProcess(
                    PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid
                )
                if not hproc:
                    hproc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if hproc:
                    try:
                        pmc = PROCESS_MEMORY_COUNTERS()
                        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                        if _psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):
                            mem_mb = round(pmc.WorkingSetSize / (1024.0 * 1024.0), 1)
                    finally:
                        _kernel32.CloseHandle(hproc)
            results.append((name, pid, mem_mb))
            ok = _kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snap)

    return results


def get_process_exe_path(pid: int) -> str:
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def set_process_priority(pid: int, high: bool = True) -> bool:
    """Ajusta a classe de prioridade de CPU de um processo (HIGH ou NORMAL)."""
    handle = _kernel32.OpenProcess(PROCESS_SET_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        prio = HIGH_PRIORITY_CLASS if high else NORMAL_PRIORITY_CLASS
        return bool(_kernel32.SetPriorityClass(handle, prio))
    finally:
        _kernel32.CloseHandle(handle)


def trim_idle_working_sets(protected_names: Set[str]) -> Tuple[int, float, float, float]:
    """
    Enxuga memória RAM ociosa (Working Set) de processos de usuário sem fechá-los.
    Retorna (processos_otimizados, ram_antes_pct, ram_depois_pct, mb_liberados_reais).
    """
    _, used_before, pct_before = get_ram_bytes()
    my_pid = os.getpid()
    trimmed = 0

    for name, pid, mem_mb in enumerate_processes_native():
        if pid <= 4 or pid == my_pid or mem_mb < 15.0:
            continue
        if name.lower() in protected_names:
            continue
        hproc = _kernel32.OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA, False, pid
        )
        if not hproc:
            continue
        try:
            if _psapi.EmptyWorkingSet(hproc):
                trimmed += 1
        finally:
            _kernel32.CloseHandle(hproc)

    _, used_after, pct_after = get_ram_bytes()
    freed_mb = max(0.0, (used_before - used_after) / (1024.0 * 1024.0))
    return trimmed, pct_before, pct_after, round(freed_mb, 1)


def send_to_recycle_bin(file_path: str) -> Tuple[bool, str]:
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    op = SHFILEOPSTRUCTW()
    op.wFunc = 3  # FO_DELETE
    op.pFrom = file_path + "\0\0"
    op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400  # ALLOWUNDO | NOCONFIRM | SILENT | NOERRORUI

    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res == 0 and not op.fAnyOperationsAborted:
        return True, f"Enviado para a Lixeira: {os.path.basename(file_path)}"
    return False, f"Não foi possível enviar '{os.path.basename(file_path)}' para a Lixeira (código {res})."
