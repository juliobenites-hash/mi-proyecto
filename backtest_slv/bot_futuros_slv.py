"""
Motor de backtest: Bot Futuros SLV, Long 4x, DCA-Martingala
=============================================================
Reglas del bot:
  - Apalancamiento: 4x (fijo)
  - Niveles: base + DCA1 + DCA2 + DCA3 (3 niveles de DCA, 4 entradas totales)
  - Pesos martingala: 1x / 2x / 4x / 8x  (suma = 15x, fijo, no se optimiza)
  - Margen base = 1.5% del capital TOTAL de la cuenta (fijo)
  - TP: % de subida desde el precio promedio ponderado -> cierra TODO el round
  - Paso DCA: % de caida desde la ULTIMA entrada -> abre siguiente nivel
  - SL: % de PERDIDA DE MARGEN del round -> cierra TODO en perdida
        (con apalancamiento L, perdida_margen = L*(1 - P/AvgP)
         => precio de SL = AvgP * (1 - SL_pct/L) )
  - Reinicio: al cerrar un round (TP o SL) se reabre un nuevo round base
    en el open del siguiente dia habil disponible.

Supuestos de ejecucion intradia (con datos OHLC diarios, sin datos tick):
  1. Si esta plano al iniciar el dia, se abre la entrada BASE al precio Open del dia.
  2. Dentro del mismo dia se procesan primero los eventos de baja (DCA, luego SL)
     usando el LOW del dia, en orden de precio (mas alto primero = DCA vienen antes
     que SL porque estan mas cerca del precio de entrada). Esto asume que las ordenes
     limit de DCA y el stop se llenan correctamente segun el recorrido de precio.
  3. Si el round sigue abierto tras procesar el lado bajista, se revisa el TP con el
     HIGH del dia.
  4. No se reabren nuevas rounds el mismo dia en que se cerro un round (evita loops
     infinitos con datos OHLC); el nuevo round base abre al Open del dia siguiente.
  5. Comisiones/funding no se modelan (backtest de mecanica pura de precio).
"""
import pandas as pd
import numpy as np

WEIGHTS = [1, 2, 4, 8]  # base, DCA1, DCA2, DCA3
TOTAL_WEIGHT = sum(WEIGHTS)  # 15


def load_data(path):
    df = pd.read_csv(path, parse_dates=["Date"])
    df = df.sort_values("Date").reset_index(drop=True)
    return df


def simulate(df, tp_pct, dca_step_pct, sl_pct, leverage=4.0,
             base_margin_pct=0.015, capital0=1000.0, weights=WEIGHTS):
    """
    tp_pct, dca_step_pct, sl_pct: fracciones (0.01 = 1%)
    Devuelve dict con equity_curve (por dia), trades (rounds), y metricas.
    """
    equity = capital0
    equity_curve = []  # (date, equity, in_position)
    trades = []  # rounds cerrados

    position = None  # dict: entries=[(price,qty,margin)], level, avg_price

    dates = df["Date"].values
    O, H, L, C = df["Open"].values, df["High"].values, df["Low"].values, df["Close"].values
    n = len(df)

    def avg_price(entries):
        qty_sum = sum(q for _, q, _ in entries)
        val_sum = sum(p * q for p, q, _ in entries)
        return val_sum / qty_sum, qty_sum

    def open_entry(price, level_idx, day_idx):
        margin = capital0 * base_margin_pct * weights[level_idx]
        qty = margin * leverage / price
        return price, qty, margin

    skip_open_today = False  # tras cerrar un round, no reabrir el mismo dia

    for i in range(n):
        o, h, l, c = O[i], H[i], L[i], C[i]
        skip_open_today = False

        # 1) Si esta plano, abrir base al Open del dia
        if position is None:
            entry = open_entry(o, 0, i)
            position = {"entries": [entry], "level": 0, "open_date_idx": i}

        # 2) Procesar lado bajista: DCA sucesivos, luego SL
        while True:
            entries = position["entries"]
            avgp, qty_sum = avg_price(entries)
            last_price = entries[-1][0]
            level = position["level"]

            dca_triggered = False
            if level < 3:  # quedan niveles DCA1/2/3 (indices 1,2,3)
                next_dca_price = last_price * (1 - dca_step_pct)
                if l <= next_dca_price:
                    new_entry = open_entry(next_dca_price, level + 1, i)
                    entries.append(new_entry)
                    position["level"] = level + 1
                    dca_triggered = True

            if dca_triggered:
                continue  # re-chequear si hay mas niveles y SL con el nuevo avg

            # chequear SL con el nuevo avg (o el original si no hubo DCA)
            avgp, qty_sum = avg_price(entries)
            margin_sum = sum(m for _, _, m in entries)
            sl_price = avgp * (1 - sl_pct / leverage)
            if l <= sl_price:
                pnl = qty_sum * (sl_price - avgp)  # negativo
                equity += pnl
                trades.append({
                    "date_close": dates[i], "type": "SL", "result": pnl,
                    "avg_price": avgp, "exit_price": sl_price,
                    "levels_used": position["level"] + 1, "margin": margin_sum,
                })
                position = None
                skip_open_today = True
            break

        # 3) Si sigue abierto, chequear TP con el High del dia
        if position is not None:
            avgp, qty_sum = avg_price(position["entries"])
            margin_sum = sum(m for _, _, m in position["entries"])
            tp_price = avgp * (1 + tp_pct)
            if h >= tp_price:
                pnl = qty_sum * (tp_price - avgp)  # positivo
                equity += pnl
                trades.append({
                    "date_close": dates[i], "type": "TP", "result": pnl,
                    "avg_price": avgp, "exit_price": tp_price,
                    "levels_used": position["level"] + 1, "margin": margin_sum,
                })
                position = None
                skip_open_today = True

        # equity flotante para la curva (marcar a Close del dia si hay posicion abierta)
        if position is not None:
            avgp, qty_sum = avg_price(position["entries"])
            floating = qty_sum * (c - avgp)
            eq_mark = equity + floating
        else:
            eq_mark = equity

        equity_curve.append((dates[i], eq_mark, position is not None))

    ec = pd.DataFrame(equity_curve, columns=["Date", "Equity", "InPosition"])
    return {
        "equity_curve": ec,
        "trades": pd.DataFrame(trades),
        "final_equity": equity,
    }


