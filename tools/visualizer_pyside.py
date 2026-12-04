"""Visualizer simples (PySide6) para preços no banco DEV.

Uso:
  ./.venv/Scripts/python.exe tools\visualizer_pyside.py

Requisitos:
  - PySide6 instalado no venv
  - Banco configurado (app.conf ou variáveis DB_*)

Observação:
  Este script lê do banco configurado (use sempre DEV).
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPushButton,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except Exception as exc:  # noqa: BLE001
    raise SystemExit(
        "PySide6 não está disponível neste ambiente.\n"
        "Instale no venv com: .\\.venv\\Scripts\\python.exe -m pip install PySide6\n"
        f"Erro original: {type(exc).__name__}: {exc}"
    )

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


class JanelaVisualizer(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Visualizer de Preços (DEV) - Pichau")
        self.resize(1100, 600)

        self.label_db = QLabel(f"DB: {_sanitizar_database_url(DATABASE_URL)}")

        self.combo_tipo = QComboBox()
        self.input_limite = QLineEdit()
        self.input_limite.setPlaceholderText("Limite")
        self.input_limite.setText(os.getenv("VISUALIZER_LIMIT", "200"))
        self.botao_atualizar = QPushButton("Atualizar")
        self.botao_json = QPushButton("Imprimir JSON")

        topo = QHBoxLayout()
        topo.addWidget(QLabel("Tipo produto:"))
        topo.addWidget(self.combo_tipo, stretch=1)
        topo.addWidget(QLabel("Limite:"))
        topo.addWidget(self.input_limite)
        topo.addWidget(self.botao_atualizar)
        topo.addWidget(self.botao_json)

        self.tabela = QTableWidget(0, 4)
        self.tabela.setHorizontalHeaderLabels(
            ["Nome", "Marca", "Preço", "Data pesquisa"]
        )
        self.tabela.setSortingEnabled(True)

        layout = QVBoxLayout()
        layout.addWidget(self.label_db)
        layout.addLayout(topo)
        layout.addWidget(self.tabela)
        self.setLayout(layout)

        self.botao_atualizar.clicked.connect(self.atualizar)  # type: ignore[attr-defined]
        self.botao_json.clicked.connect(self.imprimir_json)  # type: ignore[attr-defined]

        self._linhas: list[LinhaPreco] = []

        self._carregar_tipos_iniciais()
        self.atualizar()

    def _carregar_tipos_iniciais(self) -> None:
        try:
            tipos = carregar_tipos_produto()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Erro",
                f"Falha ao carregar tipos_produto do banco.\n{type(exc).__name__}: {exc}",
            )
            tipos = []

        self.combo_tipo.clear()
        self.combo_tipo.addItems(tipos)

        tipo_env = os.getenv("VISUALIZER_TIPO_PRODUTO")
        if tipo_env:
            idx = self.combo_tipo.findText(tipo_env, Qt.MatchFixedString)
            if idx >= 0:
                self.combo_tipo.setCurrentIndex(idx)

    def _limite(self) -> int:
        try:
            limite = int(self.input_limite.text().strip() or "200")
        except ValueError:
            return 200
        return max(1, min(limite, 5000))

    def atualizar(self) -> None:
        tipo = (self.combo_tipo.currentText() or "").strip()
        if not tipo:
            return

        try:
            self._linhas = carregar_precos(tipo_produto=tipo, limite=self._limite())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Erro",
                f"Falha ao carregar preços.\n{type(exc).__name__}: {exc}",
            )
            return

        self._renderizar(self._linhas)

    def _renderizar(self, linhas: list[LinhaPreco]) -> None:
        self.tabela.setRowCount(0)
        for linha in linhas:
            row = self.tabela.rowCount()
            self.tabela.insertRow(row)

            self.tabela.setItem(row, 0, QTableWidgetItem(linha.nome_produto))
            self.tabela.setItem(row, 1, QTableWidgetItem(linha.marca or ""))
            self.tabela.setItem(row, 2, QTableWidgetItem(str(linha.preco)))
            self.tabela.setItem(row, 3, QTableWidgetItem(str(linha.data_pesquisa)))

        self.tabela.resizeColumnsToContents()

    def imprimir_json(self) -> None:
        tipo = (self.combo_tipo.currentText() or "").strip()
        payload = {
            "tipo_produto": tipo,
            "limite": self._limite(),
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


def main() -> int:
    app = QApplication(sys.argv)
    janela = JanelaVisualizer()
    janela.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
