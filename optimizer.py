"""
Motor seguro e reversível do PC Boost v3.0:
- Estado persistente em %APPDATA%\\PCBoost (compatível com .exe em Program Files)
- Snapshots versionados com Diff, Modo Simulação (Dry-Run) e Export/Import JSON
- Limpeza de RAM ociosa (K32EmptyWorkingSet) + Fechar/Reabrir apps com Telemetria Antes vs Depois
- Game Auto-Boost Watcher (prioridade de CPU + plano de energia automático ao abrir/fechar jogos)
- Limpeza segura, Hibernação, Caçador de Arquivos Grandes, Inicialização completa e Winget
"""

from __future__ import annotations

import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
import winreg

from app_paths import get_data_dir, migrate_legacy_state
from system_monitor import SystemMonitor
from win32_native import (
    CREATE_NO_WINDOW,
    enumerate_processes_native,
    get_hibernation_status,
    get_process_exe_path,
    get_ram_bytes,
    is_admin,
    send_to_recycle_bin,
    set_process_priority,
    trim_idle_working_sets,
)

LogFn = Callable[[str], None]

POWER_BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
POWER_HIGH_PERF = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
POWER_SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
POWER_ULTIMATE_TEMPLATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"

# Processos críticos que o programa NUNCA permite encerrar ou mexer
PROTECTED_PROCESSES = {
    "system",
    "system idle process",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "lsaiso.exe",
    "winlogon.exe",
    "dwm.exe",
    "fontdrvhost.exe",
    "svchost.exe",
    "explorer.exe",
    "memory compression",
    "secure system",
    "ntoskrnl.exe",
    "sihost.exe",
    "ctfmon.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "audiodg.exe",
    "msmpeng.exe",
    "securityhealthservice.exe",
    "securityhealthsystray.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "searchhost.exe",
    "textinputhost.exe",
    "conhost.exe",
    "srtasks.exe",
    "tiworker.exe",
    "trustedinstaller.exe",
    "searchindexer.exe",
    "spoolsv.exe",
    "python.exe",
    "pythonw.exe",
    "pc_boost.exe",
}

GAME_RAM_CANDIDATES: Dict[str, str] = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "brave.exe": "Brave Browser",
    "opera.exe": "Opera",
    "firefox.exe": "Mozilla Firefox",
    "discord.exe": "Discord",
    "spotify.exe": "Spotify",
    "ms-teams.exe": "Microsoft Teams",
    "teams.exe": "Microsoft Teams",
    "onedrive.exe": "Microsoft OneDrive",
    "whatsapp.exe": "WhatsApp",
    "telegram.exe": "Telegram",
    "slack.exe": "Slack",
    "notion.exe": "Notion",
    "code.exe": "Visual Studio Code",
    "steamwebhelper.exe": "Steam WebHelper",
    "epicgameslauncher.exe": "Epic Games Launcher",
    "epicwebhelper.exe": "Epic WebHelper",
    "creative cloud.exe": "Adobe Creative Cloud",
    "ccxprocess.exe": "Adobe Background Process",
    "yourphone.exe": "Vincular ao Celular",
    "phoneexperiencehost.exe": "Vincular ao Celular",
    "widgets.exe": "Widgets do Windows",
}

DEFAULT_WATCHED_GAMES: List[str] = [
    "cs2.exe",
    "VALORANT-Win64-Shipping.exe",
    "League of Legends.exe",
    "GTA5.exe",
    "FortniteClient-Win64-Shipping.exe",
    "Minecraft.Windows.exe",
    "RocketLeague.exe",
    "RobloxPlayerBeta.exe",
]

HIVE_MAP = {
    "HKCU": winreg.HKEY_CURRENT_USER,
    "HKLM": winreg.HKEY_LOCAL_MACHINE,
}


@dataclass
class RegTarget:
    hive: str
    path: str
    name: str
    reg_type: int
    optimized_value: object
    default_value: object


@dataclass
class TweakSpec:
    key: str
    category: str  # "jogos" ou "geral"
    title: str
    description: str
    requires_admin: bool
    requires_reboot: bool
    targets: List[RegTarget]


@dataclass
class CleanupItem:
    key: str
    title: str
    description: str
    requires_admin: bool
    default_checked: bool


@dataclass
class PowerPlan:
    guid: str
    name: str
    active: bool


@dataclass
class StartupEntry:
    id: str
    source: str
    name: str
    command: str
    enabled: bool
    requires_admin: bool = False


@dataclass
class RamAppEntry:
    exe: str
    label: str
    memory_mb: float
    process_count: int
    exe_path: str
    recommended: bool


@dataclass
class RamImpactReport:
    action_label: str
    before_pct: float
    after_pct: float
    freed_mb: float
    affected_count: int


@dataclass
class LargeFileEntry:
    path: str
    name: str
    folder: str
    size_bytes: int
    category: str


@dataclass
class WingetUpgradeItem:
    name: str
    pkg_id: str
    current_version: str
    available_version: str


@dataclass
class DiffItem:
    category: str
    title: str
    current_state: str
    new_state: str
    will_change: bool


@dataclass
class SnapshotRecord:
    id: str
    created_at: str
    label: str
    power_plan_guid: str
    power_plan_name: str
    tweak_states: Dict[str, bool] = field(default_factory=dict)


TWEAK_SPECS: List[TweakSpec] = [
    TweakSpec(
        key="game_mode",
        category="jogos",
        title="Ativar Modo Jogo do Windows",
        description="Prioriza CPU/GPU para jogos e reduz interrupções do Windows Update durante partidas.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled", winreg.REG_DWORD, 1, 1),
            RegTarget("HKCU", r"Software\Microsoft\GameBar", "AllowAutoGameMode", winreg.REG_DWORD, 1, 1),
        ],
    ),
    TweakSpec(
        key="disable_game_dvr",
        category="jogos",
        title="Desativar Gravação em Segundo Plano (Game DVR)",
        description="Evita captura oculta de vídeo em segundo plano, reduzindo quedas de FPS e travadinhas.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", winreg.REG_DWORD, 0, 1),
            RegTarget("HKCU", r"System\GameConfigStore", "GameDVR_Enabled", winreg.REG_DWORD, 0, 1),
        ],
    ),
    TweakSpec(
        key="disable_mouse_accel",
        category="jogos",
        title="Desativar Aceleração do Mouse",
        description="Desliga 'Aprimorar precisão do ponteiro' para mira 1:1 mais consistente em jogos.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Control Panel\Mouse", "MouseSpeed", winreg.REG_SZ, "0", "1"),
            RegTarget("HKCU", r"Control Panel\Mouse", "MouseThreshold1", winreg.REG_SZ, "0", "6"),
            RegTarget("HKCU", r"Control Panel\Mouse", "MouseThreshold2", winreg.REG_SZ, "0", "10"),
        ],
    ),
    TweakSpec(
        key="hags",
        category="jogos",
        title="Agendamento de GPU Acelerado por Hardware (HAGS)",
        description="Permite que a placa de vídeo gerencie sua própria fila de memória (requer Admin e reinício).",
        requires_admin=True,
        requires_reboot=True,
        targets=[
            RegTarget("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode", winreg.REG_DWORD, 2, 1),
        ],
    ),
    TweakSpec(
        key="disable_transparency",
        category="geral",
        title="Desativar Efeitos de Transparência",
        description="Remove o desfoque/transparência das janelas e barra de tarefas, deixando a interface mais leve.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", winreg.REG_DWORD, 0, 1),
        ],
    ),
    TweakSpec(
        key="reduce_animations",
        category="geral",
        title="Desativar Animações ao Minimizar/Maximizar",
        description="Abre e minimiza janelas instantaneamente, dando sensação imediata de agilidade no trabalho.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Control Panel\Desktop\WindowMetrics", "MinAnimate", winreg.REG_SZ, "0", "1"),
        ],
    ),
    TweakSpec(
        key="fast_menus",
        category="geral",
        title="Acelerar Abertura de Menus do Windows",
        description="Reduz o atraso padrão de abertura de submenus de 400ms para 50ms.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Control Panel\Desktop", "MenuShowDelay", winreg.REG_SZ, "50", "400"),
        ],
    ),
    TweakSpec(
        key="disable_tips",
        category="geral",
        title="Desativar Dicas e Sugestões em Segundo Plano",
        description="Reduz notificações promocionais e tarefas silenciosas de recomendações do Windows.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager", "SoftLandingEnabled", winreg.REG_DWORD, 0, 1),
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager", "SubscribedContent-338389Enabled", winreg.REG_DWORD, 0, 1),
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager", "SubscribedContent-310093Enabled", winreg.REG_DWORD, 0, 1),
        ],
    ),
    # Privacidade & Debloat (estilo WinUtil / O&O ShutUp10++)
    TweakSpec(
        key="disable_bing_search",
        category="privacidade",
        title="Desativar Busca Web (Bing) no Menu Iniciar",
        description="Deixa a pesquisa do Menu Iniciar instantânea, buscando apenas arquivos e apps locais.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Policies\Microsoft\Windows\Explorer", "DisableSearchBoxSuggestions", winreg.REG_DWORD, 1, 0),
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Search", "BingSearchEnabled", winreg.REG_DWORD, 0, 1),
        ],
    ),
    TweakSpec(
        key="disable_widgets",
        category="privacidade",
        title="Desativar Widgets e Feeds na Barra de Tarefas",
        description="Impede o painel de Widgets/Notícias (WebView2) de consumir RAM e rede em segundo plano.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", "TaskbarDa", winreg.REG_DWORD, 0, 1),
        ],
    ),
    TweakSpec(
        key="disable_advertising_id",
        category="privacidade",
        title="Desativar ID de Publicidade e Experiências Personalizadas",
        description="Bloqueia rastreamento de anúncios por apps e sugestões baseadas em dados de diagnóstico.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", winreg.REG_DWORD, 0, 1),
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Privacy", "TailoredExperiencesWithDiagnosticDataEnabled", winreg.REG_DWORD, 0, 1),
        ],
    ),
    TweakSpec(
        key="disable_bg_uwp_apps",
        category="privacidade",
        title="Restringir Apps da Loja em Segundo Plano",
        description="Reduz consumo oculto de RAM, CPU e bateria por apps UWP que ficam abertos sem uso.",
        requires_admin=False,
        requires_reboot=False,
        targets=[
            RegTarget("HKCU", r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications", "GlobalUserDisabled", winreg.REG_DWORD, 1, 0),
        ],
    ),
    TweakSpec(
        key="disable_telemetry_hklm",
        category="privacidade",
        title="Minimizar Telemetria de Diagnóstico do Windows",
        description="Define o nível mínimo de telemetria permitido pela política do Windows (requer Admin).",
        requires_admin=True,
        requires_reboot=True,
        targets=[
            RegTarget("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", winreg.REG_DWORD, 0, 1),
        ],
    ),
]

