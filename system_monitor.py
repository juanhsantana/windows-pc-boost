"""
Monitoramento ultraleve de recursos e diagnóstico de hardware do Windows.
Usa 100% APIs Win32 nativas (win32_native.py) no loop de monitoramento — zero subprocessos a cada 2s.
"""

from __future__ import annotations

from collections import deque
import ctypes
import json
import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Tuple

from win32_native import (
    CREATE_NO_WINDOW,
    FILETIME,
    enumerate_processes_native,
    get_active_power_scheme_native,
    get_hibernation_status,
    get_ram_bytes,
    is_admin,
)


@dataclass
class SystemMetrics:
    cpu_percent: float
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disk_percent: float
    disk_free_gb: float
    disk_total_gb: float


@dataclass
class ProcessInfo:
    name: str
    pid: int
    memory_mb: float


@dataclass
class GroupedProcessInfo:
    name: str
    count: int
    memory_mb: float
    pids: List[int] = field(default_factory=list)


@dataclass
class HardwareProfile:
    cpu_name: str
    cpu_threads: int
    gpu_name: str
    ram_usable_gb: float
    disk_model: str
    disk_media_type: str
    windows_version: str
    hibernation_enabled: bool
    hibernation_bytes: int


@dataclass
class DiagnosticTip:
    severity: str  # "alto", "medio", "info"
    title: str
    detail: str
    target_page: str


