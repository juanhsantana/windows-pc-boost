"""
Script reproduzível de build do PC Boost v3.0:
1. Executa a suíte de testes automatizados (unittest)
2. Gera o ícone Zinc Dark atualizado (pc_boost.ico)
3. Compila dist/PC_Boost.exe (--onefile --windowed) com PyInstaller + metadados de versão
4. Gera checksum dist/PC_Boost.exe.sha256
5. Atualiza os atalhos na Área de Trabalho e Menu Iniciar apontando para o .exe
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys

from app_paths import APP_NAME, APP_VERSION
from shortcuts import create_windows_shortcuts, ensure_app_icon

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
EXE_PATH = DIST_DIR / "PC_Boost.exe"
VERSION_FILE = BUILD_DIR / "version_info.txt"


def write_version_info() -> Path:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    parts = [int(x) for x in APP_VERSION.split(".")] + [0, 0, 0, 0]
    v_tuple = tuple(parts[:4])
    content = f"""
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v_tuple},
    prodvers={v_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '041604B0',
        [
          StringStruct('CompanyName', 'PC Boost'),
          StringStruct('FileDescription', 'PC Boost - Otimizador Seguro para Windows (Trabalho e Jogos)'),
          StringStruct('FileVersion', '{APP_VERSION}'),
          StringStruct('InternalName', 'PC_Boost'),
          StringStruct('OriginalFilename', 'PC_Boost.exe'),
          StringStruct('ProductName', '{APP_NAME}'),
          StringStruct('ProductVersion', '{APP_VERSION}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1046, 1200])])
  ]
)
""".strip()
    VERSION_FILE.write_text(content, encoding="utf-8")
    return VERSION_FILE


def ensure_pyinstaller() -> None:
    try:
        __import__("PyInstaller")
        return
    except ImportError:
        print("[build] PyInstaller não encontrado. Instalando via pip...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "pyinstaller"],
            check=True,
        )


def run_tests() -> None:
    print("[build] Executando suíte de testes automatizados...")
    subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"],
        check=True,
        cwd=str(ROOT),
    )


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_exe(update_shortcuts: bool = True) -> None:
    run_tests()
    ensure_pyinstaller()

    ico = ensure_app_icon(force=True, target_path=ROOT / "pc_boost.ico")
    ver_file = write_version_info()

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR, ignore_errors=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "PC_Boost",
        "--icon",
        str(ico),
        "--version-file",
        str(ver_file),
        str(ROOT / "app.py"),
    ]
    print("[build] Compilando dist/PC_Boost.exe...")
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    if not EXE_PATH.exists():
        raise FileNotFoundError(f"Executável não foi gerado em {EXE_PATH}")

    digest = compute_sha256(EXE_PATH)
    sha_file = DIST_DIR / "PC_Boost.exe.sha256"
    sha_file.write_text(f"{digest}  PC_Boost.exe\n", encoding="utf-8")

    size_mb = EXE_PATH.stat().st_size / (1024 * 1024)
    print(f"[build] SUCESSO: {EXE_PATH} ({size_mb:.2f} MB)")
    print(f"[build] SHA-256: {digest}")

    if update_shortcuts:
        ok, created = create_windows_shortcuts(
            desktop=True, start_menu=True, exe_override=EXE_PATH
        )
        print(f"[build] Atalhos atualizados ({ok}): {created}")


if __name__ == "__main__":
    no_sc = "--no-shortcuts" in sys.argv
    build_exe(update_shortcuts=not no_sc)
