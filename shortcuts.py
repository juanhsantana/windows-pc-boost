"""
Geração do ícone nativo (.ico) em Python puro (sem dependências externas)
e criação de atalhos na Área de Trabalho e Menu Iniciar (suporta modo .py e .exe congelado).
"""

from __future__ import annotations

import os
from pathlib import Path
import struct
import subprocess
import sys
from typing import List, Tuple
import zlib

from app_paths import get_data_dir, get_install_dir, is_frozen
from win32_native import CREATE_NO_WINDOW


def get_icon_path() -> Path:
    if is_frozen():
        return get_data_dir() / "pc_boost.ico"
    return get_install_dir() / "pc_boost.ico"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _render_rgba_pixels(size: int) -> bytearray:
    """Ícone minimalista Zinc Dark (#09090B + borda #3F3F46 + raio branco/prata estilo shadcn)."""
    radius = size * 0.22
    border = max(1.5, size * 0.04)

    bolt: List[Tuple[float, float]] = [
        (0.57, 0.15),
        (0.29, 0.54),
        (0.49, 0.54),
        (0.42, 0.85),
        (0.72, 0.45),
        (0.52, 0.45),
    ]

    def point_in_poly(px: float, py: float, poly: List[Tuple[float, float]]) -> bool:
        inside = False
        j = len(poly) - 1
        for i in range(len(poly)):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-9) + xi):
                inside = not inside
            j = i
        return inside

    rgba = bytearray()
    for y in range(size):
        ny = (y + 0.5) / size
        for x in range(size):
            nx = (x + 0.5) / size
            dx = max(0.0, abs(x + 0.5 - size / 2.0) - (size / 2.0 - radius))
            dy = max(0.0, abs(y + 0.5 - size / 2.0) - (size / 2.0 - radius))
            dist = (dx * dx + dy * dy) ** 0.5

            if dist > radius:
                rgba.extend((0, 0, 0, 0))
                continue

            if point_in_poly(nx, ny, bolt):
                # Raio branco nítido (#FAFAFA -> #D4D4D8)
                t = max(0.0, min(1.0, (ny - 0.15) / 0.70))
                v = int(250 - 28 * t)
                rgba.extend((v, v, min(255, v + 4), 255))
            elif dist >= radius - border:
                # Borda zinc-700
                rgba.extend((82, 82, 91, 255))
            else:
                # Fundo zinc-950 -> zinc-900
                v = int(11 + 13 * ny)
                rgba.extend((v, v, v + 3, 255))
    return rgba


def _render_icon_dib(size: int = 32) -> bytes:
    rgba = _render_rgba_pixels(size)
    bih = struct.pack("<IIIHHIIIIII", 40, size, size * 2, 1, 32, 0, size * size * 4, 0, 0, 0, 0)
    xor_mask = bytearray()
    for y in range(size - 1, -1, -1):
        row_start = y * size * 4
        for x in range(size):
            i = row_start + x * 4
            r, g, b, a = rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]
            xor_mask.extend((b, g, r, a))
    and_row_bytes = ((size + 31) // 32) * 4
    and_mask = bytes(and_row_bytes * size)
    return bih + bytes(xor_mask) + and_mask


def _render_icon_png(size: int = 128) -> bytes:
    rgba = _render_rgba_pixels(size)
    rows = bytearray()
    stride = size * 4
    for y in range(size):
        rows.append(0)
        rows.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def ensure_app_icon(force: bool = False, target_path: Path | None = None) -> Path:
    """Cria o arquivo pc_boost.ico multi-resolução (32x32 DIB + 48x48 DIB + 128x128 PNG)."""
    ico_path = target_path or get_icon_path()
    if not force and ico_path.exists() and ico_path.stat().st_size > 200:
        return ico_path

    ico_path.parent.mkdir(parents=True, exist_ok=True)
    images = [
        (32, _render_icon_dib(32)),
        (48, _render_icon_dib(48)),
        (128, _render_icon_png(128)),
    ]
    count = len(images)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count

    entries = bytearray()
    payload = bytearray()
    for size, img_data in images:
        w_byte = 0 if size >= 256 else size
        h_byte = 0 if size >= 256 else size
        entries.extend(
            struct.pack("<BBBBHHII", w_byte, h_byte, 0, 0, 1, 32, len(img_data), offset)
        )
        payload.extend(img_data)
        offset += len(img_data)

    ico_path.write_bytes(header + bytes(entries) + bytes(payload))
    return ico_path


def _find_pythonw() -> str:
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        cand = exe[:-10] + "pythonw.exe"
        if os.path.exists(cand):
            return cand
    return exe


def create_windows_shortcuts(
    desktop: bool = True,
    start_menu: bool = True,
    exe_override: Path | None = None,
) -> Tuple[bool, List[str]]:
    """Cria atalhos .lnk na Área de Trabalho e Menu Iniciar (apontando para .exe quando congelado/informado)."""
    icon = ensure_app_icon()

    if exe_override and exe_override.exists():
        target = str(exe_override.resolve())
        arguments = ""
        work_dir = str(exe_override.resolve().parent)
        icon_loc = f"{target},0"
    elif is_frozen():
        target = str(Path(sys.executable).resolve())
        arguments = ""
        work_dir = str(Path(sys.executable).resolve().parent)
        icon_loc = f"{target},0"
    else:
        target = _find_pythonw()
        arguments = f'"{get_install_dir() / "app.py"}"'
        work_dir = str(get_install_dir())
        icon_loc = f"{icon},0"

    destinations: List[Tuple[str, Path]] = []
    if desktop:
        destinations.append(("Área de Trabalho", Path.home() / "Desktop" / "PC Boost.lnk"))
    if start_menu:
        sm = (
            Path(os.environ.get("APPDATA", ""))
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
            / "PC Boost.lnk"
        )
        destinations.append(("Menu Iniciar", sm))

    created: List[str] = []
    for label, lnk_path in destinations:
        lnk_path.parent.mkdir(parents=True, exist_ok=True)
        esc = lambda s: s.replace("'", "''")
        ps = (
            "$ws = New-Object -ComObject WScript.Shell; "
            f"$sc = $ws.CreateShortcut('{esc(str(lnk_path))}'); "
            f"$sc.TargetPath = '{esc(target)}'; "
            f"$sc.Arguments = '{esc(arguments)}'; "
            f"$sc.WorkingDirectory = '{esc(work_dir)}'; "
            f"$sc.IconLocation = '{esc(icon_loc)}'; "
            "$sc.Description = 'PC Boost - Otimizador Seguro (Trabalho e Jogos)'; "
            "$sc.Save()"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=10,
        )
        if res.returncode == 0 and lnk_path.exists():
            created.append(f"{label} ({lnk_path})")

    return len(created) > 0, created
