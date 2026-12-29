# 03 — Arquitetura do Robô RPA (RemoteApp)

Relacionado: [[INDEX]] | [[01-Fluxo-CTe-Avulso]] | [[05-Runbook-Operacional]]

## Visão Geral dos Módulos

```text
Avulso/
├── brain/                     # Cérebro Obsidian do projeto
├── config/
│   ├── calibration.json       # Coordenadas normalizadas e calibração da janela FIRFOREG
│   └── settings.json          # Parâmetros de velocidade, delays e opções padrão
├── src/
│   ├── models.py              # Dataclasses: NotaFiscalItem, PedidoCTe, ExecutionResult
│   ├── config_manager.py      # Carregamento/salvamento de settings e calibração
│   ├── excel_service.py       # Leitura, agrupamento, validação e escrita segura (COM + openpyxl)
│   ├── state_db.py            # SQLite para histórico de execuções, checkpoints e auditoria
│   ├── vision_engine.py       # Captura de tela (mss), detecção de janela, coordenadas relativas, OCR
│   ├── flexx_driver.py        # Ações atômicas no Flexx (digitação segura, TAB, popups, 3 abas)
│   └── ui_panel.py            # Painel flutuante Tkinter (always-on-top) para operação assistida
├── tests/                     # Testes unitários automatizados (Excel, formatação, agrupamento, DB)
├── logs/                      # Logs estruturados e screenshots de diagnóstico
├── backups/                   # Backups automáticos da planilha antes de gravações
└── main.py                    # Ponto de entrada (GUI flutuante, --dry-run, --calibrate)
```

## Estratégia para RemoteApp / RDP

Como o `Flexx Register` roda em RemoteApp (`mstsc.exe` / RAIL), os controles internos não existem na árvore Win32 local. Nossa solução combina 3 camadas:

1. **Âncora da Janela `FIRFOREG`:**
   - As coordenadas de todos os 30+ campos são armazenadas de forma **normalizada (`0.0` a `1.0`)** em relação ao retângulo `(x, y, w, h)` da janela `FIRFOREG 2.0.208 - Livro Serviço (Novo)`.
   - Os valores padrão foram medidos diretamente das capturas reais (`~776x590`) do guia [projCTeAvulso.pdf](file:///c:/Users/Rafael/Downloads/ProjetosScript/Avulso/projCTeAvulso.pdf).
   - O operador pode calibrar em 5 segundos clicando nos 2 cantos da janela `FIRFOREG` (canto superior esquerdo e canto inferior direito), adaptando instantaneamente a qualquer monitor ou escala DPI.
2. **Digitação Segura para RDP:**
   - Caracteres acentuados (ex.: `Nestlé`) e dígitos são enviados respeitando layout ABNT2 e sem abusar do clipboard do RDP.
   - Delays configuráveis (`typing_interval`, `tab_delay`, `popup_delay`) evitam perda de teclas sob latência de rede na sessão RemoteApp.
3. **OCR Leve Nativo Windows (WinRT) + Fallback Tesseract:**
   - Recorta exatamente a região do campo `Número da NF` ou `Viagem` dentro do `FIRFOREG` e extrai os dígitos via API nativa de OCR do Windows (`Windows.Media.Ocr`) via PowerShell, sem exigir instalação manual do Tesseract.
