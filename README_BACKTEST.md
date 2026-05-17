## Backtest Metodo Agressao

Arquivos principais:

- `metodo_agressao_backtest.py`: adaptador Python do `Metodo Agressao.mq5`.
- `fluxo_real_backtest.py`: utilitarios reaproveitados para cache MT5, leitura de parquet e metadados.
- `generate_metodo_agressao_dashboard.py`: gera o HTML standalone com o ultimo resultado salvo.
- `run_metodo_agressao_backtest.ps1`: executa o backtest padrao para `WIN$N`.
- `run_generate_metodo_agressao_dashboard.ps1`: atualiza o HTML standalone.

Uso padrao:

```powershell
.\run_metodo_agressao_backtest.ps1
.\run_generate_metodo_agressao_dashboard.ps1
```

O script usa por padrao o cache compartilhado:

```text
..\..\Backtest\mt5_cache
```

Esse cache contem `WIN$N` em parquet diario de 1 segundo. Os resultados novos ficam em `mt5_data/` dentro desta pasta do robo.

Para criar ou atualizar um cache proprio nesta pasta, informe outro `--cache-dir` e use `--refresh-data`:

```powershell
python .\metodo_agressao_backtest.py `
  --symbol 'WIN$N' `
  --start '2026-01-01' `
  --end '2026-05-08' `
  --cache-dir '.\mt5_cache' `
  --refresh-data
```

Observacoes de equivalencia:

- A regra foi traduzida a partir do `.mq5`: janela de agressao por volume liquido, filtros MA/ADX/range, filtro de movimento direcional excessivo pelo fechamento do dia anterior e rompimento contra minima/maxima do candle anterior.
- O cache disponivel esta agregado em 1 segundo. Isso e adequado para simular a janela de agressao, mas nao e identico ao fluxo tick a tick bruto do MetaTrader.
- Os indicadores MA, ADX e range usam candles fechados de `indicator_bar_minutes`. O filtro direcional compara o fechamento do dia anterior com a maxima/minima acumulada do dia atual.
- Para o mini indice, os defaults usam `WIN$N`, `tipo_saldo_agressao=volume`, `tempo_calculo_saldo=9`, `saldo_agressao=72`, `max_movimento_direcional_pct=0.50`, `fixed_spread_points=5` e `point_value_brl=0.20`.
