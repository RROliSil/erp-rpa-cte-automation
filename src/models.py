from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from typing import List, Optional


@dataclass
class NotaFiscalItem:
    """Representa uma linha da aba Template pertencente a um Pedido de Frete."""

    row_index: int
    pedido_frete: str
    numero_nf: str
    data_nf: str  # Formato normalizado DD/MM/YYYY
    total_nf: float
    destinatario: str
    m3: float
    peso_bruto: float
    peso_liquido: float
    chave_acesso: str
    frieg: float
    cte_gerado: Optional[str] = None

    @property
    def data_nf_digits(self) -> str:
        """Retorna DDMMYYYY para campos mascarados (__/__/____)."""
        return self.data_nf.replace("/", "")


@dataclass
class PedidoCTe:
    """Agrupamento lógico: 1 Pedido de Frete = 1 CT-e Avulso (1 ou N notas)."""

    pedido_frete: str
    destinatario: str
    frieg_total: float
    m3_raw: float
    notas: List[NotaFiscalItem] = field(default_factory=list)

    @property
    def row_indices(self) -> List[int]:
        return [n.row_index for n in self.notas]

    @property
    def quantidade_notas(self) -> int:
        return len(self.notas)

    @property
    def valor_icms_esperado(self) -> float:
        return round(self.frieg_total * 0.12, 2)

    def m3_para_lancamento(self, min_m3: float = 0.001) -> float:
        """Regra aprovada: trunca em 3 casas decimais (sem arredondar para cima), com piso mínimo de 0,001."""
        truncated = Decimal(str(self.m3_raw)).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
        floor_val = Decimal(str(min_m3)).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
        return float(max(truncated, floor_val))


@dataclass
class ValidationIssue:
    """Inconsistência encontrada durante a leitura/validação da planilha."""

    row_index: int
    pedido_frete: str
    reason: str
    severity: str = "SKIPPED"  # SKIPPED | WARNING


@dataclass
class LoadSummary:
    """Resumo completo do carregamento da aba Template."""

    excel_path: str
    sheet_name: str
    total_rows_read: int
    already_done_rows: int
    pending_pedidos: List[PedidoCTe]
    issues: List[ValidationIssue]

    @property
    def pending_rows_count(self) -> int:
        return sum(p.quantidade_notas for p in self.pending_pedidos)


@dataclass
class FillResult:
    """Resultado do preenchimento assistido de um Pedido de Frete."""

    pedido_frete: str
    success: bool
    message: str
    viagem_usada: str = ""
    icms_lido_ocr: Optional[str] = None
    icms_esperado: float = 0.0
    screenshot_path: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def format_br_number(value: float, decimals: Optional[int] = None) -> str:
    """Formata número para o padrão aceito pelo Flexx (vírgula decimal, sem separador de milhar)."""
    if decimals is not None:
        return f"{value:.{decimals}f}".replace(".", ",")
    # Preserva exatamente as casas decimais relevantes do Excel (sem notação científica)
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    if not text or text == "-0":
        return "0"
    return text.replace(".", ",")
