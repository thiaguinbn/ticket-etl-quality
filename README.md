# Ticket ETL Quality

**EU FAÇO ACONTECER. Começando pelos dados que entram.**

ETL local em Python e SQLite: recebe um CSV de tickets, valida um contrato, normaliza horários para UTC, separa registros inválidos e calcula indicadores por canal. O mesmo arquivo pode ser reprocessado sem duplicar tickets. Projeto de estudo em engenharia de dados, complementar ao Support Eval API.

Todos os tickets, datas e tempos deste repositório são **fictícios**, criados para demonstração. Não há conversas de clientes ou dados internos de empresas. Desenvolvimento com assistência de IA.

## Por que este projeto existe

Uma exportação de atendimento pode conter canais desconhecidos, horários sem fuso, duplicatas e o mesmo ID com valores diferentes. Somar tudo diretamente produz indicadores difíceis de confiar. Aqui, cada registro é aceito, reconhecido como repetição ou rejeitado com o motivo disponível no relatório.

O foco é a engenharia da carga e sua qualidade. Não há chamadas a modelos, serviços pagos ou dependências externas.

## Executar

Requer **Python 3.12+ com o módulo sqlite3**. Não precisa executar `pip install`.

```bash
git clone https://github.com/thiaguinbn/ticket-etl-quality.git
cd ticket-etl-quality
python -m unittest -v
python demo.py
python pipeline.py sample_tickets.csv
```

`demo.py` usa um banco temporário limpo, faz duas cargas, verifica os resultados esperados e imprime o relatório completo. `demo-results.json` é a saída efetivamente gerada nessa demonstração.

O comando `pipeline.py` grava `output/tickets.sqlite3` e `output/report.json`. Execute novamente para verificar a deduplicação. Caminhos personalizados:

```bash
python pipeline.py sample_tickets.csv --database output/meus-tickets.sqlite3 --report output/minha-carga.json
```

No Windows, use `py` no lugar de `python` se necessário. Saída padrão da CLI resume a carga; o relatório JSON inclui também a quarentena completa. Rejeições individuais não tornam o comando uma falha: devem ser verificadas pelo campo `rejected`. Erros de formato global ou banco encerram com código diferente de zero.

## Contrato da entrada

CSV UTF-8, opcionalmente com BOM, separado por vírgulas e com este cabeçalho na ordem exata:

```csv
ticket_id,opened_at,channel,status,resolution_minutes
T001,2026-12-01T09:00:00-03:00,whatsapp,closed,30
T002,2026-12-01T09:10:00-03:00,chat,open,
```

| Campo | Regra |
| --- | --- |
| `ticket_id` | Identificador não vazio, até 80 caracteres |
| `opened_at` | Data/hora aceita por `datetime.fromisoformat`, obrigatoriamente com fuso; convertida para UTC |
| `channel` | `email`, `chat` ou `whatsapp`; normalizado para minúsculas |
| `status` | `open` ou `closed`; normalizado para minúsculas |
| `resolution_minutes` | Vazio para aberto; inteiro ASCII não negativo de até 9 dígitos para fechado |

Espaços nas bordas dos campos são removidos. Campos faltantes/excedentes em uma linha são rejeitados. Cabeçalhos errados, duplicados ou fora da ordem interrompem antes de abrir o banco. Erros sintáticos do CSV interrompem e revertem as inserções da carga.

## Arquitetura e decisões

| Etapa | Implementação |
| --- | --- |
| Extração | Leitura única dos bytes do arquivo; SHA-256 para identificar a origem exata |
| Transformação | `validation.py` aplica o contrato e normaliza valores |
| Carga | `pipeline.py` usa consultas parametrizadas e uma transação SQLite |
| Deduplicação | Chave primária `ticket_id`; conteúdo normalizado idêntico é ignorado |
| Conflito | Mesmo ID com conteúdo diferente vai à quarentena; o primeiro registro válido permanece |
| Agregação | SQL agrupa todo o banco por canal; média considera apenas tickets fechados |
| Auditoria da execução | JSON com contagens, hash da fonte, indicadores e motivos das rejeições |

Trata-se de uma política **first valid record wins**, não de atualização incremental de estado. Por exemplo, reenviar um ticket aberto como fechado gera conflito: não atualiza automaticamente o banco. Isso evita escolher silenciosamente um valor sem regra de versão ou data de atualização.

A idempotência se refere ao conteúdo da tabela: uma repetição não cria tickets adicionais. As contagens do relatório mudam, porque registros inseridos na primeira carga passam a ser duplicatas idênticas na segunda.

## Resultado reproduzido

| Indicador | Primeira carga | Reprocessamento |
| --- | --- | --- |
| Linhas de entrada | 10 | 10 |
| Tickets novos | 5 | 0 |
| Duplicatas idênticas ignoradas | 1 | 6 |
| Linhas rejeitadas | 4 | 4 |
| Tickets armazenados | 5 | 5 |

As quatro rejeições demonstram canal desconhecido, tempo negativo, data sem fuso e conflito de ID. O relatório preserva a linha de origem e o motivo. `source_line_end` indica a linha física final do registro CSV, inclusive quando houver campos multilinha.

| Canal | Tickets | Fechados | Média de resolução dos fechados |
| --- | --- | --- | --- |
| chat | 1 | 0 | `null` |
| email | 2 | 1 | 120 minutos |
| whatsapp | 2 | 2 | 15 minutos |

Um ticket fechado em zero minutos é uma observação válida, não um dado ausente. Os indicadores representam todos os tickets acumulados no banco, não somente o arquivo desta execução. Não representam estatísticas de atendimento de uma empresa real.

## Validação executada

**21 testes passaram em Python 3.12.16**, usando `unittest`. Incluem normalização, contrato, campos inválidos, duplicatas e conflitos, horários equivalentes, hash, CSV com BOM, médias com valores ausentes, SQL parametrizado, rollback por erro de banco/CSV e comandos reais da CLI.

```bash
python -m unittest -v
python demo.py > resultado-local.json
```

O segundo comando gera novamente a demonstração. O resultado é determinístico para a amostra fornecida. `requirements.txt` documenta a ausência de pacotes externos.

## Limites e próximas etapas

- Carga local de pequeno volume, com arquivo e quarentena mantidos em memória; sem processamento distribuído, orquestrador ou testes de concorrência.
- Modelo imutável por ID; alterações legítimas exigiriam versionamento ou outra política de atualização.
- O relatório é gravado depois do commit do banco. Uma falha na escrita do relatório não desfaz a carga; reprocessar preserva os tickets existentes.
- Uma falha de carga reverte as inserções, mas um banco novo e sua tabela vazia podem permanecer.
- A quarentena contém os valores recebidos. Use somente dados fictícios nesta demonstração e não publique arquivos reais de atendimento.
- Sem API, integração com n8n/Langfuse ou avaliação semântica. Essas integrações não são necessárias para demonstrar o ETL.

Próximas evoluções possíveis: contratos configuráveis, tabelas de histórico de cargas, ingestão paginada de uma API e estratégia explícita de atualização de snapshots. Esses itens ainda não estão implementados.

Referências consultadas: [CSV na biblioteca padrão](https://docs.python.org/3/library/csv.html) e [transações e consultas SQLite em Python](https://docs.python.org/3/library/sqlite3.html).
