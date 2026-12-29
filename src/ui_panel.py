from __future__ import annotations

import logging
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Optional

import keyboard
import pyautogui

from src.config_manager import BASE_DIR, ConfigManager
from src.excel_service import ExcelService
from src.flexx_driver import FlexxDriver, RobotAbortedError
from src.models import FillResult, LoadSummary, PedidoCTe, format_br_number
from src.state_db import StateDB
from src.vision_engine import VisionEngine

logger = logging.getLogger(__name__)


class CTeControlPanel:
    """Painel flutuante (always-on-top) para operação assistida do Robô CT-e Avulso."""

    def __init__(self, config: ConfigManager, excel_path: Optional[Path] = None) -> None:
        self.config = config
        self.logs_dir = BASE_DIR / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        self.vision = VisionEngine(self.logs_dir)
        self.db = StateDB(BASE_DIR / "data" / "state.db")
        self.excel_path = excel_path or self.config.resolve_excel_path()
        self.excel = ExcelService(
            excel_path=self.excel_path,
            sheet_name=self.config.settings.get("sheet_name", "Template"),
            backups_dir=BASE_DIR / "backups",
        )

        self.summary: Optional[LoadSummary] = None
        self.current_index: int = 0
        self.stop_event = threading.Event()
        self.worker_thread: Optional[threading.Thread] = None
        self.is_running = False

        self.root = tk.Tk()
        self.root.title("Robô CT-e Avulso — Flexx")
        self.root.geometry("450x740+20+20")
        self.root.minsize(420, 660)
        self.root.attributes("-topmost", True)
        icon_file = BASE_DIR / "assets" / "cte_avulso.ico"
        if icon_file.exists():
            try:
                self.root.iconbitmap(str(icon_file))
            except tk.TclError:
                pass

        self.var_topmost = tk.BooleanVar(value=True)
        self.var_viagem = tk.StringVar(value=self.db.get_daily_viagem())
        self.var_auto_viagem = tk.BooleanVar(value=False)
        self.var_dry_run = tk.BooleanVar(value=False)
        self.var_auto_next = tk.BooleanVar(value=False)
        self.var_auto_save = tk.BooleanVar(value=False)
        self.var_cte_gerado = tk.StringVar(value="")
        self.var_status = tk.StringVar(value="Pronto para iniciar")

        self._build_ui()
        self._bind_global_esc()
        self.reload_excel()

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        # --- Cabeçalho ---
        header = ttk.Frame(main)
        header.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(header, text="Robô CT-e Avulso (Modo Assistido)", font=("Segoe UI", 11, "bold")).pack(
            side=tk.LEFT
        )
        ttk.Checkbutton(
            header,
            text="Sempre no topo",
            variable=self.var_topmost,
            command=lambda: self.root.attributes("-topmost", self.var_topmost.get()),
        ).pack(side=tk.RIGHT)

        # --- Planilha ---
        frm_excel = ttk.LabelFrame(main, text="1. Planilha Base (aba Template)", padding=6)
        frm_excel.pack(fill=tk.X, pady=4)

        row_file = ttk.Frame(frm_excel)
        row_file.pack(fill=tk.X)
        self.lbl_excel_file = ttk.Label(row_file, text=self.excel_path.name, font=("Segoe UI", 9, "bold"))
        self.lbl_excel_file.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row_file, text="Trocar...", width=9, command=self._choose_excel).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(row_file, text="Recarregar", width=10, command=self.reload_excel).pack(side=tk.RIGHT)

        self.lbl_summary = ttk.Label(frm_excel, text="Carregando...", foreground="#334155")
        self.lbl_summary.pack(fill=tk.X, pady=(4, 0))

        # --- Calibração ---
        frm_cal = ttk.LabelFrame(main, text="2. Calibração da Janela FIRFOREG", padding=6)
        frm_cal.pack(fill=tk.X, pady=4)

        self.lbl_cal_status = ttk.Label(frm_cal, text="")
        self.lbl_cal_status.pack(fill=tk.X)

        row_cal = ttk.Frame(frm_cal)
        row_cal.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(row_cal, text="Calibrar (2 Pontos)", command=self._start_calibration).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4)
        )
        ttk.Button(row_cal, text="Testar Pontos (Visual)", command=self._start_preview_points).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )
        self._refresh_calibration_label()

        # --- Viagem & Opções ---
        frm_opts = ttk.LabelFrame(main, text="3. Viagem do Dia e Opções", padding=6)
        frm_opts.pack(fill=tk.X, pady=4)

        row_v = ttk.Frame(frm_opts)
        row_v.pack(fill=tk.X)
        ttk.Label(row_v, text="Nº Viagem:").pack(side=tk.LEFT)
        ttk.Entry(row_v, textvariable=self.var_viagem, width=14).pack(side=tk.LEFT, padx=(6, 8))
        ttk.Checkbutton(
            row_v,
            text="Criar via caminhão se vazio",
            variable=self.var_auto_viagem,
        ).pack(side=tk.LEFT)

        row_flags = ttk.Frame(frm_opts)
        row_flags.pack(fill=tk.X, pady=(4, 0))
        ttk.Checkbutton(row_flags, text="Simulação (Dry-Run)", variable=self.var_dry_run).pack(side=tk.LEFT)
        ttk.Checkbutton(
            row_flags,
            text="Auto-preencher próximo ao registrar",
            variable=self.var_auto_next,
        ).pack(side=tk.RIGHT)

        row_auto = ttk.Frame(frm_opts)
        row_auto.pack(fill=tk.X, pady=(4, 0))
        ttk.Checkbutton(
            row_auto,
            text="Modo Automático (Salvar no Disquete e continuar sozinho)",
            variable=self.var_auto_save,
            command=self._on_toggle_auto_save,
        ).pack(side=tk.LEFT)

        # --- Pedido Atual ---
        frm_ped = ttk.LabelFrame(main, text="4. Pedido de Frete Atual", padding=6)
        frm_ped.pack(fill=tk.X, pady=4)

        nav = ttk.Frame(frm_ped)
        nav.pack(fill=tk.X)
        ttk.Button(nav, text="◀ Anterior", width=11, command=self._prev_pedido).pack(side=tk.LEFT)
        self.lbl_ped_pos = ttk.Label(nav, text="0 / 0", font=("Segoe UI", 9, "bold"), anchor="center")
        self.lbl_ped_pos.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(nav, text="Próximo ▶", width=11, command=self._next_pedido).pack(side=tk.RIGHT)

        self.txt_pedido_info = tk.Text(
            frm_ped,
            height=6,
            wrap=tk.WORD,
            font=("Consolas", 8),
            bg="#f8fafc",
            relief=tk.FLAT,
            state=tk.DISABLED,
        )
        self.txt_pedido_info.pack(fill=tk.X, pady=(5, 0))

        # --- Controles de Execução ---
        frm_exec = ttk.LabelFrame(main, text="5. Preenchimento e Registro pós-Disquete", padding=6)
        frm_exec.pack(fill=tk.X, pady=4)

        row_btns = ttk.Frame(frm_exec)
        row_btns.pack(fill=tk.X)
        self.btn_fill = tk.Button(
            row_btns,
            text="▶ Preencher Pedido Atual",
            bg="#1d4ed8",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=6,
            command=self._start_fill_current,
        )
        self.btn_fill.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.btn_abort = tk.Button(
            row_btns,
            text="■ Parar (ESC)",
            bg="#dc2626",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=6,
            command=self._abort_execution,
        )
        self.btn_abort.pack(side=tk.RIGHT)

        self.lbl_status = ttk.Label(
            frm_exec,
            textvariable=self.var_status,
            font=("Segoe UI", 9, "bold"),
            foreground="#0f172a",
            wraplength=410,
        )
        self.lbl_status.pack(fill=tk.X, pady=(6, 6))

        ttk.Separator(frm_exec, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=4)

        row_cte = ttk.Frame(frm_exec)
        row_cte.pack(fill=tk.X)
        ttk.Label(row_cte, text="CT-e Gerado:").pack(side=tk.LEFT)
        ttk.Entry(row_cte, textvariable=self.var_cte_gerado, width=14, font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT, padx=(6, 6)
        )
        ttk.Button(row_cte, text="Ler OCR", width=10, command=self._ocr_cte_now).pack(side=tk.LEFT, padx=(0, 6))
        self.btn_save_cte = tk.Button(
            row_cte,
            text="✓ Registrar & Avançar",
            bg="#15803d",
            fg="white",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=4,
            command=self._register_cte_and_advance,
        )
        self.btn_save_cte.pack(side=tk.RIGHT)

        # --- Log ---
        frm_log = ttk.LabelFrame(main, text="Log de Execução", padding=4)
        frm_log.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self.txt_log = scrolledtext.ScrolledText(
            frm_log,
            height=9,
            font=("Consolas", 8),
            state=tk.DISABLED,
            wrap=tk.WORD,
        )
        self.txt_log.pack(fill=tk.BOTH, expand=True)

    def _bind_global_esc(self) -> None:
        try:
            keyboard.add_hotkey("esc", self._on_global_esc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Não foi possível registrar hotkey global ESC: %s", exc)

    def _on_global_esc(self) -> None:
        if self.is_running:
            self.stop_event.set()
            self.root.after(0, lambda: self._log("[ESC] Parada de emergência solicitada!"))

    def _log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {msg}\n"

        def _append() -> None:
            self.txt_log.configure(state=tk.NORMAL)
            self.txt_log.insert(tk.END, line)
            self.txt_log.see(tk.END)
            self.txt_log.configure(state=tk.DISABLED)

        self.root.after(0, _append)

    def _set_status(self, text: str, color: str = "#0f172a") -> None:
        def _upd() -> None:
            self.var_status.set(text)
            self.lbl_status.configure(foreground=color)

        self.root.after(0, _upd)

    def _refresh_calibration_label(self) -> None:
        left, top, w, h = self.config.get_window_rect()
        disq = self.config.get_disquete_pos()
        disq_txt = f" | Disquete: {disq}" if disq else " | Disquete: pendente"
        if self.config.calibration.get("calibrated"):
            self.lbl_cal_status.configure(
                text=f"Calibrado: ({left}, {top}) — {w}x{h} px{disq_txt}",
                foreground="#15803d",
            )
        else:
            self.lbl_cal_status.configure(
                text=f"Usando padrão ({left}, {top} — {w}x{h} px){disq_txt}. Clique em 'Calibrar (2 Pontos)' com o FIRFOREG aberto.",
                foreground="#b45309",
            )

    def _on_toggle_auto_save(self) -> None:
        if not self.var_auto_save.get() or self.is_running:
            return
        if self.config.get_disquete_pos() is not None:
            return

        messagebox.showinfo(
            "Calibração única do Disquete",
            "Para ativar o Modo Automático pela 1ª vez:\n\n"
            "1. Clique em OK nesta mensagem.\n"
            "2. Aponte o mouse em cima do ícone do DISQUETE (Salvar) na barra superior do Flexx.\n"
            "3. Pressione a tecla ESPAÇO (ou ESC para cancelar).",
        )
        self._set_running_state(True)
        self.stop_event.clear()

        def _cal_disquete_worker() -> None:
            try:
                self._set_status(
                    "CALIBRANDO DISQUETE: Aponte o mouse no ícone do DISQUETE (Salvar) do Flexx e aperte ESPAÇO",
                    "#b45309",
                )
                self._log("Calibração do Disquete: aponte o mouse no Disquete do Flexx e aperte ESPAÇO (ESC cancela).")
                while not self.stop_event.is_set():
                    if keyboard.is_pressed("space"):
                        dx, dy = pyautogui.position()
                        while keyboard.is_pressed("space"):
                            time.sleep(0.05)
                        self.config.update_disquete_pos(dx, dy)
                        self.root.after(0, self._refresh_calibration_label)
                        self._log(f"Disquete calibrado e salvo em ({dx}, {dy}).")
                        self._set_status(f"Disquete calibrado em ({dx}, {dy})! Modo Automático pronto.", "#15803d")
                        return
                    time.sleep(0.03)
                # Cancelado via ESC
                self.root.after(0, lambda: self.var_auto_save.set(False))
                self._set_status("Calibração do Disquete cancelada (Modo Automático desmarcado).", "#dc2626")
            finally:
                self._set_running_state(False)

        threading.Thread(target=_cal_disquete_worker, daemon=True).start()

    def _choose_excel(self) -> None:
        selected = filedialog.askopenfilename(
            title="Selecionar planilha TemplateAvulso",
            initialdir=str(self.excel_path.parent),
            filetypes=[("Planilhas Excel", "*.xlsx *.xlsm")],
        )
        if selected:
            self.excel_path = Path(selected)
            self.excel = ExcelService(
                excel_path=self.excel_path,
                sheet_name=self.config.settings.get("sheet_name", "Template"),
                backups_dir=BASE_DIR / "backups",
            )
            self.lbl_excel_file.configure(text=self.excel_path.name)
            self.reload_excel()

    def reload_excel(self) -> None:
        try:
            self.summary = self.excel.load_pending_pedidos()
            self.current_index = 0
            self.lbl_summary.configure(
                text=(
                    f"Pendentes: {len(self.summary.pending_pedidos)} pedidos "
                    f"({self.summary.pending_rows_count} NFs) | "
                    f"Já lançados: {self.summary.already_done_rows} | "
                    f"Ignorados: {len(self.summary.issues)}"
                )
            )
            self._log(
                f"Planilha carregada: {len(self.summary.pending_pedidos)} pedido(s) pendente(s), "
                f"{len(self.summary.issues)} linha(s) ignorada(s)/aviso(s)."
            )
            for issue in self.summary.issues[:5]:
                self._log(f"  [{issue.severity}] Linha {issue.row_index}: {issue.reason}")
            self._render_current_pedido()
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Erro ao ler planilha", str(exc))
            self._log(f"ERRO ao carregar Excel: {exc}")

    def _current_pedido(self) -> Optional[PedidoCTe]:
        if not self.summary or not self.summary.pending_pedidos:
            return None
        if 0 <= self.current_index < len(self.summary.pending_pedidos):
            return self.summary.pending_pedidos[self.current_index]
        return None

    def _render_current_pedido(self) -> None:
        ped = self._current_pedido()
        self.txt_pedido_info.configure(state=tk.NORMAL)
        self.txt_pedido_info.delete("1.0", tk.END)
        if not ped or not self.summary:
            self.lbl_ped_pos.configure(text="0 / 0 (Sem pendências)")
            self.txt_pedido_info.insert(tk.END, "Nenhum pedido pendente na aba Template.")
        else:
            total = len(self.summary.pending_pedidos)
            min_m3 = float(self.config.settings.get("rules", {}).get("min_m3", 0.001))
            m3_fmt = format_br_number(ped.m3_para_lancamento(min_m3), 3)
            self.lbl_ped_pos.configure(text=f"Pedido {self.current_index + 1} de {total}")
            lines = [
                f"Pedido: {ped.pedido_frete}   | Destinatário: {ped.destinatario}",
                f"Frieg:  R$ {format_br_number(ped.frieg_total, 2)}  | ICMS (12%): R$ {format_br_number(ped.valor_icms_esperado, 2)}  | M3: {m3_fmt}",
                f"Notas ({ped.quantidade_notas}) — Linhas Excel: {ped.row_indices}",
            ]
            for idx, nf in enumerate(ped.notas, start=1):
                lines.append(
                    f"  {idx}. NF {nf.numero_nf} | {nf.data_nf} | R$ {format_br_number(nf.total_nf, 2)} | "
                    f"Bruto {format_br_number(nf.peso_bruto)} / Liq {format_br_number(nf.peso_liquido)}"
                )
            self.txt_pedido_info.insert(tk.END, "\n".join(lines))
        self.txt_pedido_info.configure(state=tk.DISABLED)

    def _prev_pedido(self) -> None:
        if self.summary and self.current_index > 0:
            self.current_index -= 1
            self.var_cte_gerado.set("")
            self._render_current_pedido()

    def _next_pedido(self) -> None:
        if self.summary and self.current_index + 1 < len(self.summary.pending_pedidos):
            self.current_index += 1
            self.var_cte_gerado.set("")
            self._render_current_pedido()

    def _set_running_state(self, running: bool) -> None:
        self.is_running = running
        state = tk.DISABLED if running else tk.NORMAL
        self.root.after(0, lambda: self.btn_fill.configure(state=state))

    def _minimize_panel(self) -> None:
        """Minimiza a janela do robô para deixar o FIRFOREG 100% visível e livre para cliques/OCR."""
        done = threading.Event()

        def _do() -> None:
            try:
                self.root.iconify()
            finally:
                done.set()

        self.root.after(0, _do)
        done.wait(timeout=1.5)
        time.sleep(0.35)

    def _restore_panel(self) -> None:
        """Restaura a janela do robô após concluir ou interromper a ação."""
        def _do() -> None:
            try:
                self.root.deiconify()
                self.root.lift()
                self.root.attributes("-topmost", self.var_topmost.get())
            except tk.TclError:
                pass

        self.root.after(0, _do)

    def _start_calibration(self) -> None:
        if self.is_running:
            return
        self._set_running_state(True)
        self.stop_event.clear()

        def _cal_worker() -> None:
            try:
                self._set_status("CALIBRAÇÃO 1/2: Aponte o mouse no CANTO SUPERIOR ESQUERDO do FIRFOREG e aperte ESPAÇO", "#b45309")
                self._log("Calibração 1/2: mova o mouse para o canto superior esquerdo da janela FIRFOREG e pressione ESPAÇO.")
                while not self.stop_event.is_set():
                    if keyboard.is_pressed("space"):
                        x1, y1 = pyautogui.position()
                        while keyboard.is_pressed("space"):
                            time.sleep(0.05)
                        break
                    time.sleep(0.03)
                else:
                    self._set_status("Calibração cancelada.", "#dc2626")
                    return

                self._log(f"Ponto 1 capturado: ({x1}, {y1})")
                self._set_status("CALIBRAÇÃO 2/2: Agora aponte no CANTO INFERIOR DIREITO do FIRFOREG e aperte ESPAÇO", "#b45309")
                self._log("Calibração 2/2: mova o mouse para o canto inferior direito da janela FIRFOREG e pressione ESPAÇO.")
                while not self.stop_event.is_set():
                    if keyboard.is_pressed("space"):
                        x2, y2 = pyautogui.position()
                        while keyboard.is_pressed("space"):
                            time.sleep(0.05)
                        break
                    time.sleep(0.03)
                else:
                    self._set_status("Calibração cancelada.", "#dc2626")
                    return

                left, top = min(x1, x2), min(y1, y2)
                width, height = abs(x2 - x1), abs(y2 - y1)
                if width < 200 or height < 150:
                    self._set_status("Área calibrada muito pequena. Tente novamente.", "#dc2626")
                    self._log(f"Calibração inválida: {width}x{height} px.")
                    return

                self.config.update_window_rect(left, top, width, height)
                self.root.after(0, self._refresh_calibration_label)
                self._log(f"Calibração salva com sucesso: ({left}, {top}) {width}x{height} px.")
                self._set_status("Calibração salva! Use 'Testar Pontos' para confirmar visualmente.", "#15803d")
            finally:
                self._set_running_state(False)

        threading.Thread(target=_cal_worker, daemon=True).start()

    def _start_preview_points(self) -> None:
        if self.is_running:
            return
        self._set_running_state(True)
        self.stop_event.clear()

        def _preview_worker() -> None:
            try:
                self._set_status("Testando alinhamento dos pontos (sem clicar)... ESC para cancelar.", "#1d4ed8")
                self._minimize_panel()
                driver = FlexxDriver(self.config, self.vision, self.stop_event, self._log)
                driver.preview_calibration_points()
                self._set_status("Teste visual concluído!", "#15803d")
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"Teste interrompido: {exc}", "#dc2626")
                self._log(f"Preview interrompido: {exc}")
            finally:
                self._restore_panel()
                self._set_running_state(False)

        threading.Thread(target=_preview_worker, daemon=True).start()

    def _start_fill_current(self) -> None:
        if self.is_running:
            return
        ped = self._current_pedido()
        if not ped:
            messagebox.showinfo("Fila concluída", "Não há pedidos pendentes para preencher.")
            return

        if not self.var_dry_run.get() and not self.config.calibration.get("calibrated"):
            proceed = messagebox.askyesno(
                "Janela não calibrada",
                "A janela FIRFOREG ainda não foi calibrada neste computador.\n"
                "Recomendado clicar em 'Calibrar (2 Pontos)' primeiro.\n\n"
                "Deseja prosseguir mesmo assim com as coordenadas padrão?",
            )
            if not proceed:
                return

        viagem = self.var_viagem.get().strip()
        if viagem:
            self.db.save_daily_viagem(viagem)

        self._set_running_state(True)
        self.stop_event.clear()
        self.var_cte_gerado.set("")

        def _worker() -> None:
            minimized = False
            try:
                # Se Modo Automático está marcado e o Disquete ainda não foi calibrado, captura 1 única vez
                if self.var_auto_save.get() and not self.var_dry_run.get():
                    if self.config.get_disquete_pos() is None:
                        self._set_status(
                            "CALIBRAÇÃO ÚNICA DO DISQUETE: Aponte o mouse no ícone do DISQUETE (Salvar) no Flexx e aperte ESPAÇO",
                            "#b45309",
                        )
                        self._log(
                            "Modo Automático: aponte o mouse no ícone do DISQUETE (Salvar) do Flexx e pressione ESPAÇO (ESC cancela)."
                        )
                        while not self.stop_event.is_set():
                            if keyboard.is_pressed("space"):
                                dx, dy = pyautogui.position()
                                while keyboard.is_pressed("space"):
                                    time.sleep(0.05)
                                self.config.update_disquete_pos(dx, dy)
                                self._log(f"Posição do Disquete calibrada e salva: ({dx}, {dy})")
                                break
                            time.sleep(0.03)
                        else:
                            self._set_status("Calibração do Disquete cancelada.", "#dc2626")
                            return

                if not self.var_dry_run.get():
                    for sec in (2, 1):
                        if self.stop_event.is_set():
                            return
                        self._set_status(
                            f"Iniciando preenchimento em {sec}s... (não mexa no mouse | ESC cancela)",
                            "#1d4ed8",
                        )
                        time.sleep(1.0)
                    self._minimize_panel()
                    minimized = True

                driver = FlexxDriver(self.config, self.vision, self.stop_event, self._log)

                while True:
                    current_ped = self._current_pedido()
                    if not current_ped:
                        self._set_status("Todos os pedidos pendentes foram concluídos!", "#15803d")
                        self._log("Fila de pedidos pendentes finalizada.")
                        break

                    current_viagem = self.var_viagem.get().strip()
                    self._set_status(
                        f"Preenchendo Pedido {current_ped.pedido_frete} ({current_ped.quantidade_notas} NF)...",
                        "#1d4ed8",
                    )
                    result: FillResult = driver.fill_pedido(
                        pedido=current_ped,
                        viagem=current_viagem,
                        auto_create_viagem=self.var_auto_viagem.get(),
                        dry_run=self.var_dry_run.get(),
                        on_viagem_created=self._on_viagem_created,
                    )
                    self._handle_fill_result(current_ped, result)

                    if self.var_dry_run.get() or not result.success:
                        break

                    # Salva automaticamente (se Modo Automático) ou aguarda o clique manual no Disquete
                    try:
                        if self.var_auto_save.get():
                            disquete_pos = self.config.get_disquete_pos()
                            if disquete_pos is None:
                                self._set_status("Posição do Disquete não calibrada.", "#dc2626")
                                break
                            timeout_sec = float(
                                self.config.settings.get("timings", {}).get("auto_save_timeout_seconds", 60.0)
                            )
                            cte_num = driver.click_disquete_and_read_cte(disquete_pos, timeout_seconds=timeout_sec)
                        else:
                            cte_num = driver.wait_for_manual_save_and_read_cte()
                    except RobotAbortedError as exc:
                        self._set_status(str(exc), "#dc2626")
                        self._log(str(exc))
                        break

                    if not cte_num:
                        shot = self.vision.save_diagnostic_screenshot(self.config.get_window_rect(), prefix="save_check")
                        self._log(f"Print de diagnóstico salvo em: {shot}")
                        self._set_status(
                            f"Pedido {current_ped.pedido_frete}: não foi possível confirmar/ler o CT-e após salvar. "
                            "Confira o Flexx (pode haver aviso na tela) e digite/registre manualmente.",
                            "#b45309",
                        )
                        break

                    self.root.after(0, lambda v=cte_num: self.var_cte_gerado.set(v))

                    # Validação de sequência contra o último CT-e da planilha (evita erro de OCR como 5 -> 6)
                    seq_ok, seq_warning = self._validate_cte_sequence(current_ped, cte_num)
                    if not seq_ok:
                        self._log(seq_warning)
                        self._set_status(seq_warning, "#b45309")
                        self.root.after(0, self.root.bell)
                        break

                    paint_rows = bool(self.config.settings.get("rules", {}).get("paint_completed_rows", True))
                    ok, msg = self.excel.write_cte_gerado(
                        current_ped.row_indices,
                        cte_num,
                        paint_rows=paint_rows,
                    )
                    self._log(msg)
                    if not ok:
                        self._set_status(
                            f"CT-e {cte_num} lido, mas falhou ao gravar no Excel: {msg}",
                            "#dc2626",
                        )
                        break

                    min_m3 = float(self.config.settings.get("rules", {}).get("min_m3", 0.001))
                    self.db.record_event(
                        pedido_frete=current_ped.pedido_frete,
                        destinatario=current_ped.destinatario,
                        frieg_total=current_ped.frieg_total,
                        m3_lancado=current_ped.m3_para_lancamento(min_m3),
                        qtd_notas=current_ped.quantidade_notas,
                        status="CONCLUIDO",
                        viagem=self.var_viagem.get().strip(),
                        cte_gerado=cte_num,
                        mensagem=f"Gravado automaticamente nas linhas {current_ped.row_indices}",
                    )

                    # Aperta OK no popup 'Inclusão concluída!'
                    try:
                        driver.confirm_inclusao_concluida()
                    except RobotAbortedError as exc:
                        self._set_status(str(exc), "#dc2626")
                        self._log(str(exc))
                        break

                    # Avança fila e atualiza UI antes de iniciar o próximo CT-e
                    done_ui = threading.Event()

                    def _advance_ui() -> None:
                        try:
                            self._advance_after_register(trigger_auto_fill=False)
                        finally:
                            done_ui.set()

                    self.root.after(0, _advance_ui)
                    done_ui.wait(timeout=2.0)

                    if self._current_pedido() is None:
                        self._set_status("Todos os pedidos pendentes foram concluídos!", "#15803d")
                        self._log("Todos os pedidos pendentes foram concluídos!")
                        break

                    time.sleep(0.45)
            finally:
                if minimized:
                    self._restore_panel()
                self._set_running_state(False)

        self.worker_thread = threading.Thread(target=_worker, daemon=True)
        self.worker_thread.start()

    def _on_viagem_created(self, viagem_num: str) -> None:
        """Persiste imediatamente a viagem criada no 1º lançamento e desmarca a opção de criar nova."""
        clean = viagem_num.strip()
        if not clean:
            return
        self.db.save_daily_viagem(clean)

        def _upd() -> None:
            self.var_viagem.set(clean)
            self.var_auto_viagem.set(False)

        self.root.after(0, _upd)

    def _handle_fill_result(self, ped: PedidoCTe, result: FillResult) -> None:
        min_m3 = float(self.config.settings.get("rules", {}).get("min_m3", 0.001))
        if result.viagem_usada and result.viagem_usada != self.var_viagem.get().strip():
            self._on_viagem_created(result.viagem_usada)

        self.db.record_event(
            pedido_frete=ped.pedido_frete,
            destinatario=ped.destinatario,
            frieg_total=ped.frieg_total,
            m3_lancado=ped.m3_para_lancamento(min_m3),
            qtd_notas=ped.quantidade_notas,
            status="AGUARDANDO_SALVAMENTO" if result.success else "ERRO",
            viagem=result.viagem_usada,
            mensagem=result.message,
        )

        if result.success:
            self._set_status(
                f"AGUARDANDO SALVAMENTO — Pedido {ped.pedido_frete} preenchido! "
                "Confira no Flexx, clique no DISQUETE e depois use 'Ler OCR' + 'Registrar & Avançar'.",
                "#15803d",
            )
            self.root.after(0, self.root.bell)
        else:
            extra = f" (Print: {result.screenshot_path})" if result.screenshot_path else ""
            self._set_status(f"INTERROMPIDO: {result.message}", "#dc2626")
            self._log(f"Falha/Interrupção no pedido {ped.pedido_frete}: {result.message}{extra}")

    def _abort_execution(self) -> None:
        self.stop_event.set()
        self._set_status("Parada solicitada pelo operador.", "#dc2626")
        self._log("Parada manual acionada.")

    def _ocr_cte_now(self) -> None:
        self._set_status("Lendo 'Número da NF' na tela do Flexx via OCR...", "#1d4ed8")

        def _ocr_worker() -> None:
            self._minimize_panel()
            try:
                driver = FlexxDriver(self.config, self.vision, self.stop_event, self._log)
                digits = driver.read_cte_gerado_ocr()
                if digits:
                    self.root.after(0, lambda: self.var_cte_gerado.set(digits))
                    self._log(f"OCR capturou CT-e Gerado: {digits}")
                    self._set_status(f"CT-e lido via OCR: {digits}. Clique OK no Flexx e 'Registrar & Avançar'.", "#15803d")
                else:
                    self._log("OCR não conseguiu ler dígitos no campo 'Número da NF'. Digite manualmente.")
                    self._set_status("Não foi possível ler o CT-e via OCR — digite o número manualmente.", "#b45309")
            finally:
                self._restore_panel()

        threading.Thread(target=_ocr_worker, daemon=True).start()

    def _validate_cte_sequence(self, ped: PedidoCTe, cte_num: str) -> tuple[bool, str]:
        """Valida se o CT-e lido pelo OCR está em sequência plausível com a linha anterior."""
        if not cte_num.isdigit():
            return False, f"ALERTA DE SEQUÊNCIA: CT-e '{cte_num}' não é numérico."
        new_val = int(cte_num)
        max_gap = int(self.config.settings.get("rules", {}).get("max_cte_sequence_gap", 10))
        ref_cte = self.excel.get_last_cte_before_row(min(ped.row_indices))
        if ref_cte is None:
            ref_cte = self.db.get_last_cte_gerado()
        if ref_cte is None:
            return True, ""
        diff = new_val - ref_cte
        if diff <= 0 or diff > max_gap:
            return (
                False,
                f"ALERTA DE SEQUÊNCIA: OCR leu {new_val}, mas o último CT-e foi {ref_cte} "
                f"(diferença {diff:+d}). Confira na tela, corrija o campo 'CT-e Gerado' e clique em 'Registrar & Avançar'.",
            )
        return True, ""

    def _register_cte_and_advance(self) -> None:
        ped = self._current_pedido()
        if not ped:
            return
        cte_num = self.var_cte_gerado.get().strip()
        if not cte_num:
            skip = messagebox.askyesno(
                "CT-e em branco",
                "O campo 'CT-e Gerado' está vazio.\nDeseja apenas avançar para o próximo pedido sem gravar na planilha?",
            )
            if skip:
                self._advance_after_register(trigger_auto_fill=False)
            return

        if not self.var_dry_run.get():
            paint_rows = bool(self.config.settings.get("rules", {}).get("paint_completed_rows", True))
            ok, msg = self.excel.write_cte_gerado(ped.row_indices, cte_num, paint_rows=paint_rows)
            self._log(msg)
            if not ok:
                messagebox.showwarning("Aviso ao gravar Excel", msg)
                return
        else:
            self._log(f"[DRY-RUN] Registraria CT-e {cte_num} nas linhas {ped.row_indices}.")

        min_m3 = float(self.config.settings.get("rules", {}).get("min_m3", 0.001))
        self.db.record_event(
            pedido_frete=ped.pedido_frete,
            destinatario=ped.destinatario,
            frieg_total=ped.frieg_total,
            m3_lancado=ped.m3_para_lancamento(min_m3),
            qtd_notas=ped.quantidade_notas,
            status="CONCLUIDO",
            viagem=self.var_viagem.get().strip(),
            cte_gerado=cte_num,
            mensagem=f"Gravado nas linhas {ped.row_indices}",
        )
        self._set_status(f"CT-e {cte_num} registrado para o Pedido {ped.pedido_frete}!", "#15803d")
        self._advance_after_register(trigger_auto_fill=self.var_auto_next.get())

    def _advance_after_register(self, trigger_auto_fill: bool) -> None:
        if not self.summary:
            return
        # Remove o pedido já concluído da fila ativa
        if 0 <= self.current_index < len(self.summary.pending_pedidos):
            self.summary.pending_pedidos.pop(self.current_index)
            if self.current_index >= len(self.summary.pending_pedidos):
                self.current_index = max(0, len(self.summary.pending_pedidos) - 1)
        self.var_cte_gerado.set("")
        self.lbl_summary.configure(
            text=(
                f"Pendentes: {len(self.summary.pending_pedidos)} pedidos "
                f"({self.summary.pending_rows_count} NFs) | "
                f"Já lançados: {self.summary.already_done_rows} | "
                f"Ignorados: {len(self.summary.issues)}"
            )
        )
        self._render_current_pedido()

        if trigger_auto_fill and self._current_pedido() is not None:
            self.root.after(400, self._start_fill_current)

    def run(self) -> None:
        self.root.mainloop()
