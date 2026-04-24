# Status Timeline Reconstructor

Utilitário para reconstruir linhas do tempo longitudinais de **status de saúde** a partir de eventos esparsos de mudança de estado.

Ele foi desenhado para o fluxo em que existe uma planilha de saúde com registros do tipo:

```text
brinco | data_mudanca_status | status_saude | status_saude_anterior | prox_status_saude
```

A ferramenta transforma esses eventos em uma timeline regular, por exemplo, hora a hora:

```text
brinco | data_hora           | status_vigente
4604   | 2025-01-01 00:00:00 | Normal
4604   | 2025-01-01 01:00:00 | Normal
4604   | 2025-01-01 02:00:00 | Normal
...
```

## Regra metodológica central

A ferramenta aplica uma regra determinística de vigência:

> O status registrado em um evento passa a valer no timestamp desse evento e permanece vigente até imediatamente antes da próxima mudança registrada para o mesmo indivíduo.

Se não houver evento posterior, o último status pode ser inferido até o final da janela de análise, desde que a opção correspondente esteja ativa.

Importante: a timeline final **não representa observações independentes feitas em todos os horários**. Ela representa uma inferência de vigência baseada no último evento conhecido.

## Estrutura do pacote

```text
status_timeline_reconstructor/
├── status_timeline_reconstructor/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py
│   ├── config.py
│   ├── io_utils.py
│   ├── logging_utils.py
│   ├── pipeline.py
│   ├── reconstruction.py
│   └── text_utils.py
├── corrigir_status_saude.py
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Instalação

Dentro da pasta do pacote:

```bash
pip install -r requirements.txt
```

Ou em modo editável:

```bash
pip install -e .
```

## Execução recomendada para o caso da fazenda 1293

```bash
python -m status_timeline_reconstructor \
  --input dataset/raw/saude_1293.xlsx \
  --output-dir dataset/processado/status_saude \
  --id-col brinco \
  --datetime-col data_mudanca_status \
  --status-col status_saude \
  --previous-status-col status_saude_anterior \
  --next-status-col prox_status_saude \
  --output-datetime-col data_hora \
  --analysis-start "2025-01-01 00:00:00" \
  --analysis-end "2025-12-31 23:00:00" \
  --freq h \
  --valid-status Desafio \
  --valid-status Observacao \
  --valid-status Grave \
  --valid-status Normal \
  --status-alias "observação=Observacao" \
  --status-alias "observacao=Observacao" \
  --status-alias "obs=Observacao" \
  --conflict-policy flag \
  --normalize-columns \
  --prefix saude_1293 \
  --log-level INFO
```

## Execução usando o wrapper

```bash
python corrigir_status_saude.py \
  --input dataset/raw/saude_1293.xlsx \
  --output-dir dataset/processado/status_saude \
  --output-datetime-col data_hora \
  --analysis-start "2025-01-01 00:00:00" \
  --analysis-end "2025-12-31 23:00:00" \
  --freq h \
  --normalize-columns
```

## Saídas geradas

A ferramenta separa o dataset final dos arquivos de auditoria.

```text
dataset/processado/status_saude/
├── timeline_final.parquet
├── reconstruction/
│   ├── timeline_final.csv
│   ├── validated_events.csv
│   ├── episodes.csv
│   ├── timeline.csv
│   ├── issues.csv
│   ├── transition_summary.csv
│   ├── status_duration_summary.csv
│   └── individual_summary.csv
└── reports/
    ├── reconstruction_summary.json
    └── reconstruction_summary.md
