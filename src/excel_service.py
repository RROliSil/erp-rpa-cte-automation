from __future__ import annotations

import logging
import re
import shutil
import tempfile
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional, Tuple

import openpyxl
from openpyxl.styles import PatternFill

from src.models import LoadSummary, NotaFiscalItem, PedidoCTe, ValidationIssue

logger = logging.getLogger(__name__)

# Ciclo exato de 3 cores do padrão da aba Template (Verde -> Azul -> Laranja) nas colunas A:K
ROW_CYCLE_COLORS = (
    ("E2EFDA", (226, 239, 218)),  # 0: Verde claro
    ("D9E1F2", (217, 225, 242)),  # 1: Azul claro
    ("FCE4D6", (252, 228, 214)),  # 2: Laranja/Pêssego claro
)
_XL_COLOR_INDEX_NONE = -4142


def _rgb_to_excel_bgr(rgb: Tuple[int, int, int]) -> int:
    r, g, b = rgb
    return r + (g << 8) + (b << 16)


def _excel_bgr_to_rgb(bgr: int) -> Tuple[int, int, int]:
    r = bgr & 0xFF
    g = (bgr >> 8) & 0xFF
    b = (bgr >> 16) & 0xFF
    return r, g, b


def _classify_rgb_cycle_index(rgb: Tuple[int, int, int]) -> Optional[int]:
    """Identifica qual cor do ciclo (0=Verde, 1=Azul, 2=Laranja) corresponde a um RGB."""
    r, g, b = rgb
    # Branco ou quase branco -> sem pintura
    if r >= 250 and g >= 250 and b >= 250:
        return None
    best_idx: Optional[int] = None
    best_dist = 10**9
    for idx, (_hex, (cr, cg, cb)) in enumerate(ROW_CYCLE_COLORS):
        dist = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if dist < best_dist:
            best_dist = dist
            best_idx = idx
    # Limite amplo o suficiente para aceitar variações sutis de tema do Excel, mas rejeitar amarelo vivo
    return best_idx if best_dist <= 3500 else None


def _next_cycle_color_from_openpyxl_cell(cell) -> str:
    """Determina a próxima cor HEX do ciclo com base no preenchimento da linha anterior (openpyxl)."""
    fill = cell.fill
    if not fill or not fill.fill_type:
        return ROW_CYCLE_COLORS[0][0]
    fg = fill.fgColor
    prev_idx: Optional[int] = None
    if fg is not None:
        if fg.type == "theme":
            if fg.theme in (8, 9):
                prev_idx = 0  # Verde
            elif fg.theme in (3, 4):
                prev_idx = 1  # Azul
            elif fg.theme == 5:
                prev_idx = 2  # Laranja
        elif fg.type == "rgb" and isinstance(fg.rgb, str) and len(fg.rgb) >= 6:
            hex6 = fg.rgb[-6:].upper()
            try:
                rgb = (int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16))
                prev_idx = _classify_rgb_cycle_index(rgb)
            except ValueError:
                prev_idx = None
    next_idx = 0 if prev_idx is None else (prev_idx + 1) % len(ROW_CYCLE_COLORS)
    return ROW_CYCLE_COLORS[next_idx][0]


