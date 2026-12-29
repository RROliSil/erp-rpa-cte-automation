# 01 — Fluxo de Lançamento de CT-e Avulso (Flexx)

Relacionado: [[INDEX]] | [[02-Regras-Planilha-Template]] | [[03-Arquitetura-RPA]]

## Pré-condição (Manual pelo Operador)

1. Conectar no **ERP Flexx (Work Resources / RemoteApp)** no servidor corporativo.
2. Fazer login com credenciais de Distribuidor/Empresa e confirmar os avisos iniciais.
3. Abrir `FlexxRegister` → `Cadastros > (06) Livros fiscais > (02) Livro de Serviço`.
4. Manter a janela `FIRFOREG - Livro Serviço (Novo)` visível na tela.

## Regras de Ouro do Sistema Flexx

- **NUNCA usar `ENTER`** para trocar de campo — sempre clique ancorado ou `TAB`.
- **NUNCA usar `Ctrl+C / Ctrl+V`** nas abas 1 e 2 (pode travar a área de transferência do RemoteApp).
- Na aba 3 (`Chave Acesso`), o guia permite colar ou digitar; o robô suporta digitação segura configurável (padrão) ou paste dedicado apenas para a chave de 44 dígitos.
- **NUNCA clicar na lâmpada da `Viagem`** após criada — digitar o número diretamente para evitar travamento.

## Etapa 1 — Cabeçalho e Aba `Dados da Nota Fiscal`

1. `Tipo de NF`: selecionar `S - Saída`.
2. `Emissão` e `Saída`: data atual (`DD/MM/YYYY`).
3. `Número da NF`: `1` | `Série FlexX`: `1` → `TAB`.
   - Popup 1 (`Este lançamento é um CTE Avulso?`) → confirmar `Yes`.
   - Popup 2 (`No Lançamento de CTe Avulso, o Numero da NF será inserida Automaticamente.`) → confirmar `OK`.
4. `Destinatário/Remetente`: valor da coluna `Destinatário` → `TAB`.
5. `CFOP/Seq`: valor fixo `5353` → `TAB`.
6. `Vr. Total Serviço`: valor da coluna `Frieg` (vírgula decimal) → `TAB`.
   - Popup (`Deseja lançar este Valor como o Contabil?`) → confirmar `Yes`.
7. `Coluna do Livro`: selecionar `ICMS`.
8. `Base ICMS`: mesmo valor de `Frieg` → `TAB`.
9. `Aliquota ICMS`: valor fixo `12` → `TAB`.
10. Conferir `Valor ICMS` (esperado: `round(Frieg * 0.12, 2)`).
11. Clicar no botão `Adicionar Valores Livro`.

## Etapa 2 — Aba `Dados CTRC/CT-e`

1. Clicar na aba `Dados CTRC/CT-e`.
2. `Transportadora`: fixo `1` → `TAB`.
3. `Carro`: fixo `999` → `TAB`.
4. `Viagem`:
   - Se já houver viagem informada para o dia: clicar em `Viagem`, digitar o número e `TAB`.
   - Se for o 1º lançamento do dia sem viagem: clicar no ícone do caminhão → na janela `FIBEOREQ` clicar na setinha azul → confirmar `Yes` → capturar o nº da `Viagem` exibido para reutilizar nos demais CT-es.
5. `Remetente`: fixo `1` → `TAB` (preenche `1 - Nestlé`).
6. `Volume em M3`: coluna `M3` aplicando mínimo `0,001` (3 casas decimais).
7. `Produto Predominante`: texto fixo `Nestle` (sem acento para 100% compatibilidade no RemoteApp).

## Etapa 3 — Aba `Notas Fiscais para CT-e (Avulso)`

Para **cada NF** pertencente ao mesmo `Pedido de Frete`:

1. `Chave Acesso`: coluna `CHAVE` (44 dígitos) → `TAB` (preenche `Nota Fiscal`, `Série` e `Modelo`).
2. `Emissão`: coluna `Data NF` convertida de `DD.MM.YYYY` para `DD/MM/YYYY`.
3. `Volume`: fixo `1`.
4. `Peso Bruto`: coluna `Bruto` (exatamente como está na planilha, usando vírgula decimal).
5. `Peso Líquido`: coluna `Liq` (exatamente como está na planilha, usando vírgula decimal) → `TAB`.
6. `Total Produtos`: coluna `Total NF` (vírgula decimal) → `TAB` (preenche `Total NF`).
7. `Total em KG`: mesmo valor de `Peso Bruto`.
8. Clicar na **setinha azul para baixo** (canto direito) para incluir a NF na grade.

## Etapa 4 — Pausa Assistida (Salvamento pelo Operador)

1. Após incluir todas as NFs do pedido na grade, o robô **PARA e notifica o operador**.
2. O operador confere a tela e clica no **Disquete (Salvar)** no Flexx.
3. Ao aparecer `Inclusão concluída!`, o operador pode clicar em **Ler CT-e (OCR)** no painel (ou digitar o número) para gravar o `Cte Gerado` na planilha `Template` e no banco SQLite, depois clicar em `OK` no Flexx e disparar o próximo pedido.
