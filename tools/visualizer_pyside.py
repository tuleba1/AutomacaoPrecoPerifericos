"""Dashboard (PySide6) para visualizar preços já gravados no banco DEV.

Uso:
  ./.venv/Scripts/python.exe tools/visualizer_pyside.py

Requisitos:
  - PySide6 instalado
  - (Opcional) QtCharts: normalmente vem via PySide6_Addons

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
    from PySide6.QtGui import QFont, QPainter
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPushButton,
        QSizePolicy,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )

    # QtCharts pode não estar instalado em todos ambientes (PySide6_Addons)
    try:
        from PySide6.QtCharts import (
            QBarCategoryAxis,
            QBarSeries,
            QBarSet,
            QChart,
            QChartView,
            QDateTimeAxis,
            QLineSeries,
            QPieSeries,
            QValueAxis,
        )

        QTCHARTS_DISPONIVEL = True
    except Exception:
        QTCHARTS_DISPONIVEL = False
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


@dataclass(frozen=True)
class ResumoTipo:
    total: int
    preco_min: Decimal | None
    preco_max: Decimal | None
    preco_medio: Decimal | None
    ultima_pesquisa: datetime | None


@dataclass(frozen=True)
class ProdutoExtremo:
    tipo: str  # 'min' | 'max'
    nome_produto: str
    marca: str | None
    preco: Decimal
    data_pesquisa: datetime


def _sanitizar_database_url(url: str) -> str:
    # Evita printar senha no console
    if "@" not in url:
        return url
    return url.split("@", maxsplit=1)[-1]


def _formatar_preco(v: Decimal | None) -> str:
    if v is None:
        return "-"
    return f"R$ {v:.2f}"


def _formatar_data(v: datetime | None) -> str:
    if v is None:
        return "-"
    return v.isoformat(sep=" ", timespec="seconds")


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


def carregar_produto_extremo(*, tipo_produto: str, extremo: str) -> ProdutoExtremo | None:
    if extremo not in {"min", "max"}:
        raise ValueError("extremo deve ser 'min' ou 'max'")

    direcao = "ASC" if extremo == "min" else "DESC"
    query = text(
        f"""
        SELECT pp.nome_produto, pp.marca, pp.preco, pp.data_pesquisa
        FROM public.pesquisa_preco pp
        JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
        WHERE lower(tp.tipo_produto) = lower(:tipo_produto)
        ORDER BY pp.preco {direcao}, pp.data_pesquisa DESC
        LIMIT 1
        """
    )

    with SessionLocal() as session:
        row = session.execute(query, {"tipo_produto": tipo_produto}).mappings().first()

    if not row:
        return None

    return ProdutoExtremo(
        tipo=extremo,
        nome_produto=str(row["nome_produto"]),
        marca=str(row["marca"]) if row["marca"] is not None else None,
        preco=row["preco"],
        data_pesquisa=row["data_pesquisa"],
    )


def carregar_series_preco_por_dia(*, tipo_produto: str, dias: int = 45) -> list[tuple[datetime, Decimal]]:
    # Série simples para gráfico: média de preço por dia
    query = text(
        """
        SELECT
            date_trunc('day', pp.data_pesquisa) AS dia,
            AVG(pp.preco) AS preco_medio
        FROM public.pesquisa_preco pp
        JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
        WHERE lower(tp.tipo_produto) = lower(:tipo_produto)
        GROUP BY dia
        ORDER BY dia DESC
        LIMIT :dias
        """
    )

    with SessionLocal() as session:
        rows = session.execute(query, {"tipo_produto": tipo_produto, "dias": dias}).all()

    pontos = [(row[0], row[1]) for row in rows if row[0] is not None and row[1] is not None]
    pontos.reverse()
    return pontos


def carregar_top_marcas(*, tipo_produto: str, limite: int = 10) -> list[tuple[str, int]]:
    query = text(
        """
        SELECT
            COALESCE(NULLIF(TRIM(pp.marca), ''), '(sem marca)') AS marca,
            COUNT(*) AS total
        FROM public.pesquisa_preco pp
        JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
        WHERE lower(tp.tipo_produto) = lower(:tipo_produto)
        GROUP BY marca
        ORDER BY total DESC
        LIMIT :limite
        """
    )

    with SessionLocal() as session:
        rows = session.execute(query, {"tipo_produto": tipo_produto, "limite": limite}).all()

    return [(str(row[0]), int(row[1])) for row in rows]


def _truncar_label(s: str, max_len: int = 14) -> str:
    s = (s or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"


TEMA_CLARO_QSS = """
QWidget { background: #f6f7fb; color: #1b1f2a; }
#Sidebar { background: #10142a; border-radius: 14px; }
#Sidebar QLabel { color: #e9ecff; }
#SidebarTitle { color: #ffffff; }
#SidebarSub { color: #aab3ff; }
#SidebarDb { color: #c7ccff; font-size: 11px; }

#Main { background: #f6f7fb; }
#TopLabel { color: #6b7280; font-weight: 600; }

QLineEdit {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 8px 10px;
}

QComboBox {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 6px 10px;
}

QPushButton {
    background: #5b6cff;
    color: #ffffff;
    border: none;
    border-radius: 10px;
    padding: 10px 12px;
    font-weight: 600;
}
QPushButton:hover { background: #4959ff; }

#Card {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
}
#CardTitle { color: #6b7280; font-weight: 600; }
#CardValue { color: #111827; }

#WarnLabel { color: #b45309; font-weight: 600; }
#Status { color: #6b7280; }

#Tabela {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
    gridline-color: #e5e7eb;
}
QHeaderView::section {
    background: #ffffff;
    border: none;
    border-bottom: 1px solid #e5e7eb;
    padding: 8px;
    font-weight: 700;
    color: #374151;
}
"""


TEMA_ESCURO_QSS = """
QWidget { background: #0f1226; color: #e8ecff; }
#Sidebar { background: #0b0f20; border-radius: 14px; }
#Sidebar QLabel { color: #e8ecff; }
#SidebarTitle { color: #ffffff; }
#SidebarSub { color: #a9b0d6; }
#SidebarDb { color: #a9b0d6; font-size: 11px; }

#Main { background: #0f1226; }
#TopLabel { color: #a9b0d6; font-weight: 600; }

QLineEdit {
    background: #141a33;
    border: 1px solid #2a3360;
    border-radius: 10px;
    padding: 8px 10px;
    color: #e8ecff;
}

QComboBox {
    background: #141a33;
    border: 1px solid #2a3360;
    border-radius: 10px;
    padding: 6px 10px;
    color: #e8ecff;
}

QPushButton {
    background: #9b5cff;
    color: #ffffff;
    border: none;
    border-radius: 10px;
    padding: 10px 12px;
    font-weight: 700;
}
QPushButton:hover { background: #b07bff; }

#Card {
    background: #141a33;
    border: 1px solid #2a3360;
    border-radius: 14px;
}
#CardTitle { color: #a9b0d6; font-weight: 600; }
#CardValue { color: #ffffff; }

#WarnLabel { color: #f59e0b; font-weight: 700; }
#Status { color: #a9b0d6; }

#Tabela {
    background: #141a33;
    border: 1px solid #2a3360;
    border-radius: 14px;
    gridline-color: #2a3360;
    color: #e8ecff;
}
QHeaderView::section {
    background: #141a33;
    border: none;
    border-bottom: 1px solid #2a3360;
    padding: 8px;
    font-weight: 700;
    color: #e8ecff;
}
"""


class JanelaVisualizer(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Dashboard de Preços (DEV) - Pichau")
        self.resize(1280, 720)

        self._modo_escuro = False

        self._linhas: list[LinhaPreco] = []
        self._linhas_filtradas: list[LinhaPreco] = []
        self._resumo: ResumoTipo | None = None
        self._produto_min: ProdutoExtremo | None = None
        self._produto_max: ProdutoExtremo | None = None

        self._montar_ui()
        self._aplicar_tema()

        self._carregar_tipos_iniciais()
        self.atualizar()

    def _montar_ui(self) -> None:
        layout_root = QHBoxLayout(self)
        layout_root.setContentsMargins(12, 12, 12, 12)
        layout_root.setSpacing(12)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(280)
        layout_sidebar = QVBoxLayout(self.sidebar)
        layout_sidebar.setContentsMargins(14, 14, 14, 14)
        layout_sidebar.setSpacing(10)

        titulo = QLabel("Dashboard")
        titulo.setObjectName("SidebarTitle")
        titulo.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))

        subtitulo = QLabel("Preços Pichau (DEV)")
        subtitulo.setObjectName("SidebarSub")

        self.label_db = QLabel(f"DB: {_sanitizar_database_url(DATABASE_URL)}")
        self.label_db.setObjectName("SidebarDb")
        self.label_db.setWordWrap(True)

        layout_sidebar.addWidget(titulo)
        layout_sidebar.addWidget(subtitulo)
        layout_sidebar.addSpacing(4)
        layout_sidebar.addWidget(self.label_db)
        layout_sidebar.addSpacing(10)

        self.botao_tema = QPushButton("Modo dark")
        layout_sidebar.addWidget(self.botao_tema)

        layout_sidebar.addWidget(QLabel("Categoria:"))
        self.combo_tipo = QComboBox()
        layout_sidebar.addWidget(self.combo_tipo)

        layout_sidebar.addWidget(QLabel("Limite (itens):"))
        self.input_limite = QLineEdit()
        self.input_limite.setText(os.getenv("VISUALIZER_LIMIT", "200"))
        self.input_limite.setPlaceholderText("200")
        layout_sidebar.addWidget(self.input_limite)

        self.botao_atualizar = QPushButton("Atualizar")
        self.botao_json = QPushButton("Imprimir JSON")
        layout_sidebar.addWidget(self.botao_atualizar)
        layout_sidebar.addWidget(self.botao_json)
        layout_sidebar.addStretch(1)

        # Main
        self.main = QFrame()
        self.main.setObjectName("Main")
        layout_main = QVBoxLayout(self.main)
        layout_main.setContentsMargins(14, 14, 14, 14)
        layout_main.setSpacing(12)

        # Top bar (busca)
        top = QHBoxLayout()
        top.setSpacing(10)

        lbl_busca = QLabel("Search:")
        lbl_busca.setObjectName("TopLabel")

        self.input_busca = QLineEdit()
        self.input_busca.setPlaceholderText("Buscar por nome ou marca...")

        self.botao_recarregar = QPushButton("Recarregar")

        top.addWidget(lbl_busca)
        top.addWidget(self.input_busca, stretch=1)
        top.addWidget(self.botao_recarregar)

        layout_main.addLayout(top)

        # Cards
        self.cards = QGridLayout()
        self.cards.setHorizontalSpacing(12)
        self.cards.setVerticalSpacing(12)

        self.card_total = self._criar_card("Total")
        self.card_min = self._criar_card("Preço mínimo")
        self.card_max = self._criar_card("Preço máximo")
        self.card_media = self._criar_card("Preço médio")

        self.cards.addWidget(self.card_total["frame"], 0, 0)
        self.cards.addWidget(self.card_min["frame"], 0, 1)
        self.cards.addWidget(self.card_max["frame"], 0, 2)
        self.cards.addWidget(self.card_media["frame"], 0, 3)

        layout_main.addLayout(self.cards)

        # Charts + Table
        if QTCHARTS_DISPONIVEL:
            self._montar_area_graficos(layout_main)
        else:
            aviso = QLabel("QtCharts não está disponível. Instale PySide6_Addons para habilitar gráficos.")
            aviso.setObjectName("WarnLabel")
            layout_main.addWidget(aviso)

        self.tabela = QTableWidget(0, 4)
        self.tabela.setObjectName("Tabela")
        self.tabela.setHorizontalHeaderLabels(["Nome", "Marca", "Preço", "Data pesquisa"])
        self.tabela.setSortingEnabled(True)
        self.tabela.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout_main.addWidget(self.tabela, stretch=1)

        self.status = QLabel("")
        self.status.setObjectName("Status")
        layout_main.addWidget(self.status)

        layout_root.addWidget(self.sidebar)
        layout_root.addWidget(self.main, stretch=1)

        # Conexões
        self.botao_atualizar.clicked.connect(self.atualizar)  # type: ignore[attr-defined]
        self.botao_recarregar.clicked.connect(self.atualizar)  # type: ignore[attr-defined]
        self.botao_json.clicked.connect(self.imprimir_json)  # type: ignore[attr-defined]
        self.input_busca.textChanged.connect(self._aplicar_filtro)  # type: ignore[attr-defined]
        self.botao_tema.clicked.connect(self._toggle_tema)  # type: ignore[attr-defined]

        # Clique nos cards min/max
        self.card_min["frame"].mousePressEvent = lambda _evt: self._abrir_produto_extremo("min")  # type: ignore[attr-defined]
        self.card_max["frame"].mousePressEvent = lambda _evt: self._abrir_produto_extremo("max")  # type: ignore[attr-defined]

    def _montar_area_graficos(self, layout_main: QVBoxLayout) -> None:
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        # Linha (preço médio por dia)
        self.chart_preco = QChart()
        self.chart_preco.legend().hide()
        self.chart_preco.setTitle("Preço médio por dia")
        self.chart_preco_view = QChartView(self.chart_preco)
        self.chart_preco_view.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Barras (top marcas)
        self.chart_marcas = QChart()
        self.chart_marcas.setTitle("Top marcas (quantidade)")
        self.chart_marcas.legend().hide()
        self.chart_marcas_view = QChartView(self.chart_marcas)
        self.chart_marcas_view.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Pizza (distribuição marcas)
        self.chart_pizza = QChart()
        self.chart_pizza.setTitle("Distribuição por marca")
        self.chart_pizza.legend().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.chart_pizza_view = QChartView(self.chart_pizza)
        self.chart_pizza_view.setRenderHint(QPainter.RenderHint.Antialiasing)

        grid.addWidget(self.chart_preco_view, 0, 0, 1, 2)
        grid.addWidget(self.chart_marcas_view, 0, 2, 1, 1)
        grid.addWidget(self.chart_pizza_view, 0, 3, 1, 1)

        wrapper = QFrame()
        wrapper.setObjectName("Charts")
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.addLayout(grid)

        layout_main.addWidget(wrapper)

    def _criar_card(self, titulo: str) -> dict[str, object]:
        frame = QFrame()
        frame.setObjectName("Card")
        frame.setFrameShape(QFrame.Shape.StyledPanel)

        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)

        lbl_titulo = QLabel(titulo)
        lbl_titulo.setObjectName("CardTitle")

        lbl_valor = QLabel("-")
        lbl_valor.setObjectName("CardValue")
        lbl_valor.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))

        lay.addWidget(lbl_titulo)
        lay.addWidget(lbl_valor)
        return {"frame": frame, "valor": lbl_valor}

    def _toggle_tema(self) -> None:
        self._modo_escuro = not self._modo_escuro
        self.botao_tema.setText("Modo claro" if self._modo_escuro else "Modo dark")
        self._aplicar_tema()
        if QTCHARTS_DISPONIVEL:
            # Re-renderiza para aplicar tema nos charts
            self._renderizar_graficos((self.combo_tipo.currentText() or "").strip())

    def _aplicar_tema(self) -> None:
        self.setStyleSheet(TEMA_ESCURO_QSS if self._modo_escuro else TEMA_CLARO_QSS)

        if not QTCHARTS_DISPONIVEL:
            return

        # Tema dos charts
        tema = QChart.ChartTheme.ChartThemeDark if self._modo_escuro else QChart.ChartTheme.ChartThemeLight
        for chart in (getattr(self, "chart_preco", None), getattr(self, "chart_marcas", None), getattr(self, "chart_pizza", None)):
            if chart is None:
                continue
            chart.setTheme(tema)
            chart.setBackgroundRoundness(10)
            chart.setBackgroundVisible(True)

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
            self._resumo = carregar_resumo(tipo_produto=tipo)
            self._produto_min = carregar_produto_extremo(tipo_produto=tipo, extremo="min")
            self._produto_max = carregar_produto_extremo(tipo_produto=tipo, extremo="max")
            self._linhas = carregar_precos(tipo_produto=tipo, limite=self._limite())
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "Erro",
                f"Falha ao carregar dados.\n{type(exc).__name__}: {exc}",
            )
            return

        self._renderizar_cards()
        self._aplicar_filtro()

        if QTCHARTS_DISPONIVEL:
            self._renderizar_graficos(tipo)

        self.status.setText(
            f"Categoria: {tipo} | Carregado: {len(self._linhas)} | Última pesquisa: {_formatar_data(self._resumo.ultima_pesquisa if self._resumo else None)}"
        )

    def _renderizar_cards(self) -> None:
        if not self._resumo:
            self.card_total["valor"].setText("-")
            self.card_min["valor"].setText("-")
            self.card_max["valor"].setText("-")
            self.card_media["valor"].setText("-")
            return

        self.card_total["valor"].setText(str(self._resumo.total))
        self.card_min["valor"].setText(_formatar_preco(self._resumo.preco_min))
        self.card_max["valor"].setText(_formatar_preco(self._resumo.preco_max))
        self.card_media["valor"].setText(_formatar_preco(self._resumo.preco_medio))

    def _renderizar_graficos(self, tipo: str) -> None:
        if not tipo:
            return

        # Linha: preço médio por dia
        pontos = carregar_series_preco_por_dia(tipo_produto=tipo, dias=45)
        serie = QLineSeries()
        valores_y: list[float] = []

        for dt, preco in pontos:
            x_ms = int(dt.timestamp() * 1000)
            y = float(preco)
            serie.append(x_ms, y)
            valores_y.append(y)

        self.chart_preco.removeAllSeries()
        for ax in self.chart_preco.axes():
            self.chart_preco.removeAxis(ax)

        self.chart_preco.addSeries(serie)

        eixo_x = QDateTimeAxis()
        eixo_x.setFormat("dd/MM")
        eixo_x.setTickCount(6)
        eixo_x.setTitleText("Dia")

        eixo_y = QValueAxis()
        eixo_y.setTitleText("Preço")

        if pontos:
            eixo_x.setMin(datetime.fromtimestamp(pontos[0][0].timestamp()))
            eixo_x.setMax(datetime.fromtimestamp(pontos[-1][0].timestamp()))

        if valores_y:
            y_min = min(valores_y)
            y_max = max(valores_y)
            margem = max(1.0, (y_max - y_min) * 0.10)
            eixo_y.setRange(y_min - margem, y_max + margem)

        self.chart_preco.addAxis(eixo_x, Qt.AlignmentFlag.AlignBottom)
        self.chart_preco.addAxis(eixo_y, Qt.AlignmentFlag.AlignLeft)
        serie.attachAxis(eixo_x)
        serie.attachAxis(eixo_y)

        # Barras: top marcas
        top_marcas = carregar_top_marcas(tipo_produto=tipo, limite=10)
        bar_set = QBarSet("Marcas")
        categorias: list[str] = []
        valores: list[int] = []
        for marca, total in top_marcas:
            categorias.append(_truncar_label(marca))
            bar_set.append(total)
            valores.append(total)

        bar_series = QBarSeries()
        bar_series.append(bar_set)

        self.chart_marcas.removeAllSeries()
        for ax in self.chart_marcas.axes():
            self.chart_marcas.removeAxis(ax)

        self.chart_marcas.addSeries(bar_series)

        axis_x = QBarCategoryAxis()
        axis_x.append(categorias)
        axis_x.setLabelsAngle(-45)

        axis_y = QValueAxis()
        axis_y.setLabelFormat("%d")
        if valores:
            axis_y.setRange(0, max(valores) + 1)

        self.chart_marcas.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        self.chart_marcas.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        bar_series.attachAxis(axis_x)
        bar_series.attachAxis(axis_y)

        # Pizza: distribuição por marca (top 6 + outros)
        pie_series = QPieSeries()
        if top_marcas:
            total_all = sum(t for _, t in top_marcas)
            top6 = top_marcas[:6]
            outros = total_all - sum(t for _, t in top6)
            for marca, total in top6:
                sl = pie_series.append(_truncar_label(marca, 18), total)
                sl.setLabelVisible(True)
            if outros > 0:
                sl = pie_series.append("Outros", outros)
                sl.setLabelVisible(True)

        self.chart_pizza.removeAllSeries()
        for ax in self.chart_pizza.axes():
            self.chart_pizza.removeAxis(ax)

        self.chart_pizza.addSeries(pie_series)

    def _aplicar_filtro(self) -> None:
        termo = (self.input_busca.text() or "").strip().lower()

        if not termo:
            self._linhas_filtradas = self._linhas
        else:
            self._linhas_filtradas = [
                l
                for l in self._linhas
                if termo in l.nome_produto.lower() or (l.marca and termo in l.marca.lower())
            ]

        self._renderizar_tabela(self._linhas_filtradas)

    def _renderizar_tabela(self, linhas: list[LinhaPreco]) -> None:
        self.tabela.setRowCount(0)
        for linha in linhas:
            row = self.tabela.rowCount()
            self.tabela.insertRow(row)

            self.tabela.setItem(row, 0, QTableWidgetItem(linha.nome_produto))
            self.tabela.setItem(row, 1, QTableWidgetItem(linha.marca or ""))
            self.tabela.setItem(row, 2, QTableWidgetItem(_formatar_preco(linha.preco)))
            self.tabela.setItem(row, 3, QTableWidgetItem(_formatar_data(linha.data_pesquisa)))

        self.tabela.resizeColumnsToContents()

    def _abrir_produto_extremo(self, extremo: str) -> None:
        produto = self._produto_min if extremo == "min" else self._produto_max
        if not produto:
            QMessageBox.information(self, "Info", "Nenhum produto encontrado para esta categoria.")
            return

        titulo = "Preço mínimo" if extremo == "min" else "Preço máximo"
        msg = (
            f"{titulo}\n\n"
            f"Produto: {produto.nome_produto}\n"
            f"Marca: {produto.marca or '-'}\n"
            f"Preço: {_formatar_preco(produto.preco)}\n"
            f"Data: {_formatar_data(produto.data_pesquisa)}\n\n"
            "Dica: use a busca para localizar rapidamente na tabela."
        )
        QMessageBox.information(self, titulo, msg)

        # auto-preencher busca para facilitar achar na tabela
        self.input_busca.setText(produto.marca or produto.nome_produto[:18])

    def imprimir_json(self) -> None:
        tipo = (self.combo_tipo.currentText() or "").strip()
        payload = {
            "tipo_produto": tipo,
            "limite": self._limite(),
            "resumo": {
                "total": self._resumo.total if self._resumo else 0,
                "preco_min": str(self._resumo.preco_min) if self._resumo and self._resumo.preco_min is not None else None,
                "preco_max": str(self._resumo.preco_max) if self._resumo and self._resumo.preco_max is not None else None,
                "preco_medio": str(self._resumo.preco_medio) if self._resumo and self._resumo.preco_medio is not None else None,
                "ultima_pesquisa": self._resumo.ultima_pesquisa.isoformat() if self._resumo and self._resumo.ultima_pesquisa else None,
            },
            "itens": [
                {
                    "nome_produto": l.nome_produto,
                    "marca": l.marca,
                    "preco": str(l.preco),
                    "data_pesquisa": l.data_pesquisa.isoformat(),
                }
                for l in self._linhas_filtradas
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
