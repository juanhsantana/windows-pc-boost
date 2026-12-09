"""
Módulo de recursos avançados do PC Boost v4.0:
- AutoRamCleaner (estilo ISLC): enxuga RAM ociosa automaticamente ao passar do limite configurado
- AppCacheCleaner (estilo BleachBit): limpeza segura por aplicativo (Discord, Steam, Epic, Spotify, VS Code, Teams, Shaders)
- UwpDebloater (estilo WinUtil): lista e remove apps pré-instalados seguros com reinstalação pela Microsoft Store
- DiskFolderAnalyzer (estilo TreeSize): mapeamento rápido de pastas mais pesadas via os.scandir com drill-down
- AppPreferences: preferências de bandeja e inicialização silenciosa do PC Boost com o Windows
"""

from __future__ import annotations

from dataclasses import dataclass
import glob
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple
import winreg

from app_paths import get_data_dir, get_install_dir, is_frozen
from optimizer import PROTECTED_PROCESSES, format_bytes
from win32_native import CREATE_NO_WINDOW, get_ram_bytes, trim_idle_working_sets

LogFn = Callable[[str], None]


@dataclass
class AppCacheSpec:
    key: str
    app_name: str
    description: str
    default_checked: bool
    patterns: List[str]  # caminhos relativos a env vars expandidos dinamicamente


@dataclass
class AppCacheReport:
    spec: AppCacheSpec
    installed: bool
    size_bytes: int
    file_count: int
    dirs: List[Path]


@dataclass
class UwpAppEntry:
    package_name: str
    friendly_name: str
    description: str
    full_name: str


@dataclass
class FolderSizeEntry:
    name: str
    path: str
    size_bytes: int
    percent: float


# Regras estilo BleachBit: APENAS pastas de cache/logs — nunca apaga logins, tokens ou saves
APP_CACHE_SPECS: List[AppCacheSpec] = [
    AppCacheSpec(
        key="discord",
        app_name="Discord",
        description="Cache de imagens, vídeos e Code Cache (mantém sua conta conectada).",
        default_checked=True,
        patterns=[
            r"%APPDATA%\discord\Cache",
            r"%APPDATA%\discord\Code Cache",
            r"%APPDATA%\discord\GPUCache",
        ],
    ),
    AppCacheSpec(
        key="steam",
        app_name="Steam",
        description="Cache do navegador interno da loja e HTTP cache (não toca nos jogos).",
        default_checked=True,
        patterns=[
            r"%LOCALAPPDATA%\Steam\htmlcache",
            r"C:\Program Files (x86)\Steam\appcache\httpcache",
        ],
    ),
    AppCacheSpec(
        key="epic",
        app_name="Epic Games Launcher",
        description="Webcache e logs antigos do launcher (não toca nos jogos).",
        default_checked=True,
        patterns=[
            r"%LOCALAPPDATA%\EpicGamesLauncher\Saved\webcache*",
            r"%LOCALAPPDATA%\EpicGamesLauncher\Saved\Logs",
        ],
    ),
    AppCacheSpec(
        key="spotify",
        app_name="Spotify",
        description="Cache de músicas reproduzidas e capas (mantém playlists e login).",
        default_checked=True,
        patterns=[
            r"%LOCALAPPDATA%\Spotify\Storage",
            r"%LOCALAPPDATA%\Spotify\Browser\Cache",
        ],
    ),
    AppCacheSpec(
        key="vscode",
        app_name="Visual Studio Code",
        description="Cache de extensões/interface e CachedData (não apaga projetos ou configs).",
        default_checked=True,
        patterns=[
            r"%APPDATA%\Code\Cache",
            r"%APPDATA%\Code\CachedData",
            r"%APPDATA%\Code\Code Cache",
            r"%APPDATA%\Code\GPUCache",
        ],
    ),
    AppCacheSpec(
        key="teams",
        app_name="Microsoft Teams",
        description="Cache temporário de chats e arquivos visualizados.",
        default_checked=True,
        patterns=[
            r"%APPDATA%\Microsoft\Teams\Cache",
            r"%APPDATA%\Microsoft\Teams\Code Cache",
            r"%LOCALAPPDATA%\Packages\MSTeams_*\LocalCache\Microsoft\MSTeams\EBWebView\Default\Cache",
        ],
    ),
    AppCacheSpec(
        key="gpu_shaders",
        app_name="Cache de Shaders (DirectX / AMD / NVIDIA)",
        description="Opcional: limpa shaders antigos (jogos recompilam shaders na próxima abertura).",
        default_checked=False,
        patterns=[
            r"%LOCALAPPDATA%\D3DSCache",
            r"%LOCALAPPDATA%\AMD\DxCache",
            r"%LOCALAPPDATA%\AMD\DxcCache",
            r"%LOCALAPPDATA%\NVIDIA\DXCache",
            r"%LOCALAPPDATA%\NVIDIA\GLCache",
        ],
    ),
]

