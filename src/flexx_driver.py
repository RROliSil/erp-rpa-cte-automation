from __future__ import annotations

import ctypes
import logging
import re
import threading
import time
from datetime import datetime
from typing import Callable, Optional, Tuple

import pyautogui
import pyperclip

from src.config_manager import ConfigManager
from src.models import FillResult, PedidoCTe, format_br_number
from src.vision_engine import VisionEngine

logger = logging.getLogger(__name__)

# Failsafe nativo: mover o mouse para o canto superior esquerdo (0, 0) aborta imediatamente
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.04


class RobotAbortedError(RuntimeError):
    """Disparado quando o operador solicita parada de emergência (ESC ou botão Pausar)."""


# Estruturas Win32 para envio de teclas físicas (Alt + Numpad) compatível com RemoteApp/RDP sem clipboard
_INPUT_KEYBOARD = 1
_KEYEVENTF_UNICODE = 0x0004
_KEYEVENTF_KEYUP = 0x0002
_VK_LMENU = 0xA4
_VK_NUMLOCK = 0x90
_VK_NUMPAD_BASE = 0x60
_NUMPAD_SCANCODES = {
    0: 0x52,
    1: 0x4F,
    2: 0x50,
    3: 0x51,
    4: 0x4B,
    5: 0x4C,
    6: 0x4D,
    7: 0x47,
    8: 0x48,
    9: 0x49,
}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_uint),
        ("time", ctypes.c_uint),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint), ("union", _INPUT_UNION)]


def _send_vk(vk: int, scan: int, key_up: bool = False) -> None:
    extra = ctypes.c_ulong(0)
    flags = _KEYEVENTF_KEYUP if key_up else 0
    inp = _INPUT(
        type=_INPUT_KEYBOARD,
        union=_INPUT_UNION(ki=_KEYBDINPUT(vk, scan, flags, 0, ctypes.pointer(extra))),
    )
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _send_unicode_char(char: str) -> None:
    """Envia caractere acentuado via Alt + Numpad (cp1252), aceito nativamente por RemoteApp/RDP."""
    try:
        cp1252_byte = char.encode("cp1252")[0]
    except UnicodeEncodeError:
        cp1252_byte = None

    if cp1252_byte is not None:
        user32 = ctypes.windll.user32
        numlock_was_off = (user32.GetKeyState(_VK_NUMLOCK) & 1) == 0
        if numlock_was_off:
            _send_vk(_VK_NUMLOCK, 0x45, key_up=False)
            _send_vk(_VK_NUMLOCK, 0x45, key_up=True)
            time.sleep(0.03)
        try:
            _send_vk(_VK_LMENU, 0x38, key_up=False)
            time.sleep(0.03)
            for digit_ch in f"0{cp1252_byte:03d}":
                digit = int(digit_ch)
                vk = _VK_NUMPAD_BASE + digit
                scan = _NUMPAD_SCANCODES[digit]
                _send_vk(vk, scan, key_up=False)
                time.sleep(0.025)
                _send_vk(vk, scan, key_up=True)
                time.sleep(0.025)
            _send_vk(_VK_LMENU, 0x38, key_up=True)
            time.sleep(0.03)
        finally:
            if numlock_was_off:
                _send_vk(_VK_NUMLOCK, 0x45, key_up=False)
                _send_vk(_VK_NUMLOCK, 0x45, key_up=True)
        return

    code = ord(char)
    extra = ctypes.c_ulong(0)
    down = _INPUT(
        type=_INPUT_KEYBOARD,
        union=_INPUT_UNION(ki=_KEYBDINPUT(0, code, _KEYEVENTF_UNICODE, 0, ctypes.pointer(extra))),
    )
    up = _INPUT(
        type=_INPUT_KEYBOARD,
        union=_INPUT_UNION(
            ki=_KEYBDINPUT(0, code, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP, 0, ctypes.pointer(extra))
        ),
    )
    arr = (_INPUT * 2)(down, up)
    ctypes.windll.user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(_INPUT))


