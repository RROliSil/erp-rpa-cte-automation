from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import mss
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)


class VisionEngine:
    """Captura de tela (mss), detecção de janela Flexx e OCR nativo do Windows."""

    def __init__(self, logs_dir: Path) -> None:
        self.logs_dir = Path(logs_dir)
        self.screenshots_dir = self.logs_dir / "screenshots"
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def find_flexx_windows() -> List[Tuple[int, str, Tuple[int, int, int, int]]]:
        """Lista janelas visíveis do Flexx/FIRFOREG via Win32 (inclui RemoteApp RAIL)."""
        try:
            import win32gui
        except ImportError:
            return []

        matches: List[Tuple[int, str, Tuple[int, int, int, int]]] = []

        def _enum_cb(hwnd: int, _extra: object) -> None:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd) or ""
            upper = title.upper()
            if any(token in upper for token in ("FIRFOREG", "LIVRO SERVI", "FLEXX REGISTER", "FLEXX")):
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                w, h = right - left, bottom - top
                if w > 200 and h > 150:
                    matches.append((hwnd, title, (left, top, w, h)))

        win32gui.EnumWindows(_enum_cb, None)
        # Prioriza FIRFOREG se aparecer diretamente como janela top-level
        matches.sort(key=lambda item: (0 if "FIRFOREG" in item[1].upper() else 1, item[1]))
        return matches

    @staticmethod
    def focus_window(hwnd: int) -> bool:
        try:
            import win32con
            import win32gui

            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Não foi possível focar janela %s: %s", hwnd, exc)
            return False

    @staticmethod
    def capture_region(left: int, top: int, width: int, height: int) -> Image.Image:
        """Captura uma região absoluta da tela (suporta múltiplos monitores)."""
        monitor = {"left": int(left), "top": int(top), "width": max(1, int(width)), "height": max(1, int(height))}
        with mss.mss() as sct:
            shot = sct.grab(monitor)
            return Image.frombytes("RGB", shot.size, shot.rgb)

    def save_diagnostic_screenshot(
        self,
        region: Optional[Tuple[int, int, int, int]] = None,
        prefix: str = "diag",
    ) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = self.screenshots_dir / f"{prefix}_{stamp}.png"
        if region is not None:
            img = self.capture_region(*region)
        else:
            with mss.mss() as sct:
                shot = sct.grab(sct.monitors[0])
                img = Image.frombytes("RGB", shot.size, shot.rgb)
        img.save(out_path)
        return out_path

    @staticmethod
    def preprocess_for_ocr(image: Image.Image) -> Image.Image:
        """Aumenta nitidez (4x + binarização Otsu) para melhorar distinção de dígitos como 5 vs 6 no Flexx."""
        arr = np.array(image.convert("RGB"))
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        scaled = cv2.resize(gray, None, fx=4.0, fy=4.0, interpolation=cv2.INTER_CUBIC)
        _, binary = cv2.threshold(scaled, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # Borda branca ajuda o motor de OCR do Windows a reconhecer strings curtas (ex.: "2,41", "850.734")
        padded = cv2.copyMakeBorder(binary, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)
        return Image.fromarray(padded)

    def ocr_image(self, image: Image.Image) -> str:
        """Executa OCR usando Windows.Media.Ocr nativo (WinRT via PowerShell), sem depender de Tesseract."""
        processed = self.preprocess_for_ocr(image)
        with tempfile.TemporaryDirectory() as tmp_dir:
            img_path = Path(tmp_dir) / "crop.png"
            processed.save(img_path)
            text = self._run_windows_ocr(img_path)
            if text:
                return text.strip()
        return ""

    @staticmethod
    def _run_windows_ocr(image_path: Path) -> str:
        ps_script = r"""
param([string]$ImgPath)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = New-Object Windows.Globalization.Language("pt-BR")
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
Write-Output $result.Text
"""
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

            with tempfile.TemporaryDirectory() as tmp_ps_dir:
                ps_file = Path(tmp_ps_dir) / "run_ocr.ps1"
                ps_file.write_text(ps_script, encoding="utf-8")
                proc = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-NonInteractive",
                        "-WindowStyle",
                        "Hidden",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(ps_file),
                        "-ImgPath",
                        str(image_path.resolve()),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                )
            if proc.returncode == 0:
                return proc.stdout.strip()
            logger.debug("Windows OCR retornou código %s: %s", proc.returncode, proc.stderr.strip())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Falha ao executar Windows OCR: %s", exc)
        return ""

    def ocr_region_digits(self, left: int, top: int, width: int, height: int) -> str:
        """Captura uma caixa e extrai somente os dígitos (ex.: '811.601' -> '811601')."""
        img = self.capture_region(left, top, width, height)
        raw = self.ocr_image(img)
        return re.sub(r"\D+", "", raw)

    def ocr_region_currency(self, left: int, top: int, width: int, height: int) -> str:
        """Captura uma caixa e extrai valor monetário formatado (ex.: '2,41')."""
        img = self.capture_region(left, top, width, height)
        raw = self.ocr_image(img)
        match = re.search(r"\d[\d.,]*", raw)
        return match.group(0) if match else raw.strip()

    @staticmethod
    def image_has_text(image: Image.Image, dark_threshold: int = 130, min_dark_pixels: int = 12) -> bool:
        """Detecta de forma ultrarrápida se há caracteres escuros no interior de um campo do Flexx."""
        arr = np.array(image.convert("L"))
        h, w = arr.shape
        my = max(1, int(h * 0.22))
        mx = max(1, int(w * 0.12))
        inner = arr[my : max(my + 1, h - my), mx : max(mx + 1, w - mx)]
        dark_count = int(np.sum(inner < dark_threshold))
        return dark_count >= min_dark_pixels

    @staticmethod
    def images_differ(
        baseline: Image.Image,
        current: Image.Image,
        pixel_diff_threshold: int = 28,
        min_changed_pixels: int = 18,
    ) -> bool:
        """Detecta se o conteúdo interno de um campo mudou em relação ao estado inicial (imune a bordas fixas)."""
        a = np.array(baseline.convert("L"), dtype=np.int16)
        b = np.array(current.convert("L"), dtype=np.int16)
        if a.shape != b.shape:
            return True
        h, w = a.shape
        my = max(1, int(h * 0.20))
        mx = max(1, int(w * 0.10))
        diff = np.abs(a[my : max(my + 1, h - my), mx : max(mx + 1, w - mx)] - b[my : max(my + 1, h - my), mx : max(mx + 1, w - mx)])
        return int(np.sum(diff > pixel_diff_threshold)) >= min_changed_pixels

    def region_has_text(self, left: int, top: int, width: int, height: int) -> Tuple[bool, Image.Image]:
        """Captura a região e informa se já há texto visível nela."""
        img = self.capture_region(left, top, width, height)
        return self.image_has_text(img), img