# Lista curada de apps pré-instalados seguros para remover (nunca inclui Store, Defender, Calculadora, Fotos ou Xbox Gaming)
SAFE_UWP_BLOATWARE: Dict[str, Tuple[str, str]] = {
    "Microsoft.549981C3F5F10": ("Cortana", "Assistente legada descontinuada pela Microsoft."),
    "Clipchamp.Clipchamp": ("Microsoft Clipchamp", "Editor de vídeo pré-instalado."),
    "Microsoft.BingNews": ("Microsoft Notícias (Bing News)", "Feed de notícias em segundo plano."),
    "Microsoft.BingWeather": ("Clima (Bing Weather)", "App de previsão do tempo pré-instalado."),
    "Microsoft.MicrosoftSolitaireCollection": ("Microsoft Solitaire Collection", "Coleção de jogos de cartas pré-instalada."),
    "Microsoft.WindowsFeedbackHub": ("Hub de Comentários", "Ferramenta de envio de feedback à Microsoft."),
    "Microsoft.GetHelp": ("Obter Ajuda", "App de suporte guiado do Windows."),
    "Microsoft.Getstarted": ("Dicas do Windows", "Guia inicial de dicas do sistema."),
    "Microsoft.People": ("Pessoas (People)", "Agenda de contatos legada."),
    "Microsoft.MSPaint": ("Paint 3D", "Editor 3D legado."),
    "Microsoft.Microsoft3DViewer": ("Visualizador 3D", "Visualizador de modelos 3D pré-instalado."),
    "Microsoft.MixedReality.Portal": ("Portal de Realidade Mista", "Usado apenas com óculos VR Windows Mixed Reality."),
    "Microsoft.SkypeApp": ("Skype", "Mensageiro Skype pré-instalado."),
    "Microsoft.YourPhone": ("Vincular ao Celular (Phone Link)", "Sincronização com celular em segundo plano."),
    "Microsoft.Todos": ("Microsoft To Do", "App de listas de tarefas pré-instalado."),
    "MicrosoftCorporationII.QuickAssist": ("Assistência Rápida", "Suporte remoto da Microsoft."),
    "Microsoft.OutlookForWindows": ("Novo Outlook para Windows", "Cliente web de e-mail pré-instalado."),
    "Microsoft.Windows.DevHome": ("Dev Home", "Painel de desenvolvedor pré-instalado no Windows 11."),
    "Microsoft.PowerAutomateDesktop": ("Power Automate Desktop", "Automação corporativa pré-instalada."),
}


def _fast_dir_size(path: Path, max_depth: int = 12) -> Tuple[int, int]:
    """Soma bytes e contagem de arquivos usando os.scandir (3-5x mais rápido que os.walk)."""
    total = 0
    count = 0
    stack: List[Tuple[str, int]] = [(str(path), 0)]
    while stack:
        current, depth = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                            count += 1
                        elif entry.is_dir(follow_symlinks=False) and depth < max_depth:
                            stack.append((entry.path, depth + 1))
                    except OSError:
                        pass
        except OSError:
            pass
    return total, count