def _filetime_to_int(ft: FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


class SystemMonitor:
    """Coleta CPU, RAM, Disco, histórico Sparkline (60s), energia e processos sem subprocessos no loop."""

    def __init__(self) -> None:
        self._last_idle: int | None = None
        self._last_kernel: int | None = None
        self._last_user: int | None = None
        self.cpu_history: Deque[float] = deque(maxlen=30)
        self.ram_history: Deque[float] = deque(maxlen=30)
        self._sample_cpu_times()

    def _sample_cpu_times(self) -> Tuple[int, int, int] | None:
        idle = FILETIME()
        kernel = FILETIME()
        user = FILETIME()
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        )
        if not ok:
            return None
        return (
            _filetime_to_int(idle),
            _filetime_to_int(kernel),
            _filetime_to_int(user),
        )

    def get_cpu_percent(self) -> float:
        sample = self._sample_cpu_times()
        if sample is None:
            return 0.0
        idle, kernel, user = sample
        if self._last_idle is None:
            self._last_idle, self._last_kernel, self._last_user = idle, kernel, user
            time.sleep(0.12)
            sample = self._sample_cpu_times()
            if sample is None:
                return 0.0
            idle, kernel, user = sample

        idle_diff = idle - (self._last_idle or 0)
        kernel_diff = kernel - (self._last_kernel or 0)
        user_diff = user - (self._last_user or 0)

        self._last_idle, self._last_kernel, self._last_user = idle, kernel, user

        total = kernel_diff + user_diff
        if total <= 0:
            return 0.0
        busy = total - idle_diff
        pct = (busy / total) * 100.0
        return max(0.0, min(100.0, round(pct, 1)))

    @staticmethod
    def get_ram_info() -> Tuple[float, float, float]:
        total_b, used_b, pct = get_ram_bytes()
        if total_b <= 0:
            return 0.0, 0.0, 0.0
        return pct, round(used_b / (1024 ** 3), 1), round(total_b / (1024 ** 3), 1)

    @staticmethod
    def get_disk_info(drive: str | None = None) -> Tuple[float, float, float]:
        target = drive or os.environ.get("SystemDrive", "C:") + "\\"
        try:
            usage = shutil.disk_usage(target)
            total_gb = usage.total / (1024 ** 3)
            free_gb = usage.free / (1024 ** 3)
            used_pct = (usage.used / usage.total) * 100.0 if usage.total else 0.0
            return round(used_pct, 1), round(free_gb, 1), round(total_gb, 1)
        except Exception:
            return 0.0, 0.0, 0.0

    def get_metrics(self, record_history: bool = True) -> SystemMetrics:
        cpu = self.get_cpu_percent()
        ram_pct, ram_used, ram_total = self.get_ram_info()
        disk_pct, disk_free, disk_total = self.get_disk_info()
        if record_history:
            self.cpu_history.append(cpu)
            self.ram_history.append(ram_pct)
        return SystemMetrics(
            cpu_percent=cpu,
            ram_percent=ram_pct,
            ram_used_gb=ram_used,
            ram_total_gb=ram_total,
            disk_percent=disk_pct,
            disk_free_gb=disk_free,
            disk_total_gb=disk_total,
        )

    @staticmethod
    def get_active_power_plan() -> Tuple[str, str]:
        """Leitura nativa via powrprof.dll (~5ms, 0 subprocessos)."""
        return get_active_power_scheme_native()

    @staticmethod
    def get_all_processes() -> List[ProcessInfo]:
        """Enumeração nativa via Toolhelp32 + GetProcessMemoryInfo (~7ms, 0 subprocessos)."""
        return [
            ProcessInfo(name=name, pid=pid, memory_mb=mem_mb)
            for name, pid, mem_mb in enumerate_processes_native()
        ]

    @classmethod
    def get_top_processes(cls, limit: int = 35) -> List[ProcessInfo]:
        procs = cls.get_all_processes()
        procs.sort(key=lambda p: p.memory_mb, reverse=True)
        return procs[:limit]

    @classmethod
    def get_grouped_processes(cls) -> Dict[str, GroupedProcessInfo]:
        grouped: Dict[str, GroupedProcessInfo] = {}
        for p in cls.get_all_processes():
            key = p.name.lower()
            if key not in grouped:
                grouped[key] = GroupedProcessInfo(
                    name=p.name, count=1, memory_mb=p.memory_mb, pids=[p.pid]
                )
            else:
                g = grouped[key]
                g.count += 1
                g.memory_mb = round(g.memory_mb + p.memory_mb, 1)
                g.pids.append(p.pid)
        return grouped

    def get_hardware_profile(self) -> HardwareProfile:
        ps_script = r"""
$cpu = (Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Name)
$gpus = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
$disk = Get-CimInstance Win32_DiskDrive -ErrorAction SilentlyContinue | Select-Object -First 1 Model, Size
$phys = Get-PhysicalDisk -ErrorAction SilentlyContinue | Select-Object -First 1 FriendlyName, MediaType
$os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue | Select-Object -First 1 Caption, BuildNumber
[PSCustomObject]@{
  cpu = if ($cpu) { $cpu.Trim() } else { "" }
  gpus = $gpus
  disk_model = if ($phys -and $phys.FriendlyName) { $phys.FriendlyName } elseif ($disk) { $disk.Model } else { "Disco Local" }
  disk_media = if ($phys -and $phys.MediaType) { [string]$phys.MediaType } else { "Disco Fixo" }
  os_caption = if ($os) { "$($os.Caption) (Build $($os.BuildNumber))" } else { "" }
} | ConvertTo-Json -Compress
"""
        cpu_name = platform.processor() or "Processador"
        gpu_name = "Placa de Vídeo"
        disk_model = "Disco Local"
        disk_media = "Disco Fixo"
        win_ver = f"Windows {platform.release()} ({platform.version()})"

        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=12,
            )
            if res.returncode == 0 and res.stdout.strip():
                info = json.loads(res.stdout.strip())
                if info.get("cpu"):
                    cpu_name = info["cpu"]
                gpus = info.get("gpus")
                if isinstance(gpus, list) and gpus:
                    gpu_name = " + ".join(str(g) for g in gpus if g)
                elif isinstance(gpus, str) and gpus:
                    gpu_name = gpus
                if info.get("disk_model"):
                    disk_model = str(info["disk_model"]).strip()
                if info.get("disk_media"):
                    disk_media = str(info["disk_media"]).strip()
                if info.get("os_caption"):
                    win_ver = str(info["os_caption"]).strip()
        except Exception:
            pass

        _, _, ram_total = self.get_ram_info()
        hib_on, hib_bytes = get_hibernation_status()
        return HardwareProfile(
            cpu_name=cpu_name,
            cpu_threads=os.cpu_count() or 1,
            gpu_name=gpu_name,
            ram_usable_gb=ram_total,
            disk_model=disk_model,
            disk_media_type=disk_media,
            windows_version=win_ver,
            hibernation_enabled=hib_on,
            hibernation_bytes=hib_bytes,
        )

    @staticmethod
    def generate_diagnostics(
        hw: HardwareProfile,
        metrics: SystemMetrics,
        grouped_procs: Dict[str, GroupedProcessInfo],
        startup_count: int,
        active_plan_name: str,
    ) -> List[DiagnosticTip]:
        tips: List[DiagnosticTip] = []

        heavy_browsers = []
        for exe in ("chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "firefox.exe"):
            if exe in grouped_procs and grouped_procs[exe].memory_mb >= 250:
                heavy_browsers.append((grouped_procs[exe].name, grouped_procs[exe].memory_mb))

        if metrics.ram_percent >= 75:
            extra = ""
            if heavy_browsers:
                top_b = ", ".join(f"{n} ({mb:.0f} MB)" for n, mb in heavy_browsers[:2])
                extra = f" Navegadores usam {top_b}."
            tips.append(
                DiagnosticTip(
                    severity="alto",
                    title=f"Memória RAM alta ({metrics.ram_percent:.0f}% em uso)",
                    detail=(
                        f"{hw.ram_usable_gb:.1f} GB utilizáveis.{extra} "
                        "Use 'Modo Jogos' para enxugar RAM ociosa ou fechar apps pesados em 1 clique."
                    ),
                    target_page="jogos_ram",
                )
            )
        elif hw.ram_usable_gb <= 8.5 and (
            "radeon" in hw.gpu_name.lower() or "uhd" in hw.gpu_name.lower() or "iris" in hw.gpu_name.lower()
        ):
            tips.append(
                DiagnosticTip(
                    severity="info",
                    title="Gráficos integrados compartilhando RAM",
                    detail=(
                        f"Sua GPU ({hw.gpu_name}) compartilha memória com o sistema ({hw.ram_usable_gb:.1f} GB livres). "
                        "Ative o Auto-Boost para jogos ou feche navegadores antes de abrir jogos."
                    ),
                    target_page="jogos_ram",
                )
            )

        if metrics.disk_free_gb < 35:
            hib_gb = hw.hibernation_bytes / (1024 ** 3)
            hib_note = (
                f" Desativar a Hibernação libera {hib_gb:.1f} GB imediatamente."
                if hw.hibernation_enabled and hib_gb >= 1.0
                else ""
            )
            tips.append(
                DiagnosticTip(
                    severity="alto",
                    title=f"Pouco espaço livre em C: ({metrics.disk_free_gb:.1f} GB livres)",
                    detail=(
                        f"SSDs perdem velocidade quando passam de 80-85% de uso.{hib_note} "
                        "Use 'Limpeza & Disco' para limpar caches e localizar arquivos grandes."
                    ),
                    target_page="limpeza",
                )
            )
        elif hw.hibernation_enabled and hw.hibernation_bytes >= 2 * (1024 ** 3):
            hib_gb = hw.hibernation_bytes / (1024 ** 3)
            tips.append(
                DiagnosticTip(
                    severity="medio",
                    title=f"Arquivo de Hibernação ocupando {hib_gb:.1f} GB",
                    detail="Desativar a hibernação em 'Limpeza & Disco' recupera esse espaço na hora em C:.",
                    target_page="limpeza",
                )
            )

        if startup_count >= 8:
            tips.append(
                DiagnosticTip(
                    severity="medio",
                    title=f"{startup_count} programas iniciando com o Windows",
                    detail="Revise e desative itens desnecessários em 'Inicialização' para acelerar o boot.",
                    target_page="inicializacao",
                )
            )

        if "equilibrado" in active_plan_name.lower() or "balanced" in active_plan_name.lower():
            tips.append(
                DiagnosticTip(
                    severity="info",
                    title="Plano de energia atual: Equilibrado",
                    detail="Ideal para trabalho. Para jogos, ative 'Auto-Boost Jogos' ou o plano 'Alto Desempenho'.",
                    target_page="jogos_ram",
                )
            )

        if not tips:
            tips.append(
                DiagnosticTip(
                    severity="info",
                    title="Sistema saudável no momento",
                    detail="CPU, RAM e armazenamento estão em níveis confortáveis.",
                    target_page="limpeza",
                )
            )

        return tips


__all__ = [
    "CREATE_NO_WINDOW",
    "DiagnosticTip",
    "GroupedProcessInfo",
    "HardwareProfile",
    "ProcessInfo",
    "SystemMetrics",
    "SystemMonitor",
    "get_hibernation_status",
    "is_admin",
]