```

### `timeline_final.parquet`

Arquivo final oficial da timeline reconstruída. É o arquivo recomendado para integrar ao pipeline final.

Colunas principais:

```text
brinco
data_hora
status_vigente
status_inicio_vigencia
status_fim_vigencia_inferido
proxima_mudanca
episode_number
event_row_id_origem
original_row_number_origem
step_number_in_episode
```

### `validated_events.csv`

Eventos originais preparados e enriquecidos. Inclui:

```text
original_row_number
original_input_order
event_row_id
observed_previous_status
observed_next_status
next_event_datetime
```

Esse arquivo serve para auditoria e rastreamento dos registros originais.

### `episodes.csv`

Tabela de intervalos de vigência de status. Cada linha representa um episódio contínuo de um status para um indivíduo.

Inclui duração em:

```text
duration_timedelta
duration_seconds
duration_hours
duration_days
```

### `timeline.csv`

Timeline expandida completa, na frequência definida por `--freq`.

### `issues.csv`

Relatório de problemas detectados. Inclui linha original da planilha, status bruto, status normalizado, severidade e ação tomada.

Tipos de issue detectados:

```text
invalid_datetime
missing_individual_id
missing_status
invalid_status
exact_duplicate
input_not_chronologically_sorted
same_timestamp_duplicate_status
same_timestamp_conflicting_status
previous_status_mismatch
next_status_mismatch
repeated_status_without_change
```

### `transition_summary.csv`

Resumo das transições entre status, por exemplo:

```text
Normal -> Desafio
Desafio -> Grave
Grave -> Observacao
Observacao -> Normal
```

### `status_duration_summary.csv`

Resumo da duração dos episódios por status, incluindo média, mediana, mínimo e máximo em segundos, horas e dias.

### `individual_summary.csv`

Resumo por indivíduo, incluindo:

```text
n_eventos
n_episodios
n_transicoes
primeiro_evento
ultimo_evento
status_mais_frequente
maior_periodo_sem_mudanca_segundos
maior_periodo_sem_mudanca_horas
instabilidade_eventos_por_dia_observado
```

### `reconstruction_summary.json` e `reconstruction_summary.md`

Relatórios gerais da execução, com configuração, arquivos gerados, contagens de linhas e resumo de issues.

## Políticas de conflito

Quando existem múltiplos eventos para o mesmo indivíduo no mesmo timestamp com status diferentes, a opção `--conflict-policy` controla a ação.

### `flag`

Marca o conflito no `issues.csv`, mas mantém os eventos.

Uso recomendado para auditoria inicial.

### `keep_first`

Mantém o primeiro evento do grupo conflitante.

### `keep_last`

Mantém o último evento do grupo conflitante.

Uso comum quando o arquivo representa atualizações sucessivas e a última linha é considerada a mais confiável.

### `drop_all_conflicts`

Remove todos os eventos conflitantes daquele indivíduo naquele timestamp.

## Opções de segurança

### Falhar em conflitos

```bash
--fail-on-conflicts
```

Interrompe o pipeline se houver conflitos de status no mesmo timestamp.

### Falhar em qualquer erro

```bash
--fail-on-errors
```

Interrompe o pipeline se houver qualquer issue com severidade `error`, como data inválida, status inválido ou identificador ausente.

## Normalização de status

Por padrão, a ferramenta normaliza valores de status usando diferença de acento, caixa e espaços.

Exemplos aceitos:

```text
Observação -> Observacao
observacao -> Observacao
OBSERVACAO -> Observacao
Normal     -> Normal
grave      -> Grave
```

Aliases adicionais podem ser passados por CLI:

```bash
--status-alias "obs=Observacao" \
--status-alias "observação=Observacao"
```

Para desativar a normalização:

```bash
--no-normalize-status-values
```

## Janela temporal

A janela de reconstrução é definida por:

```bash
--analysis-start "2025-01-01 00:00:00"
--analysis-end "2025-12-31 23:00:00"
```

Com frequência horária:

```bash
--freq h
```

O `analysis_end` é tratado como o último timestamp desejado quando o último episódio é fechado à direita.

## Antes do primeiro evento

Por padrão, a ferramenta não inventa status antes do primeiro evento de cada indivíduo.

Para preencher esse período com `Desconhecido`:

```bash
--fill-before-first-event
```

Para mudar o rótulo:

```bash
--unknown-status-label SemRegistro
```

## Último status até o fim da análise

Por padrão, o último status conhecido é propagado até o fim da janela de análise.

Para impedir isso:

```bash
--no-infer-until-analysis-end
```

## Integração com o monitoramento

Para integrar com o dataset de monitoramento, use:

```text
monitoramento_corrigido.csv
        +
timeline_final.parquet
        ↓
dataset_final_1293.parquet
```

A chave típica é:

```text
brinco + data_hora
```

Por isso, para o teu fluxo, recomenda-se gerar a timeline já com `data_hora`:

```bash
--output-datetime-col data_hora
```

## Recomendação operacional

Primeira execução, para auditoria:

```bash
--conflict-policy flag
```

Depois de revisar `issues.csv`, execução de produção:

```bash
--conflict-policy keep_last
```

ou:

```bash
--fail-on-errors --fail-on-conflicts
```

quando o objetivo for bloquear automaticamente datasets problemáticos.
