from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from src.config_manager import BASE_DIR, ConfigManager
from src.excel_service import ExcelService
from src.models import format_br_number


def _setup_logging() -> None:
    logs_dir = BASE_DIR / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "robo_cte.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def _run_dry_run_cli(config: ConfigManager, excel_path: Path, limit: int) -> int:
    excel = ExcelService(
        excel_path=excel_path,
        sheet_name=config.settings.get("sheet_name", "Template"),
        backups_dir=BASE_DIR / "backups",
    )
    summary = excel.load_pending_pedidos()
    min_m3 = float(config.settings.get("rules", {}).get("min_m3", 0.001))

    print("=" * 78)
    print(f"RELATÓRIO DRY-RUN — {excel_path.name} (Aba: {summary.sheet_name})")
    print("=" * 78)
    print(f"Linhas lidas com dados     : {summary.total_rows_read}")
    print(f"Linhas já lançadas (CTe OK): {summary.already_done_rows}")
    print(f"Pedidos pendentes          : {len(summary.pending_pedidos)} ({summary.pending_rows_count} NFs)")
    print(f"Linhas ignoradas / avisos  : {len(summary.issues)}")
    print("-" * 78)

    if summary.issues:
        print("Linhas ignoradas / avisos:")
        for issue in summary.issues:
            print(f"  - Linha {issue.row_index} [{issue.severity}] Pedido={issue.pedido_frete or '-'}: {issue.reason}")
        print("-" * 78)

    show = summary.pending_pedidos[:limit] if limit > 0 else summary.pending_pedidos
    print(f"Prévia dos primeiros {len(show)} pedidos pendentes:")
    for idx, ped in enumerate(show, start=1):
        m3_fmt = format_br_number(ped.m3_para_lancamento(min_m3), 3)
        print(
            f"{idx:03d}. Pedido {ped.pedido_frete} | Dest={ped.destinatario} | "
            f"Frieg=R$ {format_br_number(ped.frieg_total, 2)} | "
            f"ICMS=R$ {format_br_number(ped.valor_icms_esperado, 2)} | "
            f"M3={m3_fmt} (orig={ped.m3_raw}) | NFs={ped.quantidade_notas} (linhas {ped.row_indices})"
        )
        for n_idx, nf in enumerate(ped.notas, start=1):
            print(
                f"      NF {n_idx}: {nf.numero_nf} | Data={nf.data_nf} | Total={format_br_number(nf.total_nf, 2)} | "
                f"Bruto={format_br_number(nf.peso_bruto)} | Liq={format_br_number(nf.peso_liquido)} | "
                f"Chave={nf.chave_acesso}"
            )
    print("=" * 78)
    return 0


def main() -> int:
    _setup_logging()
    parser = argparse.ArgumentParser(description="Robô Assistido de Lançamento de CT-e Avulso (Flexx)")
    parser.add_argument("--excel", type=str, default=None, help="Caminho alternativo para a planilha Excel")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Executa validação e relatório da fila no terminal sem abrir a interface gráfica",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Quantidade máxima de pedidos exibidos no --dry-run (0 = todos)",
    )
    args = parser.parse_args()

    config = ConfigManager()
    excel_path = Path(args.excel).resolve() if args.excel else config.resolve_excel_path()

    if args.dry_run:
        return _run_dry_run_cli(config, excel_path, args.limit)

    from src.ui_panel import CTeControlPanel

    app = CTeControlPanel(config=config, excel_path=excel_path)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