class AppCacheCleaner:
    """Analisador e limpador de caches por aplicativo (estilo BleachBit)."""

    @staticmethod
    def _resolve_patterns(patterns: List[str]) -> List[Path]:
        found: List[Path] = []
        seen: set[str] = set()
        for pat in patterns:
            expanded = os.path.expandvars(pat)
            if "*" in expanded:
                matches = glob.glob(expanded)
            else:
                matches = [expanded] if os.path.exists(expanded) else []
            for m in matches:
                p = Path(m)
                key = str(p).lower()
                if p.exists() and p.is_dir() and key not in seen:
                    seen.add(key)
                    found.append(p)
        return found

    def analyze_all(self) -> List[AppCacheReport]:
        reports: List[AppCacheReport] = []
        for spec in APP_CACHE_SPECS:
            dirs = self._resolve_patterns(spec.patterns)
            total_b = 0
            total_c = 0
            for d in dirs:
                b, c = _fast_dir_size(d)
                total_b += b
                total_c += c
            reports.append(
                AppCacheReport(
                    spec=spec,
                    installed=len(dirs) > 0,
                    size_bytes=total_b,
                    file_count=total_c,
                    dirs=dirs,
                )
            )
        return reports

    def clean_selected(
        self, selected_keys: List[str], log: Optional[LogFn] = None
    ) -> Tuple[int, int]:
        total_freed = 0
        total_files = 0
        spec_map = {s.key: s for s in APP_CACHE_SPECS}

        for key in selected_keys:
            spec = spec_map.get(key)
            if not spec:
                continue
            dirs = self._resolve_patterns(spec.patterns)
            app_freed = 0
            app_files = 0
            for d in dirs:
                try:
                    for item in list(d.iterdir()):
                        try:
                            if item.is_file() or item.is_symlink():
                                sz = item.stat().st_size
                                item.unlink()
                                app_freed += sz
                                app_files += 1
                            elif item.is_dir():
                                sz, cnt = _fast_dir_size(item)
                                shutil.rmtree(item, ignore_errors=True)
                                rem_sz, rem_cnt = _fast_dir_size(item) if item.exists() else (0, 0)
                                app_freed += max(0, sz - rem_sz)
                                app_files += max(0, cnt - rem_cnt)
                        except OSError:
                            pass
                except OSError:
                    pass
            total_freed += app_freed
            total_files += app_files
            if log:
                log(f"[OK] Cache {spec.app_name}: {format_bytes(app_freed)} liberados ({app_files} arquivos).")

        return total_freed, total_files


class UwpDebloater:
    """Scanner e removedor seguro de apps UWP pré-instalados (estilo WinUtil)."""

    @staticmethod
    def list_installed_bloatware() -> List[UwpAppEntry]:
        ps = "Get-AppxPackage | Select-Object Name, PackageFullName | ConvertTo-Json -Compress"
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=20,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return []
            raw = json.loads(res.stdout.strip())
            if isinstance(raw, dict):
                raw = [raw]
            found: List[UwpAppEntry] = []
            seen: set[str] = set()
            for item in raw:
                pkg = str(item.get("Name", "")).strip()
                full = str(item.get("PackageFullName", "")).strip()
                if pkg in SAFE_UWP_BLOATWARE and pkg not in seen:
                    seen.add(pkg)
                    friendly, desc = SAFE_UWP_BLOATWARE[pkg]
                    found.append(
                        UwpAppEntry(
                            package_name=pkg,
                            friendly_name=friendly,
                            description=desc,
                            full_name=full,
                        )
                    )
            found.sort(key=lambda x: x.friendly_name.lower())
            return found
        except Exception:
            return []

    @staticmethod
    def remove_packages(
        entries: List[UwpAppEntry], log: Optional[LogFn] = None
    ) -> Tuple[int, int]:
        removed = 0
        failed = 0
        for entry in entries:
            if entry.package_name not in SAFE_UWP_BLOATWARE:
                continue
            esc = entry.full_name.replace("'", "''")
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"Remove-AppxPackage -Package '{esc}' -ErrorAction Stop"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
                timeout=30,
            )
            if res.returncode == 0:
                removed += 1
                if log:
                    log(f"[OK] App removido: {entry.friendly_name} (reinstalável pela Microsoft Store).")
            else:
                failed += 1
                if log:
                    log(f"[AVISO] Não foi possível remover {entry.friendly_name}: {(res.stderr or res.stdout).strip()[:120]}")
        return removed, failed