def metrics_from_result(res, capital0=1000.0):
    ec = res["equity_curve"]
    trades = res["trades"]
    final_eq = res["final_equity"]
    total_return = final_eq / capital0 - 1

    # drawdown sobre equity marcada (incluye flotante)
    roll_max = ec["Equity"].cummax()
    dd = ec["Equity"] / roll_max - 1
    max_dd = dd.min()

    n_trades = len(trades)
    if n_trades > 0:
        n_tp = (trades["type"] == "TP").sum()
        n_sl = (trades["type"] == "SL").sum()
        win_rate = n_tp / n_trades
        avg_win = trades.loc[trades["type"] == "TP", "result"].mean() if n_tp else 0
        avg_loss = trades.loc[trades["type"] == "SL", "result"].mean() if n_sl else 0
        profit_factor = (
            trades.loc[trades["result"] > 0, "result"].sum()
            / abs(trades.loc[trades["result"] < 0, "result"].sum())
            if (trades["result"] < 0).any() else np.inf
        )
    else:
        n_tp = n_sl = 0
        win_rate = avg_win = avg_loss = 0
        profit_factor = np.nan

    years = (ec["Date"].iloc[-1] - ec["Date"].iloc[0]).days / 365.25
    cagr = (final_eq / capital0) ** (1 / years) - 1 if years > 0 and final_eq > 0 else np.nan

    return {
        "final_equity": final_eq,
        "total_return_pct": total_return * 100,
        "cagr_pct": cagr * 100 if cagr == cagr else np.nan,
        "max_drawdown_pct": max_dd * 100,
        "n_rounds": n_trades,
        "n_tp": n_tp,
        "n_sl": n_sl,
        "win_rate_pct": win_rate * 100,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "profit_factor": profit_factor,
    }


def _print_report(params, m):
    print(f"Parametros: TP={params['tp_pct']*100:.2f}%  "
          f"DCA={params['dca_step_pct']*100:.2f}%  SL={params['sl_pct']*100:.2f}% margen")
    print("-" * 60)
    for k, v in m.items():
        print(f"{k:20s} {v}")


def _grid_search(df, tp_grid, dca_grid, sl_grid, **kwargs):
    import itertools
    rows = []
    for tp, dca, sl in itertools.product(tp_grid, dca_grid, sl_grid):
        res = simulate(df, tp_pct=tp, dca_step_pct=dca, sl_pct=sl, **kwargs)
        m = metrics_from_result(res)
        m.update({"tp": tp, "dca": dca, "sl": sl})
        rows.append(m)
    return pd.DataFrame(rows)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Backtest del Bot Futuros SLV Long 4x (DCA-martingala)."
    )
    parser.add_argument("csv_path", help="Ruta al CSV con columnas Date,Open,High,Low,Close,Volume")
    parser.add_argument("--tp", type=float, default=1.0, help="Take profit %% (default 1.0)")
    parser.add_argument("--dca", type=float, default=1.0, help="Paso DCA %% (default 1.0)")
    parser.add_argument("--sl", type=float, default=95.0, help="Stop loss %% de margen (default 95.0)")
    parser.add_argument("--leverage", type=float, default=4.0)
    parser.add_argument("--base-margin-pct", type=float, default=1.5, help="%% del capital inicial (default 1.5)")
    parser.add_argument("--capital", type=float, default=1000.0)
    parser.add_argument("--grid", action="store_true",
                         help="Corre una grilla en vez de una sola simulacion (usa --tp-grid/--dca-grid/--sl-grid)")
    parser.add_argument("--tp-grid", type=str, default="0.5,0.75,1,1.25,1.5,2,2.5",
                         help="Lista de TP%% separada por comas (solo con --grid)")
    parser.add_argument("--dca-grid", type=str, default="0.5,0.75,1,1.25,1.5,2",
                         help="Lista de DCA%% separada por comas (solo con --grid)")
    parser.add_argument("--sl-grid", type=str, default="70,80,85,90,95,99",
                         help="Lista de SL%% separada por comas (solo con --grid)")
    parser.add_argument("--out", type=str, default=None, help="CSV de salida para --grid")
    args = parser.parse_args()

    df = load_data(args.csv_path)
    kwargs = dict(leverage=args.leverage, base_margin_pct=args.base_margin_pct / 100, capital0=args.capital)

    if args.grid:
        tp_grid = [float(x) / 100 for x in args.tp_grid.split(",")]
        dca_grid = [float(x) / 100 for x in args.dca_grid.split(",")]
        sl_grid = [float(x) / 100 for x in args.sl_grid.split(",")]
        gridf = _grid_search(df, tp_grid, dca_grid, sl_grid, **kwargs)
        gridf = gridf.sort_values("final_equity", ascending=False)
        print(gridf.head(20).to_string(index=False))
        if args.out:
            gridf.to_csv(args.out, index=False)
            print(f"\nGrilla completa ({len(gridf)} combinaciones) guardada en {args.out}")
    else:
        params = dict(tp_pct=args.tp / 100, dca_step_pct=args.dca / 100, sl_pct=args.sl / 100)
        res = simulate(df, **params, **kwargs)
        m = metrics_from_result(res, capital0=args.capital)
        _print_report(params, m)
