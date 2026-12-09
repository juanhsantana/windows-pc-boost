"""
Suíte de testes automatizados (unittest) do PC Boost v4.0.
Todos os testes de escrita usam diretórios temporários isolados e nunca alteram o sistema do usuário.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from advanced_tools import (
    SAFE_UWP_BLOATWARE,
    AppCacheCleaner,
    AppPreferences,
    AutoRamCleaner,
    DiskFolderAnalyzer,
)
from app import PCBoostApp
from app_paths import SingleInstanceGuard
from optimizer import (
    PROTECTED_PROCESSES,
    TWEAK_SPECS,
    BackupManager,
    GameAutoBoostManager,
    OptimizerEngine,
    SnapshotManager,
    format_bytes,
    parse_winget_upgrade_output,
)
from ui_kit import CommandPaletteDialog, DiffPreviewDialog
from win32_native import (
    enumerate_processes_native,
    get_active_power_scheme_native,
    get_hibernation_status,
    get_ram_bytes,
)


class TestWin32Native(unittest.TestCase):
    def test_power_scheme_native(self) -> None:
        guid, name = get_active_power_scheme_native()
        self.assertEqual(len(guid), 36)
        self.assertEqual(guid.count("-"), 4)
        self.assertTrue(len(name) > 0)

    def test_enumerate_processes_native(self) -> None:
        procs = enumerate_processes_native()
        self.assertGreater(len(procs), 15)
        names = {p[0].lower() for p in procs}
        self.assertIn("python.exe", names)

    def test_ram_bytes_and_hibernation(self) -> None:
        total, used, pct = get_ram_bytes()
        self.assertGreater(total, 512 * 1024 * 1024)
        self.assertGreaterEqual(used, 0)
        self.assertGreaterEqual(pct, 0.0)
        self.assertLessEqual(pct, 100.0)

        hib_on, hib_bytes = get_hibernation_status()
        self.assertIsInstance(hib_on, bool)
        self.assertGreaterEqual(hib_bytes, 0)

    def test_single_instance_mutex(self) -> None:
        name = "Local\\PCBoost_UnitTest_Mutex_Isolated"
        g1 = SingleInstanceGuard(name)
        g2 = SingleInstanceGuard(name)
        try:
            self.assertTrue(g1.acquire())
            self.assertFalse(g2.acquire())
            self.assertTrue(g2.already_running)
        finally:
            g2.release()
            g1.release()


class TestOptimizerCore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.engine = OptimizerEngine(data_dir=self.tmp_dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_protected_processes_blocked(self) -> None:
        for critical in ("explorer.exe", "svchost.exe", "lsass.exe", "System", "PC_Boost.exe"):
            self.assertIn(critical.lower(), PROTECTED_PROCESSES)
            ok, msg = self.engine.terminate_process(999999, critical)
            self.assertFalse(ok)
            self.assertIn("segurança", msg.lower())

    def test_privacy_tweaks_registered(self) -> None:
        priv = [s for s in TWEAK_SPECS if s.category == "privacidade"]
        self.assertGreaterEqual(len(priv), 5)

    def test_backup_records_original_only_once(self) -> None:
        bm = BackupManager(self.tmp_dir / "backup.json")
        bm.record_registry_once("HKCU", r"Test\Path", "Val", True, 1, 4)
        bm.record_registry_once("HKCU", r"Test\Path", "Val", True, 99, 4)
        bm2 = BackupManager(self.tmp_dir / "backup.json")
        entry = bm2.data["registry"][r"HKCU\Test\Path::Val"]
        self.assertEqual(entry["value"], 1)

    def test_snapshots_crud_and_diff(self) -> None:
        sm = SnapshotManager(self.tmp_dir / "snaps.json")
        rec = self.engine.create_snapshot("Teste Unitário")
        snaps = self.engine.snapshots.list_snapshots()
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0].label, "Teste Unitário")

        diffs = self.engine.diff_against_snapshot(rec)
        self.assertGreater(len(diffs), 4)
        self.assertTrue(self.engine.snapshots.delete_snapshot(rec.id))
        self.assertEqual(len(self.engine.snapshots.list_snapshots()), 0)
        self.assertEqual(sm.list_snapshots(), [])

    def test_dry_run_preview_does_not_mutate(self) -> None:
        diffs_gaming = self.engine.preview_profile_diff("gaming")
        diffs_work = self.engine.preview_profile_diff("work")
        self.assertGreater(len(diffs_gaming), 4)
        self.assertGreater(len(diffs_work), 4)
        self.assertTrue(any(d.category == "Energia" for d in diffs_gaming))
        self.assertTrue(any(d.category == "Limpeza" for d in diffs_work))

    def test_export_and_invalid_import(self) -> None:
        out_file = self.tmp_dir / "perfil.json"
        ok, _ = self.engine.export_profile_json(out_file, ["cs2.exe"])
        self.assertTrue(ok)
        data = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "pc_boost_profile_v3")
        self.assertEqual(data["watched_games"], ["cs2.exe"])

        bad_file = self.tmp_dir / "bad.json"
        bad_file.write_text('{"foo": 123}', encoding="utf-8")
        ok_imp, _, _ = self.engine.import_profile_json(bad_file)
        self.assertFalse(ok_imp)

    def test_game_autoboost_list_normalization(self) -> None:
        ab = GameAutoBoostManager(self.engine)
        ab.set_games([])
        self.assertTrue(ab.add_game("eldenring"))
        self.assertFalse(ab.add_game("ELDENRING.EXE"))
        self.assertEqual(ab.get_games(), ["eldenring.exe"])
        ab.remove_game("eldenring.exe")
        self.assertEqual(ab.get_games(), [])

    def test_winget_parser(self) -> None:
        sample = """
