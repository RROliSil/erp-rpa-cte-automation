# ERP RPA — Automação de Lançamento de CT-e Avulso

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![RPA](https://img.shields.io/badge/RPA-OpenCV%20%2B%20WinRT%20OCR-16A34A)
![Excel](https://img.shields.io/badge/Excel-COM%20%2B%20OpenPyXL-217346?logo=microsoftexcel&logoColor=white)
![CI](https://github.com/RROliSil/erp-rpa-cte-automation/actions/workflows/ci.yml/badge.svg)
![License](https://img.shields.io/badge/License-MIT-blue)

Robô RPA em Python desenvolvido para automatizar o processo fiscal de **Lançamento de CT-e Avulso** em um **ERP legado executado via Windows RemoteApp / RDP**, eliminando digitação manual repetitiva de centenas de notas fiscais por lote e garantindo rastreabilidade ponta a ponta no Excel e em banco SQLite.

---

## O Desafio de Engenharia

Automatizar ERPs desktop rodando via **Windows RemoteApp / RDP** apresenta obstáculos que quebram ferramentas tradicionais de RPA:

- **Sem árvore de controles Win32 / UI Automation:** o PC local recebe apenas o bitmap renderizado da sessão remota.
- **Restrições do ERP legado:** pressionar `ENTER` quebra a navegação dos campos, `Ctrl+C / Ctrl+V` congela a área de transferência do RDP e popups modais bloqueiam o fluxo.
- **Planilhas corporativas com fórmulas dinâmicas (`CHOOSECOLS`/`FILTER`):** sobrescrever o `.xlsx` de forma ingênua destrói fórmulas matriciais ou falha quando o arquivo está aberto no Excel.
- **Segurança fiscal:** erros de OCR (ex.: confundir `5` com `6`) ou movimentação acidental do operador não podem resultar em gravações incorretas.

---

## Arquitetura da Solução

```mermaid
flowchart LR
    A["Excel (aba Template)<br/>Fórmulas Dinâmicas"] -->|Leitura segura + agrupamento| B["ExcelService<br/>(COM + OpenPyXL)"]
    B -->|1 Pedido = 1 CT-e (1..N NFs)| C["Painel Flutuante<br/>Tkinter (Assistido / Autônomo)"]
    C --> D["FlexxDriver<br/>Coordenadas Normalizadas + Mouse Guard"]
    D -->|Teclado/Mouse seguro RDP| E["ERP Legado<br/>(RemoteApp / RDP)"]
    E -->|Captura mss + Detecção de Mudança| F["VisionEngine<br/>OpenCV + WinRT OCR Nativo"]
    F -->|Validação de Sequência| B
    F -->|Auditoria + Viagem do Dia| G[("SQLite<br/>state.db")]
```

---

## Principais Funcionalidades

- **Agrupamento Inteligente Multi-NF:** lê a aba `Template`, pula linhas já emitidas e linhas irregulares, agrupa automaticamente múltiplas NFs sob o mesmo `Pedido de Frete`, trunca `Volume em M3` em 3 casas decimais (`Decimal` `ROUND_DOWN`, piso `0,001`) e preserva pesos exatos.
- **Calibração Rápida por Coordenadas Normalizadas:** calibração de 2 pontos da janela do formulário (`FIRFOREG`), adaptando todos os 30+ campos automaticamente a qualquer posição, resolução ou escala DPI.
- **OCR Nativo Windows (WinRT) sem Dependências Externas:** usa `Windows.Media.Ocr` com pré-processamento `4x + binarização Otsu` e `CREATE_NO_WINDOW` (100% silencioso, sem instalar Tesseract e sem piscar janelas CMD).
- **Modo Assistido e Modo Autônomo:**
  - *Assistido:* preenche integralmente as 3 abas (nota única ou múltiplas notas) e aguarda a conferência e o clique manual no Disquete.
  - *Autônomo:* clica automaticamente no Disquete (com duplo clique e reforço inteligente), lê o nº do CT-e via OCR, confirma `OK` e parte para o próximo pedido.
- **Validação de Sequência Anti-Erro de OCR:** compara o CT-e lido com o último CT-e da planilha/SQLite; qualquer salto suspeito interrompe imediatamente antes de gravar ou fechar o popup.
- **Escrita Segura no Excel Aberto (COM) + Pintura Visual Automática:** grava `Cte Gerado` direto na instância ativa do Excel preservando 100% das fórmulas matriciais e pinta automaticamente as linhas `A:K` em ciclo de 3 cores (**Verde → Azul → Laranja**) por CT-e.
- **Criação e Reuso Automático de Viagem:** cria a viagem do dia na 1ª execução, captura o número via OCR, persiste no SQLite e reutiliza automaticamente em todos os CT-es seguintes.
- **Múltiplas Camadas de Segurança:** guarda de movimento manual do mouse (qualquer movimento `> 10 px` durante o preenchimento aborta imediatamente), tecla global `ESC`, failsafe nativo e prints automáticos de diagnóstico em `logs/screenshots/`.
- **Empacotamento Standalone (`.exe`):** build automatizado via PyInstaller (`build_exe.bat`) com ícone personalizado.

---

## Estrutura do Projeto

```text
erp-rpa-cte-automation/
├── .github/workflows/ci.yml   # Pipeline de testes automatizados (GitHub Actions)
├── assets/cte_avulso.ico      # Ícone multi-resolução do executável
├── brain/                     # Documentação viva estilo Obsidian (fluxo, arquitetura, runbook)
├── config/
│   ├── calibration.json       # Coordenadas normalizadas dos campos e caixas de OCR
│   └── settings.json          # Regras de negócio, valores fixos e tempos de espera
├── src/
│   ├── models.py              # Dataclasses, formatação BR e regra de truncamento M3
│   ├── config_manager.py      # Carregamento/persistência (compatível com PyInstaller)
│   ├── excel_service.py       # Leitura, agrupamento, COM/OpenPyXL e pintura em 3 cores
│   ├── state_db.py            # Histórico, checkpoints e viagem diária em SQLite
│   ├── vision_engine.py       # Captura mss, detecção de mudança por baseline e WinRT OCR
│   ├── flexx_driver.py        # Orquestração RPA nas 3 abas, popups e guarda de mouse
│   └── ui_panel.py            # Painel flutuante Tkinter (always-on-top) com auto-minimize
├── tests/test_core.py         # Suíte de testes unitários
├── build_exe.bat              # Script 1-clique para gerar o executável standalone
├── iniciar_robo.bat           # Atalho rápido via Python
├── main.py                    # Ponto de entrada (GUI e --dry-run CLI)
└── requirements.txt
```

---

## Como Executar

### 1. Instalar dependências

```powershell
pip install -r requirements.txt
```

### 2. Validar uma planilha em modo simulação (CLI)

```powershell
python main.py --dry-run --excel caminho\para\planilha.xlsx
```

### 3. Abrir o Painel Flutuante

```powershell
python main.py
```

### 4. Gerar o Executável Standalone (`.exe`)

```powershell
.\build_exe.bat
```

### 5. Rodar os Testes Automatizados

```powershell
python -m unittest discover -s tests -v
```

---

## Documentação Técnica (Obsidian Brain)

Todo o conhecimento de processo, decisões arquiteturais e runbook operacional está organizado em `brain/` com links no estilo Obsidian (`[[wikilinks]]`), começando por [brain/INDEX.md](brain/INDEX.md).

---

## Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais detalhes.
