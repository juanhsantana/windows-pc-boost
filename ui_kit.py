"""
Biblioteca leve de componentes Tkinter inspirados no shadcn/ui (tema Zinc Dark).
100% Python padrão, sem dependências externas, desenhados em Canvas com visual minimalista.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Dict, List, Optional, Tuple

# Paleta autêntica shadcn/ui (Zinc Dark)
THEME = {
    "bg": "#09090B",           # zinc-950
    "sidebar": "#0C0C0F",      # superfície lateral sutil
    "card": "#111114",         # superfície de cards
    "muted_bg": "#18181B",     # zinc-900
    "hover_bg": "#27272A",     # zinc-800
    "border": "#27272A",       # zinc-800
    "border_strong": "#3F3F46",# zinc-700
    "fg": "#FAFAFA",           # zinc-50
    "muted_fg": "#A1A1AA",     # zinc-400
    "subtle_fg": "#71717A",    # zinc-500
    # Botão primário clássico shadcn (alto contraste branco sobre preto)
    "primary_bg": "#FAFAFA",
    "primary_hover": "#E4E4E7",
    "primary_fg": "#09090B",
    # Secundário
    "secondary_bg": "#27272A",
    "secondary_hover": "#3F3F46",
    "secondary_fg": "#FAFAFA",
    # Destrutivo
    "danger_bg": "#991B1B",
    "danger_hover": "#B91C1C",
    "danger_fg": "#FEF2F2",
    # Semânticos sutis (badges e status)
    "emerald": "#10B981",
    "emerald_bg": "#052E16",
    "emerald_border": "#14532D",
    "emerald_fg": "#6EE7B7",
    "amber": "#F59E0B",
    "amber_bg": "#271A06",
    "amber_border": "#78350F",
    "amber_fg": "#FCD34D",
    "red": "#EF4444",
    "red_bg": "#2A0E10",
    "red_border": "#7F1D1D",
    "red_fg": "#FCA5A5",
    "info_bg": "#18181B",
    "info_border": "#3F3F46",
    "info_fg": "#E4E4E7",
}

_RESOLVED_FONT: Optional[str] = None


def get_ui_font() -> str:
    global _RESOLVED_FONT
    if _RESOLVED_FONT is not None:
        return _RESOLVED_FONT
    try:
        available = set(tkfont.families())
        for candidate in ("Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", "Inter"):
            if candidate in available:
                _RESOLVED_FONT = candidate
                return candidate
    except Exception:
        pass
    _RESOLVED_FONT = "Segoe UI"
    return _RESOLVED_FONT


def _draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    r: float,
    fill: str,
    outline: str = "",
    width: int = 1,
) -> int:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(
        points,
        smooth=True,
        splinesteps=18,
        fill=fill,
        outline=outline if outline else fill,
        width=width if outline else 0,
    )


def configure_shadcn_ttk() -> None:
    """Estiliza Scrollbar, Treeview e Combobox para combinar com o tema Zinc Dark."""
    font_name = get_ui_font()
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure(
        "Shadcn.Vertical.TScrollbar",
        background=THEME["border"],
        troughcolor=THEME["bg"],
        bordercolor=THEME["bg"],
        darkcolor=THEME["border"],
        lightcolor=THEME["border"],
        arrowcolor=THEME["bg"],
        gripcount=0,
        relief="flat",
        width=8,
    )
    style.map(
        "Shadcn.Vertical.TScrollbar",
        background=[("active", THEME["border_strong"]), ("pressed", THEME["subtle_fg"])],
    )

    style.configure(
        "Shadcn.Treeview",
        background=THEME["card"],
        foreground=THEME["fg"],
        fieldbackground=THEME["card"],
        borderwidth=0,
        relief="flat",
        rowheight=32,
        font=(font_name, 9),
    )
    style.configure(
        "Shadcn.Treeview.Heading",
        background=THEME["muted_bg"],
        foreground=THEME["muted_fg"],
        borderwidth=0,
        relief="flat",
        padding=(10, 6),
        font=(font_name, 9, "bold"),
    )
    style.map(
        "Shadcn.Treeview.Heading",
        background=[("active", THEME["hover_bg"])],
    )
    style.map(
        "Shadcn.Treeview",
        background=[("selected", THEME["hover_bg"])],
        foreground=[("selected", THEME["fg"])],
    )

    style.configure(
        "Shadcn.TCombobox",
        fieldbackground=THEME["muted_bg"],
        background=THEME["muted_bg"],
        foreground=THEME["fg"],
        bordercolor=THEME["border"],
        darkcolor=THEME["border"],
        lightcolor=THEME["border"],
        arrowcolor=THEME["muted_fg"],
        padding=(8, 5),
        relief="flat",
    )
    style.map(
        "Shadcn.TCombobox",
        fieldbackground=[("readonly", THEME["muted_bg"])],
        foreground=[("readonly", THEME["fg"])],
        bordercolor=[("focus", THEME["border_strong"])],
    )


class Separator(tk.Frame):
    def __init__(self, parent: tk.Widget, vertical: bool = False) -> None:
        if vertical:
            super().__init__(parent, bg=THEME["border"], width=1)
        else:
            super().__init__(parent, bg=THEME["border"], height=1)


class ScrollableFrame(tk.Frame):
    """Área com rolagem suave e barra minimalista."""

    def __init__(self, parent: tk.Widget, bg: str = THEME["bg"]) -> None:
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview, style="Shadcn.Vertical.TScrollbar"
        )
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y", padx=(2, 2), pady=4)

        self.inner.bind("<Configure>", self._on_frame_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_frame_configure(self, _e: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, e: tk.Event) -> None:
        self.canvas.itemconfig(self.inner_id, width=e.width)

    def _on_mousewheel(self, e: tk.Event) -> None:
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")

    def _bind_wheel(self, _e: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_wheel(self, _e: tk.Event) -> None:
        self.canvas.unbind_all("<MouseWheel>")


class ShadcnButton(tk.Canvas):
    """Botão vetorial arredondado com variantes shadcn/ui: primary, secondary, outline, ghost, destructive."""

    VARIANTS = {
        "primary": (THEME["primary_bg"], THEME["primary_hover"], THEME["primary_fg"], ""),
        "secondary": (THEME["secondary_bg"], THEME["secondary_hover"], THEME["secondary_fg"], ""),
        "outline": (THEME["card"], THEME["muted_bg"], THEME["fg"], THEME["border"]),
        "ghost": (THEME["bg"], THEME["muted_bg"], THEME["muted_fg"], ""),
        "destructive": (THEME["danger_bg"], THEME["danger_hover"], THEME["danger_fg"], ""),
    }

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        variant: str = "primary",
        size: str = "md",
        parent_bg: Optional[str] = None,
        width: Optional[int] = None,
    ) -> None:
        bg_outer = parent_bg or parent.cget("bg")
        self._variant = variant
        self._text = text
        self._command = command
        self._hovered = False
        self._disabled = False

        font_name = get_ui_font()
        font_sz = 9 if size == "sm" else 9
        weight = "bold" if variant in ("primary", "destructive") else "normal"
        self._font = tkfont.Font(family=font_name, size=font_sz, weight=weight)
        self._height = 30 if size == "sm" else 36
        self._pad_x = 12 if size == "sm" else 16
        self._radius = 7

        calc_w = width or (self._font.measure(text) + self._pad_x * 2)
        super().__init__(
            parent,
            width=calc_w,
            height=self._height,
            bg=bg_outer,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._fixed_width = width
        self._draw()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Configure>", lambda _e: self._draw())

    def _palette(self) -> Tuple[str, str, str]:
        bg, hover, fg, border = self.VARIANTS.get(self._variant, self.VARIANTS["primary"])
        if self._variant == "ghost":
            bg = self.cget("bg")
            if self._hovered:
                fg = THEME["fg"]
        fill = hover if (self._hovered and not self._disabled) else bg
        if self._disabled:
            fg = THEME["subtle_fg"]
        return fill, fg, border

    def _draw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(self.cget("width")))
        h = self._height
        fill, fg, border = self._palette()
        _draw_rounded_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=fill, outline=border, width=1)
        self.create_text(w / 2.0, h / 2.0, text=self._text, fill=fg, font=self._font)

    def set_text(self, text: str) -> None:
        self._text = text
        if not self._fixed_width:
            new_w = self._font.measure(text) + self._pad_x * 2
            self.configure(width=new_w)
        self._draw()

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._draw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._draw()

    def _on_click(self, e: tk.Event) -> None:
        if self._disabled:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._command()


class ShadcnSwitch(tk.Canvas):
    """Toggle Switch arredondado autêntico estilo shadcn/ui."""

    def __init__(
        self,
        parent: tk.Widget,
        variable: tk.BooleanVar,
        command: Optional[Callable[[], None]] = None,
        parent_bg: Optional[str] = None,
    ) -> None:
        bg_outer = parent_bg or parent.cget("bg")
        super().__init__(
            parent,
            width=40,
            height=22,
            bg=bg_outer,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.variable = variable
        self.command = command
        self._hovered = False
        self.bind("<ButtonRelease-1>", self._toggle)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.variable.trace_add("write", lambda *_: self._draw())
        self._draw()

    def _set_hover(self, val: bool) -> None:
        self._hovered = val
        self._draw()

    def _toggle(self, _e: tk.Event) -> None:
        self.variable.set(not self.variable.get())
        if self.command:
            self.command()

    def _draw(self) -> None:
        self.delete("all")
        on = bool(self.variable.get())
        track_fill = THEME["primary_bg"] if on else (THEME["border_strong"] if self._hovered else THEME["border"])
        thumb_fill = THEME["bg"] if on else THEME["fg"]
        # Pílula de fundo (40x22 -> raio 10)
        self.create_oval(1, 1, 21, 21, fill=track_fill, outline=track_fill)
        self.create_oval(19, 1, 39, 21, fill=track_fill, outline=track_fill)
        self.create_rectangle(11, 1, 29, 21, fill=track_fill, outline=track_fill)
        # Círculo deslizante (thumb 16x16)
        tx = 21 if on else 3
        self.create_oval(tx, 3, tx + 16, 19, fill=thumb_fill, outline=thumb_fill)


class ShadcnBadge(tk.Label):
    """Badge minimalista estilo shadcn/ui com borda sutil de 1px."""

    STYLES = {
        "default": (THEME["info_bg"], THEME["info_border"], THEME["info_fg"]),
        "success": (THEME["emerald_bg"], THEME["emerald_border"], THEME["emerald_fg"]),
        "warning": (THEME["amber_bg"], THEME["amber_border"], THEME["amber_fg"]),
        "danger": (THEME["red_bg"], THEME["red_border"], THEME["red_fg"]),
    }

    def __init__(self, parent: tk.Widget, text: str, variant: str = "default") -> None:
        bg, border, fg = self.STYLES.get(variant, self.STYLES["default"])
        super().__init__(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            highlightbackground=border,
            highlightthickness=1,
            font=(get_ui_font(), 8, "bold"),
            padx=8,
            pady=2,
        )

    def set_style(self, text: str, variant: str = "default") -> None:
        bg, border, fg = self.STYLES.get(variant, self.STYLES["default"])
        self.config(text=text, bg=bg, fg=fg, highlightbackground=border)


class ShadcnCard(tk.Frame):
    """Card clean com fundo #111114 e borda fina de 1px (#27272A)."""

    def __init__(
        self,
        parent: tk.Widget,
        title: Optional[str] = None,
        description: Optional[str] = None,
        padx: int = 18,
        pady: int = 16,
    ) -> None:
        super().__init__(
            parent,
            bg=THEME["card"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=padx,
            pady=pady,
        )
        font_name = get_ui_font()
        if title:
            tk.Label(
                self,
                text=title,
                bg=THEME["card"],
                fg=THEME["fg"],
                font=(font_name, 11, "bold"),
                anchor="w",
            ).pack(fill="x")
        if description:
            tk.Label(
                self,
                text=description,
                bg=THEME["card"],
                fg=THEME["muted_fg"],
                font=(font_name, 9),
                anchor="w",
                justify="left",
            ).pack(fill="x", pady=(2, 10))


class ShadcnProgress(tk.Canvas):
    """Barra de progresso fina (6px) com cantos arredondados estilo shadcn/ui."""

    def __init__(self, parent: tk.Widget, parent_bg: str = THEME["card"]) -> None:
        super().__init__(parent, height=6, bg=parent_bg, highlightthickness=0, bd=0)
        self._pct = 0.0
        self.bind("<Configure>", lambda _e: self._draw())

    def set_value(self, pct: float) -> None:
        self._pct = max(0.0, min(100.0, pct))
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w = max(10, self.winfo_width())
        h = 6
        _draw_rounded_rect(self, 0, 0, w, h, 3, fill=THEME["border"])
        fill_w = max(0, int(w * (self._pct / 100.0)))
        if fill_w >= 4:
            color = THEME["fg"]
            if self._pct >= 88:
                color = THEME["red"]
            elif self._pct >= 75:
                color = THEME["amber"]
            _draw_rounded_rect(self, 0, 0, fill_w, h, 3, fill=color)


class ShadcnSparkline(tk.Canvas):
    """Mini gráfico de linha minimalista (últimos 60s) estilo shadcn/Vercel."""

    def __init__(self, parent: tk.Widget, parent_bg: str = THEME["card"], height: int = 32) -> None:
        super().__init__(parent, height=height, bg=parent_bg, highlightthickness=0, bd=0)
        self._values: List[float] = []
        self._h = height
        self.bind("<Configure>", lambda _e: self._draw())

    def set_values(self, values: List[float]) -> None:
        self._values = list(values)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w = max(20, self.winfo_width())
        h = self._h
        # Linha de base sutil
        self.create_line(0, h - 1, w, h - 1, fill=THEME["border"], width=1)
        if len(self._values) < 2:
            return

        vals = self._values
        n = len(vals)
        step = w / max(1, n - 1)
        pts: List[float] = []
        for i, v in enumerate(vals):
            clamped = max(0.0, min(100.0, v))
            x = i * step
            y = (h - 4) - (clamped / 100.0) * (h - 8)
            pts.extend((x, y))

        last = vals[-1]
        stroke = THEME["fg"]
        if last >= 88:
            stroke = THEME["red"]
        elif last >= 75:
            stroke = THEME["amber"]

        # Área sutil abaixo da linha
        poly = [0, h - 1] + pts + [w, h - 1]
        self.create_polygon(poly, fill=THEME["muted_bg"], outline="")
        self.create_line(*pts, fill=stroke, width=1.8, smooth=True)


class ShadcnMetricCard(ShadcnCard):
    """Card minimalista de métrica (CPU / RAM / Disco) com suporte opcional a Sparkline."""

    def __init__(
        self, parent: tk.Widget, label: str, tag: str, show_sparkline: bool = False
    ) -> None:
        super().__init__(parent, padx=18, pady=14)
        font_name = get_ui_font()

        top = tk.Frame(self, bg=THEME["card"])
        top.pack(fill="x")
        tk.Label(
            top,
            text=label,
            bg=THEME["card"],
            fg=THEME["muted_fg"],
            font=(font_name, 9),
            anchor="w",
        ).pack(side="left")
        tk.Label(
            top,
            text=tag,
            bg=THEME["card"],
            fg=THEME["subtle_fg"],
            font=(font_name, 8, "bold"),
            anchor="e",
        ).pack(side="right")

        self.value_lbl = tk.Label(
            self,
            text="--",
            bg=THEME["card"],
            fg=THEME["fg"],
            font=(font_name, 21, "bold"),
            anchor="w",
        )
        self.value_lbl.pack(fill="x", pady=(4, 6))

        self.sparkline: Optional[ShadcnSparkline] = None
        if show_sparkline:
            self.sparkline = ShadcnSparkline(self, parent_bg=THEME["card"], height=28)
            self.sparkline.pack(fill="x", pady=(0, 6))
        else:
            self.progress = ShadcnProgress(self, parent_bg=THEME["card"])
            self.progress.pack(fill="x", pady=(6, 10))

        self.detail_lbl = tk.Label(
            self,
            text="Carregando...",
            bg=THEME["card"],
            fg=THEME["subtle_fg"],
            font=(font_name, 8),
            anchor="w",
        )
        self.detail_lbl.pack(fill="x")

    def update_metric(
        self,
        value_text: str,
        pct: float,
        detail_text: str,
        history: Optional[List[float]] = None,
    ) -> None:
        self.value_lbl.config(text=value_text)
        self.detail_lbl.config(text=detail_text)
        if self.sparkline is not None and history is not None:
            self.sparkline.set_values(history)
        elif hasattr(self, "progress"):
            self.progress.set_value(pct)


class ShadcnInput(tk.Frame):
    """Campo de busca/texto clean estilo shadcn/ui com borda fina e placeholder."""

    def __init__(
        self,
        parent: tk.Widget,
        placeholder: str = "Buscar...",
        on_change: Optional[Callable[[str], None]] = None,
        width: int = 24,
    ) -> None:
        super().__init__(
            parent,
            bg=THEME["bg"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=8,
            pady=4,
        )
        self._placeholder = placeholder
        self._on_change = on_change
        self._has_placeholder = True
        self.var = tk.StringVar()

        self.entry = tk.Entry(
            self,
            textvariable=self.var,
            bg=THEME["bg"],
            fg=THEME["subtle_fg"],
            insertbackground=THEME["fg"],
            relief="flat",
            bd=0,
            width=width,
            font=(get_ui_font(), 9),
        )
        self.entry.pack(fill="x", expand=True)
        self.entry.insert(0, placeholder)

        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.var.trace_add("write", self._handle_write)

    def get_value(self) -> str:
        if self._has_placeholder:
            return ""
        return self.var.get().strip()

    def clear(self) -> None:
        self._has_placeholder = False
        self.var.set("")
        self.entry.config(fg=THEME["fg"])

    def _on_focus_in(self, _e: tk.Event) -> None:
        self.config(highlightbackground=THEME["border_strong"])
        if self._has_placeholder:
            self._has_placeholder = False
            self.entry.delete(0, "end")
            self.entry.config(fg=THEME["fg"])

    def _on_focus_out(self, _e: tk.Event) -> None:
        self.config(highlightbackground=THEME["border"])
        if not self.var.get():
            self._has_placeholder = True
            self.entry.insert(0, self._placeholder)
            self.entry.config(fg=THEME["subtle_fg"])

    def _handle_write(self, *_: object) -> None:
        if self._has_placeholder:
            return
        if self._on_change:
            self._on_change(self.var.get().strip())


class CommandPaletteDialog(tk.Toplevel):
    """Paleta de Comandos (Ctrl+K) estilo shadcn/Linear para navegar e executar ações pelo teclado."""

    def __init__(
        self,
        parent: tk.Tk,
        commands: List[Tuple[str, str, Callable[[], None]]],
    ) -> None:
        super().__init__(parent)
        self.commands = commands
        self.filtered: List[Tuple[str, str, Callable[[], None]]] = list(commands)
        self.selected_idx = 0

        self.title("Paleta de Comandos")
        self.configure(bg=THEME["card"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        # Centraliza sobre a janela principal
        w, h = 520, 390
        parent.update_idletasks()
        px = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        py = parent.winfo_rooty() + max(50, (parent.winfo_height() - h) // 3)
        self.geometry(f"{w}x{h}+{px}+{py}")

        outer = tk.Frame(
            self,
            bg=THEME["card"],
            highlightbackground=THEME["border_strong"],
            highlightthickness=1,
        )
        outer.pack(fill="both", expand=True)

        font_name = get_ui_font()
        top = tk.Frame(outer, bg=THEME["card"], padx=14, pady=12)
        top.pack(fill="x")
        tk.Label(
            top,
            text="⌘",
            bg=THEME["card"],
            fg=THEME["subtle_fg"],
            font=(font_name, 11),
        ).pack(side="left", padx=(0, 8))

        self.query_var = tk.StringVar()
        self.entry = tk.Entry(
            top,
            textvariable=self.query_var,
            bg=THEME["card"],
            fg=THEME["fg"],
            insertbackground=THEME["fg"],
            relief="flat",
            bd=0,
            font=(font_name, 10),
        )
        self.entry.pack(side="left", fill="x", expand=True)
        ShadcnBadge(top, "ESC", variant="default").pack(side="right")

        Separator(outer).pack(fill="x")

        self.list_frame = tk.Frame(outer, bg=THEME["card"], padx=8, pady=8)
        self.list_frame.pack(fill="both", expand=True)
        self._row_widgets: List[Tuple[tk.Frame, tk.Label, tk.Label]] = []

        self.query_var.trace_add("write", lambda *_: self._filter())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Down>", lambda _e: self._move(1))
        self.bind("<Up>", lambda _e: self._move(-1))
        self.bind("<Return>", lambda _e: self._execute_selected())

        self._filter()
        self.entry.focus_set()

    def _filter(self) -> None:
        q = self.query_var.get().strip().lower()
        if not q:
            self.filtered = list(self.commands)[:9]
        else:
            self.filtered = [
                c for c in self.commands if q in c[0].lower() or q in c[1].lower()
            ][:9]
        self.selected_idx = 0
        self._render()

    def _render(self) -> None:
        for child in self.list_frame.winfo_children():
            child.destroy()
        self._row_widgets.clear()
        font_name = get_ui_font()

        if not self.filtered:
            tk.Label(
                self.list_frame,
                text="Nenhum comando encontrado.",
                bg=THEME["card"],
                fg=THEME["subtle_fg"],
                font=(font_name, 9),
                pady=24,
            ).pack()
            return

        for idx, (cat, title, _fn) in enumerate(self.filtered):
            is_sel = idx == self.selected_idx
            bg = THEME["hover_bg"] if is_sel else THEME["card"]
            row = tk.Frame(self.list_frame, bg=bg, padx=10, pady=7, cursor="hand2")
            row.pack(fill="x", pady=1)

            lbl_title = tk.Label(
                row,
                text=title,
                bg=bg,
                fg=THEME["fg"] if is_sel else THEME["muted_fg"],
                font=(font_name, 9, "bold" if is_sel else "normal"),
                anchor="w",
            )
            lbl_title.pack(side="left", fill="x", expand=True)

            lbl_cat = tk.Label(
                row,
                text=cat,
                bg=bg,
                fg=THEME["subtle_fg"],
                font=(font_name, 8),
                anchor="e",
            )
            lbl_cat.pack(side="right")

            for w in (row, lbl_title, lbl_cat):
                w.bind("<ButtonRelease-1>", lambda _e, i=idx: self._click_row(i))
            self._row_widgets.append((row, lbl_title, lbl_cat))

    def _move(self, delta: int) -> None:
        if not self.filtered:
            return
        self.selected_idx = (self.selected_idx + delta) % len(self.filtered)
        self._render()

    def _click_row(self, idx: int) -> None:
        self.selected_idx = idx
        self._execute_selected()

    def _execute_selected(self) -> None:
        if not self.filtered:
            return
        _, _, fn = self.filtered[self.selected_idx]
        self.destroy()
        fn()


class DiffPreviewDialog(tk.Toplevel):
    """Modal de Simulação (Dry-Run) mostrando exatamente o que vai mudar antes de confirmar."""

    def __init__(
        self,
        parent: tk.Tk,
        title: str,
        subtitle: str,
        diffs: List[object],
        confirm_label: str = "Confirmar e Aplicar",
        on_confirm: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent)
        self.on_confirm = on_confirm
        self.title(title)
        self.configure(bg=THEME["bg"])
        self.transient(parent)
        self.grab_set()

        w, h = 680, 440
        parent.update_idletasks()
        px = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        py = parent.winfo_rooty() + max(40, (parent.winfo_height() - h) // 3)
        self.geometry(f"{w}x{h}+{px}+{py}")
        self.minsize(580, 360)

        font_name = get_ui_font()
        hdr = tk.Frame(self, bg=THEME["bg"], padx=20, pady=16)
        hdr.pack(fill="x")
        tk.Label(
            hdr, text=title, bg=THEME["bg"], fg=THEME["fg"], font=(font_name, 13, "bold"), anchor="w"
        ).pack(fill="x")
        tk.Label(
            hdr, text=subtitle, bg=THEME["bg"], fg=THEME["muted_fg"], font=(font_name, 9), anchor="w"
        ).pack(fill="x", pady=(2, 0))

        body = tk.Frame(self, bg=THEME["bg"], padx=20)
        body.pack(fill="both", expand=True)

        tree = ttk.Treeview(
            body,
            columns=("cat", "item", "cur", "new"),
            show="headings",
            style="Shadcn.Treeview",
        )
        tree.heading("cat", text="Tipo")
        tree.heading("item", text="Ajuste")
        tree.heading("cur", text="Atual")
        tree.heading("new", text="Depois")
        tree.column("cat", width=85, anchor="center", stretch=False)
        tree.column("item", width=290, anchor="w")
        tree.column("cur", width=115, anchor="center", stretch=False)
        tree.column("new", width=130, anchor="center", stretch=False)
        tree.pack(fill="both", expand=True)

        for d in diffs:
            marker = "→ " + str(getattr(d, "new_state", "")) if getattr(d, "will_change", True) else "Sem mudança"
            tree.insert(
                "",
                "end",
                values=(
                    getattr(d, "category", ""),
                    getattr(d, "title", ""),
                    getattr(d, "current_state", ""),
                    marker,
                ),
            )

        foot = tk.Frame(self, bg=THEME["bg"], padx=20, pady=14)
        foot.pack(fill="x")
        if on_confirm:
            ShadcnButton(
                foot,
                confirm_label,
                self._confirm,
                variant="primary",
                size="sm",
                parent_bg=THEME["bg"],
            ).pack(side="right")
            ShadcnButton(
                foot,
                "Cancelar",
                self.destroy,
                variant="outline",
                size="sm",
                parent_bg=THEME["bg"],
            ).pack(side="right", padx=(0, 8))
        else:
            ShadcnButton(
                foot, "Fechar", self.destroy, variant="outline", size="sm", parent_bg=THEME["bg"]
            ).pack(side="right")

        self.bind("<Escape>", lambda _e: self.destroy())

    def _confirm(self) -> None:
        self.destroy()
        if self.on_confirm:
            self.on_confirm()


class ShadcnSegmentedTabs(tk.Frame):
    """TabsList segmentada estilo shadcn/ui para manter páginas densas ultra-limpas."""

    def __init__(
        self,
        parent: tk.Widget,
        tabs: List[Tuple[str, str]],
        on_change: Callable[[str], None],
    ) -> None:
        super().__init__(
            parent,
            bg=THEME["muted_bg"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=3,
            pady=3,
        )
        self._on_change = on_change
        self._buttons: Dict[str, tk.Label] = {}
        self._active = tabs[0][0] if tabs else ""
        font_name = get_ui_font()

        for key, label in tabs:
            lbl = tk.Label(
                self,
                text=label,
                bg=THEME["muted_bg"],
                fg=THEME["muted_fg"],
                font=(font_name, 9),
                padx=14,
                pady=6,
                cursor="hand2",
            )
            lbl.pack(side="left", padx=2)
            lbl.bind("<ButtonRelease-1>", lambda _e, k=key: self.select(k))
            self._buttons[key] = lbl

        self._refresh_styles()

    def select(self, key: str) -> None:
        self._active = key
        self._refresh_styles()
        self._on_change(key)

    def _refresh_styles(self) -> None:
        font_name = get_ui_font()
        for k, lbl in self._buttons.items():
            if k == self._active:
                lbl.config(
                    bg=THEME["bg"],
                    fg=THEME["fg"],
                    font=(font_name, 9, "bold"),
                    highlightbackground=THEME["border"],
                    highlightthickness=1,
                )
            else:
                lbl.config(
                    bg=THEME["muted_bg"],
                    fg=THEME["muted_fg"],
                    font=(font_name, 9),
                    highlightthickness=0,
                )
