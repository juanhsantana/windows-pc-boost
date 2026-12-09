"""
PC Boost v4.0 — Otimizador Seguro para Windows (Trabalho & Jogos)
Visual minimalista estilo shadcn/ui (Zinc Dark) em Python puro, sem dependências externas.
Inclui: Win32 nativo, Sparklines, Ctrl+K, Dry-Run, Snapshots, Game Auto-Boost, Auto-RAM (ISLC),
Limpeza por App (BleachBit), Mapa Visual de Pastas (TreeSize), Privacidade & Debloater UWP e System Tray.
"""

from __future__ import annotations

import ctypes
from datetime import datetime
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Dict, List, Optional, Tuple

from advanced_tools import (
    APP_CACHE_SPECS,
    AppCacheCleaner,
    AppCacheReport,
    AppPreferences,
    AutoRamCleaner,
    DiskFolderAnalyzer,
    FolderSizeEntry,
    UwpAppEntry,
    UwpDebloater,
)
from app_paths import (
    APP_NAME,
    APP_VERSION,
    SingleInstanceGuard,
    get_data_dir,
    install_crash_handler,
    is_frozen,
    setup_logging,
)
from optimizer import (
    CLEANUP_ITEMS,
    TWEAK_SPECS,
    GameAutoBoostManager,
    LargeFileEntry,
    OptimizerEngine,
    RamAppEntry,
    RamImpactReport,
    SnapshotRecord,
    StartupEntry,
    TweakSpec,
    WingetUpgradeItem,
    format_bytes,
    open_in_explorer,
    send_to_recycle_bin,
)
from shortcuts import create_windows_shortcuts, ensure_app_icon
from system_monitor import (
    HardwareProfile,
    SystemMonitor,
    get_hibernation_status,
    is_admin,
)
from tray_icon import SystemTrayController
from ui_kit import (
    THEME,
    CommandPaletteDialog,
    DiffPreviewDialog,
    ScrollableFrame,
    Separator,
    ShadcnBadge,
    ShadcnButton,
    ShadcnCard,
    ShadcnInput,
    ShadcnMetricCard,
    ShadcnProgress,
    ShadcnSegmentedTabs,
    ShadcnSwitch,
    configure_shadcn_ttk,
    get_ui_font,
)


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_dark_titlebar(win: tk.Misc) -> None:
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)
        )
    except Exception:
        pass


def relaunch_as_admin() -> bool:
    if is_frozen():
        exe = sys.executable
        params = ""
    else:
        script = os.path.abspath(__file__)
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            candidate = exe[:-10] + "pythonw.exe"
            if os.path.exists(candidate):
                exe = candidate
        params = f'"{script}"'
    ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
    return ret > 32


