# Backtest Bot Futuros SLV (Long 4x, DCA-martingala)

Motor de backtest en Python puro (pandas/numpy) para el bot descrito en la
tarea: SLV Futuros Long 4x con 3 niveles de DCA (base + DCA1 + DCA2 + DCA3),
pesos martingala 1x/2x/4x/8x, margen base 1.5% del capital y TP/DCA/SL
parametrizables.

Ver las reglas completas y los supuestos de ejecucion intradia en el
docstring de `bot_futuros_slv.py`.

## Instalar

```bash
pip install -r requirements.txt
```

## Uso: una sola simulacion

```bash
python3 bot_futuros_slv.py SLV_1d_full.csv --tp 4 --dca 4 --sl 80
```

Parametros (todos opcionales salvo la ruta al CSV):

| Flag | Default | Significado |
|---|---|---|
| `--tp` | 1.0 | Take profit, % de subida desde el precio promedio |
| `--dca` | 1.0 | Paso DCA, % de caida desde la ultima entrada |
| `--sl` | 95.0 | Stop loss, % de PERDIDA DE MARGEN del round |
| `--leverage` | 4.0 | Apalancamiento |
| `--base-margin-pct` | 1.5 | Margen base, % del capital inicial |
| `--capital` | 1000.0 | Capital inicial |

El CSV debe tener columnas `Date,Open,High,Low,Close,Volume` (formato
Yahoo Finance / OHLC diario estandar).

## Uso: grilla de optimizacion

```bash
python3 bot_futuros_slv.py SLV_1d_full.csv --grid \
  --tp-grid 0.5,0.75,1,1.25,1.5,2,2.5 \
  --dca-grid 0.5,0.75,1,1.25,1.5,2 \
  --sl-grid 70,80,85,90,95,99 \
  --out grid_results.csv
```

Imprime el top 20 por capital final y opcionalmente guarda la grilla
completa en un CSV.

## Uso como libreria

```python
from bot_futuros_slv import load_data, simulate, metrics_from_result

df = load_data("SLV_1d_full.csv")
res = simulate(df, tp_pct=0.0075, dca_step_pct=0.005, sl_pct=0.95)
metrics = metrics_from_result(res)

res["trades"]         # DataFrame con cada round cerrado (TP/SL)
res["equity_curve"]    # DataFrame con equity diario (incluye PnL flotante)
```