TWEAKS_BY_KEY: Dict[str, TweakSpec] = {s.key: s for s in TWEAK_SPECS}

PROFILE_DEFINITIONS: Dict[str, Dict[str, object]] = {
    "work": {
        "label": "Modo Trabalho & Uso Geral",
        "tweaks": ["disable_transparency", "reduce_animations", "fast_menus", "disable_tips"],
        "cleanup": ["user_temp", "browser_cache", "thumb_cache", "dns_cache"],
        "high_perf": False,
    },
    "gaming": {
        "label": "Modo Jogos",
        "tweaks": ["game_mode", "disable_game_dvr", "disable_transparency", "reduce_animations"],
        "cleanup": ["user_temp", "dns_cache"],
        "high_perf": True,
    },
}

CLEANUP_ITEMS: List[CleanupItem] = [
    CleanupItem("user_temp", "Arquivos Temporários do Usuário (%TEMP%)", "Sobras de instaladores e programas em AppData\\Local\\Temp.", False, True),
    CleanupItem("win_temp", "Arquivos Temporários do Windows (C:\\Windows\\Temp)", "Temporários do sistema operacional (requer Administrador para limpeza completa).", True, True),
    CleanupItem("browser_cache", "Cache de Navegadores (Chrome, Edge, Brave)", "Remove apenas cache temporário — NÃO apaga senhas, favoritos ou logins.", False, True),
    CleanupItem("thumb_cache", "Cache de Miniaturas e Relatórios de Erro", "Limpa relatórios antigos do Windows (WER) e miniaturas obsoletas.", False, True),
    CleanupItem("win_update_cache", "Cache de Downloads do Windows Update", "Remove instaladores antigos em SoftwareDistribution\\Download (requer Admin).", True, False),
    CleanupItem("recycle_bin", "Esvaziar Lixeira do Windows", "Remove permanentemente itens que já estão na Lixeira.", False, False),
    CleanupItem("dns_cache", "Limpar Cache DNS da Rede", "Executa ipconfig /flushdns para renovar rotas de rede.", False, True),
]


def format_bytes(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"


_format_size = format_bytes


def open_in_explorer(file_path: str) -> None:
    try:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(file_path)])
    except Exception:
        pass


def parse_winget_upgrade_output(stdout: str) -> List[WingetUpgradeItem]:
    """Parser robusto da tabela do 'winget upgrade' (lida com IDs longos separados por 1 espaço)."""
    lines = [ln.rstrip() for ln in stdout.splitlines() if ln.strip()]
    sep_idx = -1
    for i, ln in enumerate(lines):
        stripped = ln.strip()
        if set(stripped) <= {"-"} and len(stripped) >= 20:
            sep_idx = i
            break
    if sep_idx == -1:
        return []

    items: List[WingetUpgradeItem] = []
    for ln in lines[sep_idx + 1 :]:
        s = ln.strip()
        if re.match(r"^\d+\s+", s):
            continue
        if "winget" in s.lower() and "upgrade" in s.lower():
            continue

        tokens = s.split()
        if len(tokens) < 4:
            continue

        # Última coluna costuma ser a origem ("winget" / "msstore")
        if tokens[-1].lower() in ("winget", "msstore"):
            tokens = tokens[:-1]
        if len(tokens) < 4:
            continue

        avail_v = tokens[-1]
        cur_v = tokens[-2]
        idx_id = len(tokens) - 3
        if idx_id >= 1 and tokens[idx_id] == "<":
            cur_v = f"< {cur_v}"
            idx_id -= 1
        if idx_id < 1:
            continue

        pkg_id = tokens[idx_id]
        name = " ".join(tokens[:idx_id]).strip()
        if name and ( "." in pkg_id or "\\" in pkg_id or len(pkg_id) >= 3 ):
            items.append(
                WingetUpgradeItem(
                    name=name,
                    pkg_id=pkg_id,
                    current_version=cur_v,
                    available_version=avail_v,
                )
            )
    return items


class BackupManager:
    """Guarda valores originais de Registro e Energia em %APPDATA%\\PCBoost\\backup_config.json."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or (get_data_dir() / "backup_config.json")
        self.data: Dict[str, object] = self._load()

    def _load(self) -> Dict[str, object]:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                return {"registry": {}, "power_plan": None}
        return {"registry": {}, "power_plan": None}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def record_registry_once(
        self, hive: str, path: str, name: str, existed: bool, value: object, reg_type: int
    ) -> None:
        reg_dict = self.data.setdefault("registry", {})
        assert isinstance(reg_dict, dict)
        full_key = f"{hive}\\{path}::{name}"
        if full_key not in reg_dict:
            reg_dict[full_key] = {
                "hive": hive,
                "path": path,
                "name": name,
                "existed": existed,
                "value": value,
                "reg_type": reg_type,
            }
            self.save()

    def record_power_plan_once(self, guid: str) -> None:
        if not self.data.get("power_plan") and guid:
            self.data["power_plan"] = guid
            self.save()


class SnapshotManager:
    """Snapshots versionados do estado do PC (Registro + Energia) com restauração seletiva."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or (get_data_dir() / "snapshots.json")

    def list_snapshots(self) -> List[SnapshotRecord]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            out: List[SnapshotRecord] = []
            for item in raw:
                out.append(
                    SnapshotRecord(
                        id=str(item.get("id", "")),
                        created_at=str(item.get("created_at", "")),
                        label=str(item.get("label", "Snapshot")),
                        power_plan_guid=str(item.get("power_plan_guid", "")),
                        power_plan_name=str(item.get("power_plan_name", "")),
                        tweak_states=dict(item.get("tweak_states", {})),
                    )
                )
            return out
        except Exception:
            return []

    def _save_all(self, snaps: List[SnapshotRecord]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            {
                "id": s.id,
                "created_at": s.created_at,
                "label": s.label,
                "power_plan_guid": s.power_plan_guid,
                "power_plan_name": s.power_plan_name,
                "tweak_states": s.tweak_states,
            }
            for s in snaps[:25]
        ]
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def add_snapshot(self, record: SnapshotRecord) -> None:
        snaps = self.list_snapshots()
        snaps.insert(0, record)
        self._save_all(snaps)

    def delete_snapshot(self, snap_id: str) -> bool:
        snaps = self.list_snapshots()
        new_snaps = [s for s in snaps if s.id != snap_id]
        if len(new_snaps) == len(snaps):
            return False
        self._save_all(new_snaps)
        return True