class DiskFolderAnalyzer:
    """Analisador rápido de maiores pastas no disco (estilo TreeSize) usando os.scandir."""

    @staticmethod
    def scan_directory(root_path: Path, top_n: int = 18) -> Tuple[int, List[FolderSizeEntry]]:
        if not root_path.exists() or not root_path.is_dir():
            return 0, []

        raw_sizes: List[Tuple[str, str, int]] = []
        root_files_bytes = 0

        try:
            with os.scandir(str(root_path)) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            root_files_bytes += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            # Pula pastas virtuais/reparse do sistema
                            if entry.name.lower() in ("$recycle.bin", "system volume information", "recovery"):
                                continue
                            sz, _ = _fast_dir_size(Path(entry.path), max_depth=8)
                            if sz > 0:
                                raw_sizes.append((entry.name, entry.path, sz))
                    except OSError:
                        pass
        except OSError:
            pass

        if root_files_bytes > 0:
            raw_sizes.append(("(Arquivos na raiz)", str(root_path), root_files_bytes))

        total_bytes = sum(s for _, _, s in raw_sizes)
        raw_sizes.sort(key=lambda x: x[2], reverse=True)

        results: List[FolderSizeEntry] = []
        for name, path_str, sz in raw_sizes[:top_n]:
            pct = (sz / total_bytes * 100.0) if total_bytes > 0 else 0.0
            results.append(FolderSizeEntry(name=name, path=path_str, size_bytes=sz, percent=round(pct, 1)))
        return total_bytes, results


class AutoRamCleaner:
    """
    Monitor automático de memória estilo ISLC:
    Enxuga RAM ociosa (EmptyWorkingSet) automaticamente quando o uso ultrapassa threshold_pct,
    respeitando um intervalo mínimo (cooldown) para zero impacto em CPU.
    """

    def __init__(
        self,
        data_dir: Optional[Path] = None,
        on_trim: Optional[Callable[[float, float, float], None]] = None,
        log: Optional[LogFn] = None,
    ) -> None:
        self.data_dir = data_dir or get_data_dir()
        self.config_file = self.data_dir / "auto_ram.json"
        self.on_trim = on_trim
        self.log = log
        self.config = self._load_config()

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_trim_ts: float = 0.0
        self.session_trim_count: int = 0
        self.session_freed_mb: float = 0.0

    def _load_config(self) -> Dict[str, object]:
        default = {
            "enabled": False,
            "threshold_pct": 85,
            "cooldown_sec": 60,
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
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            self.config_file.write_text(json.dumps(self.config, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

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

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            if self.config.get("enabled"):
                self._tick()
            self._stop_event.wait(5.0)

    def _tick(self) -> None:
        threshold = float(self.config.get("threshold_pct", 85))
        cooldown = float(self.config.get("cooldown_sec", 60))
        now = time.monotonic()
        if (now - self._last_trim_ts) < cooldown:
            return
        _, _, ram_pct = get_ram_bytes()
        if ram_pct >= threshold:
            self._last_trim_ts = now
            cnt, before_p, after_p, freed_mb = trim_idle_working_sets(PROTECTED_PROCESSES)
            self.session_trim_count += 1
            self.session_freed_mb = round(self.session_freed_mb + freed_mb, 1)
            if self.log:
                self.log(
                    f"[AUTO-RAM] Limite {threshold:.0f}% atingido ({before_p:.0f}% → {after_p:.0f}% • +{freed_mb:.0f} MB em {cnt} processos)."
                )
            if self.on_trim:
                self.on_trim(before_p, after_p, freed_mb)


class AppPreferences:
    """Preferências do aplicativo: Minimizar para Bandeja e Iniciar com o Windows (--minimized)."""

    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    RUN_VALUE_NAME = "PCBoost"

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = data_dir or get_data_dir()
        self.file = self.data_dir / "preferences.json"
        self.data = self._load()

    def _load(self) -> Dict[str, object]:
        default = {"minimize_to_tray": True}
        if self.file.exists():
            try:
                raw = json.loads(self.file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    default.update(raw)
            except Exception:
                pass
        return default

    def save(self) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    @classmethod
    def is_start_with_windows_enabled(cls) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.RUN_KEY, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, cls.RUN_VALUE_NAME)
                return True
        except OSError:
            return False

    @classmethod
    def set_start_with_windows(cls, enable: bool) -> Tuple[bool, str]:
        try:
            if enable:
                if is_frozen():
                    cmd = f'"{Path(sys.executable).resolve()}" --minimized'
                else:
                    pyw = sys.executable
                    if pyw.lower().endswith("python.exe"):
                        cand = pyw[:-10] + "pythonw.exe"
                        if os.path.exists(cand):
                            pyw = cand
                    cmd = f'"{pyw}" "{get_install_dir() / "app.py"}" --minimized'
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, cls.RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "PC Boost configurado para iniciar minimizado na bandeja com o Windows."
            else:
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                        winreg.DeleteValue(key, cls.RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
                return True, "PC Boost removido da inicialização automática do Windows."
        except Exception as exc:
            return False, f"Erro ao configurar inicialização: {exc}"