class FlexxDriver:
    """Automação RPA assistida do formulário FIRFOREG 2.0.208 - Livro Serviço (Novo).

    Preenche integralmente as 3 abas (nota única ou múltiplas notas) e PARA antes do disquete (Salvar),
    aguardando a conferência e o salvamento manual do operador.
    """

    def __init__(
        self,
        config: ConfigManager,
        vision: VisionEngine,
        stop_event: Optional[threading.Event] = None,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.config = config
        self.vision = vision
        self.stop_event = stop_event or threading.Event()
        self.progress_callback = progress_callback
        self._mouse_guard_active: bool = False
        self._expected_mouse_pos: Optional[Tuple[int, int]] = None

    def _emit(self, msg: str) -> None:
        logger.info(msg)
        if self.progress_callback:
            self.progress_callback(msg)

    def _mouse_tolerance_px(self) -> int:
        return int(self.config.settings.get("rules", {}).get("mouse_abort_tolerance_px", 10))

    def _arm_mouse_guard(self) -> None:
        pos = pyautogui.position()
        self._expected_mouse_pos = (int(pos.x), int(pos.y))
        self._mouse_guard_active = True

    def _disarm_mouse_guard(self) -> None:
        self._mouse_guard_active = False
        self._expected_mouse_pos = None

    def _sync_mouse_guard(self) -> None:
        if self._mouse_guard_active:
            pos = pyautogui.position()
            self._expected_mouse_pos = (int(pos.x), int(pos.y))

    def _check_abort(self) -> None:
        if self.stop_event.is_set():
            raise RobotAbortedError("Execução interrompida pelo operador.")
        if self._mouse_guard_active and self._expected_mouse_pos is not None:
            pos = pyautogui.position()
            tol = self._mouse_tolerance_px()
            ex, ey = self._expected_mouse_pos
            if abs(int(pos.x) - ex) > tol or abs(int(pos.y) - ey) > tol:
                self.stop_event.set()
                raise RobotAbortedError("Execução interrompida: movimento manual do mouse detectado.")

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end:
            self._check_abort()
            time.sleep(min(0.05, max(0.0, end - time.monotonic())))

    def _timing(self, name: str, default: float) -> float:
        return float(self.config.settings.get("timings", {}).get(name, default))

    def _fixed(self, name: str, default: str) -> str:
        return str(self.config.settings.get("fixed_values", {}).get(name, default))

    def _click_point(self, key: str, pause_after: Optional[float] = None) -> None:
        self._check_abort()
        x, y = self.config.resolve_point(key)
        pyautogui.click(x, y)
        if self._mouse_guard_active:
            pos = pyautogui.position()
            self._expected_mouse_pos = (int(pos.x), int(pos.y))
        self._sleep(pause_after if pause_after is not None else self._timing("click_delay", 0.18))

    def _type_safe(self, text: str) -> None:
        """Digita texto caractere a caractere sem usar Ctrl+C/Ctrl+V (evita travar RDP do Flexx)."""
        interval = self._timing("typing_interval", 0.03)
        for ch in text:
            self._check_abort()
            if ord(ch) < 128:
                pyautogui.write(ch, interval=0)
            else:
                _send_unicode_char(ch)
            self._sleep(interval)

    def _clear_and_type(self, key: str, text: str, press_tab: bool = False) -> None:
        self._click_point(key)
        # Seleciona do início ao fim sem tocar na área de transferência
        pyautogui.press("home")
        pyautogui.hotkey("shift", "end")
        pyautogui.press("backspace")
        self._sleep(0.06)
        self._type_safe(text)
        if press_tab:
            self._press_tab()

    def _fill_date_field(self, key: str, date_digits: str, press_tab: bool = False) -> None:
        """Preenche campos de data mascarados (__/__/____) a partir da posição inicial."""
        self._click_point(key)
        pyautogui.press("home")
        self._sleep(0.05)
        self._type_safe(date_digits)
        if press_tab:
            self._press_tab()

    def _press_tab(self, extra_delay: float = 0.0) -> None:
        self._check_abort()
        pyautogui.press("tab")
        self._sleep(self._timing("tab_delay", 0.35) + extra_delay)

    def _confirm_popup(self, button_point_key: str) -> None:
        """Confirma popups modais do Flexx (Yes/OK) usando Space (botão focado) ou clique calibrado."""
        self._sleep(self._timing("popup_delay", 0.75))
        method = str(self.config.settings.get("rules", {}).get("popup_confirm_method", "space")).lower()
        if method == "click":
            self._click_point(button_point_key)
        else:
            self._check_abort()
            pyautogui.press("space")
            self._sleep(self._timing("click_delay", 0.20))

    def preview_calibration_points(self) -> None:
        """Move o mouse suavemente por pontos-chave da Aba 1 sem clicar, para o usuário conferir o alinhamento."""
        sample_points = [
            ("Tipo de NF", "tipo_nf_dropdown"),
            ("Emissão", "emissao_header"),
            ("Número da NF", "numero_nf_header"),
            ("Destinatário", "destinatario"),
            ("CFOP/Seq", "cfop_seq"),
            ("Vr. Total Serviço", "vr_total_servico"),
            ("Coluna do Livro", "coluna_livro_dropdown"),
            ("Adicionar Valores Livro", "btn_adicionar_valores_livro"),
            ("Aba Dados CTRC/CT-e", "tab_dados_cte"),
            ("Aba Notas Fiscais", "tab_notas_fiscais"),
        ]
        for label, key in sample_points:
            self._check_abort()
            x, y = self.config.resolve_point(key)
            self._emit(f"Preview ponto '{label}' -> ({x}, {y})")
            pyautogui.moveTo(x, y, duration=0.35)
            self._sleep(0.35)
        self._emit("Teste visual de pontos concluído!")

    def read_cte_gerado_ocr(self) -> str:
        """Lê via OCR o campo 'Número da NF' na tela do Flexx (antes de clicar OK em 'Inclusão concluída!')."""
        box = self.config.resolve_ocr_box("numero_nf_gerado")
        return self.vision.ocr_region_digits(*box)

    def read_viagem_ocr(self) -> str:
        """Lê via OCR o campo 'Viagem' na Aba 2."""
        box = self.config.resolve_ocr_box("viagem_numero")
        return self.vision.ocr_region_digits(*box)

    def wait_for_manual_save_and_read_cte(
        self,
        poll_interval: float = 0.20,
        timeout_seconds: Optional[float] = None,
        baseline=None,
    ) -> str:
        """Aguarda o salvamento no Disquete, detecta mudança no campo 'Número da NF'
        comparando com o estado inicial vazio e retorna os dígitos lidos via OCR.
        """
        box = self.config.resolve_ocr_box("numero_nf_gerado")
        if baseline is None:
            self._sleep(0.20)
            baseline = self.vision.capture_region(*box)
            self._emit("Aguardando você conferir e clicar no DISQUETE (Salvar)... (ESC para pausar)")

        deadline = (time.monotonic() + timeout_seconds) if timeout_seconds is not None else None

        while True:
            self._check_abort()
            if deadline is not None and time.monotonic() > deadline:
                self._emit(f"Timeout ({timeout_seconds:.0f}s) aguardando o número do CT-e aparecer após salvar.")
                return ""
            current = self.vision.capture_region(*box)
            if self.vision.images_differ(baseline, current):
                # Pequena pausa para garantir renderização completa do número e do popup 'Inclusão concluída!'
                self._sleep(0.35)
                for _ in range(3):
                    self._check_abort()
                    img = self.vision.capture_region(*box)
                    raw = self.vision.ocr_image(img)
                    digits = re.sub(r"\D+", "", raw)
                    if len(digits) >= 4:
                        self._emit(f"Salvamento detectado! CT-e lido via OCR: {digits}")
                        return digits
                    self._sleep(0.25)
                # Se foi apenas o mouse passando por cima da caixa, continua aguardando sem falso disparo
                if not self.vision.images_differ(baseline, self.vision.capture_region(*box)):
                    continue
                self._emit("Mudança detectada em 'Número da NF', mas o OCR não conseguiu ler os dígitos.")
                return ""
            self._sleep(poll_interval)

    def click_disquete_and_read_cte(
        self,
        disquete_pos: Tuple[int, int],
        timeout_seconds: float = 60.0,
    ) -> str:
        """Modo Automático: dá duplo clique no Disquete calibrado, afasta o cursor da barra e lê o CT-e via OCR."""
        box = self.config.resolve_ocr_box("numero_nf_gerado")
        self._sleep(0.20)
        baseline = self.vision.capture_region(*box)
        dx, dy = disquete_pos
        neutral_x, neutral_y = dx, dy + 80

        def _fire_disquete(double: bool) -> None:
            self._check_abort()
            pyautogui.click(dx, dy)
            pos = pyautogui.position()
            self._expected_mouse_pos = (int(pos.x), int(pos.y))
            if double:
                self._sleep(0.15)
                pyautogui.click(dx, dy)
                pos = pyautogui.position()
                self._expected_mouse_pos = (int(pos.x), int(pos.y))
            self._sleep(0.12)
            # Afasta o cursor da barra superior para evitar tooltip/foco preso no RemoteApp
            pyautogui.moveTo(neutral_x, neutral_y)
            pos = pyautogui.position()
            self._expected_mouse_pos = (int(pos.x), int(pos.y))

        self._emit(f"Modo Automático: dando duplo clique no DISQUETE em {disquete_pos}...")
        self._arm_mouse_guard()
        try:
            _fire_disquete(double=True)
            first_wait = min(8.0, timeout_seconds)
            digits = self.wait_for_manual_save_and_read_cte(
                poll_interval=0.20,
                timeout_seconds=first_wait,
                baseline=baseline,
            )
            if digits:
                return digits

            remaining = timeout_seconds - first_wait
            if remaining > 1.0:
                self._emit("Sem resposta após 8s — enviando clique de reforço no DISQUETE...")
                _fire_disquete(double=False)
                return self.wait_for_manual_save_and_read_cte(
                    poll_interval=0.20,
                    timeout_seconds=remaining,
                    baseline=baseline,
                )
            return ""
        finally:
            self._disarm_mouse_guard()

    def confirm_inclusao_concluida(self) -> None:
        """Confirma o popup 'Inclusão concluída!' apertando OK e aguarda o formulário limpar."""
        self._emit("Confirmando 'OK' em Inclusão concluída!...")
        box = self.config.resolve_ocr_box("numero_nf_gerado")
        before_ok = self.vision.capture_region(*box)
        left, top, width, height = self.config.get_window_rect()
        ok_x = int(round(left + 0.573 * width))
        ok_y = int(round(top + 0.822 * height))

        method = str(self.config.settings.get("rules", {}).get("popup_confirm_method", "space")).lower()
        if method == "click":
            self._check_abort()
            pyautogui.click(ok_x, ok_y)
        else:
            self._check_abort()
            pyautogui.press("space")

        self._sleep(0.65)
        # Se o campo 'Número da NF' ainda não mudou (popup ainda aberto), clica diretamente no botão OK
        after_ok = self.vision.capture_region(*box)
        if not self.vision.images_differ(before_ok, after_ok):
            self._check_abort()
            pyautogui.click(ok_x, ok_y)
            self._sleep(0.65)

    def fill_pedido(
        self,
        pedido: PedidoCTe,
        viagem: str = "",
        auto_create_viagem: bool = False,
        dry_run: bool = False,
        on_viagem_created: Optional[Callable[[str], None]] = None,
    ) -> FillResult:
        """Preenche todas as 3 abas do FIRFOREG para um PedidoCTe e PARA antes do botão Salvar (disquete)."""
        self.stop_event.clear()
        today_digits = datetime.now().strftime("%d%m%Y")
        min_m3 = float(self.config.settings.get("rules", {}).get("min_m3", 0.001))
        m3_fmt = format_br_number(pedido.m3_para_lancamento(min_m3), decimals=3)
        frieg_fmt = format_br_number(pedido.frieg_total, decimals=2)
        viagem_usada = viagem.strip()

        if dry_run:
            self._emit(
                f"[DRY-RUN] Pedido {pedido.pedido_frete} | Dest={pedido.destinatario} | "
                f"Frieg={frieg_fmt} | ICMS esperado={format_br_number(pedido.valor_icms_esperado, 2)} | "
                f"M3={m3_fmt} | Viagem={viagem or ('AUTO' if auto_create_viagem else 'NÃO INFORMADA')} | "
                f"NFs={pedido.quantidade_notas}"
            )
            for idx, nf in enumerate(pedido.notas, start=1):
                self._emit(
                    f"  [DRY-RUN NF {idx}/{pedido.quantidade_notas}] Chave={nf.chave_acesso} | "
                    f"Data={nf.data_nf} | Bruto={format_br_number(nf.peso_bruto)} | "
                    f"Liq={format_br_number(nf.peso_liquido)} | Total={format_br_number(nf.total_nf, 2)}"
                )
            return FillResult(
                pedido_frete=pedido.pedido_frete,
                success=True,
                message="Simulação concluída (nenhum clique enviado ao Flexx).",
                viagem_usada=viagem,
                icms_esperado=pedido.valor_icms_esperado,
            )

        try:
            self._arm_mouse_guard()
            # --- ABA 1: DADOS DA NOTA FISCAL ---
            self._emit(f"Pedido {pedido.pedido_frete}: preenchendo Aba 1 (Dados da Nota Fiscal)...")
            self._click_point("tab_dados_nf", pause_after=self._timing("tab_switch_delay", 0.45))

            # Tipo de NF -> S - Saída
            self._click_point("tipo_nf_dropdown", pause_after=self._timing("dropdown_delay", 0.30))
            self._click_point("tipo_nf_opcao_saida")

            # Emissão e Saída = Data de hoje
            self._fill_date_field("emissao_header", today_digits)
            self._fill_date_field("saida_header", today_digits)

            # Número da NF = 1 e Série FlexX = 1 + TAB -> 2 Popups (Yes -> OK)
            self._clear_and_type("numero_nf_header", self._fixed("numero_nf_inicial", "1"))
            self._clear_and_type("serie_flexx", self._fixed("serie_flexx", "1"), press_tab=True)
            self._emit("Confirmando popups de CT-e Avulso (Yes -> OK)...")
            self._confirm_popup("popup_cte_avulso_yes")
            self._confirm_popup("popup_cte_avulso_ok")

            # Destinatário/Remetente + TAB
            self._clear_and_type("destinatario", pedido.destinatario, press_tab=True)

            # CFOP/Seq = 5353 + TAB
            self._clear_and_type("cfop_seq", self._fixed("cfop_seq", "5353"), press_tab=True)

            # Vr. Total Serviço + TAB -> Popup Contábil (Yes)
            self._clear_and_type("vr_total_servico", frieg_fmt, press_tab=True)
            self._emit("Confirmando popup de Valor Contábil (Yes)...")
            self._confirm_popup("popup_contabil_yes")

            # Coluna do Livro = ICMS
            self._click_point("coluna_livro_dropdown", pause_after=self._timing("dropdown_delay", 0.30))
            self._click_point("coluna_livro_opcao_icms")

            # Base ICMS = Frieg + TAB | Aliquota ICMS = 12 + TAB
            self._clear_and_type("base_icms", frieg_fmt, press_tab=True)
            self._clear_and_type("aliquota_icms", self._fixed("aliquota_icms", "12"), press_tab=True)

            # Leitura rápida do Valor ICMS exibido (informativo para conferência)
            icms_ocr = self.vision.ocr_region_currency(*self.config.resolve_ocr_box("valor_icms"))
            self._sync_mouse_guard()
            self._emit(
                f"ICMS calculado (OCR='{icms_ocr}' | esperado='{format_br_number(pedido.valor_icms_esperado, 2)}'). "
                "Clicando em 'Adicionar Valores Livro'..."
            )
            self._click_point("btn_adicionar_valores_livro", pause_after=self._timing("tab_delay", 0.35))

            # --- ABA 2: DADOS CTRC/CT-e ---
            self._emit(f"Pedido {pedido.pedido_frete}: preenchendo Aba 2 (Dados CTRC/CT-e)...")
            self._click_point("tab_dados_cte", pause_after=self._timing("tab_switch_delay", 0.45))

            self._clear_and_type("transportadora", self._fixed("transportadora", "1"), press_tab=True)
            self._clear_and_type("carro", self._fixed("carro", "999"), press_tab=True)

            if viagem_usada:
                self._clear_and_type("viagem", viagem_usada, press_tab=True)
            elif auto_create_viagem:
                self._emit("Criando nova Viagem pelo ícone do caminhão...")
                self._click_point("btn_caminhao_viagem", pause_after=self._timing("viagem_modal_delay", 1.20))
                self._click_point("fibeoreq_seta_azul")
                self._confirm_popup("popup_viagem_yes")
                self._sleep(self._timing("popup_delay", 0.75))
                for _ in range(3):
                    self._check_abort()
                    lida = self.read_viagem_ocr()
                    self._sync_mouse_guard()
                    if len(lida) >= 4:
                        viagem_usada = lida
                        break
                    self._sleep(0.50)
                if viagem_usada:
                    self._emit(f"Viagem capturada via OCR e salva para os próximos CT-es: '{viagem_usada}'")
                    if on_viagem_created:
                        on_viagem_created(viagem_usada)
                else:
                    self._emit("Viagem não lida via OCR — confira na tela e preencha 'Nº Viagem' manualmente.")
            else:
                self._emit("Aviso: Viagem não informada (mantido o valor atual do campo no Flexx).")

            # Remetente = 1 + TAB
            self._clear_and_type("remetente", self._fixed("remetente", "1"), press_tab=True)

            # Volume em M3 (mínimo 0,001) e Produto Predominante = Nestle
            self._clear_and_type("volume_m3", m3_fmt)
            self._clear_and_type("produto_predominante", self._fixed("produto_predominante", "Nestle"))

            # --- ABA 3: NOTAS FISCAIS PARA CT-e (AVULSO) ---
            self._emit(
                f"Pedido {pedido.pedido_frete}: preenchendo Aba 3 ({pedido.quantidade_notas} nota(s) fiscal(is))..."
            )
            self._click_point("tab_notas_fiscais", pause_after=self._timing("tab_switch_delay", 0.45))

            use_clipboard_chave = bool(
                self.config.settings.get("rules", {}).get("use_clipboard_for_chave", False)
            )
            vol_fixo = self._fixed("nf_volume", "1")

            for idx, nf in enumerate(pedido.notas, start=1):
                self._emit(f"  Lançando NF {idx}/{pedido.quantidade_notas} (NF {nf.numero_nf})...")
                if use_clipboard_chave:
                    self._click_point("chave_acesso")
                    pyperclip.copy(nf.chave_acesso)
                    pyautogui.hotkey("ctrl", "v")
                    self._sleep(0.15)
                    self._press_tab(extra_delay=0.25)
                else:
                    self._clear_and_type("chave_acesso", nf.chave_acesso, press_tab=False)
                    self._press_tab(extra_delay=0.25)

                self._fill_date_field("nf_emissao", nf.data_nf_digits)
                self._clear_and_type("nf_volume", vol_fixo)

                bruto_fmt = format_br_number(nf.peso_bruto)
                liq_fmt = format_br_number(nf.peso_liquido)
                total_fmt = format_br_number(nf.total_nf, decimals=2)

                self._clear_and_type("nf_peso_bruto", bruto_fmt)
                self._clear_and_type("nf_peso_liquido", liq_fmt, press_tab=True)
                self._clear_and_type("nf_total_produtos", total_fmt, press_tab=True)
                self._clear_and_type("nf_total_kg", bruto_fmt)

                # Inclui NF na grade (setinha azul para baixo)
                self._click_point("btn_adicionar_nf_seta_azul", pause_after=self._timing("add_nf_delay", 0.55))

            # PARA AQUI — NÃO clica no Disquete (Salvar)!
            self._emit(
                f"CONCLUÍDO! Pedido {pedido.pedido_frete} ({pedido.quantidade_notas} NF(s)) preenchido. "
                "Aguardando você conferir e clicar no DISQUETE (Salvar)."
            )
            return FillResult(
                pedido_frete=pedido.pedido_frete,
                success=True,
                message="Preenchimento concluído. Aguardando salvamento manual no disquete.",
                viagem_usada=viagem_usada,
                icms_lido_ocr=icms_ocr,
                icms_esperado=pedido.valor_icms_esperado,
            )

        except RobotAbortedError as exc:
            shot = self.vision.save_diagnostic_screenshot(self.config.get_window_rect(), prefix="aborted")
            return FillResult(
                pedido_frete=pedido.pedido_frete,
                success=False,
                message=str(exc),
                viagem_usada=viagem_usada,
                icms_esperado=pedido.valor_icms_esperado,
                screenshot_path=str(shot),
            )
        except pyautogui.FailSafeException:
            shot = self.vision.save_diagnostic_screenshot(self.config.get_window_rect(), prefix="failsafe")
            return FillResult(
                pedido_frete=pedido.pedido_frete,
                success=False,
                message="Failsafe acionado (mouse movido ao canto superior esquerdo).",
                viagem_usada=viagem_usada,
                icms_esperado=pedido.valor_icms_esperado,
                screenshot_path=str(shot),
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Erro inesperado ao preencher pedido %s", pedido.pedido_frete)
            shot = self.vision.save_diagnostic_screenshot(self.config.get_window_rect(), prefix="error")
            return FillResult(
                pedido_frete=pedido.pedido_frete,
                success=False,
                message=f"Erro durante preenchimento: {exc}",
                viagem_usada=viagem_usada,
                icms_esperado=pedido.valor_icms_esperado,
                screenshot_path=str(shot),
            )
        finally:
            self._disarm_mouse_guard()
