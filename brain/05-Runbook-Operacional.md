# 05 — Runbook Operacional

Relacionado: [[INDEX]] | [[03-Arquitetura-RPA]]

## 1. Preparação

1. Abra o **Flexx (Work Resources)**, faça login e abra:
   `FlexxRegister` → `Cadastros > (06) Livros fiscais > (02) Livro de Serviço`.
2. Deixe a janela `FIRFOREG 2.0.208 - Livro Serviço (Novo)` visível na tela (sem sobreposição).
3. Execute o painel do robô pelo atalho **CTe Avulso** na Área de Trabalho (que abre o executável `CTeAvulso.exe`), ou via terminal:
   ```powershell
   python main.py
   ```
   *(Para regerar o executável após futuras alterações no código, basta rodar `build_exe.bat`.)*

## 2. Calibração (Apenas 1ª vez ou se mover a janela `FIRFOREG`)

1. No painel flutuante, clique em **Calibrar Janela**.
2. Posicione o mouse no **canto superior esquerdo** da barra de título da janela `FIRFOREG` e pressione **ESPAÇO**.
3. Posicione o mouse no **canto inferior direito** da janela `FIRFOREG` e pressione **ESPAÇO**.
4. Opcionalmente clique em **Testar Pontos** (modo visual que apenas move o mouse sobre os principais campos sem clicar) para validar o alinhamento.

## 3. Operação Assistida (Lote Diário)

1. Informe o número da **Viagem** do dia no painel (ou marque **Criar Viagem no 1º lançamento** para clicar no caminhão automaticamente).
2. Clique em **Preencher Pedido Atual**. A janela do robô será minimizada automaticamente para deixar o `FIRFOREG` 100% visível durante o preenchimento.
3. Aguarde o robô preencher Aba 1 → Aba 2 → todas as NFs da Aba 3. Ao concluir, ele emite um aviso sonoro e fica aguardando você salvar.
4. Confira os dados no Flexx e clique no **Disquete (Salvar)**.
5. Assim que o Flexx exibir `Inclusão concluída!` com o `Número da NF`, o robô automaticamente:
   - Lê o número do CT-e via OCR e valida a sequência contra o último CT-e;
   - Grava o `Cte Gerado` e pinta as linhas `A:K` no ciclo de 3 cores na planilha `Template` e no `state.db`;
   - Aperta **OK** em `Inclusão concluída!`;
   - Começa imediatamente a preencher o próximo pedido pendente (pressione **ESC** ou mexa o mouse a qualquer momento para pausar e restaurar o painel).
6. **Modo Automático (Autônomo):** marque a checkbox **Modo Automático (Salvar no Disquete e continuar sozinho)**. Na primeira utilização, o robô pede para você apontar o mouse no ícone do Disquete do Flexx e apertar **ESPAÇO** (calibração única). A partir daí, ele também clica no Disquete sozinho e processa toda a fila de forma autônoma (com timeout de 15s e trava de sequência para pausar em caso de qualquer aviso inesperado).

## 4. Parada de Emergência

- **Mexa o mouse** durante o preenchimento (movimento > 10 px interrompe imediatamente e restaura o painel); ou
- Pressione **ESC** a qualquer momento (inclusive enquanto aguarda o Disquete).
