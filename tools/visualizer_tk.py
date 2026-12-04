"""Visualizer simples (Tkinter) para preços no banco DEV.

Objetivo: uma UI leve (sem instalar libs) para inspecionar rapidamente
os produtos já gravados no banco de desenvolvimento.

Uso:
  ./.venv/Scripts/python.exe tools/visualizer_tk.py

Variáveis (opcional):
  - VISUALIZER_TIPO_PRODUTO
  - VISUALIZER_LIMIT
"""

from __future__ import annotations

import json
import os
import sys
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tkinter import messagebox, ttk

from sqlalchemy import text

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.connection import DATABASE_URL, SessionLocal


@dataclass(frozen=True)
class LinhaPreco:
    nome_produto: str
    marca: str | None
    preco: Decimal
    data_pesquisa: datetime


@dataclass(frozen=True)
class ResumoTipo:
    total: int
    preco_min: Decimal | None
    preco_max: Decimal | None
    preco_medio: Decimal | None
    ultima_pesquisa: datetime | None


# Paleta simples (dark)
COR_BG = "#0f1226"
COR_PANEL = "#141a33"
COR_CARD = "#1b2342"
COR_BORDA = "#2a3360"
COR_TEXTO = "#e8ecff"
COR_SUBTEXTO = "#a9b0d6"
COR_ACENTO = "#9b5cff"


def _sanitizar_database_url(url: str) -> str:
    # Evita printar senha no console
    if "@" not in url:
        return url
    return url.split("@", maxsplit=1)[-1]


def carregar_tipos_produto() -> list[str]:
    query = text(
        """
        SELECT tipo_produto
        FROM public.tipos_produto
        WHERE ativo = TRUE
        ORDER BY tipo_produto
        """
    )
    with SessionLocal() as session:
        return [str(row[0]) for row in session.execute(query).all()]


def carregar_resumo(*, tipo_produto: str) -> ResumoTipo:
    query = text(
        """
        SELECT
            COUNT(*) AS total,
            MIN(pp.preco) AS preco_min,
            MAX(pp.preco) AS preco_max,
            AVG(pp.preco) AS preco_medio,
            MAX(pp.data_pesquisa) AS ultima_pesquisa
        FROM public.pesquisa_preco pp
        JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
        WHERE lower(tp.tipo_produto) = lower(:tipo_produto)
        """
    )
    with SessionLocal() as session:
        row = session.execute(query, {"tipo_produto": tipo_produto}).mappings().one()

    return ResumoTipo(
        total=int(row["total"] or 0),
        preco_min=row["preco_min"],
        preco_max=row["preco_max"],
        preco_medio=row["preco_medio"],
        ultima_pesquisa=row["ultima_pesquisa"],
    )


def carregar_precos(*, tipo_produto: str, limite: int) -> list[LinhaPreco]:
    query = text(
        """
        SELECT pp.nome_produto, pp.marca, pp.preco, pp.data_pesquisa
        FROM public.pesquisa_preco pp
        JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
        WHERE lower(tp.tipo_produto) = lower(:tipo_produto)
        ORDER BY pp.data_pesquisa DESC
        LIMIT :limite
        """
    )
    with SessionLocal() as session:
        rows = (
            session.execute(query, {"tipo_produto": tipo_produto, "limite": limite})
            .mappings()
            .all()
        )

    return [
        LinhaPreco(
            nome_produto=str(row["nome_produto"]),
            marca=str(row["marca"]) if row["marca"] is not None else None,
            preco=row["preco"],
            data_pesquisa=row["data_pesquisa"],
        )
        for row in rows
    ]


def _formatar_preco(v: Decimal | None) -> str:
    if v is None:
        return "-"
    return f"R$ {v:.2f}"


def _formatar_data(v: datetime | None) -> str:
    if v is None:
        return "-"
    return v.isoformat(sep=" ", timespec="seconds")


class VisualizerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Dashboard de Preços (DEV) - Pichau")
        self.root.geometry("1280x720")
        self.root.configure(bg=COR_BG)

        self._linhas: list[LinhaPreco] = []
        self._resumo: ResumoTipo | None = None

        self._montar_estilos()
        self._montar_layout()

        self._carregar_tipos_iniciais()
        self.atualizar()

    def _montar_estilos(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background=COR_BG)
        style.configure("Panel.TFrame", background=COR_PANEL)
        style.configure("Card.TFrame", background=COR_CARD, relief="solid", borderwidth=1)

        style.configure("TLabel", background=COR_BG, foreground=COR_TEXTO)
        style.configure("Sub.TLabel", background=COR_BG, foreground=COR_SUBTEXTO)
        style.configure("Panel.TLabel", background=COR_PANEL, foreground=COR_TEXTO)
        style.configure("CardTitle.TLabel", background=COR_CARD, foreground=COR_SUBTEXTO)
        style.configure("CardValue.TLabel", background=COR_CARD, foreground=COR_TEXTO, font=("Segoe UI", 18, "bold"))

        style.configure(
            "TButton",
            background=COR_ACENTO,
            foreground=COR_TEXTO,
            borderwidth=0,
            padding=(10, 6),
        )
        style.map("TButton", background=[("active", "#b07bff")])

        style.configure("TEntry", fieldbackground=COR_PANEL, foreground=COR_TEXTO)
        style.configure("TCombobox", fieldbackground=COR_PANEL, foreground=COR_TEXTO)

        style.configure(
            "Treeview",
            background=COR_PANEL,
            fieldbackground=COR_PANEL,
            foreground=COR_TEXTO,
            rowheight=26,
            bordercolor=COR_BORDA,
            borderwidth=1,
        )
        style.configure(
            "Treeview.Heading",
            background=COR_CARD,
            foreground=COR_TEXTO,
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#2b2f55")])

    def _montar_layout(self) -> None:
        self.root.columnconfigure(0, weight=0)
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        self.sidebar = ttk.Frame(self.root, style="Panel.TFrame", padding=14)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.configure(width=260)

        ttk.Label(self.sidebar, text="Dashboard", style="Panel.TLabel", font=("Segoe UI", 16, "bold")).pack(
            side=tk.TOP, anchor=tk.W
        )
        ttk.Label(self.sidebar, text="Preços Pichau (DEV)", style="Panel.TLabel").pack(
            side=tk.TOP, anchor=tk.W, pady=(2, 14)
        )

        ttk.Label(
            self.sidebar,
            text=f"DB: {_sanitizar_database_url(DATABASE_URL)}",
            style="Panel.TLabel",
            wraplength=230,
        ).pack(side=tk.TOP, anchor=tk.W, pady=(0, 14))

        ttk.Label(self.sidebar, text="Categoria:", style="Panel.TLabel").pack(side=tk.TOP, anchor=tk.W)

        self.tipo_var = tk.StringVar(value=os.getenv("VISUALIZER_TIPO_PRODUTO", "mouse"))
        self.combo_tipo = ttk.Combobox(
            self.sidebar,
            textvariable=self.tipo_var,
            width=28,
            state="readonly",
        )
        self.combo_tipo.pack(side=tk.TOP, anchor=tk.W, pady=(6, 12))

        ttk.Label(self.sidebar, text="Limite (itens):", style="Panel.TLabel").pack(side=tk.TOP, anchor=tk.W)

        self.limite_var = tk.StringVar(value=os.getenv("VISUALIZER_LIMIT", "200"))
        self.input_limite = ttk.Entry(self.sidebar, textvariable=self.limite_var, width=10)
        self.input_limite.pack(side=tk.TOP, anchor=tk.W, pady=(6, 14))

        self.botao_atualizar_sidebar = ttk.Button(self.sidebar, text="Atualizar", command=self.atualizar)
        self.botao_atualizar_sidebar.pack(side=tk.TOP, anchor=tk.W, fill=tk.X, pady=(0, 8))

        self.botao_json = ttk.Button(self.sidebar, text="Imprimir JSON", command=self.imprimir_json)
        self.botao_json.pack(side=tk.TOP, anchor=tk.W, fill=tk.X)

        self.main = ttk.Frame(self.root, padding=16)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.columnconfigure(0, weight=1)
        self.main.rowconfigure(2, weight=1)

        top = ttk.Frame(self.main)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Busca:", style="Sub.TLabel").grid(row=0, column=0, sticky="w")
        self.busca_var = tk.StringVar(value="")
        self.input_busca = ttk.Entry(top, textvariable=self.busca_var)
        self.input_busca.grid(row=0, column=1, sticky="ew", padx=(8, 8))
        self.input_busca.bind("<KeyRelease>", lambda _evt: self._aplicar_filtro())

        self.botao_atualizar_top = ttk.Button(top, text="Recarregar", command=self.atualizar)
        self.botao_atualizar_top.grid(row=0, column=2, sticky="e")

        self.cards = ttk.Frame(self.main)
        self.cards.grid(row=1, column=0, sticky="ew", pady=(14, 14))
        for i in range(4):
            self.cards.columnconfigure(i, weight=1, uniform="card")

        self._card_total = self._criar_card(self.cards, 0, "Total no banco")
        self._card_min = self._criar_card(self.cards, 1, "Preço mínimo")
        self._card_max = self._criar_card(self.cards, 2, "Preço máximo")
        self._card_media = self._criar_card(self.cards, 3, "Preço médio")

        table_frame = ttk.Frame(self.main)
        table_frame.grid(row=2, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)

        columns = ("nome", "marca", "preco", "data")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings")
        self.tree.heading("nome", text="Nome")
        self.tree.heading("marca", text="Marca")
        self.tree.heading("preco", text="Preço")
        self.tree.heading("data", text="Data pesquisa")

        self.tree.column("nome", width=720)
        self.tree.column("marca", width=140)
        self.tree.column("preco", width=110)
        self.tree.column("data", width=200)

        scroll_y = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll_y.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll_y.grid(row=0, column=1, sticky="ns")

        self.status_var = tk.StringVar(value="")
        ttk.Label(self.main, textvariable=self.status_var, style="Sub.TLabel").grid(
            row=3, column=0, sticky="w", pady=(10, 0)
        )

    def _criar_card(self, parent: ttk.Frame, col: int, titulo: str) -> ttk.Label:
        frame = ttk.Frame(parent, style="Card.TFrame", padding=(14, 12))
        frame.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 10, 0))

        ttk.Label(frame, text=titulo, style="CardTitle.TLabel").pack(side=tk.TOP, anchor=tk.W)
        value_label = ttk.Label(frame, text="-", style="CardValue.TLabel")
        value_label.pack(side=tk.TOP, anchor=tk.W, pady=(8, 0))
        return value_label

    def _limite(self) -> int:
        try:
            limite = int((self.limite_var.get() or "200").strip())
        except ValueError:
            return 200
        return max(1, min(limite, 5000))

    def _carregar_tipos_iniciais(self) -> None:
        try:
            tipos = carregar_tipos_produto()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(
                "Erro",
                f"Falha ao carregar tipos_produto do banco.\n{type(exc).__name__}: {exc}",
            )
            tipos = []

        self.combo_tipo["values"] = tipos

        if self.tipo_var.get() not in tipos and tipos:
            self.tipo_var.set(tipos[0])

    def atualizar(self) -> None:
        tipo = (self.tipo_var.get() or "").strip()
        if not tipo:
            return

        try:
            self._resumo = carregar_resumo(tipo_produto=tipo)
            self._linhas = carregar_precos(tipo_produto=tipo, limite=self._limite())
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Erro", f"Falha ao carregar dados.\n{type(exc).__name__}: {exc}")
            return

        self._renderizar_cards()
        self._aplicar_filtro()

        ultima = _formatar_data(self._resumo.ultima_pesquisa if self._resumo else None)
        self.status_var.set(
            f"Categoria: {tipo} | Limite carregado: {len(self._linhas)} | Última pesquisa no banco: {ultima}"
        )

    def _renderizar_cards(self) -> None:
        if not self._resumo:
            self._card_total.configure(text="-")
            self._card_min.configure(text="-")
            self._card_max.configure(text="-")
            self._card_media.configure(text="-")
            return

        self._card_total.configure(text=str(self._resumo.total))
        self._card_min.configure(text=_formatar_preco(self._resumo.preco_min))
        self._card_max.configure(text=_formatar_preco(self._resumo.preco_max))
        self._card_media.configure(text=_formatar_preco(self._resumo.preco_medio))

    def _aplicar_filtro(self) -> None:
        termo = (self.busca_var.get() or "").strip().lower()

        if not termo:
            linhas = self._linhas
        else:
            linhas = [
                l
                for l in self._linhas
                if termo in l.nome_produto.lower()
                or (l.marca and termo in l.marca.lower())
            ]

        for item in self.tree.get_children():
            self.tree.delete(item)

        for linha in linhas:
            self.tree.insert(
                "",
                tk.END,
                values=(
                    linha.nome_produto,
                    linha.marca or "",
                    _formatar_preco(linha.preco),
                    linha.data_pesquisa.isoformat(sep=" ", timespec="seconds"),
                ),
            )

    def imprimir_json(self) -> None:
        tipo = (self.tipo_var.get() or "").strip()
        payload = {
            "tipo_produto": tipo,
            "limite": self._limite(),
            "resumo": {
                "total": self._resumo.total if self._resumo else 0,
                "preco_min": str(self._resumo.preco_min)
                if self._resumo and self._resumo.preco_min is not None
                else None,
                "preco_max": str(self._resumo.preco_max)
                if self._resumo and self._resumo.preco_max is not None
                else None,
                "preco_medio": str(self._resumo.preco_medio)
                if self._resumo and self._resumo.preco_medio is not None
                else None,
                "ultima_pesquisa": self._resumo.ultima_pesquisa.isoformat()
                if self._resumo and self._resumo.ultima_pesquisa
                else None,
            },
            "itens": [
                {
                    "nome_produto": l.nome_produto,
                    "marca": l.marca,
                    "preco": str(l.preco),
                    "data_pesquisa": l.data_pesquisa.isoformat(),
                }
                for l in self._linhas
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> None:
    root = tk.Tk()
    VisualizerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