def _clean_digits(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip().replace("\xa0", "")
    # Se vier float do Excel (ex.: 7000000001.0), remove .0
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    return re.sub(r"\D+", "", text)


def _parse_float(value: object) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("\xa0", "")
    if not text or text.startswith("#") or text == "-":
        return None
    # Trata formatos pt-BR e en-US
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _parse_date_br(value: object) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


class ExcelService:
    """Leitura, agrupamento, pré-validação e atualização segura da aba Template."""

    COL_PEDIDO = 1
    COL_FRIEG = 2
    COL_NUMERO_NF = 3
    COL_DATA_NF = 4
    COL_TOTAL_NF = 5
    COL_DESTINATARIO = 6
    COL_M3 = 7
    COL_BRUTO = 8
    COL_LIQ = 9
    COL_CHAVE = 10
    COL_CTE_GERADO = 11

    def __init__(self, excel_path: Path, sheet_name: str = "Template", backups_dir: Optional[Path] = None) -> None:
        self.excel_path = Path(excel_path).resolve()
        self.sheet_name = sheet_name
        self.backups_dir = backups_dir or (self.excel_path.parent / "backups")

    def load_pending_pedidos(self) -> LoadSummary:
        """Lê a aba Template (mesmo se aberta no Excel), valida e agrupa por Pedido de Frete."""
        if not self.excel_path.exists():
            raise FileNotFoundError(f"Planilha não encontrada: {self.excel_path}")

        # Copia para temp para leitura segura mesmo com o arquivo aberto/travado no Excel
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_copy = Path(tmp_dir) / self.excel_path.name
            shutil.copy2(self.excel_path, tmp_copy)
            wb = openpyxl.load_workbook(tmp_copy, data_only=True, read_only=True)
            try:
                if self.sheet_name not in wb.sheetnames:
                    raise ValueError(
                        f"Aba '{self.sheet_name}' não encontrada em {self.excel_path.name}. "
                        f"Abas disponíveis: {wb.sheetnames}"
                    )
                ws = wb[self.sheet_name]
                return self._parse_worksheet(ws)
            finally:
                wb.close()

    def _parse_worksheet(self, ws) -> LoadSummary:
        grouped: "OrderedDict[str, List[NotaFiscalItem]]" = OrderedDict()
        issues: List[ValidationIssue] = []
        total_rows_read = 0
        already_done_rows = 0

        for row_idx, row in enumerate(ws.iter_rows(min_row=2, max_col=13, values_only=True), start=2):
            if not any(cell is not None for cell in row[:11]):
                continue
            total_rows_read += 1

            raw_pedido = row[self.COL_PEDIDO - 1]
            raw_frieg = row[self.COL_FRIEG - 1]
            raw_num_nf = row[self.COL_NUMERO_NF - 1]
            raw_data_nf = row[self.COL_DATA_NF - 1]
            raw_total_nf = row[self.COL_TOTAL_NF - 1]
            raw_dest = row[self.COL_DESTINATARIO - 1]
            raw_m3 = row[self.COL_M3 - 1]
            raw_bruto = row[self.COL_BRUTO - 1]
            raw_liq = row[self.COL_LIQ - 1]
            raw_chave = row[self.COL_CHAVE - 1]
            raw_cte = row[self.COL_CTE_GERADO - 1]

            cte_str = _clean_digits(raw_cte)
            if cte_str:
                already_done_rows += 1
                continue

            pedido = _clean_digits(raw_pedido)
            chave = _clean_digits(raw_chave)
            numero_nf = _clean_digits(raw_num_nf)
            destinatario = _clean_digits(raw_dest)
            data_nf = _parse_date_br(raw_data_nf)
            frieg = _parse_float(raw_frieg)
            total_nf = _parse_float(raw_total_nf)
            m3 = _parse_float(raw_m3)
            bruto = _parse_float(raw_bruto)
            liq = _parse_float(raw_liq)

            # Ignora linhas auxiliares/irregulares sem pedido ou sem chave válida de 44 dígitos
            if not pedido:
                issues.append(ValidationIssue(row_idx, "", "Linha sem Pedido de Frete (ignorada)."))
                continue
            if len(chave) != 44:
                issues.append(
                    ValidationIssue(
                        row_idx,
                        pedido,
                        f"Chave NFe inválida ({len(chave)} dígitos, esperado 44) — ignorada.",
                    )
                )
                continue
            if not destinatario:
                issues.append(ValidationIssue(row_idx, pedido, "Destinatário vazio — ignorada."))
                continue
            if data_nf is None:
                issues.append(ValidationIssue(row_idx, pedido, f"Data NF inválida ({raw_data_nf!r}) — ignorada."))
                continue
            if total_nf is None or bruto is None or liq is None:
                issues.append(
                    ValidationIssue(
                        row_idx,
                        pedido,
                        "Campos numéricos obrigatórios (Total NF/Bruto/Liq) ausentes — ignorada.",
                    )
                )
                continue

            item = NotaFiscalItem(
                row_index=row_idx,
                pedido_frete=pedido,
                numero_nf=numero_nf,
                data_nf=data_nf,
                total_nf=total_nf,
                destinatario=destinatario,
                m3=m3 if m3 is not None else 0.0,
                peso_bruto=bruto,
                peso_liquido=liq,
                chave_acesso=chave,
                frieg=frieg if frieg is not None else 0.0,
                cte_gerado=None,
            )
            grouped.setdefault(pedido, []).append(item)

        pending_pedidos: List[PedidoCTe] = []
        for pedido_id, items in grouped.items():
            frieg_total = round(sum(i.frieg for i in items), 2)
            if frieg_total <= 0:
                for it in items:
                    issues.append(
                        ValidationIssue(
                            it.row_index,
                            pedido_id,
                            f"Pedido com Frieg total <= 0 ({frieg_total}) — ignorado por segurança.",
                        )
                    )
                continue

            # M3 vem normalmente na primeira linha do pedido (as demais linhas têm 0); somamos para cobrir ambos os casos
            m3_total = sum(i.m3 for i in items)
            dest = items[0].destinatario
            if len({i.destinatario for i in items}) > 1:
                issues.append(
                    ValidationIssue(
                        items[0].row_index,
                        pedido_id,
                        "Pedido possui destinatários divergentes entre suas NFs (usando o da 1ª linha).",
                        severity="WARNING",
                    )
                )

            pending_pedidos.append(
                PedidoCTe(
                    pedido_frete=pedido_id,
                    destinatario=dest,
                    frieg_total=frieg_total,
                    m3_raw=m3_total,
                    notas=items,
                )
            )

        return LoadSummary(
            excel_path=str(self.excel_path),
            sheet_name=self.sheet_name,
            total_rows_read=total_rows_read,
            already_done_rows=already_done_rows,
            pending_pedidos=pending_pedidos,
            issues=issues,
        )

    def create_backup(self) -> Path:
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = self.backups_dir / f"{self.excel_path.stem}_backup_{stamp}{self.excel_path.suffix}"
        shutil.copy2(self.excel_path, backup_path)
        logger.info("Backup criado em %s", backup_path)
        return backup_path

    def write_cte_gerado(
        self,
        row_indices: List[int],
        cte_numero: str,
        paint_rows: bool = True,
    ) -> Tuple[bool, str]:
        """Grava o número do CT-e gerado na coluna K (Cte Gerado) preservando fórmulas e pintando A:K.

        1. Se a planilha estiver aberta no Excel do usuário, grava diretamente via COM (win32com),
           preservando 100% das fórmulas matriciais dinâmicas (CHOOSECOLS/FILTER) e atualizando na hora.
        2. Caso contrário, gera backup e grava via openpyxl.
        """
        cte_clean = _clean_digits(cte_numero)
        if not cte_clean:
            return False, "Número de CT-e inválido ou vazio."

        cte_value: object = int(cte_clean) if cte_clean.isdigit() else cte_clean

        # Tentativa 1: Excel aberto via COM (ideal para preservar fórmulas dinâmicas)
        com_ok, com_msg = self._try_write_via_excel_com(row_indices, cte_value, paint_rows=paint_rows)
        if com_ok:
            return True, com_msg

        # Tentativa 2: openpyxl com backup prévio (quando o arquivo NÃO está travado no Excel)
        try:
            self.create_backup()
            wb = openpyxl.load_workbook(self.excel_path)
            ws = wb[self.sheet_name]
            fill: Optional[PatternFill] = None
            if paint_rows and row_indices:
                prev_row = min(row_indices) - 1
                hex_color = (
                    _next_cycle_color_from_openpyxl_cell(ws.cell(row=prev_row, column=1))
                    if prev_row >= 2
                    else ROW_CYCLE_COLORS[0][0]
                )
                fill = PatternFill(start_color=hex_color, end_color=hex_color, fill_type="solid")

            for r in row_indices:
                ws.cell(row=r, column=self.COL_CTE_GERADO, value=cte_value)
                if fill is not None:
                    for col in range(1, self.COL_CTE_GERADO + 1):
                        ws.cell(row=r, column=col).fill = fill
            wb.save(self.excel_path)
            wb.close()
            return True, f"CT-e {cte_clean} gravado nas linhas {row_indices} (openpyxl)."
        except PermissionError:
            return (
                False,
                f"Arquivo bloqueado pelo Excel e falha no COM ({com_msg}). "
                f"Salve manualmente o CT-e {cte_clean} nas linhas {row_indices} ou feche o Excel.",
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Erro ao gravar CT-e no Excel")
            return False, f"Erro ao gravar no Excel: {exc}"

    def _try_write_via_excel_com(
        self,
        row_indices: List[int],
        cte_value: object,
        paint_rows: bool = True,
    ) -> Tuple[bool, str]:
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            return False, "pywin32 indisponível"

        pythoncom.CoInitialize()
        try:
            excel = win32com.client.GetActiveObject("Excel.Application")
            target_norm = str(self.excel_path).lower()
            for wb in excel.Workbooks:
                if str(wb.FullName).lower() == target_norm:
                    ws = wb.Worksheets(self.sheet_name)
                    bgr_color: Optional[int] = None
                    if paint_rows and row_indices:
                        prev_row = min(row_indices) - 1
                        prev_idx: Optional[int] = None
                        if prev_row >= 2:
                            prev_cell = ws.Cells(prev_row, 1)
                            if int(prev_cell.Interior.ColorIndex) != _XL_COLOR_INDEX_NONE:
                                prev_bgr = int(prev_cell.Interior.Color)
                                prev_idx = _classify_rgb_cycle_index(_excel_bgr_to_rgb(prev_bgr))
                        next_idx = 0 if prev_idx is None else (prev_idx + 1) % len(ROW_CYCLE_COLORS)
                        bgr_color = _rgb_to_excel_bgr(ROW_CYCLE_COLORS[next_idx][1])

                    for r in row_indices:
                        ws.Cells(r, self.COL_CTE_GERADO).Value = cte_value
                        if bgr_color is not None:
                            ws.Range(f"A{r}:K{r}").Interior.Color = bgr_color
                    wb.Save()
                    return True, f"CT-e {cte_value} gravado e pintado direto no Excel aberto (linhas {row_indices})."
            return False, "Planilha não está aberta nesta instância do Excel."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
        finally:
            pythoncom.CoUninitialize()

    def get_last_cte_before_row(self, row_index: int) -> Optional[int]:
        """Retorna o último número de CT-e válido preenchido nas linhas acima de row_index."""
        if not self.excel_path.exists() or row_index <= 2:
            return None
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_copy = Path(tmp_dir) / self.excel_path.name
            shutil.copy2(self.excel_path, tmp_copy)
            wb = openpyxl.load_workbook(tmp_copy, data_only=True, read_only=True)
            try:
                ws = wb[self.sheet_name]
                last_cte: Optional[int] = None
                for r_idx, row in enumerate(
                    ws.iter_rows(min_row=2, max_row=row_index - 1, min_col=self.COL_CTE_GERADO, max_col=self.COL_CTE_GERADO, values_only=True),
                    start=2,
                ):
                    digits = _clean_digits(row[0])
                    if digits.isdigit() and len(digits) >= 4:
                        last_cte = int(digits)
                return last_cte
            finally:
                wb.close()