class OptimizerEngine:
    def __init__(self, data_dir: Optional[Path] = None) -> None:
        if data_dir is None:
            migrate_legacy_state()
            self.data_dir = get_data_dir()
        else:
            self.data_dir = data_dir
            self.data_dir.mkdir(parents=True, exist_ok=True)

        self.backup = BackupManager(self.data_dir / "backup_config.json")
        self.snapshots = SnapshotManager(self.data_dir / "snapshots.json")
        self.startup_backup_file = self.data_dir / "startup_disabled.json"
        self.disabled_startup_dir = self.data_dir / "disabled_startup_files"
        self.closed_apps_file = self.data_dir / "closed_work_apps.json"

    # ------------------------------------------------------------------
    # Utilitários de Registro
    # ------------------------------------------------------------------
    @staticmethod
    def read_reg_value(hive: str, path: str, name: str) -> Tuple[bool, object, int]:
        try:
            with winreg.OpenKey(HIVE_MAP[hive], path, 0, winreg.KEY_READ) as key:
                val, reg_type = winreg.QueryValueEx(key, name)
                return True, val, reg_type
        except OSError:
            return False, None, 0

    def write_reg_value(
        self, hive: str, path: str, name: str, value: object, reg_type: int
    ) -> None:
        existed, old_val, old_type = self.read_reg_value(hive, path, name)
        self.backup.record_registry_once(hive, path, name, existed, old_val, old_type or reg_type)
        with winreg.CreateKeyEx(HIVE_MAP[hive], path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, reg_type, value)

    @staticmethod
    def delete_reg_value(hive: str, path: str, name: str) -> None:
        try:
            with winreg.OpenKey(HIVE_MAP[hive], path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass

    def get_tweak_state(self, spec: TweakSpec) -> bool:
        for t in spec.targets:
            existed, val, _ = self.read_reg_value(t.hive, t.path, t.name)
            if not existed or str(val) != str(t.optimized_value):
                return False
        return True

    def set_tweak(self, spec: TweakSpec, enable: bool, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        if spec.requires_admin and not is_admin():
            msg = f"'{spec.title}' requer execução como Administrador."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg

        try:
            for t in spec.targets:
                target_val = t.optimized_value if enable else t.default_value
                self.write_reg_value(t.hive, t.path, t.name, target_val, t.reg_type)

            if spec.key == "disable_mouse_accel":
                self._apply_mouse_accel_live(disable=enable)
            elif spec.key == "reduce_animations":
                self._apply_min_animate_live(disable=enable)
            elif spec.key == "disable_transparency":
                self._broadcast_settings_change()

            estado = "ativada" if enable else "revertida para o padrão"
            extra = " (reinicie o PC para concluir)" if spec.requires_reboot else ""
            msg = f"Otimização '{spec.title}' {estado}{extra}."
            if log:
                log(f"[OK] {msg}")
            return True, msg
        except PermissionError:
            msg = f"Sem permissão para alterar '{spec.title}'. Execute como Administrador."
            if log:
                log(f"[ERRO] {msg}")
            return False, msg
        except Exception as exc:
            msg = f"Erro ao aplicar '{spec.title}': {exc}"
            if log:
                log(f"[ERRO] {msg}")
            return False, msg

    @staticmethod
    def _apply_mouse_accel_live(disable: bool) -> None:
        params = (ctypes.c_int * 3)(0, 0, 0) if disable else (ctypes.c_int * 3)(6, 10, 1)
        try:
            ctypes.windll.user32.SystemParametersInfoW(0x0004, 0, params, 0x03)
        except Exception:
            pass

    @staticmethod
    def _apply_min_animate_live(disable: bool) -> None:
        class ANIMATIONINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("iMinAnimate", ctypes.c_int)]

        info = ANIMATIONINFO()
        info.cbSize = ctypes.sizeof(ANIMATIONINFO)
        info.iMinAnimate = 0 if disable else 1
        try:
            ctypes.windll.user32.SystemParametersInfoW(0x0049, info.cbSize, ctypes.byref(info), 0x03)
        except Exception:
            pass

    @staticmethod
    def _broadcast_settings_change() -> None:
        try:
            ctypes.windll.user32.SendMessageTimeoutW(
                0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, None
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Snapshots Versionados, Dry-Run (Diff) e Export/Import JSON
    # ------------------------------------------------------------------
    def create_snapshot(self, label: str, log: Optional[LogFn] = None) -> SnapshotRecord:
        guid, plan_name = SystemMonitor.get_active_power_plan()
        states = {spec.key: self.get_tweak_state(spec) for spec in TWEAK_SPECS}
        now = datetime.now()
        rec = SnapshotRecord(
            id=now.strftime("%Y%m%d_%H%M%S_%f")[:18],
            created_at=now.strftime("%d/%m/%Y %H:%M:%S"),
            label=label,
            power_plan_guid=guid,
            power_plan_name=plan_name,
            tweak_states=states,
        )
        self.snapshots.add_snapshot(rec)
        if log:
            log(f"[OK] Snapshot salvo: '{label}' ({rec.created_at}).")
        return rec

    def diff_against_snapshot(self, snap: SnapshotRecord) -> List[DiffItem]:
        diffs: List[DiffItem] = []
        _, cur_plan = SystemMonitor.get_active_power_plan()
        if snap.power_plan_name:
            diffs.append(
                DiffItem(
                    category="Energia",
                    title="Plano de Energia",
                    current_state=cur_plan,
                    new_state=snap.power_plan_name,
                    will_change=(cur_plan != snap.power_plan_name),
                )
            )
        for spec in TWEAK_SPECS:
            if spec.key not in snap.tweak_states:
                continue
            cur = self.get_tweak_state(spec)
            target = bool(snap.tweak_states[spec.key])
            diffs.append(
                DiffItem(
                    category="Otimização",
                    title=spec.title,
                    current_state="Ativado" if cur else "Padrão",
                    new_state="Ativado" if target else "Padrão",
                    will_change=(cur != target),
                )
            )
        return diffs

    def restore_snapshot(self, snap: SnapshotRecord, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        applied = 0
        skipped = 0
        for key, desired in snap.tweak_states.items():
            spec = TWEAKS_BY_KEY.get(key)
            if not spec:
                continue
            if self.get_tweak_state(spec) == bool(desired):
                continue
            ok, _ = self.set_tweak(spec, bool(desired), log=log)
            if ok:
                applied += 1
            else:
                skipped += 1

        if snap.power_plan_guid:
            cur_guid, _ = SystemMonitor.get_active_power_plan()
            if cur_guid != snap.power_plan_guid:
                self.set_power_plan(snap.power_plan_guid, record_backup=False)

        msg = f"Snapshot '{snap.label}' restaurado ({applied} ajustes aplicados, {skipped} ignorados)."
        if log:
            log(f"[OK] {msg}")
        return skipped == 0, msg

    def preview_profile_diff(self, profile_key: str) -> List[DiffItem]:
        """Modo Simulação (Dry-Run): calcula exatamente o que o perfil vai alterar sem tocar no sistema."""
        prof = PROFILE_DEFINITIONS.get(profile_key)
        if not prof:
            return []
        diffs: List[DiffItem] = []

        tweak_keys = prof["tweaks"]
        assert isinstance(tweak_keys, list)
        for key in tweak_keys:
            spec = TWEAKS_BY_KEY.get(key)
            if not spec:
                continue
            cur = self.get_tweak_state(spec)
            diffs.append(
                DiffItem(
                    category="Registro",
                    title=spec.title,
                    current_state="Ativado" if cur else "Padrão",
                    new_state="Ativado",
                    will_change=(not cur),
                )
            )

        if prof.get("high_perf"):
            _, cur_plan = SystemMonitor.get_active_power_plan()
            already_hp = any(w in cur_plan.lower() for w in ("alto", "high", "máximo", "ultimate"))
            diffs.append(
                DiffItem(
                    category="Energia",
                    title="Plano de Energia",
                    current_state=cur_plan,
                    new_state="Alto Desempenho / Máximo",
                    will_change=(not already_hp),
                )
            )

        cleanup_keys = prof["cleanup"]
        assert isinstance(cleanup_keys, list)
        cleanup_map = {c.key: c.title for c in CLEANUP_ITEMS}
        for ck in cleanup_keys:
            diffs.append(
                DiffItem(
                    category="Limpeza",
                    title=cleanup_map.get(ck, ck),
                    current_state="Pendente",
                    new_state="Limpar agora",
                    will_change=True,
                )
            )

        return diffs

    def export_profile_json(self, target_path: Path, watched_games: List[str]) -> Tuple[bool, str]:
        try:
            guid, plan_name = SystemMonitor.get_active_power_plan()
            payload = {
                "schema": "pc_boost_profile_v3",
                "exported_at": datetime.now().isoformat(timespec="seconds"),
                "power_plan_guid": guid,
                "power_plan_name": plan_name,
                "tweaks": {s.key: self.get_tweak_state(s) for s in TWEAK_SPECS},
                "watched_games": watched_games,
            }
            target_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            return True, f"Perfil exportado para {target_path.name}."
        except Exception as exc:
            return False, f"Erro ao exportar perfil: {exc}"

    def import_profile_json(
        self, source_path: Path, log: Optional[LogFn] = None
    ) -> Tuple[bool, str, Optional[List[str]]]:
        try:
            data = json.loads(source_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "tweaks" not in data:
                return False, "Arquivo JSON inválido (não é um perfil do PC Boost).", None

            self.create_snapshot(f"Antes de importar {source_path.name}", log=log)
            tweaks = data.get("tweaks", {})
            applied = 0
            if isinstance(tweaks, dict):
                for key, val in tweaks.items():
                    spec = TWEAKS_BY_KEY.get(key)
                    if spec and self.get_tweak_state(spec) != bool(val):
                        ok, _ = self.set_tweak(spec, bool(val), log=log)
                        if ok:
                            applied += 1

            p_guid = data.get("power_plan_guid")
            if isinstance(p_guid, str) and p_guid:
                self.set_power_plan(p_guid)

            games = data.get("watched_games")
            games_out = [str(g) for g in games] if isinstance(games, list) else None
            msg = f"Perfil importado com sucesso ({applied} ajustes aplicados)."
            if log:
                log(f"[OK] {msg}")
            return True, msg, games_out
        except Exception as exc:
            return False, f"Erro ao importar perfil: {exc}", None

    def restore_all_defaults(self, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        reg_backup = self.backup.data.get("registry", {})
        restored = 0
        errors = 0

        if isinstance(reg_backup, dict):
            for entry in reg_backup.values():
                hive = entry["hive"]
                path = entry["path"]
                name = entry["name"]
                if hive == "HKLM" and not is_admin():
                    if log:
                        log(f"[AVISO] Pulando {hive}\\{path}\\{name} (requer Admin).")
                    continue
                try:
                    if entry.get("existed"):
                        with winreg.CreateKeyEx(HIVE_MAP[hive], path, 0, winreg.KEY_SET_VALUE) as key:
                            winreg.SetValueEx(key, name, 0, entry["reg_type"], entry["value"])
                    else:
                        self.delete_reg_value(hive, path, name)
                    restored += 1
                except Exception as exc:
                    errors += 1
                    if log:
                        log(f"[ERRO] Falha ao restaurar {name}: {exc}")

        saved_plan = self.backup.data.get("power_plan")
        if isinstance(saved_plan, str) and saved_plan:
            ok, msg = self.set_power_plan(saved_plan, record_backup=False)
            if log:
                log(f"[{'OK' if ok else 'AVISO'}] Plano de energia: {msg}")

        self._apply_mouse_accel_live(disable=False)
        self._apply_min_animate_live(disable=False)
        self._broadcast_settings_change()

        msg = f"Restauração concluída ({restored} ajustes revertidos, {errors} erros)."
        if log:
            log(f"[OK] {msg}")
        return errors == 0, msg

    # ------------------------------------------------------------------
    # Planos de Energia & Hibernação
    # ------------------------------------------------------------------
    @staticmethod
    def list_power_plans() -> List[PowerPlan]:
        plans: List[PowerPlan] = []
        try:
            res = subprocess.run(
                ["powercfg", "/list"],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=6,
            )
            for line in res.stdout.splitlines():
                if "(" not in line or ")" not in line:
                    continue
                guid = ""
                for token in line.split():
                    if len(token) == 36 and token.count("-") == 4:
                        guid = token.lower()
                        break
                if not guid:
                    continue
                name = line[line.find("(") + 1 : line.rfind(")")].strip()
                active = line.strip().endswith("*")
                plans.append(PowerPlan(guid=guid, name=name, active=active))
        except Exception:
            pass
        return plans

    def set_power_plan(self, guid: str, record_backup: bool = True) -> Tuple[bool, str]:
        if record_backup:
            current_guid, _ = SystemMonitor.get_active_power_plan()
            self.backup.record_power_plan_once(current_guid)
        try:
            res = subprocess.run(
                ["powercfg", "/setactive", guid],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=6,
            )
            if res.returncode == 0:
                _, active_name = SystemMonitor.get_active_power_plan()
                return True, f"Plano ativo: {active_name}"
            return False, res.stderr.strip() or res.stdout.strip() or "Falha ao alterar plano."
        except Exception as exc:
            return False, str(exc)

    def activate_high_performance_plan(self, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        plans = self.list_power_plans()
        by_guid = {p.guid: p for p in plans}

        for p in plans:
            if "máximo" in p.name.lower() or "ultimate" in p.name.lower():
                ok, msg = self.set_power_plan(p.guid)
                if log:
                    log(f"[{'OK' if ok else 'AVISO'}] {msg}")
                return ok, msg

        if POWER_HIGH_PERF in by_guid:
            ok, msg = self.set_power_plan(POWER_HIGH_PERF)
            if log:
                log(f"[{'OK' if ok else 'AVISO'}] {msg}")
            return ok, msg

        for template in (POWER_HIGH_PERF, POWER_ULTIMATE_TEMPLATE):
            res = subprocess.run(
                ["powercfg", "-duplicatescheme", template],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=6,
            )
            if res.returncode == 0:
                for token in res.stdout.split():
                    if len(token) == 36 and token.count("-") == 4:
                        ok, msg = self.set_power_plan(token.lower())
                        if log:
                            log(f"[{'OK' if ok else 'AVISO'}] {msg}")
                        return ok, msg

        msg = "Este PC só expõe o plano Equilibrado padrão."
        if log:
            log(f"[INFO] {msg}")
        return False, msg

    @staticmethod
    def set_hibernation(enable: bool, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        if not is_admin():
            msg = "Alterar a Hibernação requer executar o programa como Administrador."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg

        before_on, before_bytes = get_hibernation_status()
        arg = "on" if enable else "off"
        try:
            res = subprocess.run(
                ["powercfg", "/h", arg],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=15,
            )
            if res.returncode == 0:
                if not enable:
                    freed = format_bytes(before_bytes) if before_on else "0 B"
                    msg = f"Hibernação desativada! Espaço liberado em C:: ~{freed}."
                else:
                    msg = "Hibernação reativada com sucesso."
                if log:
                    log(f"[OK] {msg}")
                return True, msg
            err = (res.stderr or res.stdout).strip() or "Falha ao alterar hibernação."
            if log:
                log(f"[ERRO] {err}")
            return False, err
        except Exception as exc:
            msg = str(exc)
            if log:
                log(f"[ERRO] {msg}")
            return False, msg

    # ------------------------------------------------------------------
    # Memória RAM: Limpeza Ociosa (EmptyWorkingSet) + Fechar/Reabrir Apps
    # ------------------------------------------------------------------
    def trim_idle_ram(self, log: Optional[LogFn] = None) -> RamImpactReport:
        """Enxuga memória ociosa de processos em segundo plano sem fechar nenhum programa."""
        trimmed, pct_before, pct_after, freed_mb = trim_idle_working_sets(PROTECTED_PROCESSES)
        report = RamImpactReport(
            action_label="Limpeza de RAM Ociosa",
            before_pct=pct_before,
            after_pct=pct_after,
            freed_mb=freed_mb,
            affected_count=trimmed,
        )
        if log:
            log(
                f"[OK] RAM Ociosa otimizada em {trimmed} processos: "
                f"{pct_before:.0f}% → {pct_after:.0f}% (~{freed_mb:.0f} MB recuperados)."
            )
        return report

    def _load_closed_work_apps(self) -> List[Dict[str, str]]:
        if self.closed_apps_file.exists():
            try:
                data = json.loads(self.closed_apps_file.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except Exception:
                return []
        return []

    def _save_closed_work_apps(self, items: List[Dict[str, str]]) -> None:
        try:
            self.closed_apps_file.write_text(
                json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    def get_saved_work_apps_count(self) -> int:
        return len(self._load_closed_work_apps())

    def get_running_ram_apps(self) -> List[RamAppEntry]:
        grouped = SystemMonitor.get_grouped_processes()
        entries: List[RamAppEntry] = []

        for exe_lower, g in grouped.items():
            if exe_lower in PROTECTED_PROCESSES:
                continue
            is_known = exe_lower in GAME_RAM_CANDIDATES
            if not is_known and g.memory_mb < 120.0:
                continue

            exe_path = ""
            for pid in g.pids[:3]:
                exe_path = get_process_exe_path(pid)
                if exe_path:
                    break

            if not is_known and exe_path and "\\windows\\system32\\" in exe_path.lower():
                continue

            label = GAME_RAM_CANDIDATES.get(exe_lower, g.name)
            entries.append(
                RamAppEntry(
                    exe=g.name,
                    label=label,
                    memory_mb=g.memory_mb,
                    process_count=g.count,
                    exe_path=exe_path,
                    recommended=is_known and g.memory_mb >= 40.0,
                )
            )

        entries.sort(key=lambda e: e.memory_mb, reverse=True)
        return entries

    def close_apps_for_gaming(
        self, apps: List[RamAppEntry], log: Optional[LogFn] = None
    ) -> RamImpactReport:
        _, used_before, pct_before = get_ram_bytes()
        saved = self._load_closed_work_apps()
        existing_exes = {item.get("exe", "").lower() for item in saved}

        closed_count = 0
        for app in apps:
            exe_lower = app.exe.lower()
            if exe_lower in PROTECTED_PROCESSES:
                continue

            if app.exe_path and exe_lower not in existing_exes:
                saved.append({"exe": app.exe, "label": app.label, "path": app.exe_path})
                existing_exes.add(exe_lower)

            res = subprocess.run(
                ["taskkill", "/IM", app.exe, "/F", "/T"],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=10,
            )
            if res.returncode == 0:
                closed_count += 1
                if log:
                    log(f"[OK] Fechado para jogo: {app.label} (~{app.memory_mb:.0f} MB).")
            else:
                if log:
                    log(f"[AVISO] Não foi possível fechar {app.label}.")

        self._save_closed_work_apps(saved)
        time.sleep(0.35)
        _, used_after, pct_after = get_ram_bytes()
        freed_mb = max(0.0, (used_before - used_after) / (1024.0 * 1024.0))

        report = RamImpactReport(
            action_label="Apps Fechados para Jogo",
            before_pct=pct_before,
            after_pct=pct_after,
            freed_mb=round(freed_mb, 1),
            affected_count=closed_count,
        )
        if log:
            log(
                f"[CONCLUÍDO] {closed_count} app(s) fechado(s): RAM {pct_before:.0f}% → {pct_after:.0f}% "
                f"(+{freed_mb:.0f} MB livres)."
            )
        return report

    def reopen_closed_work_apps(self, log: Optional[LogFn] = None) -> Tuple[int, str]:
        saved = self._load_closed_work_apps()
        if not saved:
            msg = "Nenhum aplicativo de trabalho salvo para reabrir."
            if log:
                log(f"[INFO] {msg}")
            return 0, msg

        reopened = 0
        DETACHED_PROCESS = 0x00000008
        for item in saved:
            path = item.get("path", "")
            label = item.get("label", item.get("exe", "App"))
            if path and os.path.exists(path):
                try:
                    subprocess.Popen([path], creationflags=DETACHED_PROCESS, close_fds=True)
                    reopened += 1
                    if log:
                        log(f"[OK] Reaberto: {label}")
                except Exception as exc:
                    if log:
                        log(f"[AVISO] Falha ao reabrir {label}: {exc}")

        self._save_closed_work_apps([])
        msg = f"{reopened} aplicativo(s) de trabalho reaberto(s)."
        if log:
            log(f"[CONCLUÍDO] {msg}")
        return reopened, msg

    # ------------------------------------------------------------------
    # Caçador de Arquivos Grandes & Instaladores
    # ------------------------------------------------------------------
    @staticmethod
    def scan_large_files(min_size_mb: int = 50, limit: int = 60) -> List[LargeFileEntry]:
        home = Path.home()
        scan_roots = [
            ("Downloads", home / "Downloads"),
            ("Área de Trabalho", home / "Desktop"),
            ("Documentos", home / "Documents"),
            ("Vídeos", home / "Videos"),
            ("Músicas", home / "Music"),
        ]
        installer_exts = {".exe", ".msi", ".iso", ".msix", ".cab"}
        min_bytes = min_size_mb * 1024 * 1024
        min_installer_bytes = 10 * 1024 * 1024

        found: List[LargeFileEntry] = []
        seen: set[str] = set()

        for label, root in scan_roots:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [
                    d
                    for d in dirnames
                    if not d.startswith(".") and d.lower() not in ("node_modules", ".git", "__pycache__")
                ]
                for fname in filenames:
                    fpath = os.path.join(dirpath, fname)
                    if fpath in seen:
                        continue
                    try:
                        size = os.path.getsize(fpath)
                    except OSError:
                        continue

                    ext = os.path.splitext(fname)[1].lower()
                    is_installer = label == "Downloads" and ext in installer_exts and size >= min_installer_bytes
                    if size >= min_bytes or is_installer:
                        seen.add(fpath)
                        found.append(
                            LargeFileEntry(
                                path=fpath,
                                name=fname,
                                folder=label,
                                size_bytes=size,
                                category="Instalador" if is_installer else "Arquivo Grande",
                            )
                        )

        found.sort(key=lambda x: x.size_bytes, reverse=True)
        return found[:limit]

    # ------------------------------------------------------------------
    # Limpeza Segura
    # ------------------------------------------------------------------
    @staticmethod
    def _get_browser_cache_dirs() -> List[Path]:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = [
            local / "Google" / "Chrome" / "User Data",
            local / "Microsoft" / "Edge" / "User Data",
            local / "BraveSoftware" / "Brave-Browser" / "User Data",
        ]
        dirs: List[Path] = []
        for base in candidates:
            if not base.exists():
                continue
            for profile in base.iterdir():
                if not profile.is_dir():
                    continue
                if profile.name == "Default" or profile.name.startswith("Profile "):
                    for sub in ("Cache", "Code Cache", "GPUCache"):
                        p = profile / sub
                        if p.exists() and p.is_dir():
                            dirs.append(p)
        return dirs

    @staticmethod
    def _get_cleanup_dirs(key: str) -> List[Path]:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        win = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        if key == "user_temp":
            return [Path(os.environ.get("TEMP") or str(local / "Temp"))]
        if key == "win_temp":
            return [win / "Temp"]
        if key == "browser_cache":
            return OptimizerEngine._get_browser_cache_dirs()
        if key == "thumb_cache":
            dirs = [
                local / "Microsoft" / "Windows" / "Explorer",
                local / "CrashDumps",
                Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "WER" / "ReportArchive",
                Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "WER" / "ReportQueue",
            ]
            return [d for d in dirs if d.exists()]
        if key == "win_update_cache":
            return [win / "SoftwareDistribution" / "Download"]
        return []

    @staticmethod
    def _dir_size(path: Path, thumb_only: bool = False) -> Tuple[int, int]:
        total_bytes = 0
        count = 0
        if not path.exists():
            return 0, 0
        try:
            for root, _, files in os.walk(path, topdown=True):
                for fname in files:
                    if thumb_only and path.name.lower() == "explorer":
                        if not fname.lower().startswith(("thumbcache_", "iconcache_")):
                            continue
                    fp = os.path.join(root, fname)
                    try:
                        total_bytes += os.path.getsize(fp)
                        count += 1
                    except OSError:
                        pass
        except OSError:
            pass
        return total_bytes, count

    def analyze_cleanup(self, keys: List[str]) -> Dict[str, Tuple[int, int]]:
        report: Dict[str, Tuple[int, int]] = {}
        for key in keys:
            if key in ("dns_cache", "recycle_bin"):
                report[key] = (0, 0)
                continue
            total_b = 0
            total_c = 0
            for d in self._get_cleanup_dirs(key):
                b, c = self._dir_size(d, thumb_only=(key == "thumb_cache"))
                total_b += b
                total_c += c
            report[key] = (total_b, total_c)
        return report

    @staticmethod
    def _clean_directory(path: Path, thumb_only: bool = False) -> Tuple[int, int]:
        freed = 0
        removed = 0
        if not path.exists():
            return 0, 0
        try:
            entries = list(path.iterdir())
        except OSError:
            return 0, 0

        for item in entries:
            if thumb_only and path.name.lower() == "explorer":
                if not item.name.lower().startswith(("thumbcache_", "iconcache_")):
                    continue
            try:
                if item.is_file() or item.is_symlink():
                    size = item.stat().st_size
                    item.unlink()
                    freed += size
                    removed += 1
                elif item.is_dir():
                    size, cnt = OptimizerEngine._dir_size(item)
                    shutil.rmtree(item, ignore_errors=True)
                    rem_size, rem_cnt = OptimizerEngine._dir_size(item)
                    freed += max(0, size - rem_size)
                    removed += max(0, cnt - rem_cnt)
            except OSError:
                pass
        return freed, removed

    def run_cleanup(
        self, selected_keys: List[str], log: Optional[LogFn] = None
    ) -> Tuple[int, int]:
        total_freed = 0
        total_files = 0

        for key in selected_keys:
            if key == "dns_cache":
                ok, msg = self.flush_dns()
                if log:
                    log(f"[{'OK' if ok else 'ERRO'}] Cache DNS: {msg}")
                continue

            if key == "recycle_bin":
                ok, msg = self.empty_recycle_bin()
                if log:
                    log(f"[{'OK' if ok else 'INFO'}] Lixeira: {msg}")
                continue

            if key == "win_update_cache":
                if not is_admin():
                    if log:
                        log("[AVISO] Cache do Windows Update ignorado (requer Administrador).")
                    continue
                if log:
                    log("[INFO] Pausando serviço Windows Update temporariamente...")
                subprocess.run(["net", "stop", "wuauserv"], capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=20)
                try:
                    for d in self._get_cleanup_dirs(key):
                        f, c = self._clean_directory(d)
                        total_freed += f
                        total_files += c
                        if log:
                            log(f"[OK] Windows Update cache: {_format_size(f)} liberados ({c} arquivos).")
                finally:
                    subprocess.run(["net", "start", "wuauserv"], capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=20)
                continue

            item_freed = 0
            item_files = 0
            for d in self._get_cleanup_dirs(key):
                f, c = self._clean_directory(d, thumb_only=(key == "thumb_cache"))
                item_freed += f
                item_files += c
            total_freed += item_freed
            total_files += item_files
            if log:
                log(f"[OK] {key}: {_format_size(item_freed)} liberados ({item_files} itens removidos).")

        if log:
            log(f"[CONCLUÍDO] Limpeza finalizada: {_format_size(total_freed)} liberados ({total_files} arquivos).")
        return total_freed, total_files

    @staticmethod
    def empty_recycle_bin() -> Tuple[bool, str]:
        try:
            hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x00000007)
            if hr == 0:
                return True, "Lixeira esvaziada com sucesso."
            return True, "Lixeira já estava vazia."
        except Exception as exc:
            return False, str(exc)

    @staticmethod
    def flush_dns() -> Tuple[bool, str]:
        try:
            res = subprocess.run(
                ["ipconfig", "/flushdns"],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=10,
            )
            if res.returncode == 0:
                return True, "Cache de resolução DNS limpo com sucesso."
            return False, res.stderr.strip() or res.stdout.strip()
        except Exception as exc:
            return False, str(exc)

    # ------------------------------------------------------------------
    # Perfis Rápidos (com Snapshot automático antes de aplicar!)
    # ------------------------------------------------------------------
    def apply_profile(self, profile_key: str, log: Optional[LogFn] = None) -> None:
        prof = PROFILE_DEFINITIONS.get(profile_key)
        if not prof:
            return
        label = str(prof["label"])
        self.create_snapshot(f"Antes de {label}", log=log)
        if log:
            log(f"=== Aplicando {label} ===")

        tweak_keys = prof["tweaks"]
        assert isinstance(tweak_keys, list)
        for key in tweak_keys:
            spec = TWEAKS_BY_KEY.get(key)
            if spec:
                self.set_tweak(spec, True, log=log)

        if prof.get("high_perf"):
            self.activate_high_performance_plan(log=log)

        cleanup_keys = prof["cleanup"]
        assert isinstance(cleanup_keys, list)
        self.run_cleanup(cleanup_keys, log=log)
        if log:
            log(f"=== {label} concluído ===")

    def apply_profile_work(self, log: Optional[LogFn] = None) -> None:
        self.apply_profile("work", log=log)

    def apply_profile_gaming(self, log: Optional[LogFn] = None) -> None:
        self.apply_profile("gaming", log=log)

    # ------------------------------------------------------------------
    # Inicialização Completa (HKCU + HKLM + Pasta + Tarefas de Terceiros)
    # ------------------------------------------------------------------
    def _load_disabled_startup(self) -> Dict[str, object]:
        if self.startup_backup_file.exists():
            try:
                raw = json.loads(self.startup_backup_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and not any(k in raw for k in ("HKCU", "HKLM")):
                    return {"HKCU": raw, "HKLM": {}}
                return raw
            except Exception:
                return {"HKCU": {}, "HKLM": {}}
        return {"HKCU": {}, "HKLM": {}}

    def _save_disabled_startup(self, data: Dict[str, object]) -> None:
        try:
            self.startup_backup_file.write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    @staticmethod
    def _startup_folder() -> Path:
        return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

    def list_startup_items(self, include_tasks: bool = True) -> List[StartupEntry]:
        items: List[StartupEntry] = []
        run_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        disabled_store = self._load_disabled_startup()

        for hive_name, req_admin in (("HKCU", False), ("HKLM", True)):
            active_names: set[str] = set()
            try:
                with winreg.OpenKey(HIVE_MAP[hive_name], run_path, 0, winreg.KEY_READ) as key:
                    idx = 0
                    while True:
                        try:
                            name, value, _ = winreg.EnumValue(key, idx)
                            active_names.add(name)
                            items.append(
                                StartupEntry(
                                    id=f"{hive_name}::{name}",
                                    source=hive_name,
                                    name=name,
                                    command=str(value),
                                    enabled=True,
                                    requires_admin=req_admin,
                                )
                            )
                            idx += 1
                        except OSError:
                            break
            except OSError:
                pass

            disabled_map = disabled_store.get(hive_name, {})
            if isinstance(disabled_map, dict):
                for name, cmd in disabled_map.items():
                    if name not in active_names:
                        items.append(
                            StartupEntry(
                                id=f"{hive_name}::{name}",
                                source=hive_name,
                                name=name,
                                command=str(cmd),
                                enabled=False,
                                requires_admin=req_admin,
                            )
                        )

        folder = self._startup_folder()
        if folder.exists():
            for f in folder.iterdir():
                if f.is_file() and f.name.lower() != "desktop.ini":
                    items.append(StartupEntry(f"Pasta::{f.name}", "Pasta", f.stem, str(f), True, False))
        if self.disabled_startup_dir.exists():
            for f in self.disabled_startup_dir.iterdir():
                if f.is_file():
                    items.append(
                        StartupEntry(f"Pasta::{f.name}", "Pasta", f.stem, f"(Desativado) {f.name}", False, False)
                    )

        if include_tasks:
            items.extend(self._list_third_party_tasks())

        items.sort(key=lambda x: (not x.enabled, x.source, x.name.lower()))
        return items

    @staticmethod
    def _list_third_party_tasks() -> List[StartupEntry]:
        ps = r"""
Get-ScheduledTask -ErrorAction SilentlyContinue |
  Where-Object {
    $_.TaskPath -notlike '\Microsoft\Windows\*' -and
    $_.TaskPath -notlike '\Microsoft\Office\*' -and
    $_.State -ne 'Unknown'
  } |
  Select-Object -First 40 TaskName, TaskPath, @{N='State';E={[string]$_.State}}, @{N='Cmd';E={($_.Actions | Select-Object -First 1).Execute}} |
  ConvertTo-Json -Compress
"""
        tasks: List[StartupEntry] = []
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=10,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return []
            raw = json.loads(res.stdout.strip())
            if isinstance(raw, dict):
                raw = [raw]
            for t in raw:
                tname = str(t.get("TaskName", "")).strip()
                tpath = str(t.get("TaskPath", "\\"))
                state = str(t.get("State", ""))
                cmd = str(t.get("Cmd") or f"{tpath}{tname}")
                if not tname:
                    continue
                full_task = f"{tpath}{tname}"
                tasks.append(
                    StartupEntry(
                        id=f"Tarefa::{full_task}",
                        source="Tarefa",
                        name=tname,
                        command=cmd,
                        enabled=(state.lower() != "disabled"),
                        requires_admin=True,
                    )
                )
        except Exception:
            pass
        return tasks

    def toggle_startup_entry(
        self, entry: StartupEntry, enable: bool, log: Optional[LogFn] = None
    ) -> Tuple[bool, str]:
        if entry.requires_admin and not is_admin():
            msg = f"Alterar '{entry.name}' ({entry.source}) requer executar como Administrador."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg

        run_path = r"Software\Microsoft\Windows\CurrentVersion\Run"

        if entry.source in ("HKCU", "HKLM"):
            store = self._load_disabled_startup()
            bucket = store.setdefault(entry.source, {})
            assert isinstance(bucket, dict)
            hive = HIVE_MAP[entry.source]
            try:
                if not enable:
                    with winreg.OpenKey(hive, run_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                        cmd, _ = winreg.QueryValueEx(key, entry.name)
                        bucket[entry.name] = str(cmd)
                        self._save_disabled_startup(store)
                        winreg.DeleteValue(key, entry.name)
                    msg = f"'{entry.name}' ({entry.source}) desativado da inicialização."
                else:
                    if entry.name not in bucket:
                        return False, f"Backup de '{entry.name}' não encontrado."
                    with winreg.OpenKey(hive, run_path, 0, winreg.KEY_SET_VALUE) as key:
                        winreg.SetValueEx(key, entry.name, 0, winreg.REG_SZ, bucket[entry.name])
                    del bucket[entry.name]
                    self._save_disabled_startup(store)
                    msg = f"'{entry.name}' ({entry.source}) reativado na inicialização."
                if log:
                    log(f"[OK] {msg}")
                return True, msg
            except Exception as exc:
                msg = f"Erro ao alterar '{entry.name}': {exc}"
                if log:
                    log(f"[ERRO] {msg}")
                return False, msg

        if entry.source == "Pasta":
            fname = entry.id.split("::", 1)[1]
            src_active = self._startup_folder() / fname
            self.disabled_startup_dir.mkdir(parents=True, exist_ok=True)
            src_disabled = self.disabled_startup_dir / fname
            try:
                if not enable:
                    shutil.move(str(src_active), str(src_disabled))
                    msg = f"Atalho '{entry.name}' movido da pasta Inicializar (reversível)."
                else:
                    shutil.move(str(src_disabled), str(src_active))
                    msg = f"Atalho '{entry.name}' restaurado para a pasta Inicializar."
                if log:
                    log(f"[OK] {msg}")
                return True, msg
            except Exception as exc:
                msg = f"Erro ao mover atalho '{entry.name}': {exc}"
                if log:
                    log(f"[ERRO] {msg}")
                return False, msg

        if entry.source == "Tarefa":
            full_task = entry.id.split("::", 1)[1]
            flag = "/ENABLE" if enable else "/DISABLE"
            try:
                res = subprocess.run(
                    ["schtasks", "/Change", "/TN", full_task, flag],
                    capture_output=True,
                    text=True,
                    encoding="cp850",
                    errors="replace",
                    creationflags=CREATE_NO_WINDOW,
                    timeout=10,
                )
                if res.returncode == 0:
                    estado = "reativada" if enable else "desativada"
                    msg = f"Tarefa agendada '{entry.name}' {estado}."
                    if log:
                        log(f"[OK] {msg}")
                    return True, msg
                err = (res.stderr or res.stdout).strip() or "Sem permissão para alterar tarefa."
                if log:
                    log(f"[ERRO] {err}")
                return False, err
            except Exception as exc:
                return False, str(exc)

        return False, "Origem desconhecida."

    # ------------------------------------------------------------------
    # Atualizador de Programas (winget)
    # ------------------------------------------------------------------
    @staticmethod
    def list_winget_upgrades() -> Tuple[bool, List[WingetUpgradeItem], str]:
        if not shutil.which("winget"):
            return False, [], "winget não encontrado neste Windows."
        try:
            res = subprocess.run(
                ["winget", "upgrade", "--accept-source-agreements", "--disable-interactivity"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=60,
            )
            items = parse_winget_upgrade_output(res.stdout)
            msg = f"{len(items)} atualização(ões) encontrada(s)." if items else "Todos os programas estão atualizados!"
            return True, items, msg
        except subprocess.TimeoutExpired:
            return False, [], "Tempo esgotado ao consultar winget."
        except Exception as exc:
            return False, [], str(exc)

    @staticmethod
    def run_winget_upgrade(
        pkg_id: Optional[str] = None, log: Optional[LogFn] = None
    ) -> Tuple[bool, str]:
        if not shutil.which("winget"):
            return False, "winget não está disponível neste PC."

        if pkg_id:
            args = [
                "winget", "upgrade", "--id", pkg_id, "-e",
                "--silent", "--accept-package-agreements", "--accept-source-agreements",
            ]
            label = f"programa '{pkg_id}'"
        else:
            args = [
                "winget", "upgrade", "--all",
                "--silent", "--accept-package-agreements", "--accept-source-agreements",
            ]
            label = "todos os programas"

        if log:
            log(f"[INFO] Atualizando {label} via winget (aguarde)...")
        try:
            res = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=300,
            )
            ok = res.returncode == 0
            tail = [ln.strip() for ln in (res.stdout or res.stderr).splitlines() if ln.strip()][-2:]
            summary = " | ".join(tail) if tail else ("Atualização concluída!" if ok else f"Código {res.returncode}")
            if log:
                log(f"[{'OK' if ok else 'AVISO'}] winget ({label}): {summary}")
            return ok, summary
        except subprocess.TimeoutExpired:
            msg = f"Tempo esgotado ao atualizar {label}."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg
        except Exception as exc:
            return False, str(exc)

    # ------------------------------------------------------------------
    # Encerrar processo (com proteção rígida)
    # ------------------------------------------------------------------
    @staticmethod
    def terminate_process(pid: int, name: str, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        if name.lower() in PROTECTED_PROCESSES:
            msg = f"Bloqueado por segurança: '{name}' é um processo essencial do Windows."
            if log:
                log(f"[BLOQUEADO] {msg}")
            return False, msg
        try:
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=8,
            )
            if res.returncode == 0:
                msg = f"Processo '{name}' (PID {pid}) encerrado."
                if log:
                    log(f"[OK] {msg}")
                return True, msg
            msg = res.stderr.strip() or res.stdout.strip() or "Falha ao encerrar processo."
            if log:
                log(f"[ERRO] {msg}")
            return False, msg
        except Exception as exc:
            msg = str(exc)
            if log:
                log(f"[ERRO] {msg}")
            return False, msg

    # ------------------------------------------------------------------
    # Manutenção Avançada (Requer Admin)
    # ------------------------------------------------------------------
    @staticmethod
    def create_restore_point(log: Optional[LogFn] = None) -> Tuple[bool, str]:
        if not is_admin():
            msg = "Criar Ponto de Restauração requer executar o programa como Administrador."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg
        if log:
            log("[INFO] Criando Ponto de Restauração do Windows...")
        cmd = (
            "Enable-ComputerRestore -Drive $env:SystemDrive -ErrorAction SilentlyContinue; "
            "Checkpoint-Computer -Description 'PC Boost - Ponto Seguro' "
            "-RestorePointType 'MODIFY_SETTINGS'"
        )
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=120,
            )
            if res.returncode == 0:
                msg = "Ponto de Restauração criado com sucesso!"
                if log:
                    log(f"[OK] {msg}")
                return True, msg
            err = (res.stderr or res.stdout).strip()
            msg = f"Windows não criou o ponto (pode já existir um recente nas últimas 24h): {err[:180]}"
            if log:
                log(f"[AVISO] {msg}")
            return False, msg
        except Exception as exc:
            msg = f"Erro ao criar ponto de restauração: {exc}"
            if log:
                log(f"[ERRO] {msg}")
            return False, msg

    @staticmethod
    def optimize_ssd_trim(log: Optional[LogFn] = None) -> Tuple[bool, str]:
        if not is_admin():
            msg = "Otimização TRIM do SSD requer execução como Administrador."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg
        if log:
            log("[INFO] Executando otimização TRIM na unidade C:...")
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Optimize-Volume -DriveLetter C -ReTrim -Verbose"],
                capture_output=True,
                text=True,
                encoding="cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=90,
            )
            if res.returncode == 0:
                msg = "Otimização TRIM da unidade C: concluída."
                if log:
                    log(f"[OK] {msg}")
                return True, msg
            msg = (res.stderr or res.stdout).strip() or "Falha ao executar TRIM."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg
        except Exception as exc:
            msg = str(exc)
            if log:
                log(f"[ERRO] {msg}")
            return False, msg

    @staticmethod
    def run_system_check(command_name: str, log: Optional[LogFn] = None) -> Tuple[bool, str]:
        if not is_admin():
            msg = f"'{command_name}' requer execução como Administrador."
            if log:
                log(f"[AVISO] {msg}")
            return False, msg

        if command_name == "sfc":
            args = ["sfc", "/scannow"]
            label = "Verificação de arquivos do sistema (SFC)"
        else:
            args = ["DISM", "/Online", "/Cleanup-Image", "/RestoreHealth"]
            label = "Reparo de imagem do Windows (DISM)"

        if log:
            log(f"[INFO] Iniciando {label}... Pode levar alguns minutos.")
        try:
            res = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-16-le" if command_name == "sfc" else "cp850",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=600,
            )
            output = (res.stdout or res.stderr).strip().replace("\x00", "")
            last_lines = [ln.strip() for ln in output.splitlines() if ln.strip()][-3:]
            summary = " | ".join(last_lines) if last_lines else f"Código de saída: {res.returncode}"
            ok = res.returncode == 0
            if log:
                log(f"[{'OK' if ok else 'AVISO'}] {label}: {summary}")
            return ok, summary
        except Exception as exc:
            msg = str(exc)
            if log:
                log(f"[ERRO] {label}: {msg}")
            return False, msg


class GameAutoBoostManager:
    """
    Detector leve de jogos (usa API Win32 nativa a cada 3s, ~0% CPU):
    - Ao detectar jogo da lista: ativa Alto Desempenho, eleva prioridade de CPU do jogo e opcionalmente enxuga RAM ociosa.
    - Ao fechar o jogo: restaura automaticamente o plano de energia original.
    """

    def __init__(
        self,
        engine: OptimizerEngine,
        on_status_change: Optional[Callable[[Optional[str]], None]] = None,
        log: Optional[LogFn] = None,
    ) -> None:
        self.engine = engine
        self.on_status_change = on_status_change
        self.log = log
        self.config_file = engine.data_dir / "game_watcher.json"
        self.config = self._load_config()

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.active_game: Optional[str] = None
        self._saved_power_guid: Optional[str] = None
        self._boosted_pids: set[int] = set()

    def _load_config(self) -> Dict[str, object]:
        default = {
            "enabled": False,
            "high_perf": True,
            "high_cpu_priority": True,
            "trim_idle_ram": True,
            "restore_on_exit": True,
            "games": list(DEFAULT_WATCHED_GAMES),
        }
        if self.config_file.exists():
            try:
                loaded = json.loads(self.config_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    default.update(loaded)
            except Exception:
                pass
        return default

    def save_config(self) -> None:
        try:
            self.config_file.write_text(
                json.dumps(self.config, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    def get_games(self) -> List[str]:
        g = self.config.get("games", [])
        return [str(x) for x in g] if isinstance(g, list) else []

    def set_games(self, games: List[str]) -> None:
        cleaned = []
        seen = set()
        for g in games:
            s = g.strip()
            if s and not s.lower().endswith(".exe"):
                s += ".exe"
            if s and s.lower() not in seen:
                seen.add(s.lower())
                cleaned.append(s)
        self.config["games"] = cleaned
        self.save_config()

    def add_game(self, exe_name: str) -> bool:
        s = exe_name.strip()
        if not s:
            return False
        if not s.lower().endswith(".exe"):
            s += ".exe"
        games = self.get_games()
        if s.lower() in {g.lower() for g in games}:
            return False
        games.append(s)
        self.set_games(games)
        return True

    def remove_game(self, exe_name: str) -> None:
        games = [g for g in self.get_games() if g.lower() != exe_name.lower()]
        self.set_games(games)

    def start_if_enabled(self) -> None:
        if self.config.get("enabled"):
            self.start()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self.active_game and self.config.get("restore_on_exit"):
            self._deactivate_boost()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            if self.config.get("enabled"):
                self._tick()
            self._stop_event.wait(3.0)

    def _tick(self) -> None:
        watched = {g.lower(): g for g in self.get_games()}
        if not watched:
            return
        procs = enumerate_processes_native()
        found_game: Optional[str] = None
        found_pids: List[int] = []

        for name, pid, _ in procs:
            low = name.lower()
            if low in watched:
                found_game = watched[low]
                found_pids.append(pid)

        if found_game:
            if self.active_game != found_game:
                self._activate_boost(found_game, found_pids)
            elif self.config.get("high_cpu_priority"):
                for pid in found_pids:
                    if pid not in self._boosted_pids:
                        if set_process_priority(pid, high=True):
                            self._boosted_pids.add(pid)
        else:
            if self.active_game is not None:
                self._deactivate_boost()

    def _activate_boost(self, game_name: str, pids: List[int]) -> None:
        self.active_game = game_name
        self._boosted_pids.clear()
        if self.log:
            self.log(f"[AUTO-BOOST] Jogo detectado: {game_name}. Aplicando otimizações...")

        if self.config.get("high_perf"):
            cur_guid, _ = SystemMonitor.get_active_power_plan()
            if not self._saved_power_guid and cur_guid:
                self._saved_power_guid = cur_guid
            self.engine.activate_high_performance_plan(log=self.log)

        if self.config.get("high_cpu_priority"):
            elevated = 0
            for pid in pids:
                if set_process_priority(pid, high=True):
                    self._boosted_pids.add(pid)
                    elevated += 1
            if elevated and self.log:
                self.log(f"[AUTO-BOOST] Prioridade de CPU elevada para {game_name}.")

        if self.config.get("trim_idle_ram"):
            self.engine.trim_idle_ram(log=self.log)

        if self.on_status_change:
            self.on_status_change(self.active_game)

    def _deactivate_boost(self) -> None:
        prev_game = self.active_game
        self.active_game = None
        self._boosted_pids.clear()
        if self.log:
            self.log(f"[AUTO-BOOST] {prev_game} encerrado.")

        if self.config.get("restore_on_exit") and self._saved_power_guid:
            ok, msg = self.engine.set_power_plan(self._saved_power_guid, record_backup=False)
            self._saved_power_guid = None
            if self.log:
                self.log(f"[AUTO-BOOST] Plano restaurado ({'OK' if ok else 'AVISO'}): {msg}")

        if self.on_status_change:
            self.on_status_change(None)


__all__ = [
    "CLEANUP_ITEMS",
    "DEFAULT_WATCHED_GAMES",
    "GAME_RAM_CANDIDATES",
    "PROFILE_DEFINITIONS",
    "PROTECTED_PROCESSES",
    "TWEAKS_BY_KEY",
    "TWEAK_SPECS",
    "BackupManager",
    "CleanupItem",
    "DiffItem",
    "GameAutoBoostManager",
    "LargeFileEntry",
    "OptimizerEngine",
    "PowerPlan",
    "RamAppEntry",
    "RamImpactReport",
    "SnapshotManager",
    "SnapshotRecord",
    "StartupEntry",
    "TweakSpec",
    "WingetUpgradeItem",
    "format_bytes",
    "open_in_explorer",
    "parse_winget_upgrade_output",
    "send_to_recycle_bin",
]
