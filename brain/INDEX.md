# Cérebro do Projeto — Robô CT-e Avulso (Flexx)

> Base de conhecimento viva no estilo Obsidian para o projeto de automação assistida de **Lançamento de CT-e Avulso** no sistema **Flexx Register** (`FIRFOREG 2.0.208`).

## Mapa de Notas

- [[01-Fluxo-CTe-Avulso]] — Passo a passo completo das 3 abas do `FIRFOREG` e regras operacionais do guia PDF.
- [[02-Regras-Planilha-Template]] — Estrutura da aba `Template`, agrupamento por `Pedido de Frete`, arredondamento `M3` e gravação segura.
- [[03-Arquitetura-RPA]] — Arquitetura técnica para RemoteApp/RDP (coordenadas normalizadas, OpenCV, OCR nativo Windows, painel flutuante).
- [[04-Decisoes-e-Riscos]] — Decisões de design aprovadas, restrições do Flexx e estratégias de mitigação.
- [[05-Runbook-Operacional]] — Como calibrar, executar, pausar/retomar e diagnosticar erros em produção.

## Status Atual

- **Escopo aprovado:** Robô assistido que assume o Flexx já logado na tela `FIRFOREG 2.0.208 - Livro Serviço (Novo)`, preenche integralmente as 3 abas (nota única ou múltiplas notas) e **aguarda o operador na hora de salvar (disquete)**.
- **Arquivos de referência:** `projCTeAvulso.pdf` e `TemplateAvulso.xlsx`.
