# -*- coding: utf-8 -*-
"""
GUI de facturación – Estilo 'Psicología y Vida'
"""

import threading
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime

from facturacion_core import (
    month_events_for_gui_multi,
    generate_invoices_from_selection,
    get_patient_names,
)

# ================== PALETA ==================
BRAND = {
    "BG":        "#3e4519",   # Fondo general y cabecera
    "CARD":      "#f0e8da",   # Fondo de las secciones (Datos, Filtros, Configuración)
    "CONTROL":   "#f5f5f3",   # Fondo de controles (entradas, menús, botones secundarios, tabla)
    "TEXT":      "#1f2937",
    "TEXT_INV":  "#ffffff",
    "MUTED":     "#6b7280",
    "ACCENT":    "#c4913a",   # Dorado de acento
    "ACCENT_H":  "#a77928",
    "BORDER":    "#e5e7eb",
    "TABLE_HDR": "#f0e8da",
    "SEL_BG":    "#fbf3e4",
}

LOGO_PATH   = "LogoCabecera.png"
LOGO_HEIGHT = 48

# ================== UTIL COLOR ==================
def _hex_to_rgb(hexcolor: str):
    if not hexcolor or not hexcolor.startswith("#") or len(hexcolor) not in (4, 7):
        return (204, 204, 204)
    if len(hexcolor) == 4:
        hexcolor = "#" + "".join(2 * c for c in hexcolor[1:])
    try:
        return (int(hexcolor[1:3], 16), int(hexcolor[3:5], 16), int(hexcolor[5:7], 16))
    except Exception:
        return (204, 204, 204)


def _is_redish(hexcolor: str) -> bool:
    r, g, b = _hex_to_rgb(hexcolor)
    return (r >= 180) and (r - g >= 30) and (r - b >= 30)


def _tint_to_white(hexcolor: str, alpha: float = 0.90) -> str:
    r, g, b = _hex_to_rgb(hexcolor)
    nr = int(r + (255 - r) * alpha)
    ng = int(g + (255 - g) * alpha)
    nb = int(b + (255 - b) * alpha)
    return f"#{nr:02x}{ng:02x}{nb:02x}"


# ================== MESES ==================
MESES = [
    ("01 - Enero", 1), ("02 - Febrero", 2), ("03 - Marzo", 3),
    ("04 - Abril", 4), ("05 - Mayo", 5), ("06 - Junio", 6),
    ("07 - Julio", 7), ("08 - Agosto", 8), ("09 - Septiembre", 9),
    ("10 - Octubre", 10), ("11 - Noviembre", 11), ("12 - Diciembre", 12),
]
MONTH_VALUE_TO_LABEL = {val: lbl for (lbl, val) in MESES}
CHECKED, UNCHECKED = "☑", "☐"


# ================== MULTISELECT MENU ==================
class MultiSelectMenu:
    """Menú desplegable con checkboxes (+ Todos/Ninguno). Puede pintar items con fondo (para colores)."""

    def __init__(self, parent, title_base, include_select_all=True, color_mode=False):
        self.parent = parent
        self.title_base = title_base
        self.include_select_all = include_select_all
        self.color_mode = color_mode

        self.btn = ttk.Menubutton(parent, text=f"{title_base}", style="Filter.TMenubutton")
        self.menu = tk.Menu(
            self.btn,
            tearoff=0,
            bg="white",
            bd=1,
            relief="solid",
            activebackground="#f2f2f2",
        )
        self.btn["menu"] = self.menu

        self._items = []
        self._vars: dict[str, tk.BooleanVar] = {}
        self._selected_values: set[str] = set()
        self._on_change = None

    def widget(self):
        return self.btn

    def set_on_change(self, fn):
        self._on_change = fn

    def set_items(self, items, select_all=True, preselect_values=None):
        self.menu.delete(0, "end")
        self._items = list(items)
        self._vars.clear()
        self._selected_values.clear()

        if self.include_select_all:
            self.menu.add_command(label="(Todos)", command=self.select_all)
            self.menu.add_command(label="(Ninguno)", command=self.select_none)
            self.menu.add_separator()

        for tup in self._items:
            if self.color_mode:
                label, value, hexcolor = tup
            else:
                label, value = tup
                hexcolor = None
            var = tk.BooleanVar(value=False)
            self._vars[value] = var
            kwargs = dict(
                label=label,
                variable=var,
                onvalue=True,
                offvalue=False,
                command=self._on_toggle(value),
            )
            if self.color_mode and hexcolor:
                kwargs.update(background=hexcolor, activebackground=hexcolor)
            self.menu.add_checkbutton(**kwargs)

        if preselect_values is not None:
            for v in preselect_values:
                if v in self._vars:
                    self._vars[v].set(True)
                    self._selected_values.add(v)
        elif select_all:
            self.select_all()

        self._refresh_title()
        if self._on_change:
            self._on_change()

    def _on_toggle(self, value):
        def _f():
            if self._vars[value].get():
                self._selected_values.add(value)
            else:
                self._selected_values.discard(value)
            self._refresh_title()
            if self._on_change:
                self._on_change()
        return _f

    def _refresh_title(self):
        self.btn.config(text=f"{self.title_base} ({len(self._selected_values)})")

    def select_all(self):
        for v in self._vars.values():
            v.set(True)
        self._selected_values = set(self._vars.keys())
        self._refresh_title()
        if self._on_change:
            self._on_change()

    def select_none(self):
        for v in self._vars.values():
            v.set(False)
        self._selected_values.clear()
        self._refresh_title()
        if self._on_change:
            self._on_change()

    def get_selected_values(self):
        return list(self._selected_values)

    def get_selected_labels(self):
        sel = set(self._selected_values)
        labels = []
        for tup in self._items:
            if self.color_mode:
                label, value, _ = tup
            else:
                label, value = tup
            if value in sel:
                labels.append(label)
        return labels


