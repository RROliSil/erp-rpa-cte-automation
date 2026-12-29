# 04 — Decisões de Projeto e Mitigação de Riscos

Relacionado: [[INDEX]] | [[02-Regras-Planilha-Template]]

## Decisões Aprovadas (22/12/2026)

1. **Início do robô:** Manual até a tela `FIRFOREG 2.0.208 - Livro Serviço (Novo)` aberta (sem automatizar login nem menu inicial).
2. **Controle no salvamento:** O robô preenche integralmente as 3 abas e **para aguardando o operador salvar manualmente no Disquete**, eliminando risco de gravação fiscal indevida.
3. **Regra `M3`:** Valores `< 0,001` são lançados como `0,001`.
4. **Regra `Bruto` / `Liq`:** Valores lançados exatamente como constam na planilha (sem conversão).
5. **Linhas irregulares (235–244):** Ignoradas automaticamente pelo validador.

## Riscos Mapeados e Mitigações

| Risco | Impacto | Mitigação Implementada |
|---|---|---|
| Latência no RemoteApp engolir tecla/clique | Campo preenchido fora de ordem | Delays configuráveis, foco explícito por clique ancorado em cada campo e nunca usar `ENTER`. |
| Área de transferência do RDP travar | Congelamento do Flexx | Digitação simulada por padrão; clipboard usado opcionalmente apenas para a chave de 44 dígitos (desativável). |
| Planilha aberta no Excel durante gravação | Erro `PermissionError` ou corrupção de `ArrayFormula` | Gravação via COM (`win32com`) na instância ativa do Excel + backup automático + registro espelhado em SQLite (`state.db`). |
| Escala DPI / posição diferente da janela `FIRFOREG` | Cliques deslocados | Coordenadas normalizadas + calibração rápida de 2 pontos em 5 segundos no painel flutuante. |
| Popup inesperado (ex.: cliente bloqueado/CFOP) | Robô clicar no lugar errado | Detecção de cancelamento instantâneo (`ESC` / PyAutoGUI Failsafe no canto superior esquerdo) + pausa obrigatória antes de salvar. |