Nome                    ID                        Versão     Disponível  Origem
-------------------------------------------------------------------------------
Google Chrome           Google.Chrome             130.0.1    131.0.2     winget
Visual Studio Code      Microsoft.VisualStudioCode 1.94.0    1.95.1      winget
2 atualizações disponíveis.
"""
        items = parse_winget_upgrade_output(sample)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].pkg_id, "Google.Chrome")
        self.assertEqual(items[1].available_version, "1.95.1")

    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(1536), "1.5 KB")
        self.assertEqual(format_bytes(2 * 1024 * 1024), "2.0 MB")
        self.assertEqual(format_bytes(3 * 1024 ** 3), "3.0 GB")


class TestAdvancedToolsV4(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_uwp_allowlist_excludes_critical_apps(self) -> None:
        for essential in (
            "Microsoft.WindowsStore",
            "Microsoft.WindowsCalculator",
            "Microsoft.WindowsTerminal",
            "Microsoft.GamingServices",
            "Microsoft.XboxIdentityProvider",
        ):
            self.assertNotIn(essential, SAFE_UWP_BLOATWARE)

    def test_disk_folder_analyzer_accuracy(self) -> None:
        big = self.tmp_dir / "BigFolder"
        small = self.tmp_dir / "SmallFolder"
        big.mkdir()
        small.mkdir()
        (big / "a.bin").write_bytes(b"x" * 3000)
        (small / "b.bin").write_bytes(b"y" * 1000)

        total, entries = DiskFolderAnalyzer.scan_directory(self.tmp_dir, top_n=10)
        self.assertEqual(total, 4000)
        self.assertEqual(entries[0].name, "BigFolder")
        self.assertEqual(entries[0].size_bytes, 3000)
        self.assertAlmostEqual(entries[0].percent, 75.0, places=1)

    def test_auto_ram_config_persistence(self) -> None:
        ar = AutoRamCleaner(data_dir=self.tmp_dir)
        ar.config["enabled"] = True
        ar.config["threshold_pct"] = 80
        ar.save_config()

        ar2 = AutoRamCleaner(data_dir=self.tmp_dir)
        self.assertTrue(ar2.config["enabled"])
        self.assertEqual(ar2.config["threshold_pct"], 80)

    def test_app_preferences_persistence(self) -> None:
        prefs = AppPreferences(data_dir=self.tmp_dir)
        prefs.data["minimize_to_tray"] = False
        prefs.save()
        prefs2 = AppPreferences(data_dir=self.tmp_dir)
        self.assertFalse(prefs2.data["minimize_to_tray"])

    def test_app_cache_analyzer_runs_cleanly(self) -> None:
        cleaner = AppCacheCleaner()
        reports = cleaner.analyze_all()
        self.assertGreaterEqual(len(reports), 6)


class TestGUISmoke(unittest.TestCase):
    def test_all_pages_subtabs_and_dialogs(self) -> None:
        root = tk.Tk()
        root.withdraw()
        app = PCBoostApp(root, enable_tray=False)
        try:
            for page in ("painel", "jogos_ram", "limpeza", "otimizacoes", "inicializacao", "manutencao"):
                app.show_page(page)
                root.update_idletasks()
            for sub in ("ram", "autoram", "autoboost"):
                app._switch_jogos_tab(sub)
                root.update_idletasks()
            for sub in ("segura", "apps", "pastas", "hibernacao", "grandes"):
                app._switch_limpeza_tab(sub)
                root.update_idletasks()
            for sub in ("jogos", "geral", "privacidade", "debloat", "energia"):
                app._switch_otim_tab(sub)
                root.update_idletasks()
            for sub in ("boot", "ram"):
                app._switch_init_tab(sub)
                root.update_idletasks()
            for sub in ("ferramentas", "snapshots", "winget", "log"):
                app._switch_maint_tab(sub)
                root.update_idletasks()

            pal = CommandPaletteDialog(root, [("Teste", "Ação 1", lambda: None)])
            root.update_idletasks()
            pal.destroy()

            diffs = app.engine.preview_profile_diff("gaming")
            dlg = DiffPreviewDialog(root, "Dry-Run", "Sub", diffs)
            root.update_idletasks()
            dlg.destroy()
        finally:
            app._on_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