# ================== APP ==================
class App(tk.Tk):
    SUMMARY_MAX_ITEMS = 3

    def __init__(self):
        super().__init__()
        self.title("Facturación Psicología – Citas")
        # Altura reducida para 1024x768
        self.geometry("1024x720")
        self.configure(bg=BRAND["BG"])
        self.resizable(True, True)

        self._init_done = False
        self._swatches: dict[str, tk.PhotoImage] = {}
        self._bg_tags: set[str] = set()

        self.selected_rows: set[str] = set()
        self.sort_state: dict[str, bool] = {}
        self.all_rows: list[dict] = []
        self.filtered_rows: list[dict] = []

        self._build_style()
        self._build_header()
        self._build_body()

        mes_actual = datetime.now().month
        self.menu_meses.set_items(
            [(lbl, val) for (lbl, val) in MESES],
            select_all=False,
            preselect_values=[mes_actual],
        )
        self._update_months_summary()

        self._init_done = True
        self.load_rows()

        # Callbacks filtros
        self.menu_meses.set_on_change(
            lambda: (
                self._init_done and self._update_months_summary(),
                self._init_done and self.load_rows(),
            )
        )

        def _on_any_filter_change():
            if not self._init_done:
                return
            self._update_filters_summary()
            self._refresh_colors_menu_dynamic()
            self.apply_filters(auto_select_all=True)

        self.menu_estados.set_on_change(_on_any_filter_change)
        self.menu_metodos.set_on_change(_on_any_filter_change)
        self.menu_pacientes.set_on_change(_on_any_filter_change)
        self.menu_colores.set_on_change(
            lambda: (
                self._init_done and self._update_filters_summary(),
                self._init_done and self.apply_filters(auto_select_all=True),
            )
        )

    # ---------- Estilos y cabecera ----------
    def _build_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        style.configure(".", background=BRAND["BG"], foreground=BRAND["TEXT"])

        # Fondo interior (zona central)
        style.configure("CardInset.TFrame",
                        background=BRAND["BG"])

        # Texto del total / estado en la franja inferior
        style.configure("Total.TLabel",
                        background=BRAND["BG"],
                        foreground=BRAND["TEXT_INV"],
                        font=("Segoe UI", 11, "bold"))

        # Frame específico para la franja inferior
        style.configure("Bottom.TFrame",
                        background=BRAND["BG"])

        # Labels dentro de secciones
        style.configure("Label.TLabel",
                        background=BRAND["CARD"],
                        foreground=BRAND["TEXT"])
        style.configure("Muted.TLabel",
                        background=BRAND["CARD"],
                        foreground=BRAND["MUTED"])
        style.configure("Bold.TLabel",
                        background=BRAND["CARD"],
                        foreground=BRAND["TEXT"],
                        font=("Segoe UI", 9, "bold"))
        style.configure("BoldAccent.TLabel",
                        background=BRAND["CARD"],
                        foreground=BRAND["ACCENT"],
                        font=("Segoe UI", 10, "bold"))

        # Entradas
        style.configure("Entry.TEntry",
                        fieldbackground=BRAND["CONTROL"],
                        foreground=BRAND["TEXT"],
                        padding=4,
                        borderwidth=1,
                        relief="flat")
        style.map("Entry.TEntry",
                  focuscolor=[("focus", BRAND["ACCENT"])],
                  bordercolor=[("focus", BRAND["ACCENT"])])

        # Menús filtro
        style.configure("Filter.TMenubutton",
                        background=BRAND["CONTROL"],
                        foreground=BRAND["TEXT"],
                        bordercolor=BRAND["BORDER"],
                        borderwidth=1,
                        relief="flat",
                        padding=6)
        style.map("Filter.TMenubutton",
                  background=[("active", "#ecece8")])

        # Botón principal
        style.configure("Accent.TButton",
                        background=BRAND["ACCENT"],
                        foreground="#ffffff",
                        padding=8,
                        borderwidth=0,
                        relief="flat")
        style.map("Accent.TButton",
                  background=[("active", BRAND["ACCENT_H"])],
                  foreground=[("disabled", "#ffffff")])

        # Botones secundarios
        style.configure("Secondary.TButton",
                        background=BRAND["CONTROL"],
                        foreground=BRAND["TEXT"],
                        padding=6,
                        borderwidth=1,
                        relief="flat")
        style.map("Secondary.TButton",
                  background=[("active", "#ecece8")])

        # Tabla
        style.configure("Clean.Treeview",
                        background=BRAND["CONTROL"],
                        fieldbackground=BRAND["CONTROL"],
                        foreground=BRAND["TEXT"],
                        rowheight=26,
                        bordercolor=BRAND["BORDER"])
        style.configure("Clean.Treeview.Heading",
                        background=BRAND["TABLE_HDR"],
                        foreground=BRAND["TEXT"],
                        relief="flat",
                        bordercolor=BRAND["BORDER"],
                        font=("Segoe UI", 9, "bold"))
        style.map("Clean.Treeview.Heading",
                  background=[("active", BRAND["TABLE_HDR"])])
        style.map("Clean.Treeview",
                  background=[("selected", BRAND["SEL_BG"])],
                  foreground=[("selected", BRAND["TEXT"])])

    def _build_header(self):
        header = tk.Frame(self, bg=BRAND["BG"])
        header.pack(fill="x")

        self._logo_img = None
        try:
            img = tk.PhotoImage(file=LOGO_PATH)
            h = img.height()
            if h != LOGO_HEIGHT:
                ratio = h / LOGO_HEIGHT
                if ratio > 1:
                    img = img.subsample(max(1, int(round(ratio))))
                elif ratio < 1:
                    img = img.zoom(max(1, int(round(1 / ratio))))
            self._logo_img = img
        except Exception:
            pass

        tk.Label(header, image=self._logo_img, bg=BRAND["BG"]).pack(side="left", padx=14, pady=10)
        tk.Label(
            header,
            text="Psicología y Vida – Facturación",
            bg=BRAND["BG"],
            fg=BRAND["TEXT_INV"],
            font=("Segoe UI", 14, "bold"),
        ).pack(side="left", padx=(10, 0))

    # ---------- Helper secciones ----------
    def _make_section(self, parent, title: str):
        """
        Sección con:
        - Franja superior verde a todo el ancho con texto dorado.
        - Cuerpo con fondo CARD y marco dorado.
        """
        wrapper = ttk.Frame(parent, style="CardInset.TFrame")
        wrapper.columnconfigure(0, weight=1)

        # Cabecera
        header = tk.Frame(wrapper, bg=BRAND["BG"], height=28)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)

        tk.Label(
            header,
            text=title,
            bg=BRAND["BG"],
            fg="#c88f42",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
            padx=8,
        ).pack(fill="both", expand=True)

        # Cuerpo
        body = tk.Frame(
            wrapper,
            bg=BRAND["CARD"],
            highlightthickness=2,
            highlightbackground=BRAND["ACCENT"],
            highlightcolor=BRAND["ACCENT"],
            padx=12,
            pady=12,
        )
        body.grid(row=1, column=0, sticky="nsew")
        wrapper.rowconfigure(1, weight=1)

        return wrapper, body

    # ---------- Cuerpo ----------
    def _build_body(self):
        root = ttk.Frame(self, padding=(10, 10, 10, 10), style="CardInset.TFrame")
        root.pack(fill="both", expand=True)

        root.columnconfigure(0, weight=3, uniform="cols")   # izquierda (datos + filtros)
        root.columnconfigure(1, weight=2, uniform="cols")   # derecha (configuración)

        # ---- Datos de facturación (fila 0, col 0)
        datos_wrapper, datos = self._make_section(root, "Datos de facturación")
        datos_wrapper.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 4))

        for c in range(6):
            datos.columnconfigure(c, weight=1)

        ttk.Label(datos, text="Nº factura inicial:", style="Label.TLabel").grid(row=0, column=0, sticky="w")
        self.var_num = tk.StringVar(value="1")
        ttk.Entry(datos, textvariable=self.var_num, width=8, style="Entry.TEntry").grid(
            row=0, column=1, sticky="w", padx=(6, 16)
        )

        ttk.Label(datos, text="Año:", style="Label.TLabel").grid(row=0, column=2, sticky="w")
        self.var_year = tk.StringVar(value=str(datetime.now().year))
        ent_year = ttk.Entry(datos, textvariable=self.var_year, width=10, style="Entry.TEntry")
        ent_year.grid(row=0, column=3, sticky="w", padx=(6, 16))
        ent_year.bind("<Return>", lambda e: self.load_rows())
        ent_year.bind("<FocusOut>", lambda e: self.load_rows())

        self.menu_meses = MultiSelectMenu(datos, "Meses")
        self.menu_meses.widget().grid(row=0, column=4, sticky="w")

        # ---- Filtros (debajo de Datos: fila 1, col 0)
        filtros_wrapper, filtros = self._make_section(root, "Filtros")
        filtros_wrapper.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(4, 8))

        for c in range(4):
            filtros.columnconfigure(c, weight=1)

        self.menu_estados = MultiSelectMenu(filtros, "Estados")
        self.menu_metodos = MultiSelectMenu(filtros, "Métodos de pago")
        self.menu_pacientes = MultiSelectMenu(filtros, "Pacientes")
        self.menu_colores = MultiSelectMenu(filtros, "Colores", color_mode=True)

        self.menu_estados.widget().grid(row=0, column=0, sticky="w", padx=(0, 6), pady=(0, 6))
        self.menu_metodos.widget().grid(row=0, column=1, sticky="w", padx=(6, 6), pady=(0, 6))
        self.menu_pacientes.widget().grid(row=0, column=2, sticky="w", padx=(6, 6), pady=(0, 6))
        self.menu_colores.widget().grid(row=0, column=3, sticky="w", padx=(6, 0), pady=(0, 6))

        # ---- Configuración (a la derecha, ocupando filas 0 y 1)
        conf_wrapper, conf = self._make_section(root, "Configuración")
        conf_wrapper.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(8, 0), pady=(0, 8))

        rowi = 0
        ttk.Label(conf, text="Meses:", style="Bold.TLabel").grid(row=rowi, column=0, sticky="w")
        self.var_mes_res = tk.StringVar(value="")
        ttk.Label(conf, textvariable=self.var_mes_res, style="Muted.TLabel").grid(row=rowi, column=1, sticky="w")
        rowi += 1

        ttk.Label(conf, text="Estados:", style="Bold.TLabel").grid(row=rowi, column=0, sticky="w")
        self.var_res_est = tk.StringVar(value="")
        ttk.Label(conf, textvariable=self.var_res_est, style="Muted.TLabel").grid(row=rowi, column=1, sticky="w")
        rowi += 1

        ttk.Label(conf, text="Métodos de pago:", style="Bold.TLabel").grid(row=rowi, column=0, sticky="w")
        self.var_res_met = tk.StringVar(value="")
        ttk.Label(conf, textvariable=self.var_res_met, style="Muted.TLabel").grid(row=rowi, column=1, sticky="w")
        rowi += 1

        ttk.Label(conf, text="Pacientes:", style="Bold.TLabel").grid(row=rowi, column=0, sticky="w")
        self.var_res_pac = tk.StringVar(value="")
        ttk.Label(conf, textvariable=self.var_res_pac, style="Muted.TLabel").grid(row=rowi, column=1, sticky="w")
        rowi += 1

        ttk.Label(conf, text="Colores:", style="Bold.TLabel").grid(row=rowi, column=0, sticky="w")
        self.var_res_col = tk.StringVar(value="")
        ttk.Label(conf, textvariable=self.var_res_col, style="Muted.TLabel").grid(row=rowi, column=1, sticky="w")

        # Ajuste de filas del root (las dos primeras no expanden, la tabla sí)
        root.rowconfigure(0, weight=0)
        root.rowconfigure(1, weight=0)
        root.rowconfigure(2, weight=0)
        root.rowconfigure(3, weight=1)

        # ---- Acciones selección masiva
        mass = ttk.Frame(root, padding=(0, 0), style="CardInset.TFrame")
        mass.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Button(mass, text="Seleccionar todas", style="Secondary.TButton",
                   command=self.select_visible_rows).pack(side="left")
        ttk.Button(mass, text="Desmarcar todas", style="Secondary.TButton",
                   command=self.unselect_visible_rows).pack(side="left", padx=(10, 0))

        # ---- Tabla
        table_card = ttk.Frame(root, padding=0, style="CardInset.TFrame")
        table_card.grid(row=3, column=0, columnspan=2, sticky="nsew")

        table_frame = ttk.Frame(table_card, padding=(0, 0), style="CardInset.TFrame")
        table_frame.pack(fill="both", expand=True)

        columns = ("Sel", "Nombre", "DNI", "Fecha consulta", "Precio", "Método", "Estado")
        self.tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="tree headings",
            selectmode="browse",
            height=16,
            style="Clean.Treeview",
        )
        self.tree.heading("#0", text="Color")
        self.tree.column("#0", width=56, anchor="center", stretch=False)

        for col, width, anchor in [
            ("Sel", 60, "center"),
            ("Nombre", 240, "w"),
            ("DNI", 120, "w"),
            ("Fecha consulta", 160, "w"),
            ("Precio", 90, "e"),
            ("Método", 130, "w"),
            ("Estado", 120, "w"),
        ]:
            self.tree.heading(col, text=col, command=lambda c=col: self.sort_by_column(c))
            self.tree.column(col, width=width, anchor=anchor, stretch=True)

        self.tree.pack(side="left", fill="both", expand=True)
        vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        vsb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.bind("<Button-1>", self.on_tree_click)

        # ---- Botonera inferior
        bottom = ttk.Frame(root, padding=(0, 6), style="Bottom.TFrame")
        bottom.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        self.btn_gen_sel = ttk.Button(
            bottom,
            text="GENERAR FACTURAS",
            style="Accent.TButton",
            command=self.on_generate_selected,
        )
        self.btn_gen_sel.pack(side="left")

        self.var_total = tk.StringVar(value="TOTAL: 0€")
        ttk.Label(bottom, textvariable=self.var_total, style="Total.TLabel").pack(side="left", padx=14)

        self.status = ttk.Label(bottom, text="", style="Total.TLabel")
        self.status.pack(side="right")

    # ---------- Resúmenes ----------
    def _format_list_for_label(self, labels, max_items=None):
        max_items = self.SUMMARY_MAX_ITEMS if max_items is None else max_items
        labels = [l for l in labels if l]
        if not labels:
            return "(ninguno)"
        if len(labels) <= max_items:
            return ", ".join(labels)
        shown = labels[:max_items]
        extra = len(labels) - max_items
        return ", ".join(shown) + f" +{extra}"

    def _format_months_summary(self, month_values):
        labels = [MONTH_VALUE_TO_LABEL.get(int(v), str(v)) for v in sorted(set(map(int, month_values)))]
        return self._format_list_for_label(labels)

    def _update_months_summary(self):
        self.var_mes_res.set(self._format_months_summary(self.menu_meses.get_selected_values()))

    def _update_filters_summary(self):
        est = self.menu_estados.get_selected_labels()
        met = self.menu_metodos.get_selected_labels()
        pac = self.menu_pacientes.get_selected_labels()
        col = self.menu_colores.get_selected_labels()
        self.var_res_est.set(self._format_list_for_label(est))
        self.var_res_met.set(self._format_list_for_label(met))
        self.var_res_pac.set(self._format_list_for_label(pac))
        self.var_res_col.set(self._format_list_for_label(col))

    # ---------- Datos y filtros ----------
    def _selected_months(self):
        vals = self.menu_meses.get_selected_values()
        return sorted({int(v) for v in vals})

    def load_rows(self):
        try:
            year = int(self.var_year.get().strip())
        except ValueError:
            messagebox.showerror("Dato inválido", "Año debe ser un entero.")
            return
        months = self._selected_months()
        if not months:
            messagebox.showerror("Dato inválido", "Selecciona al menos un mes (Menú Meses).")
            return

        self.status.config(text="Cargando…")
        self.btn_gen_sel.config(state="disabled")
        self.tree.delete(*self.tree.get_children())
        self.selected_rows.clear()
        self.sort_state.clear()

        def worker():
            try:
                data = month_events_for_gui_multi(
                    months=months,
                    year=year,
                    calendar_id="primary",
                    patients_path="pacientes.xlsx",
                )
                estados = sorted({(r["estado"] or "").strip() for r in data}, key=lambda s: s.lower())
                methods = sorted({(r["method"] or "").strip() for r in data if r.get("method")}, key=lambda s: s.lower())
                patients = get_patient_names("pacientes.xlsx")
                self.all_rows = data

                def after_ui():
                    # Estados: preferir “en tratamiento”
                    items_est = [(s or "(vacío)", s) for s in estados]
                    pre_est = [s for s in estados if s.lower() == "en tratamiento"]
                    self.menu_estados.set_items(items_est, select_all=False, preselect_values=pre_est or estados)

                    # Métodos: preferir “bizum”
                    items_met = [(m or "(vacío)", m) for m in methods]
                    pre_met = [m for m in methods if m.lower() == "bizum"]
                    self.menu_metodos.set_items(items_met, select_all=False, preselect_values=pre_met or methods)

                    # Pacientes: todos
                    self.menu_pacientes.set_items([(p, p) for p in patients], select_all=True)

                    # Colores dinámicos
                    self._refresh_colors_menu_dynamic(initial=True)

                    self._update_months_summary()
                    self._update_filters_summary()
                    self.apply_filters(auto_select_all=True)

                self.after(0, after_ui)
            except Exception as e:
                self.after(0, lambda e=e: messagebox.showerror("Error", str(e)))
            finally:
                self.after(0, lambda: (self.btn_gen_sel.config(state="normal"), self.status.config(text="")))

        threading.Thread(target=worker, daemon=True).start()

    def _available_colors_given_other_filters(self):
        sel_states = set(self.menu_estados.get_selected_values())
        sel_methods = set(self.menu_metodos.get_selected_values())
        sel_patients = set(self.menu_pacientes.get_selected_values())

        def ok_state(r):
            return (not sel_states) or ((r["estado"] or "") in sel_states)

        def ok_method(r):
            m = (r["method"] or "")
            return (not sel_methods) or (m in sel_methods)

        def ok_patient(r):
            return (not sel_patients) or (r["nombre"] in sel_patients)

        rows = [r for r in self.all_rows if ok_state(r) and ok_method(r) and ok_patient(r)]
        hexes = []
        for r in rows:
            hx = (r.get("colorHex") or "").strip().lower()
            if hx:
                hexes.append(hx)
        return sorted(set(hexes))

    def _refresh_colors_menu_dynamic(self, initial=False):
        present_hexes = self._available_colors_given_other_filters()
        items = []
        default_pre = []
        for hx in present_hexes:
            label = hx
            items.append((label, hx, hx))
            if not _is_redish(hx):
                default_pre.append(hx)

        old_selected = set(self.menu_colores.get_selected_values())
        if initial:
            pre = default_pre or present_hexes
        else:
            # valores válidos en el menú actual
            valid_values = {value for (_label, value, _hex) in items}
            inter = list(old_selected.intersection(valid_values))
            pre = inter if inter else (default_pre or present_hexes)

        self.menu_colores.set_items(items, select_all=False, preselect_values=pre)

    def _apply_current_filters(self):
        sel_states = set(self.menu_estados.get_selected_values())
        sel_methods = set(self.menu_metodos.get_selected_values())
        sel_patients = set(self.menu_pacientes.get_selected_values())
        sel_colors = set(self.menu_colores.get_selected_values())

        def ok_state(r):
            return (not sel_states) or ((r["estado"] or "") in sel_states)

        def ok_method(r):
            m = (r["method"] or "")
            return (not sel_methods) or (m in sel_methods)

        def ok_patient(r):
            return (not sel_patients) or (r["nombre"] in sel_patients)

        def ok_color(r):
            hx = (r.get("colorHex") or "").strip().lower()
            return (not sel_colors) or (hx in sel_colors)

        return [r for r in self.all_rows if ok_state(r) and ok_method(r) and ok_patient(r) and ok_color(r)]

    def apply_filters(self, auto_select_all=False):
        rows = self._apply_current_filters()
        self._fill_table(rows)
        if auto_select_all:
            self.select_visible_rows()
        self._update_total_selected()

    # ---------- Tabla ----------
    def _get_swatch(self, hexcolor, size=14):
        if not hexcolor:
            hexcolor = "#CCCCCC"
        if hexcolor not in self._swatches:
            img = tk.PhotoImage(width=size, height=size)
            img.put(hexcolor, to=(0, 0, size, size))
            self._swatches[hexcolor] = img
        return self._swatches[hexcolor]

    def _ensure_bg_tag(self, hexcolor: str):
        if not hexcolor:
            hexcolor = "#cccccc"
        tag_name = f"bg_{hexcolor[1:].lower()}"
        if tag_name in self._bg_tags:
            return tag_name
        bg_light = _tint_to_white(hexcolor, alpha=0.90)
        try:
            self.tree.tag_configure(tag_name, background=bg_light)
        except Exception:
            pass
        self._bg_tags.add(tag_name)
        return tag_name

    def _fill_table(self, rows):
        self.tree.delete(*self.tree.get_children())
        self.filtered_rows = rows
        self.selected_rows.clear()
        for i, r in enumerate(rows):
            sel_txt = UNCHECKED
            fecha_txt = r["fecha"].strftime("%Y-%m-%d %H:%M") if r.get("fecha") else ""
            precio_txt = "" if r.get("price") is None else f"{r['price']:.2f}"
            metodo_txt = (r.get("method") or "").strip()
            hexcolor = (r.get("colorHex") or "#cccccc")
            img = self._get_swatch(hexcolor)
            tag_bg = self._ensure_bg_tag(hexcolor)

            iid = f"row-{i}"
            self.tree.insert(
                "",
                "end",
                iid=iid,
                text="",
                image=img,
                values=(sel_txt, r["nombre"], r["dni"], fecha_txt, precio_txt, metodo_txt, r["estado"]),
                tags=(tag_bg,),
            )

    def _update_total_selected(self):
        total = 0.0
        for iid in self.tree.get_children(""):
            if iid in self.selected_rows:
                precio_txt = self.tree.set(iid, "Precio")
                try:
                    total += float(precio_txt) if precio_txt else 0.0
                except Exception:
                    pass
        if abs(total - round(total)) < 1e-9:
            self.var_total.set(f"TOTAL: {int(round(total))}€")
        else:
            self.var_total.set(f"TOTAL: {total:.2f}€")

    def select_visible_rows(self):
        for iid in self.tree.get_children(""):
            self.selected_rows.add(iid)
            self.tree.set(iid, "Sel", CHECKED)
        self._update_total_selected()

    def unselect_visible_rows(self):
        for iid in self.tree.get_children(""):
            if iid in self.selected_rows:
                self.selected_rows.remove(iid)
            self.tree.set(iid, "Sel", UNCHECKED)
        self._update_total_selected()

    # ---------- Interacciones / ordenación ----------
    def on_tree_click(self, event):
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if iid in self.selected_rows:
            self.selected_rows.remove(iid)
            self.tree.set(iid, "Sel", UNCHECKED)
        else:
            self.selected_rows.add(iid)
            self.tree.set(iid, "Sel", CHECKED)
        self._update_total_selected()

    def sort_by_column(self, col_name):
        col_index = {
            "Sel": 0,
            "Nombre": 1,
            "DNI": 2,
            "Fecha consulta": 3,
            "Precio": 4,
            "Método": 5,
            "Estado": 6,
        }[col_name]
        items = [(iid, self.tree.item(iid, "values")) for iid in self.tree.get_children("")]

        def keyfunc(item):
            vals = item[1]
            val = vals[col_index]
            if col_name == "Precio":
                try:
                    return float(val) if val != "" else -1.0
                except Exception:
                    return -1.0
            if col_name == "Fecha consulta":
                try:
                    return datetime.strptime(val, "%Y-%m-%d %H:%M")
                except Exception:
                    return datetime(1900, 1, 1)
            return str(val).lower()

        asc = self.sort_state.get(col_name, True)
        items.sort(key=keyfunc, reverse=not asc)
        self.sort_state[col_name] = not asc
        for idx, (iid, _) in enumerate(items):
            self.tree.move(iid, "", idx)

    # ---------- Generación ----------
    def on_generate_selected(self):
        try:
            nstart = int(self.var_num.get().strip())
        except ValueError:
            messagebox.showerror("Dato inválido", "Número de factura debe ser un entero.")
            return
        months = self._selected_months()
        if not months:
            messagebox.showerror("Dato inválido", "Selecciona al menos un mes (Menú Meses).")
            return
        month_ref = sorted(months)[0]
        try:
            year = int(self.var_year.get().strip())
        except ValueError:
            messagebox.showerror("Dato inválido", "Año debe ser un entero.")
            return
        if not self.selected_rows:
            messagebox.showwarning("Sin selección", "Marca al menos una cita o usa 'Seleccionar visibles'.")
            return

        rows = []
        for iid in self.tree.get_children(""):
            if iid in self.selected_rows:
                vals = self.tree.item(iid, "values")
                nombre, dni = vals[1], vals[2]
                fecha_txt, precio_txt, metodo_txt, estado = vals[3], vals[4], vals[5], vals[6]
                for r in self.filtered_rows:
                    r_fecha = r["fecha"].strftime("%Y-%m-%d %H:%M") if r.get("fecha") else ""
                    r_precio = "" if r.get("price") is None else f"{r['price']:.2f}"
                    r_metodo = (r.get("method") or "").strip()
                    if (
                        r["nombre"] == nombre
                        and r["dni"] == dni
                        and r_fecha == fecha_txt
                        and r_precio == precio_txt
                        and r_metodo == metodo_txt
                        and r["estado"] == estado
                    ):
                        rows.append(r)
                        break

        if not rows:
            messagebox.showwarning("Sin datos", "No se pudieron identificar las filas seleccionadas.")
            return

        self.btn_gen_sel.config(state="disabled")
        self.status.config(text="Generando facturas…")

        def worker():
            try:
                probe = generate_invoices_from_selection(
                    nstart=nstart,
                    month=month_ref,
                    year=year,
                    selected_rows=rows,
                    patients_path="pacientes.xlsx",
                    template_path="plantilla.xlsx",
                    outdir="out",
                    dry_run=True,
                    duplicate_mode="error",
                )
                dups = probe.get("duplicates", [])

                def do_real_run(mode: str):
                    try:
                        res2 = generate_invoices_from_selection(
                            nstart=nstart,
                            month=month_ref,
                            year=year,
                            selected_rows=rows,
                            patients_path="pacientes.xlsx",
                            template_path="plantilla.xlsx",
                            outdir="out",
                            dry_run=False,
                            duplicate_mode=mode,
                        )
                        self.after(
                            0,
                            lambda: (
                                messagebox.showinfo(
                                    "OK",
                                    f"Finalizado.\nFacturas generadas: {res2['facturas_generadas']}",
                                ),
                                self.status.config(text=""),
                                self.btn_gen_sel.config(state="normal"),
                            ),
                        )
                    except Exception as e2:
                        self.after(
                            0,
                            lambda e2=e2: (
                                messagebox.showerror("Error", str(e2)),
                                self.status.config(text=""),
                                self.btn_gen_sel.config(state="normal"),
                            ),
                        )

                if not dups:
                    # Sin duplicados: generamos y saltamos existentes por seguridad
                    do_real_run("skip")
                    return

                def open_dup_dialog():
                    win = tk.Toplevel(self)
                    win.title("Facturas ya existentes")
                    win.geometry("700x420")
                    win.grab_set()

                    ttk.Label(
                        win,
                        text="Se han detectado números de factura ya existentes:",
                        style="Bold.TLabel",
                    ).pack(anchor="w", padx=10, pady=(10, 4))

                    frm = ttk.Frame(win)
                    frm.pack(fill="both", expand=True, padx=10, pady=(0, 10))

                    txt = tk.Text(frm, wrap="none", height=16)
                    vs = ttk.Scrollbar(frm, orient="vertical", command=txt.yview)
                    txt.configure(yscrollcommand=vs.set)
                    txt.pack(side="left", fill="both", expand=True)
                    vs.pack(side="right", fill="y")

                    for d in dups:
                        txt.insert("end", f"{d.get('numero','?')} – fichero: {d.get('archivo','')}\n")
                    txt.configure(state="disabled")

                    btns = ttk.Frame(win)
                    btns.pack(fill="x", pady=8)

                    def _do_copy():
                        win.destroy()
                        self.status.config(text="Generando (copias para duplicados)…")
                        threading.Thread(target=lambda: do_real_run("copy"), daemon=True).start()

                    def _do_skip():
                        win.destroy()
                        self.status.config(text="Generando (solo no repetidas)…")
                        threading.Thread(target=lambda: do_real_run("skip"), daemon=True).start()

                    def _do_cancel():
                        win.destroy()
                        self.status.config(text="")
                        self.btn_gen_sel.config(state="normal")

                    win.protocol("WM_DELETE_WINDOW", _do_cancel)
                    win.bind("<Escape>", lambda e: _do_cancel())

                    ttk.Button(btns, text="Crear copias", style="Accent.TButton", command=_do_copy).pack(
                        side="left", padx=5
                    )
                    ttk.Button(btns, text="Sólo no repetidas", style="Secondary.TButton", command=_do_skip).pack(
                        side="left", padx=5
                    )
                    ttk.Button(btns, text="Cancelar", style="Secondary.TButton", command=_do_cancel).pack(
                        side="left", padx=5
                    )

                self.after(0, open_dup_dialog)
            except Exception as e:
                self.after(
                    0,
                    lambda e=e: (
                        messagebox.showerror("Error", str(e)),
                        self.status.config(text=""),
                        self.btn_gen_sel.config(state="normal"),
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()


# ---- Arranque ----
if __name__ == "__main__":
    App().mainloop()