class PCBoostApp:
    def __init__(
        self,
        root: tk.Tk,
        instance_guard: Optional[SingleInstanceGuard] = None,
        start_minimized: bool = False,
        enable_tray: bool = True,
    ) -> None:
        self.root = root
        self.instance_guard = instance_guard
        self.logger = setup_logging()
        self.font = get_ui_font()

        self.root.title(APP_NAME)
        self.root.geometry("1160x760")
        self.root.minsize(980, 660)
        self.root.configure(bg=THEME["bg"])

        ico_path = ensure_app_icon()
        try:
            self.root.iconbitmap(default=str(ico_path))
        except Exception:
            pass
        apply_dark_titlebar(self.root)
        configure_shadcn_ttk()
        self.root.option_add("*TCombobox*Listbox*Background", THEME["card"])
        self.root.option_add("*TCombobox*Listbox*Foreground", THEME["fg"])
        self.root.option_add("*TCombobox*Listbox*selectBackground", THEME["hover_bg"])
        self.root.option_add("*TCombobox*Listbox*selectForeground", THEME["fg"])

        self.monitor = SystemMonitor()
        self.engine = OptimizerEngine()
        self.prefs = AppPreferences(self.engine.data_dir)
        self.app_cache_cleaner = AppCacheCleaner()
        self.admin_mode = is_admin()

        self.auto_boost = GameAutoBoostManager(
            self.engine,
            on_status_change=lambda g: self._safe_after(0, lambda: self._on_autoboost_status(g)),
            log=self.log,
        )
        self.auto_ram = AutoRamCleaner(
            data_dir=self.engine.data_dir,
            on_trim=lambda b, a, m: self._safe_after(0, lambda: self._on_autoram_trimmed(b, a, m)),
            log=self.log,
        )

        self.log_queue: queue.Queue[str] = queue.Queue()
        self.busy = False
        self._closing = False
        self.current_page = "painel"
        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close_request)

        # Estado dinâmico & caches
        self.nav_rows: Dict[str, tuple[tk.Frame, tk.Frame, tk.Label, tk.Label]] = {}
        self.pages: Dict[str, tk.Widget] = {}
        self.cleanup_vars: Dict[str, tk.BooleanVar] = {}
        self.cleanup_size_labels: Dict[str, tk.Label] = {}
        self.app_cache_vars: Dict[str, tk.BooleanVar] = {}
        self.app_cache_size_labels: Dict[str, tk.Label] = {}
        self.uwp_vars: Dict[str, tuple[tk.BooleanVar, UwpAppEntry]] = {}
        self.tweak_vars: Dict[str, tk.BooleanVar] = {}
        self.power_plan_map: Dict[str, str] = {}
        self.ram_app_vars: Dict[str, tuple[tk.BooleanVar, RamAppEntry]] = {}
        self.startup_entries_cache: List[StartupEntry] = []
        self.startup_entries_by_iid: Dict[str, StartupEntry] = {}
        self.proc_cache: List[tuple[str, str, str]] = []
        self.large_files_cache: List[LargeFileEntry] = []
        self.large_files_by_iid: Dict[str, LargeFileEntry] = {}
        self.winget_items_cache: List[WingetUpgradeItem] = []
        self.winget_items_by_iid: Dict[str, WingetUpgradeItem] = {}
        self.snapshots_by_iid: Dict[str, SnapshotRecord] = {}
        self.hw_profile: Optional[HardwareProfile] = None
        self.current_folder_scan_path: Path = Path.home()

        # Sub-abas internas
        self.jogos_subpages: Dict[str, tk.Widget] = {}
        self.limpeza_subpages: Dict[str, tk.Widget] = {}
        self.otim_subpages: Dict[str, tk.Widget] = {}
        self.init_subpages: Dict[str, tk.Widget] = {}
        self.maint_subpages: Dict[str, tk.Widget] = {}

        self._build_layout()
        self.show_page("painel")

        # Bandeja do Sistema (Win32 nativo)
        self.tray: Optional[SystemTrayController] = None
        if enable_tray:
            self.tray = SystemTrayController(
                icon_path=ico_path,
                tooltip=f"PC Boost v{APP_VERSION[:3]} — Clique para abrir",
                on_open=lambda: self._safe_after(0, self._restore_from_tray),
                menu_items=[
                    ("Abrir PC Boost", lambda: self._safe_after(0, self._restore_from_tray)),
                    ("Enxugar RAM Ociosa", lambda: self._safe_after(0, self._action_trim_idle_ram)),
                    ("Aplicar Modo Jogos", lambda: self._safe_after(0, lambda: self._execute_profile("gaming"))),
                    ("---", None),
                    ("Sair completamente", lambda: self._safe_after(0, self._on_close)),
                ],
            )
            self.tray.start()

        self.root.bind_all("<Control-k>", lambda _e: self._open_command_palette())
        self.root.bind_all("<Control-K>", lambda _e: self._open_command_palette())

        self.log(f"PC Boost v{APP_VERSION} iniciado (dados em {get_data_dir()}).")
        if self.admin_mode:
            self.log("Privilégios de Administrador ativos.")
        else:
            self.log("Modo padrão ativo. Use 'Elevar para Admin' para Hibernação, TRIM e Ponto de Restauração.")

        self.auto_boost.start_if_enabled()
        self.auto_ram.start_if_enabled()
        self._poll_log_queue()
        self._schedule_metrics_refresh()
        self._refresh_diagnostics_async()

        if start_minimized and self.tray and self.tray.active:
            self.root.withdraw()

    def _on_window_close_request(self) -> None:
        if self.prefs.data.get("minimize_to_tray", True) and self.tray and self.tray.active:
            self.root.withdraw()
            self.tray.notify(
                "PC Boost continua em segundo plano",
                "Auto-Boost e Monitor de RAM continuam ativos na bandeja. Clique no ícone para abrir.",
            )
            return
        self._on_close()

    def _restore_from_tray(self) -> None:
        if self._closing:
            return
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def _on_close(self) -> None:
        self._closing = True
        try:
            self.auto_boost.stop()
        except Exception:
            pass
        try:
            self.auto_ram.stop()
        except Exception:
            pass
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.instance_guard:
            self.instance_guard.release()
        self.root.destroy()

    def _safe_after(self, delay_ms: int, fn: Callable[[], None]) -> None:
        if self._closing:
            return
        try:
            self.root.after(delay_ms, fn)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Estrutura Principal
    # ------------------------------------------------------------------
    def _build_layout(self) -> None:
        shell = tk.Frame(self.root, bg=THEME["bg"])
        shell.pack(fill="both", expand=True)

        sidebar = tk.Frame(shell, bg=THEME["sidebar"], width=230)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        Separator(shell, vertical=True).pack(side="left", fill="y")

        brand = tk.Frame(sidebar, bg=THEME["sidebar"], padx=16, pady=18)
        brand.pack(fill="x")
        brand_row = tk.Frame(brand, bg=THEME["sidebar"])
        brand_row.pack(fill="x")
        tk.Label(brand_row, text="⚡  PC Boost", bg=THEME["sidebar"], fg=THEME["fg"], font=(self.font, 13, "bold")).pack(side="left")
        ShadcnBadge(brand_row, f"v{APP_VERSION[:3]}", variant="default").pack(side="right")

        cmd_btn = tk.Frame(
            brand, bg=THEME["bg"], highlightbackground=THEME["border"], highlightthickness=1, padx=10, pady=6, cursor="hand2"
        )
        cmd_btn.pack(fill="x", pady=(14, 0))
        l_cmd = tk.Label(cmd_btn, text="Buscar ação...", bg=THEME["bg"], fg=THEME["subtle_fg"], font=(self.font, 8))
        l_cmd.pack(side="left")
        r_cmd = tk.Label(cmd_btn, text="Ctrl+K", bg=THEME["muted_bg"], fg=THEME["muted_fg"], font=("Consolas", 7), padx=5, pady=1)
        r_cmd.pack(side="right")
        for w in (cmd_btn, l_cmd, r_cmd):
            w.bind("<ButtonRelease-1>", lambda _e: self._open_command_palette())

        Separator(sidebar).pack(fill="x", padx=14, pady=(0, 10))

        nav_items = [
            ("painel", "◉", "Painel"),
            ("jogos_ram", "⚡", "Modo Jogos & RAM"),
            ("limpeza", "◈", "Limpeza & Disco"),
            ("otimizacoes", "◎", "Otimizações"),
            ("inicializacao", "▤", "Inicialização"),
            ("manutencao", "⛨", "Manutenção"),
        ]
        for key, glyph, label in nav_items:
            row = tk.Frame(sidebar, bg=THEME["sidebar"], cursor="hand2")
            row.pack(fill="x", padx=10, pady=2)

            accent_bar = tk.Frame(row, bg=THEME["sidebar"], width=3)
            accent_bar.pack(side="left", fill="y", pady=6)
            icon_lbl = tk.Label(row, text=glyph, bg=THEME["sidebar"], fg=THEME["subtle_fg"], font=(self.font, 10), width=3)
            icon_lbl.pack(side="left", pady=8)
            text_lbl = tk.Label(row, text=label, bg=THEME["sidebar"], fg=THEME["muted_fg"], font=(self.font, 10), anchor="w")
            text_lbl.pack(side="left", fill="x", expand=True, pady=8, padx=(0, 8))

            for widget in (row, accent_bar, icon_lbl, text_lbl):
                widget.bind("<ButtonRelease-1>", lambda _e, k=key: self.show_page(k))
                widget.bind("<Enter>", lambda _e, k=key: self._hover_nav(k, True))
                widget.bind("<Leave>", lambda _e, k=key: self._hover_nav(k, False))
            self.nav_rows[key] = (row, accent_bar, icon_lbl, text_lbl)

        footer = tk.Frame(sidebar, bg=THEME["sidebar"], padx=14, pady=14)
        footer.pack(side="bottom", fill="x")
        Separator(footer).pack(fill="x", pady=(0, 12))

        status_row = tk.Frame(footer, bg=THEME["sidebar"])
        status_row.pack(fill="x", pady=(0, 8 if not self.admin_mode else 0))
        tk.Label(status_row, text="Permissão", bg=THEME["sidebar"], fg=THEME["subtle_fg"], font=(self.font, 8)).pack(side="left")
        ShadcnBadge(
            status_row, "Admin" if self.admin_mode else "Padrão", variant="success" if self.admin_mode else "warning"
        ).pack(side="right")

        if not self.admin_mode:
            ShadcnButton(
                footer, "Elevar para Admin", self._handle_elevate, variant="outline", size="sm", parent_bg=THEME["sidebar"], width=200
            ).pack(fill="x")

        right = tk.Frame(shell, bg=THEME["bg"])
        right.pack(side="left", fill="both", expand=True)

        self.content_area = tk.Frame(right, bg=THEME["bg"])
        self.content_area.pack(fill="both", expand=True)

        Separator(right).pack(side="bottom", fill="x")
        status_bar = tk.Frame(right, bg=THEME["sidebar"], height=32)
        status_bar.pack(side="bottom", fill="x")
        status_bar.pack_propagate(False)

        self.status_label = tk.Label(
            status_bar, text="Pronto", bg=THEME["sidebar"], fg=THEME["subtle_fg"], font=(self.font, 8), anchor="w", padx=18
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.autoboost_status_lbl = tk.Label(
            status_bar, text="", bg=THEME["sidebar"], fg=THEME["emerald_fg"], font=(self.font, 8, "bold"), padx=10
        )
        self.autoboost_status_lbl.pack(side="right")

        self.plan_status_label = tk.Label(
            status_bar, text="Energia: ...", bg=THEME["sidebar"], fg=THEME["muted_fg"], font=(self.font, 8), padx=16
        )
        self.plan_status_label.pack(side="right")

        self._build_page_painel()
        self._build_page_jogos_ram()
        self._build_page_limpeza()
        self._build_page_otimizacoes()
        self._build_page_inicializacao()
        self._build_page_manutencao()

    def _hover_nav(self, key: str, entering: bool) -> None:
        if key == self.current_page:
            return
        row, accent_bar, icon_lbl, text_lbl = self.nav_rows[key]
        bg = THEME["muted_bg"] if entering else THEME["sidebar"]
        fg = THEME["fg"] if entering else THEME["muted_fg"]
        for w in (row, accent_bar, icon_lbl, text_lbl):
            w.config(bg=bg)
        text_lbl.config(fg=fg)

    def _page_header(self, parent: tk.Widget, title: str, subtitle: str) -> tk.Frame:
        hdr = tk.Frame(parent, bg=THEME["bg"])
        hdr.pack(fill="x", padx=28, pady=(20, 12))
        tk.Label(hdr, text=title, bg=THEME["bg"], fg=THEME["fg"], font=(self.font, 18, "bold"), anchor="w").pack(fill="x")
        tk.Label(hdr, text=subtitle, bg=THEME["bg"], fg=THEME["muted_fg"], font=(self.font, 9), anchor="w").pack(fill="x", pady=(3, 0))
        return hdr

    def show_page(self, key: str) -> None:
        self.current_page = key
        for k, frame in self.pages.items():
            if k == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        for k, (row, accent_bar, icon_lbl, text_lbl) in self.nav_rows.items():
            if k == key:
                for w in (row, icon_lbl, text_lbl):
                    w.config(bg=THEME["muted_bg"])
                accent_bar.config(bg=THEME["fg"])
                icon_lbl.config(fg=THEME["fg"])
                text_lbl.config(fg=THEME["fg"], font=(self.font, 10, "bold"))
            else:
                for w in (row, accent_bar, icon_lbl, text_lbl):
                    w.config(bg=THEME["sidebar"])
                icon_lbl.config(fg=THEME["subtle_fg"])
                text_lbl.config(fg=THEME["muted_fg"], font=(self.font, 10))

        if key == "jogos_ram":
            self._refresh_ram_apps_ui()
            self._render_watched_games()
        elif key == "limpeza":
            self._refresh_hibernation_ui()
        elif key == "otimizacoes":
            self._sync_tweaks_and_power_ui()
        elif key == "inicializacao":
            self._refresh_startup_list_async()
            self._refresh_process_list()
        elif key == "manutencao":
            self._refresh_snapshots_tree()

    def _open_command_palette(self) -> None:
        commands: List[Tuple[str, str, Callable[[], None]]] = [
            ("Ação", "Aplicar Modo Jogos (com pré-visualização Dry-Run)", lambda: self._action_profile_preview("gaming")),
            ("Ação", "Aplicar Modo Trabalho (com pré-visualização Dry-Run)", lambda: self._action_profile_preview("work")),
            ("Memória", "Enxugar RAM Ociosa agora (sem fechar apps)", self._action_trim_idle_ram),
            ("Memória", "Configurar Monitor Automático de RAM (estilo ISLC)", lambda: (self.show_page("jogos_ram"), self.jogos_tabs.select("autoram"))),
            ("Automação", "Configurar Game Auto-Boost", lambda: (self.show_page("jogos_ram"), self.jogos_tabs.select("autoboost"))),
            ("Disco", "Analisar espaço recuperável (Limpeza Segura)", lambda: (self.show_page("limpeza"), self.limpeza_tabs.select("segura"), self._action_analyze_cleanup())),
            ("Disco", "Limpar Cache por Aplicativo (Discord, Steam, Spotify...)", lambda: (self.show_page("limpeza"), self.limpeza_tabs.select("apps"), self._action_analyze_app_caches())),
            ("Disco", "Abrir Mapa Visual de Pastas Maiores (estilo TreeSize)", lambda: (self.show_page("limpeza"), self.limpeza_tabs.select("pastas"), self._action_scan_folders())),
            ("Disco", "Procurar Arquivos Grandes e Instaladores", lambda: (self.show_page("limpeza"), self.limpeza_tabs.select("grandes"), self._action_scan_large_files())),
            ("Privacidade", "Ajustes de Privacidade (Bing, Widgets, Telemetria)", lambda: (self.show_page("otimizacoes"), self.otim_tabs.select("privacidade"))),
            ("Debloater", "Remover Apps Pré-instalados do Windows (UWP)", lambda: (self.show_page("otimizacoes"), self.otim_tabs.select("debloat"), self._action_scan_uwp())),
            ("Sistema", "Criar Snapshot Manual agora", self._action_create_manual_snapshot),
            ("Sistema", "Verificar Atualizações de Programas (winget)", lambda: (self.show_page("manutencao"), self.maint_tabs.select("winget"), self._action_check_winget())),
            ("Sistema", "Otimizar SSD (TRIM)", self._action_trim_ssd),
            ("Navegação", "Ir para Painel & Diagnóstico", lambda: self.show_page("painel")),
            ("Navegação", "Ver Snapshots & Backup", lambda: (self.show_page("manutencao"), self.maint_tabs.select("snapshots"))),
            ("Navegação", "Abrir Log de Atividades", lambda: (self.show_page("manutencao"), self.maint_tabs.select("log"))),
        ]
        dlg = CommandPaletteDialog(self.root, commands)
        apply_dark_titlebar(dlg)

    # ------------------------------------------------------------------
    # Página 1: Painel & Diagnóstico
    # ------------------------------------------------------------------
    def _build_page_painel(self) -> None:
        sf = ScrollableFrame(self.content_area)
        self.pages["painel"] = sf
        body = sf.inner

        self._page_header(
            body,
            "Painel de Desempenho",
            "Telemetria nativa em tempo real (últimos 60s), perfis com pré-visualização e diagnóstico.",
        )

        metrics_row = tk.Frame(body, bg=THEME["bg"])
        metrics_row.pack(fill="x", padx=28, pady=(0, 14))
        metrics_row.columnconfigure((0, 1, 2), weight=1, uniform="metrics")

        self.cpu_card = ShadcnMetricCard(metrics_row, "Processador", "CPU • 60s", show_sparkline=True)
        self.cpu_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.ram_card = ShadcnMetricCard(metrics_row, "Memória", "RAM • 60s", show_sparkline=True)
        self.ram_card.grid(row=0, column=1, sticky="nsew", padx=4)
        self.disk_card = ShadcnMetricCard(metrics_row, "Armazenamento", "DISCO C:", show_sparkline=False)
        self.disk_card.grid(row=0, column=2, sticky="nsew", padx=(8, 0))

        profiles = tk.Frame(body, bg=THEME["bg"])
        profiles.pack(fill="x", padx=28, pady=(0, 14))
        profiles.columnconfigure((0, 1), weight=1, uniform="prof")

        work_card = ShadcnCard(
            profiles, title="Modo Trabalho & Uso Geral", description="Interface mais responsiva sem fechar seus aplicativos."
        )
        work_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(
            work_card,
            text="Pré-visualiza o diff (Dry-Run) e salva snapshot automático antes de aplicar.",
            bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 8), wraplength=360, justify="left", anchor="w",
        ).pack(fill="x", pady=(0, 12))
        ShadcnButton(
            work_card, "Simular e Aplicar Trabalho", lambda: self._action_profile_preview("work"),
            variant="secondary", size="sm", parent_bg=THEME["card"],
        ).pack(anchor="w")

        game_card = ShadcnCard(
            profiles, title="Modo Jogos", description="Foco em estabilidade de FPS, energia máxima e menor latência."
        )
        game_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        tk.Label(
            game_card,
            text="Pré-visualiza alterações e salva snapshot. Combine com Auto-RAM e Game Auto-Boost.",
            bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 8), wraplength=360, justify="left", anchor="w",
        ).pack(fill="x", pady=(0, 12))
        g_actions = tk.Frame(game_card, bg=THEME["card"])
        g_actions.pack(anchor="w")
        ShadcnButton(
            g_actions, "Simular e Aplicar Jogos", lambda: self._action_profile_preview("gaming"),
            variant="primary", size="sm", parent_bg=THEME["card"],
        ).pack(side="left", padx=(0, 8))
        ShadcnButton(
            g_actions, "Enxugar RAM Ociosa", self._action_trim_idle_ram, variant="outline", size="sm", parent_bg=THEME["card"]
        ).pack(side="left")

        diag_card = ShadcnCard(body)
        diag_card.pack(fill="x", padx=28, pady=(0, 14))

        d_hdr = tk.Frame(diag_card, bg=THEME["card"])
        d_hdr.pack(fill="x", pady=(0, 10))
        d_titles = tk.Frame(d_hdr, bg=THEME["card"])
        d_titles.pack(side="left", fill="x", expand=True)
        tk.Label(d_titles, text="Diagnóstico do Hardware", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 11, "bold"), anchor="w").pack(fill="x")
        tk.Label(d_titles, text="Recomendações geradas a partir da configuração e uso atual do computador.", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(2, 0))
        ShadcnButton(d_hdr, "↻ Reanalisar", self._refresh_diagnostics_async, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right")

        hw_box = tk.Frame(diag_card, bg=THEME["muted_bg"], highlightbackground=THEME["border"], highlightthickness=1, padx=14, pady=10)
        hw_box.pack(fill="x", pady=(0, 12))
        self.hw_summary_lbl = tk.Label(
            hw_box, text="Lendo especificações do computador...", bg=THEME["muted_bg"], fg=THEME["muted_fg"], font=("Consolas", 9), justify="left", anchor="w"
        )
        self.hw_summary_lbl.pack(fill="x")

        self.diag_tips_container = tk.Frame(diag_card, bg=THEME["card"])
        self.diag_tips_container.pack(fill="x")

        safe = ShadcnCard(body, padx=18, pady=13)
        safe.pack(fill="x", padx=28, pady=(0, 24))
        s_left = tk.Frame(safe, bg=THEME["card"])
        s_left.pack(side="left", fill="x", expand=True)
        tk.Label(s_left, text="Snapshots & Backup em %APPDATA%\\PCBoost", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 10, "bold"), anchor="w").pack(fill="x")
        tk.Label(s_left, text="Todo perfil cria um snapshot versionado antes de aplicar. Reversão granular na aba Manutenção.", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(2, 0))

        s_btns = tk.Frame(safe, bg=THEME["card"])
        s_btns.pack(side="right")
        ShadcnButton(
            s_btns, "Ver Snapshots", lambda: (self.show_page("manutencao"), self.maint_tabs.select("snapshots")),
            variant="outline", size="sm", parent_bg=THEME["card"],
        ).pack(side="left", padx=(0, 8))
        ShadcnButton(s_btns, "Restaurar Padrões", self._action_restore_defaults, variant="secondary", size="sm", parent_bg=THEME["card"]).pack(side="left")

    # ------------------------------------------------------------------
    # Página 2: Modo Jogos & RAM (Liberar RAM | Auto-RAM ISLC | Auto-Boost)
    # ------------------------------------------------------------------
    def _build_page_jogos_ram(self) -> None:
        container = tk.Frame(self.content_area, bg=THEME["bg"])
        self.pages["jogos_ram"] = container

        self._page_header(
            container,
            "Modo Jogos & Memória RAM",
            "Enxugue RAM ociosa, automatize a limpeza estilo ISLC e configure o Game Auto-Boost.",
        )

        tab_wrap = tk.Frame(container, bg=THEME["bg"])
        tab_wrap.pack(fill="x", padx=28, pady=(0, 14))
        self.jogos_tabs = ShadcnSegmentedTabs(
            tab_wrap,
            [("ram", "Liberar RAM"), ("autoram", "Auto-RAM (ISLC)"), ("autoboost", "Auto-Boost Jogos")],
            on_change=self._switch_jogos_tab,
        )
        self.jogos_tabs.pack(anchor="w")

        self.jogos_host = tk.Frame(container, bg=THEME["bg"])
        self.jogos_host.pack(fill="both", expand=True)

        # Sub-aba 1: Liberar RAM
        sf_ram = ScrollableFrame(self.jogos_host)
        self.jogos_subpages["ram"] = sf_ram
        b_ram = sf_ram.inner

        self.impact_banner = tk.Frame(
            b_ram, bg=THEME["emerald_bg"], highlightbackground=THEME["emerald_border"], highlightthickness=1, padx=16, pady=10
        )
        self.impact_banner_lbl = tk.Label(
            self.impact_banner, text="", bg=THEME["emerald_bg"], fg=THEME["emerald_fg"], font=(self.font, 9, "bold"), anchor="w"
        )
        self.impact_banner_lbl.pack(fill="x")

        ctrl = ShadcnCard(b_ram)
        ctrl.pack(fill="x", padx=28, pady=(0, 14))
        self.ram_booster_summary = tk.Label(
            ctrl, text="Analisando aplicativos em execução...", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 10, "bold"), anchor="w"
        )
        self.ram_booster_summary.pack(fill="x")
        tk.Label(
            ctrl,
            text="Use 'Enxugar RAM Ociosa' para liberar memória sem fechar nada, ou feche apps pesados e reabra depois.",
            bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w",
        ).pack(fill="x", pady=(3, 12))

        btns = tk.Frame(ctrl, bg=THEME["card"])
        btns.pack(fill="x")
        ShadcnButton(btns, "Fechar Selecionados", self._action_close_ram_apps, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="left", padx=(0, 8))
        ShadcnButton(btns, "Enxugar RAM Ociosa", self._action_trim_idle_ram, variant="secondary", size="sm", parent_bg=THEME["card"]).pack(side="left", padx=(0, 8))
        self.reopen_work_btn = ShadcnButton(
            btns, "Reabrir Apps de Trabalho (0)", self._action_reopen_work_apps, variant="outline", size="sm", parent_bg=THEME["card"]
        )
        self.reopen_work_btn.pack(side="left")
        ShadcnButton(btns, "↻ Atualizar", self._refresh_ram_apps_ui, variant="ghost", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.ram_list_card = ShadcnCard(b_ram, padx=0, pady=4)
        self.ram_list_card.pack(fill="x", padx=28, pady=(0, 24))
        self.ram_apps_container = tk.Frame(self.ram_list_card, bg=THEME["card"])
        self.ram_apps_container.pack(fill="x")

        # Sub-aba 2: Auto-RAM estilo ISLC
        sf_ar = ScrollableFrame(self.jogos_host)
        self.jogos_subpages["autoram"] = sf_ar
        b_ar = sf_ar.inner

        ar_card = ShadcnCard(b_ar)
        ar_card.pack(fill="x", padx=28, pady=(0, 14))

        ar_hdr = tk.Frame(ar_card, bg=THEME["card"])
        ar_hdr.pack(fill="x", pady=(0, 10))
        ar_left = tk.Frame(ar_hdr, bg=THEME["card"])
        ar_left.pack(side="left", fill="x", expand=True)

        ar_t = tk.Frame(ar_left, bg=THEME["card"])
        ar_t.pack(fill="x")
        tk.Label(ar_t, text="Monitor Automático de RAM (estilo ISLC)", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 11, "bold")).pack(side="left")
        self.ar_badge = ShadcnBadge(ar_t, "Desativado", variant="default")
        self.ar_badge.pack(side="left", padx=(10, 0))
        tk.Label(
            ar_left,
            text="Ideal para PCs com 8–16 GB de RAM: enxuga memória ociosa automaticamente sempre que o uso ultrapassar o limite.",
            bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w",
        ).pack(fill="x", pady=(3, 0))

        self.ar_enabled_var = tk.BooleanVar(value=bool(self.auto_ram.config.get("enabled", False)))
        ShadcnSwitch(ar_hdr, self.ar_enabled_var, command=self._on_save_autoram_config, parent_bg=THEME["card"]).pack(side="right")

        Separator(ar_card).pack(fill="x", pady=(4, 12))

        cfg_row = tk.Frame(ar_card, bg=THEME["card"])
        cfg_row.pack(fill="x", pady=(0, 12))

        tk.Label(cfg_row, text="Limpar quando RAM passar de:", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9)).pack(side="left", padx=(0, 8))
        self.ar_thresh_var = tk.StringVar(value=f"{int(self.auto_ram.config.get('threshold_pct', 85))}%")
        cb_t = ttk.Combobox(
            cfg_row, textvariable=self.ar_thresh_var, values=("75%", "80%", "85%", "90%"),
            state="readonly", width=7, style="Shadcn.TCombobox", font=(self.font, 9),
        )
        cb_t.pack(side="left", padx=(0, 20))
        cb_t.bind("<<ComboboxSelected>>", lambda _e: self._on_save_autoram_config())

        tk.Label(cfg_row, text="Intervalo mínimo:", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9)).pack(side="left", padx=(0, 8))
        self.ar_cool_var = tk.StringVar(value=f"{int(self.auto_ram.config.get('cooldown_sec', 60))}s")
        cb_c = ttk.Combobox(
            cfg_row, textvariable=self.ar_cool_var, values=("30s", "60s", "120s", "300s"),
            state="readonly", width=7, style="Shadcn.TCombobox", font=(self.font, 9),
        )
        cb_c.pack(side="left")
        cb_c.bind("<<ComboboxSelected>>", lambda _e: self._on_save_autoram_config())

        ShadcnButton(cfg_row, "Enxugar Agora", self._action_trim_idle_ram, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.ar_stats_lbl = tk.Label(
            ar_card,
            text="Nesta sessão: 0 limpezas automáticas • 0 MB recuperados.",
            bg=THEME["muted_bg"],
            fg=THEME["muted_fg"],
            font=("Consolas", 9),
            anchor="w",
            padx=12,
            pady=8,
        )
        self.ar_stats_lbl.pack(fill="x")
        self._update_autoram_badge()

        # Sub-aba 3: Game Auto-Boost
        sf_ab = ScrollableFrame(self.jogos_host)
        self.jogos_subpages["autoboost"] = sf_ab
        b_ab = sf_ab.inner

        ab_card = ShadcnCard(b_ab)
        ab_card.pack(fill="x", padx=28, pady=(0, 14))

        ab_hdr = tk.Frame(ab_card, bg=THEME["card"])
        ab_hdr.pack(fill="x", pady=(0, 10))
        ab_left = tk.Frame(ab_hdr, bg=THEME["card"])
        ab_left.pack(side="left", fill="x", expand=True)

        t_line = tk.Frame(ab_left, bg=THEME["card"])
        t_line.pack(fill="x")
        tk.Label(t_line, text="Detector Automático de Jogos (Auto-Boost)", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 11, "bold")).pack(side="left")
        self.ab_state_badge = ShadcnBadge(t_line, "Desativado", variant="default")
        self.ab_state_badge.pack(side="left", padx=(10, 0))
        tk.Label(
            ab_left,
            text="Monitora processos a cada 3s via API Win32 nativa (~0% CPU). Aplica boost ao abrir e restaura ao sair.",
            bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w",
        ).pack(fill="x", pady=(3, 0))

        self.ab_enabled_var = tk.BooleanVar(value=bool(self.auto_boost.config.get("enabled", False)))
        ShadcnSwitch(ab_hdr, self.ab_enabled_var, command=self._on_toggle_autoboost_setting, parent_bg=THEME["card"]).pack(side="right")

        Separator(ab_card).pack(fill="x", pady=(4, 8))
        self.ab_opt_vars: Dict[str, tk.BooleanVar] = {}
        for key, label in (
            ("high_perf", "Alternar para Alto Desempenho ao abrir o jogo"),
            ("high_cpu_priority", "Elevar prioridade de CPU do jogo (HIGH_PRIORITY_CLASS)"),
            ("trim_idle_ram", "Enxugar RAM ociosa automaticamente ao detectar o jogo"),
            ("restore_on_exit", "Restaurar plano de energia original ao fechar o jogo"),
        ):
            row = tk.Frame(ab_card, bg=THEME["card"], pady=5)
            row.pack(fill="x")
            tk.Label(row, text=label, bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9)).pack(side="left")
            v = tk.BooleanVar(value=bool(self.auto_boost.config.get(key, True)))
            self.ab_opt_vars[key] = v
            ShadcnSwitch(row, v, command=self._on_toggle_autoboost_setting, parent_bg=THEME["card"]).pack(side="right")

        games_card = ShadcnCard(
            b_ab, title="Executáveis de Jogos Monitorados", description="Adicione o nome do .exe do seu jogo (ex.: cs2.exe, GTA5.exe)."
        )
        games_card.pack(fill="x", padx=28, pady=(0, 24))
        add_row = tk.Frame(games_card, bg=THEME["card"])
        add_row.pack(fill="x", pady=(0, 10))
        self.new_game_input = ShadcnInput(add_row, placeholder="Ex.: eldenring.exe", width=32)
        self.new_game_input.pack(side="left", padx=(0, 8))
        ShadcnButton(add_row, "Adicionar Jogo", self._action_add_watched_game, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="left")
        ShadcnButton(add_row, "Remover Selecionado", self._action_remove_watched_game, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.watched_games_tree = ttk.Treeview(games_card, columns=("exe",), show="headings", style="Shadcn.Treeview", height=7, selectmode="browse")
        self.watched_games_tree.heading("exe", text="Executável monitorado")
        self.watched_games_tree.column("exe", width=400, anchor="w")
        self.watched_games_tree.pack(fill="x")

        self._update_autoboost_badge()
        self._switch_jogos_tab("ram")

    def _switch_jogos_tab(self, key: str) -> None:
        for k, f in self.jogos_subpages.items():
            if k == key:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()
        if key == "autoboost":
            self._render_watched_games()

    # ------------------------------------------------------------------
    # Página 3: Limpeza & Disco (Segura | Cache de Apps | Mapa Pastas | Hibernação | Grandes)
    # ------------------------------------------------------------------
    def _build_page_limpeza(self) -> None:
        container = tk.Frame(self.content_area, bg=THEME["bg"])
        self.pages["limpeza"] = container

        self._page_header(
            container,
            "Limpeza & Espaço em Disco",
            "Limpeza do Windows, caches por aplicativo (BleachBit), mapa visual de pastas (TreeSize) e arquivos grandes.",
        )

        tab_wrap = tk.Frame(container, bg=THEME["bg"])
        tab_wrap.pack(fill="x", padx=28, pady=(0, 14))
        self.limpeza_tabs = ShadcnSegmentedTabs(
            tab_wrap,
            [
                ("segura", "Limpeza Segura"),
                ("apps", "Cache de Apps"),
                ("pastas", "Mapa de Pastas"),
                ("hibernacao", "Hibernação"),
                ("grandes", "Arquivos Grandes"),
            ],
            on_change=self._switch_limpeza_tab,
        )
        self.limpeza_tabs.pack(anchor="w")

        self.limpeza_host = tk.Frame(container, bg=THEME["bg"])
        self.limpeza_host.pack(fill="both", expand=True)

        # Sub-aba 1: Limpeza Segura
        sf1 = ScrollableFrame(self.limpeza_host)
        self.limpeza_subpages["segura"] = sf1
        b1 = sf1.inner

        act_card = ShadcnCard(b1, padx=18, pady=13)
        act_card.pack(fill="x", padx=28, pady=(0, 12))
        self.cleanup_summary_lbl = tk.Label(
            act_card, text="Clique em 'Analisar' para calcular o espaço recuperável antes de limpar.",
            bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold"), anchor="w",
        )
        self.cleanup_summary_lbl.pack(side="left", fill="x", expand=True)
        ShadcnButton(act_card, "Limpar Selecionados", self._action_run_cleanup, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="right")
        ShadcnButton(act_card, "Analisar Espaço", self._action_analyze_cleanup, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right", padx=(0, 8))

        list_card = ShadcnCard(b1, padx=0, pady=4)
        list_card.pack(fill="x", padx=28, pady=(0, 24))
        for idx, item in enumerate(CLEANUP_ITEMS):
            if idx > 0:
                Separator(list_card).pack(fill="x", padx=18)
            row = tk.Frame(list_card, bg=THEME["card"], padx=18, pady=12)
            row.pack(fill="x")
            var = tk.BooleanVar(value=item.default_checked)
            self.cleanup_vars[item.key] = var

            info = tk.Frame(row, bg=THEME["card"])
            info.pack(side="left", fill="x", expand=True, padx=(0, 16))
            t_row = tk.Frame(info, bg=THEME["card"])
            t_row.pack(fill="x")
            tk.Label(t_row, text=item.title, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold")).pack(side="left")
            if item.requires_admin:
                ShadcnBadge(t_row, "Admin", variant="warning").pack(side="left", padx=(8, 0))
            tk.Label(info, text=item.description, bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(2, 0))

            ShadcnSwitch(row, var, parent_bg=THEME["card"]).pack(side="right", padx=(14, 0))
            size_lbl = tk.Label(row, text="--", bg=THEME["card"], fg=THEME["muted_fg"], font=("Consolas", 9), width=12, anchor="e")
            size_lbl.pack(side="right")
            self.cleanup_size_labels[item.key] = size_lbl

        # Sub-aba 2: Cache por Aplicativo (estilo BleachBit)
        sf_apps = ScrollableFrame(self.limpeza_host)
        self.limpeza_subpages["apps"] = sf_apps
        b_apps = sf_apps.inner

        ac_bar = ShadcnCard(b_apps, padx=18, pady=13)
        ac_bar.pack(fill="x", padx=28, pady=(0, 12))
        self.app_cache_summary_lbl = tk.Label(
            ac_bar,
            text="Limpa apenas caches temporários de apps populares (nunca apaga logins, tokens ou jogos).",
            bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold"), anchor="w",
        )
        self.app_cache_summary_lbl.pack(side="left", fill="x", expand=True)
        ShadcnButton(ac_bar, "Limpar Apps", self._action_clean_app_caches, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="right")
        ShadcnButton(ac_bar, "Analisar Apps", self._action_analyze_app_caches, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right", padx=(0, 8))

        ac_list = ShadcnCard(b_apps, padx=0, pady=4)
        ac_list.pack(fill="x", padx=28, pady=(0, 24))
        for idx, spec in enumerate(APP_CACHE_SPECS):
            if idx > 0:
                Separator(ac_list).pack(fill="x", padx=18)
            row = tk.Frame(ac_list, bg=THEME["card"], padx=18, pady=12)
            row.pack(fill="x")
            var = tk.BooleanVar(value=spec.default_checked)
            self.app_cache_vars[spec.key] = var

            info = tk.Frame(row, bg=THEME["card"])
            info.pack(side="left", fill="x", expand=True, padx=(0, 16))
            tk.Label(info, text=spec.app_name, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold"), anchor="w").pack(fill="x")
            tk.Label(info, text=spec.description, bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(2, 0))

            ShadcnSwitch(row, var, parent_bg=THEME["card"]).pack(side="right", padx=(14, 0))
            sz_lbl = tk.Label(row, text="--", bg=THEME["card"], fg=THEME["muted_fg"], font=("Consolas", 9), width=14, anchor="e")
            sz_lbl.pack(side="right")
            self.app_cache_size_labels[spec.key] = sz_lbl

        # Sub-aba 3: Mapa Visual de Pastas Maiores (estilo TreeSize)
        sf_dir = ScrollableFrame(self.limpeza_host)
        self.limpeza_subpages["pastas"] = sf_dir
        b_dir = sf_dir.inner

        dir_bar = ShadcnCard(b_dir, padx=18, pady=13)
        dir_bar.pack(fill="x", padx=28, pady=(0, 12))

        d_top = tk.Frame(dir_bar, bg=THEME["card"])
        d_top.pack(fill="x")
        tk.Label(d_top, text="Analisar:", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9)).pack(side="left", padx=(0, 8))
        self.folder_target_var = tk.StringVar(value="Perfil do Usuário")
        cb_dir = ttk.Combobox(
            d_top,
            textvariable=self.folder_target_var,
            values=("Perfil do Usuário", "AppData\\Local", "AppData\\Roaming", "Disco C: (Raiz)"),
            state="readonly",
            width=20,
            style="Shadcn.TCombobox",
            font=(self.font, 9),
        )
        cb_dir.pack(side="left", padx=(0, 10))
        ShadcnButton(d_top, "Escanear Pastas", self._action_scan_folders, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="left", padx=(0, 8))
        ShadcnButton(d_top, "↑ Subir Pasta", self._action_folder_up, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="left")

        self.folder_path_lbl = tk.Label(
            dir_bar,
            text="Selecione um alvo e clique em 'Escanear Pastas' para ver o ranking visual do que ocupa espaço.",
            bg=THEME["card"], fg=THEME["subtle_fg"], font=("Consolas", 8), anchor="w",
        )
        self.folder_path_lbl.pack(fill="x", pady=(8, 0))

        self.folders_card = ShadcnCard(b_dir, padx=0, pady=4)
        self.folders_card.pack(fill="x", padx=28, pady=(0, 24))
        self.folders_container = tk.Frame(self.folders_card, bg=THEME["card"])
        self.folders_container.pack(fill="x")
        tk.Label(
            self.folders_container,
            text="Nenhuma varredura executada ainda.",
            bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 9), pady=22,
        ).pack()

        # Sub-aba 4: Hibernação
        hib_page = tk.Frame(self.limpeza_host, bg=THEME["bg"])
        self.limpeza_subpages["hibernacao"] = hib_page
        hib_card = ShadcnCard(
            hib_page,
            title="Arquivo de Hibernação (hiberfil.sys)",
            description="Usado apenas pelo recurso 'Hibernar'. O modo 'Suspender' continua funcionando normalmente sem ele.",
        )
        hib_card.pack(fill="x", padx=28, pady=(0, 16))
        st_row = tk.Frame(hib_card, bg=THEME["card"])
        st_row.pack(fill="x", pady=(4, 14))
        self.hib_badge = ShadcnBadge(st_row, "Verificando...", variant="default")
        self.hib_badge.pack(side="left")
        self.hib_status_lbl = tk.Label(st_row, text="", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9), anchor="w", padx=12)
        self.hib_status_lbl.pack(side="left", fill="x", expand=True)

        hib_btns = tk.Frame(hib_card, bg=THEME["card"])
        hib_btns.pack(anchor="w")
        ShadcnButton(
            hib_btns, "Desativar Hibernação (Liberar Espaço)", lambda: self._action_toggle_hibernation(False),
            variant="primary", size="sm", parent_bg=THEME["card"],
        ).pack(side="left", padx=(0, 8))
        ShadcnButton(
            hib_btns, "Reativar Hibernação", lambda: self._action_toggle_hibernation(True),
            variant="outline", size="sm", parent_bg=THEME["card"],
        ).pack(side="left")

        # Sub-aba 5: Arquivos Grandes
        big_page = tk.Frame(self.limpeza_host, bg=THEME["bg"])
        self.limpeza_subpages["grandes"] = big_page
        big_card = ShadcnCard(big_page)
        big_card.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        bh = tk.Frame(big_card, bg=THEME["card"])
        bh.pack(fill="x", pady=(0, 10))
        self.large_files_search = ShadcnInput(
            bh, placeholder="Filtrar arquivos...", on_change=lambda _: self._render_large_files_tree(), width=26
        )
        self.large_files_search.pack(side="left", padx=(0, 12))
        self.large_files_info = tk.Label(
            bh, text="Arquivos >= 50 MB e instaladores em Downloads.", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w"
        )
        self.large_files_info.pack(side="left", fill="x", expand=True)
        ShadcnButton(bh, "Procurar Arquivos", self._action_scan_large_files, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.large_files_tree = ttk.Treeview(
            big_card, columns=("size", "cat", "folder", "name"), show="headings", style="Shadcn.Treeview", selectmode="browse"
        )
        self.large_files_tree.heading("size", text="Tamanho")
        self.large_files_tree.heading("cat", text="Tipo")
        self.large_files_tree.heading("folder", text="Pasta")
        self.large_files_tree.heading("name", text="Arquivo")
        self.large_files_tree.column("size", width=95, anchor="e", stretch=False)
        self.large_files_tree.column("cat", width=115, anchor="center", stretch=False)
        self.large_files_tree.column("folder", width=130, anchor="w", stretch=False)
        self.large_files_tree.column("name", width=400, anchor="w")
        self.large_files_tree.pack(fill="both", expand=True, pady=(0, 12))

        bf = tk.Frame(big_card, bg=THEME["card"])
        bf.pack(fill="x")
        tk.Label(bf, text="Exclusões vão para a Lixeira do Windows (reversível).", bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 8)).pack(side="left")
        ShadcnButton(bf, "Mover para Lixeira", self._action_trash_large_file, variant="destructive", size="sm", parent_bg=THEME["card"]).pack(side="right")
        ShadcnButton(bf, "Abrir na Pasta", self._action_open_large_file_folder, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right", padx=(0, 8))

        self._switch_limpeza_tab("segura")

    def _switch_limpeza_tab(self, key: str) -> None:
        for k, f in self.limpeza_subpages.items():
            if k == key:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()
        if key == "hibernacao":
            self._refresh_hibernation_ui()

    # ------------------------------------------------------------------
    # Página 4: Otimizações (Jogos | Trabalho | Privacidade | Debloater | Energia)
    # ------------------------------------------------------------------
    def _build_page_otimizacoes(self) -> None:
        container = tk.Frame(self.content_area, bg=THEME["bg"])
        self.pages["otimizacoes"] = container

        self._page_header(
            container,
            "Otimizações, Privacidade & Debloater",
            "Alternâncias reversíveis para Jogos, Trabalho, Privacidade (ShutUp10++) e remoção segura de bloatware.",
        )

        tab_wrap = tk.Frame(container, bg=THEME["bg"])
        tab_wrap.pack(fill="x", padx=28, pady=(0, 14))
        self.otim_tabs = ShadcnSegmentedTabs(
            tab_wrap,
            [
                ("jogos", "Jogos"),
                ("geral", "Trabalho & Geral"),
                ("privacidade", "Privacidade"),
                ("debloat", "Debloater (Apps)"),
                ("energia", "Energia"),
            ],
            on_change=self._switch_otim_tab,
        )
        self.otim_tabs.pack(anchor="w")

        self.otim_host = tk.Frame(container, bg=THEME["bg"])
        self.otim_host.pack(fill="both", expand=True)

        for cat in ("jogos", "geral", "privacidade"):
            page = ScrollableFrame(self.otim_host)
            self.otim_subpages[cat] = page
            card = ShadcnCard(page.inner, padx=0, pady=4)
            card.pack(fill="x", padx=28, pady=(0, 24))

            specs = [s for s in TWEAK_SPECS if s.category == cat]
            for idx, spec in enumerate(specs):
                if idx > 0:
                    Separator(card).pack(fill="x", padx=18)
                row = tk.Frame(card, bg=THEME["card"], padx=18, pady=13)
                row.pack(fill="x")

                info = tk.Frame(row, bg=THEME["card"])
                info.pack(side="left", fill="x", expand=True, padx=(0, 18))
                t_row = tk.Frame(info, bg=THEME["card"])
                t_row.pack(fill="x")
                tk.Label(t_row, text=spec.title, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 10, "bold")).pack(side="left")
                if spec.requires_admin:
                    ShadcnBadge(t_row, "Admin", variant="warning").pack(side="left", padx=(8, 0))
                if spec.requires_reboot:
                    ShadcnBadge(t_row, "Reinício", variant="default").pack(side="left", padx=(6, 0))
                tk.Label(info, text=spec.description, bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(3, 0))

                var = tk.BooleanVar(value=False)
                self.tweak_vars[spec.key] = var
                ShadcnSwitch(row, var, command=lambda s=spec, v=var: self._on_toggle_tweak(s, v), parent_bg=THEME["card"]).pack(side="right")

        # Sub-aba Debloater UWP (estilo WinUtil)
        sf_deb = ScrollableFrame(self.otim_host)
        self.otim_subpages["debloat"] = sf_deb
        b_deb = sf_deb.inner

        deb_bar = ShadcnCard(b_deb, padx=18, pady=13)
        deb_bar.pack(fill="x", padx=28, pady=(0, 12))
        self.uwp_summary_lbl = tk.Label(
            deb_bar,
            text="Detecta apenas apps pré-instalados seguros para remover (nunca lista Store, Defender ou Xbox Gaming).",
            bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold"), anchor="w",
        )
        self.uwp_summary_lbl.pack(side="left", fill="x", expand=True)
        ShadcnButton(deb_bar, "Remover Selecionados", self._action_remove_uwp, variant="destructive", size="sm", parent_bg=THEME["card"]).pack(side="right")
        ShadcnButton(deb_bar, "Detectar Apps", self._action_scan_uwp, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="right", padx=(0, 8))

        self.uwp_card = ShadcnCard(b_deb, padx=0, pady=4)
        self.uwp_card.pack(fill="x", padx=28, pady=(0, 24))
        self.uwp_container = tk.Frame(self.uwp_card, bg=THEME["card"])
        self.uwp_container.pack(fill="x")
        tk.Label(
            self.uwp_container,
            text="Clique em 'Detectar Apps' para verificar quais apps pré-instalados estão no seu Windows.",
            bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 9), pady=22,
        ).pack()

        # Sub-aba Energia
        pwr_page = tk.Frame(self.otim_host, bg=THEME["bg"])
        self.otim_subpages["energia"] = pwr_page
        pwr_card = ShadcnCard(
            pwr_page,
            title="Plano de Energia do Windows",
            description="Use 'Equilibrado' no dia a dia e 'Alto Desempenho' durante jogos ou tarefas pesadas.",
        )
        pwr_card.pack(fill="x", padx=28, pady=(0, 20))
        ctrl = tk.Frame(pwr_card, bg=THEME["card"])
        ctrl.pack(fill="x", pady=(4, 0))
        self.power_combo = ttk.Combobox(ctrl, state="readonly", width=40, style="Shadcn.TCombobox", font=(self.font, 9))
        self.power_combo.pack(side="left")
        ShadcnButton(ctrl, "Aplicar Plano", self._action_apply_selected_power, variant="secondary", size="sm", parent_bg=THEME["card"]).pack(side="left", padx=(10, 8))
        ShadcnButton(ctrl, "Ativar Alto Desempenho", self._action_high_perf_plan, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="left")

        self._switch_otim_tab("jogos")

    def _switch_otim_tab(self, key: str) -> None:
        for k, f in self.otim_subpages.items():
            if k == key:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()

    # ------------------------------------------------------------------
    # Página 5: Inicialização & Processos
    # ------------------------------------------------------------------
    def _build_page_inicializacao(self) -> None:
        container = tk.Frame(self.content_area, bg=THEME["bg"])
        self.pages["inicializacao"] = container

        self._page_header(
            container,
            "Inicialização & Processos",
            "Gerencie programas no boot (HKCU/HKLM/Pasta/Tarefas) e monitore processos via Win32 nativo.",
        )

        tab_wrap = tk.Frame(container, bg=THEME["bg"])
        tab_wrap.pack(fill="x", padx=28, pady=(0, 14))
        ShadcnSegmentedTabs(
            tab_wrap, [("boot", "Programas no Boot"), ("ram", "Consumo de RAM")], on_change=self._switch_init_tab
        ).pack(anchor="w")

        self.init_host = tk.Frame(container, bg=THEME["bg"])
        self.init_host.pack(fill="both", expand=True)

        boot_page = tk.Frame(self.init_host, bg=THEME["bg"])
        self.init_subpages["boot"] = boot_page
        boot_card = ShadcnCard(boot_page)
        boot_card.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        b_top = tk.Frame(boot_card, bg=THEME["card"])
        b_top.pack(fill="x", pady=(0, 10))
        self.startup_search = ShadcnInput(
            b_top, placeholder="Buscar programa ou tarefa...", on_change=lambda _: self._render_startup_tree(), width=28
        )
        self.startup_search.pack(side="left", padx=(0, 10))

        self.startup_filter_var = tk.StringVar(value="Todos")
        filt = ttk.Combobox(
            b_top, textvariable=self.startup_filter_var, values=("Todos", "HKCU", "HKLM", "Pasta", "Tarefa"),
            state="readonly", width=11, style="Shadcn.TCombobox", font=(self.font, 9),
        )
        filt.pack(side="left")
        filt.bind("<<ComboboxSelected>>", lambda _e: self._render_startup_tree())
        ShadcnButton(b_top, "↻ Atualizar", self._refresh_startup_list_async, variant="ghost", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.startup_tree = ttk.Treeview(
            boot_card, columns=("source", "status", "name", "cmd"), show="headings", style="Shadcn.Treeview", selectmode="browse"
        )
        self.startup_tree.heading("source", text="Origem")
        self.startup_tree.heading("status", text="Status")
        self.startup_tree.heading("name", text="Programa / Tarefa")
        self.startup_tree.heading("cmd", text="Comando")
        self.startup_tree.column("source", width=78, anchor="center", stretch=False)
        self.startup_tree.column("status", width=95, anchor="center", stretch=False)
        self.startup_tree.column("name", width=220, anchor="w")
        self.startup_tree.column("cmd", width=360, anchor="w")
        self.startup_tree.pack(fill="both", expand=True, pady=(0, 12))

        b_foot = tk.Frame(boot_card, bg=THEME["card"])
        b_foot.pack(fill="x")
        ShadcnButton(b_foot, "Ativar / Desativar Selecionado", self._action_toggle_startup, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="left")
        tk.Label(b_foot, text="Itens desativados ficam salvos em backup para reativação imediata.", bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 8)).pack(side="right")

        ram_page = tk.Frame(self.init_host, bg=THEME["bg"])
        self.init_subpages["ram"] = ram_page
        ram_card = ShadcnCard(ram_page)
        ram_card.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        r_top = tk.Frame(ram_card, bg=THEME["card"])
        r_top.pack(fill="x", pady=(0, 10))
        self.proc_search = ShadcnInput(
            r_top, placeholder="Filtrar processo...", on_change=lambda _: self._render_proc_tree(), width=24
        )
        self.proc_search.pack(side="left", padx=(0, 14))
        self.group_procs_var = tk.BooleanVar(value=True)
        ShadcnSwitch(r_top, self.group_procs_var, command=self._refresh_process_list, parent_bg=THEME["card"]).pack(side="left")
        tk.Label(r_top, text="Agrupar por app", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9), padx=8).pack(side="left")
        ShadcnButton(r_top, "↻ Atualizar", self._refresh_process_list, variant="ghost", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.proc_tree = ttk.Treeview(
            ram_card, columns=("name", "info", "ram"), show="headings", style="Shadcn.Treeview", selectmode="browse"
        )
        self.proc_tree.heading("name", text="Aplicativo / Processo")
        self.proc_tree.heading("info", text="Instâncias / PID")
        self.proc_tree.heading("ram", text="Memória RAM")
        self.proc_tree.column("name", width=360, anchor="w")
        self.proc_tree.column("info", width=130, anchor="center", stretch=False)
        self.proc_tree.column("ram", width=130, anchor="e", stretch=False)
        self.proc_tree.pack(fill="both", expand=True, pady=(0, 12))

        r_foot = tk.Frame(ram_card, bg=THEME["card"])
        r_foot.pack(fill="x")
        ShadcnButton(r_foot, "Encerrar Selecionado", self._action_kill_process, variant="destructive", size="sm", parent_bg=THEME["card"]).pack(side="left")
        tk.Label(r_foot, text="Processos essenciais do Windows são protegidos contra encerramento acidental.", bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 8)).pack(side="right")

        self._switch_init_tab("boot")

    def _switch_init_tab(self, key: str) -> None:
        for k, f in self.init_subpages.items():
            if k == key:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()

    # ------------------------------------------------------------------
    # Página 6: Manutenção, Preferências de Bandeja, Snapshots, Winget e Log
    # ------------------------------------------------------------------
    def _build_page_manutencao(self) -> None:
        container = tk.Frame(self.content_area, bg=THEME["bg"])
        self.pages["manutencao"] = container

        self._page_header(
            container,
            "Manutenção, Snapshots & Atualizações",
            "Preferências de bandeja, ferramentas nativas, snapshots com Diff, exportação e winget.",
        )

        tab_wrap = tk.Frame(container, bg=THEME["bg"])
        tab_wrap.pack(fill="x", padx=28, pady=(0, 14))
        self.maint_tabs = ShadcnSegmentedTabs(
            tab_wrap,
            [
                ("ferramentas", "Ferramentas & App"),
                ("snapshots", "Snapshots & Perfil"),
                ("winget", "Atualizador (winget)"),
                ("log", "Log"),
            ],
            on_change=self._switch_maint_tab,
        )
        self.maint_tabs.pack(anchor="w")

        self.maint_host = tk.Frame(container, bg=THEME["bg"])
        self.maint_host.pack(fill="both", expand=True)

        # Sub-aba 1: Preferências do App (System Tray + Boot) + Ferramentas
        tools_page = ScrollableFrame(self.maint_host)
        self.maint_subpages["ferramentas"] = tools_page

        # Card Preferências de Bandeja & Inicialização
        pref_card = ShadcnCard(
            tools_page.inner,
            title="Bandeja do Sistema & Inicialização Automática",
            description="Mantenha o Game Auto-Boost e o Auto-RAM rodando discretamente perto do relógio.",
            padx=18,
            pady=14,
        )
        pref_card.pack(fill="x", padx=28, pady=(0, 12))

        r_tray = tk.Frame(pref_card, bg=THEME["card"], pady=4)
        r_tray.pack(fill="x")
        tk.Label(r_tray, text="Minimizar para a Bandeja do Sistema ao clicar em fechar (X)", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9)).pack(side="left")
        self.min_tray_var = tk.BooleanVar(value=bool(self.prefs.data.get("minimize_to_tray", True)))
        ShadcnSwitch(r_tray, self.min_tray_var, command=self._on_toggle_min_tray, parent_bg=THEME["card"]).pack(side="right")

        Separator(pref_card).pack(fill="x", pady=6)

        r_boot = tk.Frame(pref_card, bg=THEME["card"], pady=4)
        r_boot.pack(fill="x")
        tk.Label(r_boot, text="Iniciar PC Boost minimizado com o Windows", bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9)).pack(side="left")
        self.start_win_var = tk.BooleanVar(value=AppPreferences.is_start_with_windows_enabled())
        ShadcnSwitch(r_boot, self.start_win_var, command=self._on_toggle_start_with_windows, parent_bg=THEME["card"]).pack(side="right")

        grid = tk.Frame(tools_page.inner, bg=THEME["bg"])
        grid.pack(fill="x", padx=28, pady=(0, 24))
        grid.columnconfigure((0, 1), weight=1, uniform="tgrid")

        tools = [
            ("Ponto de Restauração", "Cria ponto seguro no Windows antes de alterações.", "Criar Ponto", "primary", self._action_restore_point, "Admin"),
            ("Otimizar SSD (TRIM)", "Executa TRIM na unidade C: para saúde e velocidade do SSD.", "Executar TRIM", "secondary", self._action_trim_ssd, "Admin"),
            ("Atalhos do Sistema", "Recria atalho com ícone na Área de Trabalho e Menu Iniciar.", "Criar Atalhos", "outline", self._action_create_shortcuts, None),
            ("Verificar Arquivos (SFC)", "Roda 'sfc /scannow' para corrigir arquivos do Windows.", "Executar SFC", "outline", lambda: self._action_sys_check("sfc"), "Admin"),
            ("Reparar Imagem (DISM)", "Executa DISM RestoreHealth na base do Windows.", "Executar DISM", "outline", lambda: self._action_sys_check("dism"), "Admin"),
            ("Restaurar Padrões", "Reverte Registro e Energia usando backup_config.json.", "Reverter Tudo", "secondary", self._action_restore_defaults, None),
        ]
        for idx, (title, desc, btn_txt, variant, cmd, badge_txt) in enumerate(tools):
            r, c = divmod(idx, 2)
            card = ShadcnCard(grid, padx=18, pady=14)
            card.grid(row=r, column=c, sticky="nsew", padx=(0 if c == 0 else 8, 8 if c == 0 else 0), pady=6)
            hdr = tk.Frame(card, bg=THEME["card"])
            hdr.pack(fill="x")
            tk.Label(hdr, text=title, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 10, "bold")).pack(side="left")
            if badge_txt:
                ShadcnBadge(hdr, badge_txt, variant="warning").pack(side="right")
            tk.Label(card, text=desc, bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), justify="left", wraplength=350, anchor="w").pack(fill="x", pady=(4, 12))
            ShadcnButton(card, btn_txt, cmd, variant=variant, size="sm", parent_bg=THEME["card"]).pack(anchor="w")

        # Sub-aba 2: Snapshots
        snap_page = tk.Frame(self.maint_host, bg=THEME["bg"])
        self.maint_subpages["snapshots"] = snap_page
        snap_card = ShadcnCard(snap_page)
        snap_card.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        s_top = tk.Frame(snap_card, bg=THEME["card"])
        s_top.pack(fill="x", pady=(0, 10))
        tk.Label(s_top, text="Snapshots salvos em %APPDATA%\\PCBoost", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9)).pack(side="left")
        ShadcnButton(s_top, "Criar Snapshot Agora", self._action_create_manual_snapshot, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.snapshots_tree = ttk.Treeview(
            snap_card, columns=("date", "label", "plan", "tweaks"), show="headings", style="Shadcn.Treeview", selectmode="browse"
        )
        self.snapshots_tree.heading("date", text="Data / Hora")
        self.snapshots_tree.heading("label", text="Descrição")
        self.snapshots_tree.heading("plan", text="Plano de Energia")
        self.snapshots_tree.heading("tweaks", text="Ajustes Ativos")
        self.snapshots_tree.column("date", width=155, anchor="center", stretch=False)
        self.snapshots_tree.column("label", width=260, anchor="w")
        self.snapshots_tree.column("plan", width=150, anchor="center", stretch=False)
        self.snapshots_tree.column("tweaks", width=110, anchor="center", stretch=False)
        self.snapshots_tree.pack(fill="both", expand=True, pady=(0, 12))

        s_foot = tk.Frame(snap_card, bg=THEME["card"])
        s_foot.pack(fill="x")
        ShadcnButton(s_foot, "Ver Diff / Restaurar", self._action_preview_restore_snapshot, variant="secondary", size="sm", parent_bg=THEME["card"]).pack(side="left", padx=(0, 8))
        ShadcnButton(s_foot, "Excluir", self._action_delete_snapshot, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="left")
        ShadcnButton(s_foot, "Importar Perfil (.json)", self._action_import_profile, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right")
        ShadcnButton(s_foot, "Exportar Perfil (.json)", self._action_export_profile, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right", padx=(0, 8))

        # Sub-aba 3: Winget
        wg_page = tk.Frame(self.maint_host, bg=THEME["bg"])
        self.maint_subpages["winget"] = wg_page
        wg_card = ShadcnCard(wg_page)
        wg_card.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        wg_top = tk.Frame(wg_card, bg=THEME["card"])
        wg_top.pack(fill="x", pady=(0, 10))
        self.winget_search = ShadcnInput(
            wg_top, placeholder="Filtrar programa...", on_change=lambda _: self._render_winget_tree(), width=24
        )
        self.winget_search.pack(side="left", padx=(0, 12))
        self.winget_status_lbl = tk.Label(wg_top, text="Clique em 'Verificar' para consultar winget.", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w")
        self.winget_status_lbl.pack(side="left", fill="x", expand=True)
        ShadcnButton(wg_top, "Verificar Atualizações", self._action_check_winget, variant="primary", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.winget_tree = ttk.Treeview(
            wg_card, columns=("name", "id", "cur", "new"), show="headings", style="Shadcn.Treeview", selectmode="browse"
        )
        self.winget_tree.heading("name", text="Programa")
        self.winget_tree.heading("id", text="Pacote (ID)")
        self.winget_tree.heading("cur", text="Instalada")
        self.winget_tree.heading("new", text="Disponível")
        self.winget_tree.column("name", width=250, anchor="w")
        self.winget_tree.column("id", width=230, anchor="w")
        self.winget_tree.column("cur", width=110, anchor="center", stretch=False)
        self.winget_tree.column("new", width=110, anchor="center", stretch=False)
        self.winget_tree.pack(fill="both", expand=True, pady=(0, 12))

        wg_foot = tk.Frame(wg_card, bg=THEME["card"])
        wg_foot.pack(fill="x")
        ShadcnButton(wg_foot, "Atualizar Selecionado", self._action_upgrade_winget_selected, variant="secondary", size="sm", parent_bg=THEME["card"]).pack(side="left", padx=(0, 8))
        ShadcnButton(wg_foot, "Atualizar Todos", self._action_upgrade_winget_all, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="left")

        # Sub-aba 4: Log
        log_page = tk.Frame(self.maint_host, bg=THEME["bg"])
        self.maint_subpages["log"] = log_page
        log_card = ShadcnCard(log_page)
        log_card.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        lh = tk.Frame(log_card, bg=THEME["card"])
        lh.pack(fill="x", pady=(0, 10))
        tk.Label(lh, text=f"Histórico gravado em {get_data_dir() / 'logs' / 'pc_boost.log'}", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8)).pack(side="left")
        ShadcnButton(lh, "Limpar Tela", self._clear_log, variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right")

        self.log_text = tk.Text(
            log_card, bg=THEME["bg"], fg=THEME["muted_fg"], insertbackground=THEME["fg"],
            highlightbackground=THEME["border"], highlightthickness=1, relief="flat", bd=0,
            padx=12, pady=10, font=("Consolas", 9), state="disabled", wrap="word",
        )
        self.log_text.pack(fill="both", expand=True)

        self._switch_maint_tab("ferramentas")

    def _switch_maint_tab(self, key: str) -> None:
        for k, f in self.maint_subpages.items():
            if k == key:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()
        if key == "snapshots":
            self._refresh_snapshots_tree()

    # ------------------------------------------------------------------
    # Logging & Async
    # ------------------------------------------------------------------
    def log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.logger.info(message)
        self.log_queue.put(f"[{ts}] {message}")

    def _clear_log(self) -> None:
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")

    def _poll_log_queue(self) -> None:
        if self._closing:
            return
        try:
            while True:
                line = self.log_queue.get_nowait()
                self.log_text.config(state="normal")
                self.log_text.insert("end", line + "\n")
                self.log_text.see("end")
                self.log_text.config(state="disabled")
                self.status_label.config(text=line)
        except queue.Empty:
            pass
        self._safe_after(150, self._poll_log_queue)

    def _run_async(
        self,
        status_text: str,
        worker: Callable[[], object],
        on_done: Optional[Callable[[object], None]] = None,
    ) -> None:
        if self.busy:
            messagebox.showinfo("Aguarde", "Já existe uma tarefa em andamento. Aguarde a conclusão.")
            return
        self.busy = True
        self.status_label.config(text=f"Executando: {status_text}...")

        def runner() -> None:
            result = None
            try:
                result = worker()
            except Exception as exc:
                self.log(f"[ERRO] {exc}")
            finally:
                def finish() -> None:
                    self.busy = False
                    if on_done and not self._closing:
                        on_done(result)

                self._safe_after(0, finish)

        threading.Thread(target=runner, daemon=True).start()

    # ------------------------------------------------------------------
    # Telemetria & Diagnóstico
    # ------------------------------------------------------------------
    def _schedule_metrics_refresh(self) -> None:
        if self._closing:
            return

        def fetch() -> None:
            metrics = self.monitor.get_metrics(record_history=True)
            _, plan_name = self.monitor.get_active_power_plan()
            cpu_hist = list(self.monitor.cpu_history)
            ram_hist = list(self.monitor.ram_history)

            def update_ui() -> None:
                if self._closing:
                    return
                self.cpu_card.update_metric(f"{metrics.cpu_percent:.0f}%", metrics.cpu_percent, "Utilização atual", history=cpu_hist)
                self.ram_card.update_metric(
                    f"{metrics.ram_percent:.0f}%",
                    metrics.ram_percent,
                    f"{metrics.ram_used_gb:.1f} / {metrics.ram_total_gb:.1f} GB",
                    history=ram_hist,
                )
                self.disk_card.update_metric(
                    f"{metrics.disk_free_gb:.1f} GB",
                    metrics.disk_percent,
                    f"Livres • {metrics.disk_percent:.0f}% de {metrics.disk_total_gb:.0f} GB",
                )
                self.plan_status_label.config(text=f"Energia: {plan_name}")

            self._safe_after(0, update_ui)

        threading.Thread(target=fetch, daemon=True).start()
        self._safe_after(2000, self._schedule_metrics_refresh)

    def _refresh_diagnostics_async(self) -> None:
        def worker() -> tuple:
            hw = self.monitor.get_hardware_profile()
            metrics = self.monitor.get_metrics(record_history=False)
            grouped = self.monitor.get_grouped_processes()
            startup = self.engine.list_startup_items(include_tasks=False)
            enabled_startup = sum(1 for s in startup if s.enabled)
            _, plan_name = self.monitor.get_active_power_plan()
            tips = self.monitor.generate_diagnostics(hw, metrics, grouped, enabled_startup, plan_name)
            return hw, tips

        def render(res: tuple) -> None:
            if self._closing:
                return
            hw, tips = res
            self.hw_profile = hw
            hib_str = f"Ativa ({format_bytes(hw.hibernation_bytes)})" if hw.hibernation_enabled else "Desativada"
            self.hw_summary_lbl.config(
                text=(
                    f"CPU   {hw.cpu_name} ({hw.cpu_threads} threads)\n"
                    f"GPU   {hw.gpu_name}\n"
                    f"MEM   {hw.ram_usable_gb:.1f} GB utilizáveis   •   DISCO  {hw.disk_model}\n"
                    f"SYS   {hw.windows_version}   •   HIBERNAÇÃO  {hib_str}"
                )
            )
            for child in self.diag_tips_container.winfo_children():
                child.destroy()

            badge_map = {"alto": ("Alto impacto", "danger"), "medio": ("Recomendado", "warning"), "info": ("Dica", "default")}
            for idx, tip in enumerate(tips):
                if idx > 0:
                    Separator(self.diag_tips_container).pack(fill="x", pady=2)
                b_text, b_var = badge_map.get(tip.severity, ("Dica", "default"))
                row = tk.Frame(self.diag_tips_container, bg=THEME["card"], pady=9)
                row.pack(fill="x")
                left = tk.Frame(row, bg=THEME["card"])
                left.pack(side="left", fill="x", expand=True, padx=(0, 12))
                t_line = tk.Frame(left, bg=THEME["card"])
                t_line.pack(fill="x")
                ShadcnBadge(t_line, b_text, variant=b_var).pack(side="left", padx=(0, 8))
                tk.Label(t_line, text=tip.title, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold")).pack(side="left")
                tk.Label(left, text=tip.detail, bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), justify="left", wraplength=580, anchor="w").pack(fill="x", pady=(4, 0))
                ShadcnButton(row, "Abrir →", lambda p=tip.target_page: self.show_page(p), variant="outline", size="sm", parent_bg=THEME["card"]).pack(side="right")

        def run() -> None:
            res = worker()
            self._safe_after(0, lambda: render(res))

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------------
    # Perfis Dry-Run, Auto-RAM (ISLC) & Game Auto-Boost
    # ------------------------------------------------------------------
    def _action_profile_preview(self, profile_key: str) -> None:
        diffs = self.engine.preview_profile_diff(profile_key)
        title = "Simulação: Modo Jogos" if profile_key == "gaming" else "Simulação: Modo Trabalho"
        dlg = DiffPreviewDialog(
            self.root,
            title=title,
            subtitle="Confira exatamente o que será alterado. Um snapshot automático será salvo antes.",
            diffs=diffs,
            confirm_label="Confirmar e Aplicar",
            on_confirm=lambda: self._execute_profile(profile_key),
        )
        apply_dark_titlebar(dlg)

    def _execute_profile(self, profile_key: str) -> None:
        label = "Modo Jogos" if profile_key == "gaming" else "Modo Trabalho"
        self._run_async(
            f"Aplicando {label}",
            lambda: self.engine.apply_profile(profile_key, log=self.log),
            on_done=lambda _: (
                self._sync_tweaks_and_power_ui(),
                self._refresh_diagnostics_async(),
                self._refresh_snapshots_tree(),
                messagebox.showinfo(label, f"{label} aplicado com sucesso (snapshot salvo automaticamente)."),
            ),
        )

    def _on_save_autoram_config(self) -> None:
        enabled = self.ar_enabled_var.get()
        thresh = int(self.ar_thresh_var.get().replace("%", "") or "85")
        cool = int(self.ar_cool_var.get().replace("s", "") or "60")
        self.auto_ram.config["enabled"] = enabled
        self.auto_ram.config["threshold_pct"] = thresh
        self.auto_ram.config["cooldown_sec"] = cool
        self.auto_ram.save_config()
        if enabled:
            self.auto_ram.start()
            self.log(f"[AUTO-RAM] Ativado (limite {thresh}%, intervalo {cool}s).")
        else:
            self.auto_ram.stop()
            self.log("[AUTO-RAM] Desativado.")
        self._update_autoram_badge()

    def _update_autoram_badge(self) -> None:
        if self.auto_ram.config.get("enabled"):
            t = int(self.auto_ram.config.get("threshold_pct", 85))
            self.ar_badge.set_style(f"Ativo (≥ {t}%)", variant="success")
        else:
            self.ar_badge.set_style("Desativado", variant="default")
        self.ar_stats_lbl.config(
            text=f"Nesta sessão: {self.auto_ram.session_trim_count} limpeza(s) automática(s) • {self.auto_ram.session_freed_mb:.0f} MB recuperados."
        )

    def _on_autoram_trimmed(self, before_p: float, after_p: float, freed_mb: float) -> None:
        self._update_autoram_badge()
        self._show_ram_impact(
            RamImpactReport("Auto-RAM (ISLC)", before_p, after_p, freed_mb, self.auto_ram.session_trim_count)
        )

    def _show_ram_impact(self, report: RamImpactReport) -> None:
        self.impact_banner_lbl.config(
            text=(
                f"✓  {report.action_label}: RAM {report.before_pct:.0f}% → {report.after_pct:.0f}%  "
                f"(+{report.freed_mb:.0f} MB recuperados • {report.affected_count} processo(s)/app(s))"
            )
        )
        if not self.impact_banner.winfo_ismapped():
            self.impact_banner.pack(fill="x", padx=28, pady=(0, 12), before=self.jogos_subpages["ram"].inner.winfo_children()[0])

    def _action_trim_idle_ram(self) -> None:
        def done(res: object) -> None:
            if isinstance(res, RamImpactReport):
                self._show_ram_impact(res)
                if self.current_page == "jogos_ram":
                    self._refresh_ram_apps_ui()
                messagebox.showinfo(
                    "RAM Ociosa Otimizada",
                    f"Memória RAM: {res.before_pct:.0f}% → {res.after_pct:.0f}%\n"
                    f"Recuperados: ~{res.freed_mb:.0f} MB em {res.affected_count} processos em segundo plano.",
                )

        self._run_async("Enxugando RAM ociosa", lambda: self.engine.trim_idle_ram(log=self.log), on_done=done)

    def _refresh_ram_apps_ui(self) -> None:
        saved_n = self.engine.get_saved_work_apps_count()
        self.reopen_work_btn.set_text(f"Reabrir Apps de Trabalho ({saved_n})")
        self.ram_booster_summary.config(text="Analisando aplicativos abertos...")

        def run() -> None:
            apps = self.engine.get_running_ram_apps()
            self._safe_after(0, lambda: self._render_ram_apps(apps))

        threading.Thread(target=run, daemon=True).start()

    def _render_ram_apps(self, apps: List[RamAppEntry]) -> None:
        if self._closing:
            return
        for child in self.ram_apps_container.winfo_children():
            child.destroy()
        self.ram_app_vars.clear()

        if not apps:
            self.ram_booster_summary.config(text="Nenhum aplicativo pesado aberto no momento.")
            tk.Label(self.ram_apps_container, text="Sua memória já está livre de navegadores e apps pesados.", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 9), pady=20).pack()
            return

        total_rec_mb = sum(a.memory_mb for a in apps if a.recommended)
        self.ram_booster_summary.config(
            text=f"{len(apps)} apps detectados • Recomendados somam ~{total_rec_mb:.0f} MB ({total_rec_mb / 1024:.2f} GB)"
        )
        for idx, app in enumerate(apps):
            if idx > 0:
                Separator(self.ram_apps_container).pack(fill="x", padx=18)
            row = tk.Frame(self.ram_apps_container, bg=THEME["card"], padx=18, pady=12)
            row.pack(fill="x")
            var = tk.BooleanVar(value=app.recommended)
            self.ram_app_vars[app.exe] = (var, app)

            info = tk.Frame(row, bg=THEME["card"])
            info.pack(side="left", fill="x", expand=True, padx=(0, 14))
            t_line = tk.Frame(info, bg=THEME["card"])
            t_line.pack(fill="x")
            tk.Label(t_line, text=app.label, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 10, "bold")).pack(side="left")
            if app.recommended:
                ShadcnBadge(t_line, "Recomendado", variant="default").pack(side="left", padx=(8, 0))
            sub = f"{app.exe} • {app.process_count} processo(s)" + (" • Reabertura disponível" if app.exe_path else "")
            tk.Label(info, text=sub, bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(2, 0))

            ShadcnSwitch(row, var, parent_bg=THEME["card"]).pack(side="right", padx=(14, 0))
            mem_var = "danger" if app.memory_mb >= 500 else ("warning" if app.memory_mb >= 200 else "default")
            ShadcnBadge(row, f"{app.memory_mb:.0f} MB", variant=mem_var).pack(side="right")

    def _action_close_ram_apps(self) -> None:
        selected = [app for var, app in self.ram_app_vars.values() if var.get()]
        if not selected:
            messagebox.showinfo("Modo Jogos", "Ative pelo menos um aplicativo para fechar.")
            return
        total_mb = sum(a.memory_mb for a in selected)
        if not messagebox.askyesno("Liberar RAM", f"Fechar {len(selected)} app(s) para liberar ~{total_mb:.0f} MB de RAM?"):
            return

        def done(res: object) -> None:
            if isinstance(res, RamImpactReport):
                self._show_ram_impact(res)
                self._refresh_ram_apps_ui()
                messagebox.showinfo("RAM Liberada", f"{res.affected_count} app(s) fechado(s).\nRAM: {res.before_pct:.0f}% → {res.after_pct:.0f}% (+{res.freed_mb:.0f} MB).")

        self._run_async("Fechando apps pesados", lambda: self.engine.close_apps_for_gaming(selected, log=self.log), on_done=done)

    def _action_reopen_work_apps(self) -> None:
        if self.engine.get_saved_work_apps_count() == 0:
            messagebox.showinfo("Reabrir Apps", "Não há aplicativos fechados salvos no momento.")
            return
        self._run_async(
            "Reabrindo apps de trabalho",
            lambda: self.engine.reopen_closed_work_apps(log=self.log),
            on_done=lambda res: (self._refresh_ram_apps_ui(), messagebox.showinfo("Apps", res[1] if isinstance(res, tuple) else "Concluído.")),
        )

    def _on_toggle_autoboost_setting(self) -> None:
        enabled = self.ab_enabled_var.get()
        self.auto_boost.config["enabled"] = enabled
        for k, v in self.ab_opt_vars.items():
            self.auto_boost.config[k] = v.get()
        self.auto_boost.save_config()
        if enabled:
            self.auto_boost.start()
            self.log("[AUTO-BOOST] Detector automático de jogos ativado.")
        else:
            self.auto_boost.stop()
            self.log("[AUTO-BOOST] Detector automático de jogos desativado.")
        self._update_autoboost_badge()

    def _on_autoboost_status(self, active_game: Optional[str]) -> None:
        self._update_autoboost_badge()

    def _update_autoboost_badge(self) -> None:
        if not self.auto_boost.config.get("enabled"):
            self.ab_state_badge.set_style("Desativado", variant="default")
            self.autoboost_status_lbl.config(text="")
        elif self.auto_boost.active_game:
            self.ab_state_badge.set_style(f"Boost ativo: {self.auto_boost.active_game}", variant="success")
            self.autoboost_status_lbl.config(text=f"⚡ Auto-Boost: {self.auto_boost.active_game}")
        else:
            self.ab_state_badge.set_style("Monitorando...", variant="success")
            self.autoboost_status_lbl.config(text="⚡ Auto-Boost pronto")

    def _render_watched_games(self) -> None:
        for row in self.watched_games_tree.get_children():
            self.watched_games_tree.delete(row)
        for g in self.auto_boost.get_games():
            self.watched_games_tree.insert("", "end", values=(g,))

    def _action_add_watched_game(self) -> None:
        val = self.new_game_input.get_value()
        if not val:
            return
        if self.auto_boost.add_game(val):
            self.new_game_input.clear()
            self._render_watched_games()
            self.log(f"[AUTO-BOOST] Jogo adicionado: {val}")
        else:
            messagebox.showinfo("Auto-Boost", "Este jogo já está na lista.")

    def _action_remove_watched_game(self) -> None:
        sel = self.watched_games_tree.selection()
        if not sel:
            return
        exe = str(self.watched_games_tree.item(sel[0], "values")[0])
        self.auto_boost.remove_game(exe)
        self._render_watched_games()

    # ------------------------------------------------------------------
    # Cache de Apps (BleachBit), Mapa de Pastas (TreeSize) & Debloater UWP
    # ------------------------------------------------------------------
    def _action_analyze_app_caches(self) -> None:
        self.app_cache_summary_lbl.config(text="Analisando caches de aplicativos instalados...")

        def done(reports: object) -> None:
            if not isinstance(reports, list):
                return
            total_b = 0
            detected = 0
            for rep in reports:
                assert isinstance(rep, AppCacheReport)
                lbl = self.app_cache_size_labels.get(rep.spec.key)
                if not rep.installed:
                    if lbl:
                        lbl.config(text="Não detectado", fg=THEME["subtle_fg"])
                else:
                    detected += 1
                    if lbl:
                        lbl.config(text=format_bytes(rep.size_bytes), fg=THEME["fg"] if rep.size_bytes > 0 else THEME["subtle_fg"])
                    if self.app_cache_vars[rep.spec.key].get():
                        total_b += rep.size_bytes
            self.app_cache_summary_lbl.config(
                text=f"{detected} app(s) detectado(s) • Estimativa nos selecionados: {format_bytes(total_b)}."
            )
            self.log(f"[INFO] Cache de Apps: {format_bytes(total_b)} recuperáveis em {detected} apps.")

        self._run_async("Analisando caches de aplicativos", self.app_cache_cleaner.analyze_all, on_done=done)

    def _action_clean_app_caches(self) -> None:
        selected = [k for k, v in self.app_cache_vars.items() if v.get()]
        if not selected:
            messagebox.showinfo("Cache de Apps", "Ative pelo menos um aplicativo.")
            return

        def done(res: object) -> None:
            if isinstance(res, tuple):
                freed, cnt = res
                self.app_cache_summary_lbl.config(text=f"Concluído: {format_bytes(freed)} liberados ({cnt} arquivos).")
                for k in selected:
                    if k in self.app_cache_size_labels:
                        self.app_cache_size_labels[k].config(text="Limpo", fg=THEME["emerald_fg"])
                messagebox.showinfo("Cache de Apps", f"Liberados {format_bytes(freed)} ({cnt} arquivos).")

        self._run_async(
            "Limpando caches de aplicativos",
            lambda: self.app_cache_cleaner.clean_selected(selected, log=self.log),
            on_done=done,
        )

    def _resolve_folder_target(self) -> Path:
        sel = self.folder_target_var.get()
        if sel == "AppData\\Local":
            return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        if sel == "AppData\\Roaming":
            return Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        if sel == "Disco C: (Raiz)":
            return Path(os.environ.get("SystemDrive", "C:") + "\\")
        return Path.home()

    def _action_scan_folders(self, custom_path: Optional[Path] = None) -> None:
        target = custom_path or self._resolve_folder_target()
        self.current_folder_scan_path = target
        self.folder_path_lbl.config(text=f"Escaneando {target} (aguarde)...")

        def done(res: object) -> None:
            if not isinstance(res, tuple):
                return
            total_b, entries = res
            self.folder_path_lbl.config(text=f"{target}   •   Total mapeado: {format_bytes(total_b)}")
            self._render_folder_bars(entries)
            self.log(f"[INFO] Mapa de Pastas ({target}): {format_bytes(total_b)} mapeados.")

        self._run_async(
            f"Mapeando pastas em {target}",
            lambda: DiskFolderAnalyzer.scan_directory(target, top_n=18),
            on_done=done,
        )

    def _action_folder_up(self) -> None:
        parent = self.current_folder_scan_path.parent
        if parent != self.current_folder_scan_path and parent.exists():
            self._action_scan_folders(custom_path=parent)

    def _render_folder_bars(self, entries: List[FolderSizeEntry]) -> None:
        for child in self.folders_container.winfo_children():
            child.destroy()
        if not entries:
            tk.Label(self.folders_container, text="Nenhuma subpasta com arquivos acessíveis.", bg=THEME["card"], fg=THEME["subtle_fg"], font=(self.font, 9), pady=20).pack()
            return

        for idx, entry in enumerate(entries):
            if idx > 0:
                Separator(self.folders_container).pack(fill="x", padx=18)
            row = tk.Frame(self.folders_container, bg=THEME["card"], padx=18, pady=10)
            row.pack(fill="x")

            top = tk.Frame(row, bg=THEME["card"])
            top.pack(fill="x", pady=(0, 6))
            tk.Label(top, text=entry.name, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold"), anchor="w").pack(side="left")

            btns = tk.Frame(top, bg=THEME["card"])
            btns.pack(side="right")
            tk.Label(
                btns, text=f"{format_bytes(entry.size_bytes)}  ({entry.percent:.1f}%)",
                bg=THEME["card"], fg=THEME["muted_fg"], font=("Consolas", 9), padx=10,
            ).pack(side="left")

            is_sub = entry.name != "(Arquivos na raiz)"
            if is_sub:
                ShadcnButton(
                    btns, "Explorar", lambda p=Path(entry.path): self._action_scan_folders(custom_path=p),
                    variant="outline", size="sm", parent_bg=THEME["card"],
                ).pack(side="left", padx=(0, 6))
            ShadcnButton(
                btns, "Pasta", lambda p=entry.path: open_in_explorer(p),
                variant="ghost", size="sm", parent_bg=THEME["card"],
            ).pack(side="left")

            bar = ShadcnProgress(row, parent_bg=THEME["card"])
            bar.pack(fill="x")
            bar.set_value(entry.percent)

    def _action_scan_uwp(self) -> None:
        self.uwp_summary_lbl.config(text="Escaneando apps pré-instalados do Windows...")

        def done(items: object) -> None:
            if not isinstance(items, list):
                return
            for child in self.uwp_container.winfo_children():
                child.destroy()
            self.uwp_vars.clear()

            if not items:
                self.uwp_summary_lbl.config(text="Nenhum app pré-instalado da lista de bloatware encontrado!")
                tk.Label(self.uwp_container, text="Seu Windows já está limpo dos apps pré-instalados comuns.", bg=THEME["card"], fg=THEME["emerald_fg"], font=(self.font, 9), pady=22).pack()
                return

            self.uwp_summary_lbl.config(text=f"{len(items)} app(s) pré-instalado(s) encontrado(s). Marque os que deseja remover:")
            for idx, entry in enumerate(items):
                assert isinstance(entry, UwpAppEntry)
                if idx > 0:
                    Separator(self.uwp_container).pack(fill="x", padx=18)
                row = tk.Frame(self.uwp_container, bg=THEME["card"], padx=18, pady=11)
                row.pack(fill="x")
                var = tk.BooleanVar(value=False)
                self.uwp_vars[entry.package_name] = (var, entry)

                info = tk.Frame(row, bg=THEME["card"])
                info.pack(side="left", fill="x", expand=True, padx=(0, 14))
                tk.Label(info, text=entry.friendly_name, bg=THEME["card"], fg=THEME["fg"], font=(self.font, 9, "bold"), anchor="w").pack(fill="x")
                tk.Label(info, text=f"{entry.description} ({entry.package_name})", bg=THEME["card"], fg=THEME["muted_fg"], font=(self.font, 8), anchor="w").pack(fill="x", pady=(2, 0))
                ShadcnSwitch(row, var, parent_bg=THEME["card"]).pack(side="right")

        self._run_async("Detectando apps UWP pré-instalados", UwpDebloater.list_installed_bloatware, on_done=done)

    def _action_remove_uwp(self) -> None:
        selected = [entry for var, entry in self.uwp_vars.values() if var.get()]
        if not selected:
            messagebox.showinfo("Debloater", "Marque pelo menos um app para remover.")
            return
        names = ", ".join(e.friendly_name for e in selected[:6])
        if not messagebox.askyesno(
            "Remover Apps Pré-instalados",
            f"Remover {len(selected)} app(s) ({names})?\n\nVocê pode reinstalar qualquer um deles depois pela Microsoft Store.",
        ):
            return

        def done(res: object) -> None:
            if isinstance(res, tuple):
                rem, fail = res
                messagebox.showinfo("Debloater", f"{rem} app(s) removido(s), {fail} falha(s).")
                self._action_scan_uwp()

        self._run_async("Removendo apps selecionados", lambda: UwpDebloater.remove_packages(selected, log=self.log), on_done=done)

    # ------------------------------------------------------------------
    # Preferências Bandeja & Inicialização do App
    # ------------------------------------------------------------------
    def _on_toggle_min_tray(self) -> None:
        self.prefs.data["minimize_to_tray"] = self.min_tray_var.get()
        self.prefs.save()
        estado = "ativada" if self.min_tray_var.get() else "desativada"
        self.log(f"[OK] Minimizar para bandeja ao fechar: {estado}.")

    def _on_toggle_start_with_windows(self) -> None:
        desired = self.start_win_var.get()
        ok, msg = AppPreferences.set_start_with_windows(desired)
        if not ok:
            self.start_win_var.set(not desired)
            messagebox.showwarning("Inicialização", msg)
        else:
            self.log(f"[OK] {msg}")

    # ------------------------------------------------------------------
    # Hibernação, Limpeza Segura, Arquivos Grandes, Tweaks, Boot, Winget, Snapshots
    # ------------------------------------------------------------------
    def _refresh_hibernation_ui(self) -> None:
        on, size_b = get_hibernation_status()
        if on:
            self.hib_badge.set_style(f"Ativa • {format_bytes(size_b)}", variant="warning")
            self.hib_status_lbl.config(text="Ocupando espaço em C:. Desativar libera esse espaço imediatamente (Admin).")
        else:
            self.hib_badge.set_style("Desativada", variant="success")
            self.hib_status_lbl.config(text="O arquivo C:\\hiberfil.sys não está ocupando espaço em disco.")

    def _action_toggle_hibernation(self, enable: bool) -> None:
        if not enable:
            if not messagebox.askyesno("Desativar Hibernação", "Remover C:\\hiberfil.sys para liberar espaço? 'Suspender' continua funcionando."):
                return
        self._run_async(
            "Alterando hibernação",
            lambda: self.engine.set_hibernation(enable, log=self.log),
            on_done=lambda res: (
                self._refresh_hibernation_ui(),
                self._refresh_diagnostics_async(),
                messagebox.showinfo("Hibernação", res[1] if isinstance(res, tuple) else "Concluído."),
            ),
        )

    def _action_scan_large_files(self) -> None:
        self.large_files_info.config(text="Procurando arquivos grandes e instaladores...")

        def done(files: object) -> None:
            if not isinstance(files, list):
                return
            self.large_files_cache = files
            self._render_large_files_tree()
            total_b = sum(f.size_bytes for f in files)
            self.large_files_info.config(text=f"{len(files)} itens somando {format_bytes(total_b)}.")

        self._run_async("Procurando arquivos grandes", lambda: self.engine.scan_large_files(min_size_mb=50, limit=60), on_done=done)

    def _render_large_files_tree(self) -> None:
        for row in self.large_files_tree.get_children():
            self.large_files_tree.delete(row)
        self.large_files_by_iid.clear()
        q = self.large_files_search.get_value().lower()
        for f in self.large_files_cache:
            if q and q not in f.name.lower() and q not in f.folder.lower() and q not in f.category.lower():
                continue
            iid = self.large_files_tree.insert("", "end", values=(format_bytes(f.size_bytes), f.category, f.folder, f.name))
            self.large_files_by_iid[iid] = f

    def _action_open_large_file_folder(self) -> None:
        sel = self.large_files_tree.selection()
        if sel and sel[0] in self.large_files_by_iid:
            open_in_explorer(self.large_files_by_iid[sel[0]].path)

    def _action_trash_large_file(self) -> None:
        sel = self.large_files_tree.selection()
        if not sel or sel[0] not in self.large_files_by_iid:
            return
        entry = self.large_files_by_iid[sel[0]]
        if not messagebox.askyesno("Mover para Lixeira", f"Mover '{entry.name}' ({format_bytes(entry.size_bytes)}) para a Lixeira?"):
            return
        ok, msg = send_to_recycle_bin(entry.path)
        self.log(f"[{'OK' if ok else 'ERRO'}] {msg}")
        if ok:
            self.large_files_cache = [x for x in self.large_files_cache if x.path != entry.path]
            self._render_large_files_tree()
        else:
            messagebox.showwarning("Erro", msg)

    def _action_analyze_cleanup(self) -> None:
        keys = list(self.cleanup_vars.keys())
        self.cleanup_summary_lbl.config(text="Analisando pastas temporárias e caches...")

        def done(report: object) -> None:
            if not isinstance(report, dict):
                return
            total_b = 0
            total_c = 0
            for k, (b, c) in report.items():
                lbl = self.cleanup_size_labels.get(k)
                if k == "dns_cache":
                    if lbl:
                        lbl.config(text="Rede", fg=THEME["muted_fg"])
                elif k == "recycle_bin":
                    if lbl:
                        lbl.config(text="Lixeira", fg=THEME["muted_fg"])
                else:
                    if lbl:
                        lbl.config(text=format_bytes(b), fg=THEME["fg"] if b > 0 else THEME["subtle_fg"])
                    if self.cleanup_vars[k].get():
                        total_b += b
                        total_c += c
            self.cleanup_summary_lbl.config(text=f"Estimativa nos itens ativos: {format_bytes(total_b)} ({total_c} arquivos).")

        self._run_async("Analisando temporários", lambda: self.engine.analyze_cleanup(keys), on_done=done)

    def _action_run_cleanup(self) -> None:
        selected = [k for k, v in self.cleanup_vars.items() if v.get()]
        if not selected:
            messagebox.showinfo("Limpeza", "Ative pelo menos um item.")
            return
        if "recycle_bin" in selected and not messagebox.askyesno("Confirmar Lixeira", "Esvaziar a Lixeira permanentemente?"):
            return

        def done(res: object) -> None:
            if isinstance(res, tuple):
                freed, files = res
                self.cleanup_summary_lbl.config(text=f"Concluído: {format_bytes(freed)} liberados ({files} itens).")
                for k in selected:
                    if k not in ("dns_cache", "recycle_bin") and k in self.cleanup_size_labels:
                        self.cleanup_size_labels[k].config(text="Limpo", fg=THEME["emerald_fg"])
                messagebox.showinfo("Limpeza Concluída", f"Liberados {format_bytes(freed)} ({files} arquivos).")

        self._run_async("Executando limpeza segura", lambda: self.engine.run_cleanup(selected, log=self.log), on_done=done)

    def _sync_tweaks_and_power_ui(self) -> None:
        for spec in TWEAK_SPECS:
            var = self.tweak_vars.get(spec.key)
            if var is not None:
                var.set(self.engine.get_tweak_state(spec))

        plans = self.engine.list_power_plans()
        self.power_plan_map.clear()
        labels: List[str] = []
        active_label = ""
        for p in plans:
            lbl = p.name if p.name not in self.power_plan_map else f"{p.name} ({p.guid[:8]})"
            self.power_plan_map[lbl] = p.guid
            labels.append(lbl)
            if p.active:
                active_label = lbl
        self.power_combo["values"] = labels
        if active_label:
            self.power_combo.set(active_label)
        elif labels:
            self.power_combo.current(0)

    def _on_toggle_tweak(self, spec: TweakSpec, var: tk.BooleanVar) -> None:
        desired = var.get()
        ok, msg = self.engine.set_tweak(spec, desired, log=self.log)
        if not ok:
            var.set(not desired)
            messagebox.showwarning("Atenção", msg)

    def _action_apply_selected_power(self) -> None:
        guid = self.power_plan_map.get(self.power_combo.get())
        if not guid:
            return
        ok, msg = self.engine.set_power_plan(guid)
        self.log(f"[{'OK' if ok else 'ERRO'}] {msg}")
        if not ok:
            messagebox.showwarning("Plano de Energia", msg)
        else:
            self._sync_tweaks_and_power_ui()

    def _action_high_perf_plan(self) -> None:
        _, msg = self.engine.activate_high_performance_plan(log=self.log)
        self._sync_tweaks_and_power_ui()
        messagebox.showinfo("Plano de Energia", msg)

    def _refresh_startup_list_async(self) -> None:
        def run() -> None:
            entries = self.engine.list_startup_items(include_tasks=True)
            self._safe_after(0, lambda: self._set_startup_entries(entries))

        threading.Thread(target=run, daemon=True).start()

    def _set_startup_entries(self, entries: List[StartupEntry]) -> None:
        if self._closing:
            return
        self.startup_entries_cache = entries
        self._render_startup_tree()

    def _render_startup_tree(self) -> None:
        for row in self.startup_tree.get_children():
            self.startup_tree.delete(row)
        self.startup_entries_by_iid.clear()
        filt = self.startup_filter_var.get()
        q = self.startup_search.get_value().lower()
        for entry in self.startup_entries_cache:
            if filt != "Todos" and entry.source != filt:
                continue
            if q and q not in entry.name.lower() and q not in entry.command.lower():
                continue
            status = "Ativo" if entry.enabled else "Desativado"
            iid = self.startup_tree.insert("", "end", values=(entry.source, status, entry.name, entry.command))
            self.startup_entries_by_iid[iid] = entry

    def _action_toggle_startup(self) -> None:
        sel = self.startup_tree.selection()
        if not sel or sel[0] not in self.startup_entries_by_iid:
            return
        entry = self.startup_entries_by_iid[sel[0]]
        ok, msg = self.engine.toggle_startup_entry(entry, enable=(not entry.enabled), log=self.log)
        if not ok:
            messagebox.showwarning("Inicialização", msg)
        self._refresh_startup_list_async()

    def _refresh_process_list(self) -> None:
        grouped_mode = self.group_procs_var.get()

        def run() -> None:
            if grouped_mode:
                data = sorted(self.monitor.get_grouped_processes().values(), key=lambda g: g.memory_mb, reverse=True)[:50]
                rows = [(g.name, f"{g.count} proc(s)", f"{g.memory_mb:.1f} MB") for g in data]
            else:
                data = self.monitor.get_top_processes(limit=50)
                rows = [(p.name, f"PID {p.pid}", f"{p.memory_mb:.1f} MB") for p in data]
            self._safe_after(0, lambda: self._set_proc_cache(rows))

        threading.Thread(target=run, daemon=True).start()

    def _set_proc_cache(self, rows: List[tuple[str, str, str]]) -> None:
        if self._closing:
            return
        self.proc_cache = rows
        self._render_proc_tree()

    def _render_proc_tree(self) -> None:
        for row in self.proc_tree.get_children():
            self.proc_tree.delete(row)
        q = self.proc_search.get_value().lower()
        for name, info_s, ram_s in self.proc_cache:
            if q and q not in name.lower():
                continue
            self.proc_tree.insert("", "end", values=(name, info_s, ram_s))

    def _action_kill_process(self) -> None:
        sel = self.proc_tree.selection()
        if not sel:
            return
        name, info_str, ram_str = self.proc_tree.item(sel[0], "values")
        if str(info_str).startswith("PID "):
            pid = int(str(info_str).replace("PID ", ""))
            if not messagebox.askyesno("Encerrar", f"Encerrar '{name}' (PID {pid}, {ram_str})?"):
                return
            ok, msg = self.engine.terminate_process(pid, str(name), log=self.log)
        else:
            if not messagebox.askyesno("Encerrar", f"Encerrar todos os processos de '{name}' ({info_str}, {ram_str})?"):
                return
            rep = self.engine.close_apps_for_gaming(
                [RamAppEntry(exe=str(name), label=str(name), memory_mb=0.0, process_count=1, exe_path="", recommended=False)],
                log=self.log,
            )
            ok = rep.affected_count > 0
            msg = f"'{name}' encerrado." if ok else f"Não foi possível encerrar '{name}'."
        if not ok:
            messagebox.showwarning("Encerrar", msg)
        self._refresh_process_list()

    def _refresh_snapshots_tree(self) -> None:
        for row in self.snapshots_tree.get_children():
            self.snapshots_tree.delete(row)
        self.snapshots_by_iid.clear()
        for snap in self.engine.snapshots.list_snapshots():
            active_cnt = sum(1 for v in snap.tweak_states.values() if v)
            iid = self.snapshots_tree.insert(
                "", "end", values=(snap.created_at, snap.label, snap.power_plan_name, f"{active_cnt} ativos")
            )
            self.snapshots_by_iid[iid] = snap

    def _action_create_manual_snapshot(self) -> None:
        self.engine.create_snapshot("Snapshot Manual", log=self.log)
        self._refresh_snapshots_tree()
        messagebox.showinfo("Snapshot", "Snapshot do estado atual salvo com sucesso!")

    def _action_preview_restore_snapshot(self) -> None:
        sel = self.snapshots_tree.selection()
        if not sel or sel[0] not in self.snapshots_by_iid:
            messagebox.showinfo("Snapshots", "Selecione um snapshot na lista.")
            return
        snap = self.snapshots_by_iid[sel[0]]
        diffs = self.engine.diff_against_snapshot(snap)
        dlg = DiffPreviewDialog(
            self.root,
            title=f"Restaurar Snapshot: {snap.label}",
            subtitle=f"Salvo em {snap.created_at}. Veja as diferenças antes de restaurar.",
            diffs=diffs,
            confirm_label="Restaurar Snapshot",
            on_confirm=lambda: self._run_async(
                "Restaurando snapshot",
                lambda: self.engine.restore_snapshot(snap, log=self.log),
                on_done=lambda res: (
                    self._sync_tweaks_and_power_ui(),
                    messagebox.showinfo("Snapshot", res[1] if isinstance(res, tuple) else "Concluído."),
                ),
            ),
        )
        apply_dark_titlebar(dlg)

    def _action_delete_snapshot(self) -> None:
        sel = self.snapshots_tree.selection()
        if sel and sel[0] in self.snapshots_by_iid:
            snap = self.snapshots_by_iid[sel[0]]
            if messagebox.askyesno("Excluir Snapshot", f"Remover snapshot '{snap.label}'?"):
                self.engine.snapshots.delete_snapshot(snap.id)
                self._refresh_snapshots_tree()

    def _action_export_profile(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Exportar Perfil PC Boost", defaultextension=".json", initialfile="meu_perfil_pc_boost.json", filetypes=[("JSON", "*.json")]
        )
        if not path:
            return
        ok, msg = self.engine.export_profile_json(Path(path), self.auto_boost.get_games())
        self.log(f"[{'OK' if ok else 'ERRO'}] {msg}")
        messagebox.showinfo("Exportar Perfil", msg)

    def _action_import_profile(self) -> None:
        path = filedialog.askopenfilename(title="Importar Perfil PC Boost", filetypes=[("JSON", "*.json")])
        if not path:
            return
        ok, msg, games = self.engine.import_profile_json(Path(path), log=self.log)
        if ok and games is not None:
            self.auto_boost.set_games(games)
            self._render_watched_games()
        self._sync_tweaks_and_power_ui()
        self._refresh_snapshots_tree()
        messagebox.showinfo("Importar Perfil", msg)

    def _action_create_shortcuts(self) -> None:
        ok, created = create_windows_shortcuts(desktop=True, start_menu=True)
        if ok:
            self.log("[OK] Atalhos recriados.")
            messagebox.showinfo("Atalhos", "Atalhos criados em:\n• " + "\n• ".join(created))
        else:
            messagebox.showwarning("Atalhos", "Não foi possível criar os atalhos.")

    def _action_check_winget(self) -> None:
        self.winget_status_lbl.config(text="Consultando winget...")

        def done(res: object) -> None:
            if not isinstance(res, tuple):
                return
            ok, items, msg = res
            self.winget_items_cache = items
            self._render_winget_tree()
            self.winget_status_lbl.config(text=msg)
            self.log(f"[{'OK' if ok else 'AVISO'}] winget: {msg}")

        self._run_async("Verificando atualizações (winget)", self.engine.list_winget_upgrades, on_done=done)

    def _render_winget_tree(self) -> None:
        for row in self.winget_tree.get_children():
            self.winget_tree.delete(row)
        self.winget_items_by_iid.clear()
        q = self.winget_search.get_value().lower()
        for item in self.winget_items_cache:
            if q and q not in item.name.lower() and q not in item.pkg_id.lower():
                continue
            iid = self.winget_tree.insert("", "end", values=(item.name, item.pkg_id, item.current_version, item.available_version))
            self.winget_items_by_iid[iid] = item

    def _action_upgrade_winget_selected(self) -> None:
        sel = self.winget_tree.selection()
        if not sel or sel[0] not in self.winget_items_by_iid:
            return
        item = self.winget_items_by_iid[sel[0]]
        if not messagebox.askyesno("Atualizar Programa", f"Atualizar '{item.name}' ({item.current_version} → {item.available_version})?"):
            return
        self._run_async(
            f"Atualizando {item.name}",
            lambda: self.engine.run_winget_upgrade(pkg_id=item.pkg_id, log=self.log),
            on_done=lambda res: (messagebox.showinfo("winget", res[1] if isinstance(res, tuple) else "Concluído."), self._action_check_winget()),
        )

    def _action_upgrade_winget_all(self) -> None:
        if not messagebox.askyesno("Atualizar Todos", "Atualizar todos os programas desatualizados via winget?"):
            return
        self._run_async(
            "Atualizando todos os programas",
            lambda: self.engine.run_winget_upgrade(pkg_id=None, log=self.log),
            on_done=lambda res: messagebox.showinfo("winget", res[1] if isinstance(res, tuple) else "Concluído."),
        )

    def _handle_elevate(self) -> None:
        if self.instance_guard:
            self.instance_guard.release()
        if relaunch_as_admin():
            self._on_close()
        else:
            if self.instance_guard:
                self.instance_guard.acquire()
            messagebox.showwarning("Elevação cancelada", "Prompt UAC cancelado.")

    def _action_restore_defaults(self) -> None:
        if not messagebox.askyesno("Restaurar Padrões", "Reverter alterações de Registro e Plano de Energia usando o backup salvo?"):
            return
        self._run_async(
            "Restaurando padrões",
            lambda: self.engine.restore_all_defaults(log=self.log),
            on_done=lambda res: (
                self._sync_tweaks_and_power_ui(),
                messagebox.showinfo("Restauração", res[1] if isinstance(res, tuple) else "Concluído."),
            ),
        )

    def _action_restore_point(self) -> None:
        self._run_async(
            "Criando Ponto de Restauração",
            lambda: self.engine.create_restore_point(log=self.log),
            on_done=lambda res: messagebox.showinfo("Ponto de Restauração", res[1] if isinstance(res, tuple) else "Concluído."),
        )

    def _action_trim_ssd(self) -> None:
        self._run_async(
            "Otimizando SSD (TRIM)",
            lambda: self.engine.optimize_ssd_trim(log=self.log),
            on_done=lambda res: messagebox.showinfo("Otimização SSD", res[1] if isinstance(res, tuple) else "Concluído."),
        )

    def _action_sys_check(self, cmd: str) -> None:
        label = "SFC /scannow" if cmd == "sfc" else "DISM RestoreHealth"
        if not messagebox.askyesno(label, f"Executar '{label}' agora? Pode levar alguns minutos."):
            return
        self._run_async(
            f"Executando {label}",
            lambda: self.engine.run_system_check(cmd, log=self.log),
            on_done=lambda res: messagebox.showinfo(label, res[1] if isinstance(res, tuple) else "Finalizado."),
        )


def main() -> None:
    enable_dpi_awareness()
    logger = setup_logging()
    start_minimized = "--minimized" in sys.argv

    guard = SingleInstanceGuard()
    if not guard.acquire():
        guard.focus_existing_window(APP_NAME)
        return

    root = tk.Tk()
    install_crash_handler(
        logger,
        on_crash=lambda err: messagebox.showerror(
            "Erro inesperado — PC Boost",
            f"Ocorreu um erro inesperado:\n{err}\n\nDetalhes salvos em:\n{get_data_dir() / 'logs' / 'pc_boost.log'}",
        ),
    )
    PCBoostApp(root, instance_guard=guard, start_minimized=start_minimized)
    root.mainloop()


if __name__ == "__main__":
    main()
