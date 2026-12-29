# 02 — Regras da Planilha `TemplateAvulso.xlsx`

Relacionado: [[INDEX]] | [[01-Fluxo-CTe-Avulso]] | [[04-Decisoes-e-Riscos]]

## Aba Alvo: `Template`

| Coluna | Nome | Uso no Flexx | Regra de Formatação / Validação |
|---|---|---|---|
| A | `Pedido de Frete` | Chave de agrupamento (1 pedido = 1 CT-e) | Deve ser numérico válido (ignora linhas vazias/irregulares). |
| B | `Frieg` | `Vr. Total Serviço` e `Base ICMS` | Somado/obtido da 1ª linha do pedido (`> 0`). Formato BR com 2 decimais (`129,49`). |
| C | `Numero NF` | Referência / conferência | Informativo no painel de acompanhamento. |
| D | `Data NF` | Aba 3 → `Emissão` | Converte `DD.MM.YYYY` (ou `datetime`) para `DDMMYYYY` / `DD/MM/YYYY`. |
| E | `Total NF` | Aba 3 → `Total Produtos` | Formato BR com 2 decimais (`5066,57`). |
| F | `Destinatário` | Aba 1 → `Destinatário/Remetente` | Código inteiro sem formatação (`2623740`). |
| G | `M3` | Aba 2 → `Volume em M3` | **Regra aprovada:** truncar em 3 casas decimais (`ROUND_DOWN`, ex.: `0,00185` → `0,001`, nunca arredondar para cima), com piso mínimo `0,001`. |
| H | `Bruto` | Aba 3 → `Peso Bruto` e `Total em KG` | **Regra aprovada:** exatamente como está na planilha (sem conversão g→kg), vírgula decimal. |
| I | `Liq` | Aba 3 → `Peso Líquido` | **Regra aprovada:** exatamente como está na planilha, vírgula decimal. |
| J | `CHAVE` | Aba 3 → `Chave Acesso` | Obrigatório 44 dígitos numéricos (sanitiza espaços/`\xa0`). |
| K | `Cte Gerado` | Retorno gravado após salvamento | Linhas já preenchidas são automaticamente ignoradas. |

## Regras de Agrupamento e Filtros

1. **Agrupamento:** Linhas pendentes (`Cte Gerado` vazio) são agrupadas pelo `Pedido de Frete` preservando a ordem original da planilha.
2. **Linhas ignoradas:**
   - Linhas onde `Cte Gerado` já está preenchido.
   - Linhas sem `Pedido de Frete` ou sem `CHAVE` válida de 44 dígitos (ex.: linhas auxiliares/rascunhos no rodapé como linhas 235–244).
   - Pedidos cuja soma de `Frieg` seja `<= 0` (sinalizados no log de pré-validação e pulados por segurança).
3. **Preservação de Fórmulas Dinâmicas e Pintura das Linhas:**
   - A aba `Template` possui `ArrayFormula` (`CHOOSECOLS`/`FILTER`) vinculadas à aba `base`.
   - Ao gravar `Cte Gerado`, o serviço tenta gravar diretamente na instância aberta do Excel via **COM (`win32com`)** quando o arquivo estiver aberto (preservando 100% das fórmulas matriciais nativas), ou grava com `openpyxl` após criar backup automático em `backups/` caso o Excel esteja fechado.
   - **Pintura automática (`A:K`):** cada CT-e gravado pinta todas as suas linhas nas colunas `A` até `K` seguindo o ciclo de 3 cores do padrão da planilha (**Verde `#E2EFDA` → Azul `#D9E1F2` → Laranja `#FCE4D6`**), continuando a partir da cor da linha imediatamente acima.
   - **Validação de sequência:** antes de gravar o CT-e lido por OCR, compara com o último CT-e da linha anterior; se houver salto fora do intervalo permitido (`max_cte_sequence_gap`, padrão `10`), o robô pausa sem apertar `OK` e restaura o painel para conferência.
