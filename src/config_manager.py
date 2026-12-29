from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

CONFIG_DIR = BASE_DIR / "config"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
CALIBRATION_PATH = CONFIG_DIR / "calibration.json"


class ConfigManager:
    """Gerencia leitura e persistência de settings.json e calibration.json."""

    def __init__(
        self,
        settings_path: Path = SETTINGS_PATH,
        calibration_path: Path = CALIBRATION_PATH,
    ) -> None:
        self.settings_path = settings_path
        self.calibration_path = calibration_path
        self.settings: Dict[str, Any] = self._load_json(self.settings_path)
        self.calibration: Dict[str, Any] = self._load_json(self.calibration_path)

    @staticmethod
    def _load_json(path: Path) -> Dict[str, Any]:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def reload(self) -> None:
        self.settings = self._load_json(self.settings_path)
        self.calibration = self._load_json(self.calibration_path)

    def save_calibration(self) -> None:
        self.calibration_path.parent.mkdir(parents=True, exist_ok=True)
        with self.calibration_path.open("w", encoding="utf-8") as fh:
            json.dump(self.calibration, fh, indent=2, ensure_ascii=False)

    def save_settings(self) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        with self.settings_path.open("w", encoding="utf-8") as fh:
            json.dump(self.settings, fh, indent=2, ensure_ascii=False)

    def update_window_rect(self, left: int, top: int, width: int, height: int) -> None:
        self.calibration["calibrated"] = True
        self.calibration["window_rect"] = {
            "left": int(left),
            "top": int(top),
            "width": int(width),
            "height": int(height),
        }
        self.save_calibration()

    def get_window_rect(self) -> Tuple[int, int, int, int]:
        rect = self.calibration["window_rect"]
        return int(rect["left"]), int(rect["top"]), int(rect["width"]), int(rect["height"])

    def get_disquete_pos(self) -> Optional[Tuple[int, int]]:
        """Retorna a coordenada absoluta (x, y) calibrada do ícone Disquete (Salvar) no Flexx."""
        raw = self.calibration.get("disquete_pos")
        if isinstance(raw, list) and len(raw) == 2:
            return int(raw[0]), int(raw[1])
        return None

    def update_disquete_pos(self, x: int, y: int) -> None:
        self.calibration["disquete_pos"] = [int(x), int(y)]
        self.save_calibration()

    def resolve_point(self, key: str) -> Tuple[int, int]:
        """Converte coordenada normalizada (rx, ry) em pixel absoluto na tela."""
        left, top, width, height = self.get_window_rect()
        rx, ry = self.calibration["points"][key]
        return int(round(left + rx * width)), int(round(top + ry * height))

    def resolve_ocr_box(self, key: str) -> Tuple[int, int, int, int]:
        """Converte caixa normalizada [x1, y1, x2, y2] em (left, top, width, height) absolutos."""
        left, top, width, height = self.get_window_rect()
        x1, y1, x2, y2 = self.calibration["ocr_boxes"][key]
        abs_x1 = int(round(left + x1 * width))
        abs_y1 = int(round(top + y1 * height))
        abs_x2 = int(round(left + x2 * width))
        abs_y2 = int(round(top + y2 * height))
        return abs_x1, abs_y1, max(1, abs_x2 - abs_x1), max(1, abs_y2 - abs_y1)

    def resolve_excel_path(self) -> Path:
        raw = Path(self.settings["excel_path"])
        return raw if raw.is_absolute() else (BASE_DIR / raw).resolve()
