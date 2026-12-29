from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import openpyxl
from PIL import Image, ImageDraw

from src.config_manager import BASE_DIR, ConfigManager
from src.excel_service import ExcelService, ROW_CYCLE_COLORS
from src.flexx_driver import FlexxDriver, RobotAbortedError
from src.models import NotaFiscalItem, PedidoCTe, format_br_number
from src.state_db import StateDB
from src.vision_engine import VisionEngine


class TestCoreRules(unittest.TestCase):
    def test_format_br_number_preserves_exact_weights(self) -> None:
        self.assertEqual(format_br_number(10277.12), "10277,12")
        self.assertEqual(format_br_number(158.034), "158,034")
        self.assertEqual(format_br_number(2.0), "2")
        self.assertEqual(format_br_number(129.49, decimals=2), "129,49")
        self.assertEqual(format_br_number(0.001, decimals=3), "0,001")

    def test_m3_truncate_and_minimum_rule(self) -> None:
        nf = NotaFiscalItem(
            row_index=2,
            pedido_frete="7000000001",
            numero_nf="1000001",
            data_nf="12/12/2026",
            total_nf=580.45,
            destinatario="5000001",
            m3=0.00007,
            peso_bruto=8.63,
            peso_liquido=8.31,
            chave_acesso="35260100000000000100550010010000011000000001",
            frieg=6.64,
        )
        ped = PedidoCTe("7000000001", "5000001", 6.64, 0.00007, [nf])
        self.assertAlmostEqual(ped.m3_para_lancamento(0.001), 0.001)
        self.assertEqual(format_br_number(ped.m3_para_lancamento(0.001), 3), "0,001")
        self.assertEqual(nf.data_nf_digits, "12122026")
        self.assertAlmostEqual(ped.valor_icms_esperado, 0.80)

        # Truncamento em 3 casas decimais (0,00185 -> 0,001 e não 0,002; 0,01099 -> 0,010)
        ped_trunc = PedidoCTe("7000000002", "5000002", 51.47, 0.00185, [nf])
        self.assertAlmostEqual(ped_trunc.m3_para_lancamento(0.001), 0.001)
        self.assertEqual(format_br_number(ped_trunc.m3_para_lancamento(0.001), 3), "0,001")

        ped_trunc2 = PedidoCTe("7000000003", "5000003", 202.54, 0.01099, [nf])
        self.assertAlmostEqual(ped_trunc2.m3_para_lancamento(0.001), 0.010)
        self.assertEqual(format_br_number(ped_trunc2.m3_para_lancamento(0.001), 3), "0,010")

    def test_excel_grouping_filtering_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "template_demo.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Template"
            ws.append(
                ["Pedido de Frete", "Frieg", "Numero NF", "Data NF", "Total NF", "Destinatário", "M3", "Bruto", "Liq", "CHAVE", "Cte Gerado"]
            )
            # Pedido 1: 2 NFs (multi-NF)
            ws.append([7000000010, 129.49, 1000101, "16.12.2026", 5066.57, 5000010, 0.00413, 158.034, 146.472, "3" * 44, None])
            ws.append([7000000010, 0, 1000102, "16.12.2026", 273.18, 5000010, 0, 10277.12, 9597.12, "4" * 44, None])
            # Pedido 2: já concluído (deve ser ignorado)
            ws.append([7000000011, 25.00, 1000103, "15.12.2026", 400.00, 5000011, 0.002, 20.0, 18.0, "5" * 44, 850100])
            # Pedido 3: nota única com M3 < 0.001
            ws.append([7000000012, 6.64, 1000104, "12.12.2026", 580.45, 5000012, 0.00007, 8.63, 8.31, "6" * 44, None])
            # Linha irregular sem Pedido (deve ser ignorada)
            ws.append([None, None, None, None, None, None, None, None, 311000, None, None])
            wb.save(p)
            wb.close()

            svc = ExcelService(p, sheet_name="Template", backups_dir=Path(tmp) / "backups")
            summary = svc.load_pending_pedidos()

            self.assertEqual(summary.already_done_rows, 1)
            self.assertEqual(len(summary.pending_pedidos), 2)
            self.assertEqual(len(summary.issues), 1)

            first = summary.pending_pedidos[0]
            self.assertEqual(first.pedido_frete, "7000000010")
            self.assertEqual(first.quantidade_notas, 2)
            self.assertAlmostEqual(first.frieg_total, 129.49)
            self.assertAlmostEqual(first.notas[1].peso_bruto, 10277.12)

            second = summary.pending_pedidos[1]
            self.assertEqual(second.pedido_frete, "7000000012")
            self.assertAlmostEqual(second.m3_para_lancamento(0.001), 0.001)

    def test_config_resolution(self) -> None:
        cfg = ConfigManager()
        x, y = cfg.resolve_point("destinatario")
        self.assertGreater(x, 0)
        self.assertGreater(y, 0)
        bx, by, bw, bh = cfg.resolve_ocr_box("numero_nf_gerado")
        self.assertGreater(bw, 10)
        self.assertGreater(bh, 10)

    def test_state_db_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = StateDB(Path(tmp) / "test_state.db")
            db.save_daily_viagem("311000", data_ref="2026-12-22")
            self.assertEqual(db.get_daily_viagem("2026-12-22"), "311000")
            db.record_event(
                pedido_frete="7000000010",
                destinatario="5000010",
                frieg_total=129.49,
                m3_lancado=0.004,
                qtd_notas=2,
                status="CONCLUIDO",
                viagem="311000",
                cte_gerado="850750",
            )
            events = db.get_recent_events(5)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["cte_gerado"], "850750")
            self.assertEqual(db.get_last_cte_gerado(), 850750)

    def test_vision_image_has_text_detector(self) -> None:
        blank = Image.new("RGB", (90, 26), color=(255, 255, 255))
        self.assertFalse(VisionEngine.image_has_text(blank))

        with_text = Image.new("RGB", (90, 26), color=(255, 255, 255))
        draw = ImageDraw.Draw(with_text)
        draw.text((22, 6), "850.734", fill=(0, 0, 0))
        self.assertTrue(VisionEngine.image_has_text(with_text))
        self.assertTrue(VisionEngine.images_differ(blank, with_text))

    def test_mouse_movement_guard_aborts_immediately(self) -> None:
        cfg = ConfigManager()
        vis = VisionEngine(BASE_DIR / "logs")
        driver = FlexxDriver(cfg, vis)

        with patch("src.flexx_driver.pyautogui.position", return_value=SimpleNamespace(x=500, y=500)):
            driver._arm_mouse_guard()
            driver._check_abort()

        with patch("src.flexx_driver.pyautogui.position", return_value=SimpleNamespace(x=505, y=505)):
            driver._check_abort()

        with patch("src.flexx_driver.pyautogui.position", return_value=SimpleNamespace(x=540, y=500)):
            with self.assertRaises(RobotAbortedError):
                driver._check_abort()

    def test_row_color_cycle_painting_openpyxl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Template"
            ws.append(["Pedido", "Frieg", "NF", "Data", "Total", "Dest", "M3", "Bruto", "Liq", "CHAVE", "Cte Gerado"])
            for i in range(4):
                ws.append([7000000001 + i, 10.0, 2000 + i, "23.12.2026", 100.0, 12345, 0.001, 5.0, 4.0, "3" * 44, None])
            wb.save(p)
            wb.close()

            svc = ExcelService(p, sheet_name="Template", backups_dir=Path(tmp) / "backups")
            ok1, _ = svc.write_cte_gerado([2], "850734", paint_rows=True)
            ok2, _ = svc.write_cte_gerado([3, 4], "850735", paint_rows=True)
            ok3, _ = svc.write_cte_gerado([5], "850736", paint_rows=True)
            self.assertTrue(ok1 and ok2 and ok3)

            wb2 = openpyxl.load_workbook(p)
            ws2 = wb2["Template"]
            self.assertEqual(ws2.cell(2, 1).fill.fgColor.rgb[-6:], ROW_CYCLE_COLORS[0][0])
            self.assertEqual(ws2.cell(3, 1).fill.fgColor.rgb[-6:], ROW_CYCLE_COLORS[1][0])
            self.assertEqual(ws2.cell(4, 11).fill.fgColor.rgb[-6:], ROW_CYCLE_COLORS[1][0])
            self.assertEqual(ws2.cell(5, 1).fill.fgColor.rgb[-6:], ROW_CYCLE_COLORS[2][0])
            self.assertEqual(svc.get_last_cte_before_row(5), 850735)
            wb2.close()

    def test_disquete_pos_calibration_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            s_path = Path(tmp) / "settings.json"
            c_path = Path(tmp) / "calibration.json"
            s_path.write_text(json.dumps({"excel_path": "TemplateAvulso.xlsx"}), encoding="utf-8")
            c_path.write_text(
                json.dumps(
                    {
                        "calibrated": True,
                        "window_rect": {"left": 0, "top": 0, "width": 776, "height": 590},
                        "points": {},
                        "ocr_boxes": {},
                    }
                ),
                encoding="utf-8",
            )
            cfg = ConfigManager(settings_path=s_path, calibration_path=c_path)
            self.assertIsNone(cfg.get_disquete_pos())
            cfg.update_disquete_pos(64, 58)
            cfg.reload()
            self.assertEqual(cfg.get_disquete_pos(), (64, 58))


if __name__ == "__main__":
    unittest.main()
