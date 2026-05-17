from __future__ import annotations

import argparse
from collections import deque
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from fluxo_real_backtest import (
    initialize_mt5,
    list_missing_cache_days,
    load_cached_base_events,
    load_symbol_metadata,
    update_mt5_cache,
)


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SHARED_CACHE_DIR = BASE_DIR.parents[1] / "Backtest" / "mt5_cache"


@dataclass(frozen=True)
class MetodoAgressaoConfig:
    magic_number: int = 200002
    volume: float = 1.0
    stop_loss_pontos: float = 260.0
    take_profit_pontos: float = 520.0
    hora_inicio: int = 9
    minuto_inicio: int = 3
    hora_fim: int = 16
    minuto_fim: int = 50
    usar_filtro_ma: bool = True
    periodo_ma: int = 21
    metodo_ma: str = "sma"
    price_ma: str = "typical"
    tolerancia_ma_pontos: float = 2.0
    usar_inclinacao_ma: bool = True
    min_inclinacao_ma: float = 30.0
    usar_filtro_adx: bool = True
    periodo_adx: int = 14
    min_adx_para_tendencia: float = 15.0
    exigir_forca_adx: bool = True
    usar_filtro_range: bool = True
    max_range_consolidacao: float = 0.30
    barras_range: int = 20
    usar_filtro_movimento_direcional: bool = True
    max_movimento_direcional_pct: float = 0.50
    tipo_saldo_agressao: str = "volume"
    tempo_calculo_saldo: int = 9
    saldo_agressao: float = 72.0
    fixed_spread_points: float = 5.0
    point_value_brl: float = 0.20
    aggregation_ms: int = 1000
    indicator_bar_minutes: int = 1


@dataclass
class PositionState:
    side: int
    entry_time: pd.Timestamp
    entry_price: float
    volume_inicial: float
    volume_atual: float
    stop_loss: float
    take_profit: float


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backtest em Python para o EA Metodo Agressao usando cache local de ticks do MT5."
    )
    parser.add_argument("--symbol", default="WIN$N")
    parser.add_argument("--start", required=True, help="Data inicial YYYY-MM-DD.")
    parser.add_argument("--end", required=True, help="Data final YYYY-MM-DD.")
    parser.add_argument(
        "--terminal-path",
        default=r"C:\Program Files\MetaTrader\terminal64.exe",
        help="Caminho do terminal64.exe usado para ler os ticks quando --refresh-data for usado.",
    )
    parser.add_argument("--output-dir", default="mt5_data")
    parser.add_argument("--cache-dir", default=str(DEFAULT_SHARED_CACHE_DIR))
    parser.add_argument("--refresh-data", action="store_true")
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--volume", type=float, default=1.0)
    parser.add_argument("--stop-loss", type=float, default=260.0)
    parser.add_argument("--take-profit", type=float, default=520.0)
    parser.add_argument("--hora-inicio", type=int, default=9)
    parser.add_argument("--minuto-inicio", type=int, default=3)
    parser.add_argument("--hora-fim", type=int, default=16)
    parser.add_argument("--minuto-fim", type=int, default=50)
    parser.add_argument("--usar-filtro-ma", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--periodo-ma", type=int, default=21)
    parser.add_argument("--metodo-ma", choices=("sma", "ema", "smma", "lwma"), default="sma")
    parser.add_argument(
        "--price-ma",
        choices=("close", "open", "high", "low", "median", "typical", "weighted"),
        default="typical",
    )
    parser.add_argument("--tolerancia-ma-pontos", type=float, default=2.0)
    parser.add_argument("--usar-inclinacao-ma", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--min-inclinacao-ma", type=float, default=30.0)
    parser.add_argument("--usar-filtro-adx", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--periodo-adx", type=int, default=14)
    parser.add_argument("--min-adx-para-tendencia", type=float, default=15.0)
    parser.add_argument("--exigir-forca-adx", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--usar-filtro-range", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--max-range-consolidacao", type=float, default=0.30)
    parser.add_argument("--barras-range", type=int, default=20)
    parser.add_argument("--usar-filtro-movimento-direcional", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--max-movimento-direcional-pct", type=float, default=0.50)
    parser.add_argument("--tipo-saldo-agressao", choices=("quantidade", "volume", "financeiro"), default="volume")
    parser.add_argument("--tempo-calculo-saldo", type=int, default=9)
    parser.add_argument("--saldo-agressao", type=float, default=72.0)
    parser.add_argument("--fixed-spread-points", type=float, default=5.0)
    parser.add_argument("--point-value-brl", type=float, default=0.20)
    parser.add_argument("--aggregation-ms", type=int, default=1000)
    parser.add_argument("--indicator-bar-minutes", type=int, default=1)
    return parser.parse_args()


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def minute_key(value: pd.Timestamp) -> int:
    return value.hour * 60 + value.minute


def normalize_price(price: float, tick_size: float, digits: int) -> float:
    if tick_size <= 0:
        return round(price, digits)
    return round(round(price / tick_size) * tick_size, digits)


def normalize_volume(volume: float, volume_step: float) -> float:
    if volume_step <= 0:
        return volume
    return float(np.floor(volume / volume_step) * volume_step)


def aggregate_events(base_events: pd.DataFrame, config: MetodoAgressaoConfig) -> pd.DataFrame:
    if base_events.empty:
        return pd.DataFrame()
    if config.aggregation_ms < 1000:
        raise ValueError("`aggregation_ms` deve ser no minimo 1000 para usar o cache local.")

    work = base_events.copy()
    bucket_ms = int(config.aggregation_ms)
    work["agg_bucket_msc"] = (work["time_msc"] // bucket_ms) * bucket_ms
    grouped = (
        work.groupby("agg_bucket_msc", sort=True)
        .agg(
            time_msc=("time_msc", "last"),
            trade_count=("trade_count", "sum"),
            net_count=("net_count", "sum"),
            net_volume=("net_volume", "sum"),
            net_financial=("net_financial", "sum"),
            low_price=("low_price", "min"),
            high_price=("high_price", "max"),
            close_price=("close_price", "last"),
        )
        .reset_index(drop=True)
    )
    grouped["timestamp"] = pd.to_datetime(grouped["time_msc"], unit="ms")
    metric_column = {
        "quantidade": "net_count",
        "volume": "net_volume",
        "financeiro": "net_financial",
    }[config.tipo_saldo_agressao]
    grouped["net_aggr"] = grouped[metric_column].astype("float64")
    return grouped


def build_indicator_bars(events: pd.DataFrame, bar_minutes: int, config: MetodoAgressaoConfig) -> pd.DataFrame:
    if events.empty:
        return pd.DataFrame()
    if bar_minutes < 1:
        raise ValueError("`indicator_bar_minutes` deve ser pelo menos 1.")

    bucket = events["timestamp"].dt.floor(f"{bar_minutes}min")
    bars = (
        events.assign(bar_time=bucket)
        .groupby("bar_time", sort=True)
        .agg(
            open=("close_price", "first"),
            high=("high_price", "max"),
            low=("low_price", "min"),
            close=("close_price", "last"),
        )
        .reset_index()
        .rename(columns={"bar_time": "timestamp"})
    )
    bars["ma_price"] = applied_price(bars, config.price_ma)
    bars["ma"] = moving_average(bars["ma_price"], config.periodo_ma, config.metodo_ma)
    bars["ma_slope"] = bars["ma"] - bars["ma"].shift(6)
    adx = calculate_adx(bars, config.periodo_adx)
    bars = pd.concat([bars, adx], axis=1)
    rolling_high = bars["high"].rolling(config.barras_range, min_periods=config.barras_range).max()
    rolling_low = bars["low"].rolling(config.barras_range, min_periods=config.barras_range).min()
    mid = (rolling_high + rolling_low) / 2.0
    bars["range_pct"] = ((rolling_high - rolling_low) / mid.replace(0.0, np.nan)) * 100.0
    bars["available_time"] = bars["timestamp"] + pd.Timedelta(minutes=bar_minutes)
    return bars


def applied_price(bars: pd.DataFrame, mode: str) -> pd.Series:
    if mode == "open":
        return bars["open"]
    if mode == "high":
        return bars["high"]
    if mode == "low":
        return bars["low"]
    if mode == "median":
        return (bars["high"] + bars["low"]) / 2.0
    if mode == "typical":
        return (bars["high"] + bars["low"] + bars["close"]) / 3.0
    if mode == "weighted":
        return (bars["high"] + bars["low"] + 2.0 * bars["close"]) / 4.0
    return bars["close"]


def moving_average(values: pd.Series, period: int, method: str) -> pd.Series:
    if period <= 0:
        raise ValueError("`periodo_ma` deve ser positivo.")
    if method == "ema":
        return values.ewm(span=period, adjust=False, min_periods=period).mean()
    if method == "smma":
        return values.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    if method == "lwma":
        weights = np.arange(1, period + 1, dtype="float64")
        return values.rolling(period).apply(lambda window: float(np.dot(window, weights) / weights.sum()), raw=True)
    return values.rolling(period, min_periods=period).mean()


def calculate_adx(bars: pd.DataFrame, period: int) -> pd.DataFrame:
    if period <= 0:
        raise ValueError("`periodo_adx` deve ser positivo.")

    high = bars["high"].astype("float64")
    low = bars["low"].astype("float64")
    close = bars["close"].astype("float64")
    prev_close = close.shift(1)
    high_diff = high.diff()
    low_diff = -low.diff()

    plus_dm = pd.Series(np.where((high_diff > low_diff) & (high_diff > 0.0), high_diff, 0.0), index=bars.index)
    minus_dm = pd.Series(np.where((low_diff > high_diff) & (low_diff > 0.0), low_diff, 0.0), index=bars.index)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    plus_smoothed = plus_dm.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    minus_smoothed = minus_dm.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    plus_di = 100.0 * plus_smoothed / atr.replace(0.0, np.nan)
    minus_di = 100.0 * minus_smoothed / atr.replace(0.0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    adx = dx.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    return pd.DataFrame({"adx": adx, "plus_di": plus_di, "minus_di": minus_di})


def attach_indicator_snapshot(events: pd.DataFrame, bars: pd.DataFrame) -> pd.DataFrame:
    if events.empty or bars.empty:
        return events

    events = events.copy()
    bars = bars.copy()
    events["timestamp"] = pd.to_datetime(events["timestamp"]).astype("datetime64[ns]")
    bars["available_time"] = pd.to_datetime(bars["available_time"]).astype("datetime64[ns]")

    snapshot_cols = [
        "available_time",
        "high",
        "low",
        "ma",
        "ma_slope",
        "adx",
        "plus_di",
        "minus_di",
        "range_pct",
    ]
    snapshots = bars[snapshot_cols].rename(columns={"high": "prev_bar_high", "low": "prev_bar_low"})
    return pd.merge_asof(
        events.sort_values("timestamp"),
        snapshots.sort_values("available_time"),
        left_on="timestamp",
        right_on="available_time",
        direction="backward",
    )


def attach_daily_movement_context(events: pd.DataFrame) -> pd.DataFrame:
    if events.empty:
        return events

    work = events.sort_values("timestamp").copy()
    trade_day = work["timestamp"].dt.date
    daily_close = work.groupby(trade_day, sort=True)["close_price"].last()
    previous_close_by_day = daily_close.shift(1)

    work["prev_day_close"] = trade_day.map(previous_close_by_day)
    work["day_high_so_far"] = work.groupby(trade_day, sort=False)["high_price"].cummax()
    work["day_low_so_far"] = work.groupby(trade_day, sort=False)["low_price"].cummin()
    return work


def row_value(row: object, name: str, default: float = np.nan) -> float:
    return getattr(row, name, default)


def trend_ma(row: object, config: MetodoAgressaoConfig) -> int:
    if not config.usar_filtro_ma:
        return 0
    ma_value = row_value(row, "ma")
    slope_value = row_value(row, "ma_slope")
    if pd.isna(ma_value) or pd.isna(slope_value):
        return 0
    if config.usar_inclinacao_ma:
        slope = float(slope_value)
        if abs(slope) < config.min_inclinacao_ma:
            return 0
        return 1 if slope > 0 else -1

    mid_price = float(row_value(row, "close_price"))
    ma = float(ma_value)
    if mid_price > ma + config.tolerancia_ma_pontos:
        return 1
    if mid_price < ma - config.tolerancia_ma_pontos:
        return -1
    return 0


def trend_adx(row: object, config: MetodoAgressaoConfig) -> int:
    if not config.usar_filtro_adx:
        return 0
    adx_value = row_value(row, "adx")
    plus_di = row_value(row, "plus_di")
    minus_di = row_value(row, "minus_di")
    if pd.isna(adx_value) or pd.isna(plus_di) or pd.isna(minus_di):
        return 0
    if float(adx_value) < config.min_adx_para_tendencia:
        return 0
    return 1 if float(plus_di) > float(minus_di) else -1


def filters_allow_trade(signal: int, row: object, config: MetodoAgressaoConfig) -> tuple[bool, int, int, bool]:
    prev_day_close = row_value(row, "prev_day_close")
    if (
        config.usar_filtro_movimento_direcional
        and config.max_movimento_direcional_pct > 0.0
        and not pd.isna(prev_day_close)
        and float(prev_day_close) > 0.0
    ):
        if signal == 1:
            alta_pct = ((float(row_value(row, "day_high_so_far")) - float(prev_day_close)) / float(prev_day_close)) * 100.0
            if alta_pct >= config.max_movimento_direcional_pct:
                return False, 0, 0, False
        if signal == -1:
            queda_pct = ((float(row_value(row, "day_low_so_far")) - float(prev_day_close)) / float(prev_day_close)) * 100.0
            if queda_pct <= -config.max_movimento_direcional_pct:
                return False, 0, 0, False

    range_pct = row_value(row, "range_pct")
    consolidated = (
        config.usar_filtro_range
        and not pd.isna(range_pct)
        and float(range_pct) < config.max_range_consolidacao
    )
    if consolidated:
        return False, 0, 0, True

    ma = trend_ma(row, config)
    adx = trend_adx(row, config)
    allowed = True
    if signal == 1:
        if config.usar_filtro_ma and ma == -1:
            return False, 0, 0, False
        if config.usar_filtro_ma and config.usar_inclinacao_ma and ma == 0:
            return False, 0, 0, False
        if config.usar_filtro_adx and adx == -1:
            allowed = False
        if config.exigir_forca_adx and config.usar_filtro_adx and adx == 0:
            allowed = False
    elif signal == -1:
        if config.usar_filtro_ma and ma == 1:
            allowed = False
        if config.usar_filtro_ma and config.usar_inclinacao_ma and ma == 0:
            allowed = False
        if config.usar_filtro_adx and adx == 1:
            allowed = False
        if config.exigir_forca_adx and config.usar_filtro_adx and adx == 0:
            allowed = False
    return allowed, ma, adx, False


def close_position(
    position: PositionState,
    exit_time: pd.Timestamp,
    exit_price: float,
    reason: str,
    config: MetodoAgressaoConfig,
) -> dict[str, float | str | pd.Timestamp | bool]:
    gross_points = (exit_price - position.entry_price) * position.side * position.volume_atual
    result_brl = gross_points * config.point_value_brl
    return {
        "entry_time": position.entry_time,
        "exit_time": exit_time,
        "side": "BUY" if position.side == 1 else "SELL",
        "entry_price": position.entry_price,
        "exit_price": exit_price,
        "volume_inicial": position.volume_inicial,
        "volume_final": position.volume_atual,
        "gross_points": gross_points,
        "spread_cost_points": 0.0,
        "result_brl": result_brl,
        "reason": reason,
    }


def check_server_exit(
    position: PositionState,
    row: object,
    config: MetodoAgressaoConfig,
) -> dict[str, float | str | pd.Timestamp | bool] | None:
    low = float(row_value(row, "low_price"))
    high = float(row_value(row, "high_price"))
    timestamp = pd.Timestamp(row_value(row, "timestamp"))
    if position.side == 1:
        stop_hit = low <= position.stop_loss
        take_hit = high >= position.take_profit
    else:
        stop_hit = high >= position.stop_loss
        take_hit = low <= position.take_profit
    if stop_hit and take_hit:
        return close_position(position, timestamp, position.stop_loss, "stop_loss_same_tick", config)
    if stop_hit:
        return close_position(position, timestamp, position.stop_loss, "stop_loss", config)
    if take_hit:
        return close_position(position, timestamp, position.take_profit, "take_profit", config)
    return None


def summarize_trades(trades: pd.DataFrame) -> dict[str, float]:
    if trades.empty:
        return {
            "trades": 0.0,
            "net_result_brl": 0.0,
            "avg_result_brl": 0.0,
            "win_rate": float("nan"),
            "profit_factor": float("nan"),
            "avg_trade_per_day": 0.0,
        }

    pnl = trades["result_brl"]
    positive = pnl[pnl > 0]
    negative = pnl[pnl < 0]
    gross_profit = float(positive.sum()) if not positive.empty else 0.0
    gross_loss = float(negative.sum()) if not negative.empty else 0.0
    trade_days = trades["entry_time"].dt.date.nunique()
    return {
        "trades": float(len(trades)),
        "net_result_brl": float(pnl.sum()),
        "avg_result_brl": float(pnl.mean()),
        "win_rate": float((pnl > 0).mean()) if len(pnl) else float("nan"),
        "profit_factor": float(abs(gross_profit / gross_loss)) if gross_loss else float("inf"),
        "avg_trade_per_day": float(len(trades) / trade_days) if trade_days else 0.0,
    }


def backtest_events(
    events: pd.DataFrame,
    config: MetodoAgressaoConfig,
    symbol_metadata: dict[str, float | int | str],
) -> tuple[pd.DataFrame, dict[str, float]]:
    if events.empty:
        empty = pd.DataFrame()
        return empty, summarize_trades(empty)

    tick_size = float(symbol_metadata["tick_size"])
    digits = int(symbol_metadata["digits"])
    start_minute = config.hora_inicio * 60 + config.minuto_inicio
    end_minute = config.hora_fim * 60 + config.minuto_fim

    trades: list[dict[str, float | str | pd.Timestamp | bool]] = []
    position: PositionState | None = None
    current_day: date | None = None
    aggression_window: deque[tuple[int, float, int]] = deque()
    rolling_aggression = 0.0
    rolling_ticks = 0

    for row in events.itertuples(index=False):
        timestamp = pd.Timestamp(row.timestamp)
        event_day = timestamp.date()

        if event_day != current_day:
            current_day = event_day
            aggression_window.clear()
            rolling_aggression = 0.0
            rolling_ticks = 0

        if position is not None:
            closed = check_server_exit(position, row, config)
            if closed is not None:
                trades.append(closed)
                position = None

        current_minute = minute_key(timestamp)
        if not (start_minute <= current_minute <= end_minute):
            continue

        time_msc = int(row.time_msc)
        aggression = float(row.net_aggr)
        trade_count = int(row.trade_count)
        aggression_window.append((time_msc, aggression, trade_count))
        rolling_aggression += aggression
        rolling_ticks += trade_count

        limit_msc = time_msc - config.tempo_calculo_saldo * 1000
        while aggression_window and aggression_window[0][0] < limit_msc:
            _, expired_aggression, expired_ticks = aggression_window.popleft()
            rolling_aggression -= expired_aggression
            rolling_ticks -= expired_ticks

        if position is not None:
            continue

        signal = 0
        if rolling_ticks >= 10:
            if rolling_aggression >= config.saldo_agressao:
                signal = 1
            elif rolling_aggression <= -config.saldo_agressao:
                signal = -1
        if signal == 0:
            continue

        allowed, ma, adx, consolidated = filters_allow_trade(signal, row, config)
        if not allowed:
            continue
        prev_bar_low = row_value(row, "prev_bar_low")
        prev_bar_high = row_value(row, "prev_bar_high")
        if pd.isna(prev_bar_low) or pd.isna(prev_bar_high):
            continue

        close_price = float(row.close_price)
        if signal == 1:
            ask = close_price + config.fixed_spread_points
            if ask >= float(prev_bar_low):
                continue
            entry_price = normalize_price(ask, tick_size, digits)
            position = PositionState(
                side=1,
                entry_time=timestamp,
                entry_price=entry_price,
                volume_inicial=config.volume,
                volume_atual=config.volume,
                stop_loss=normalize_price(entry_price - config.stop_loss_pontos, tick_size, digits),
                take_profit=normalize_price(entry_price + config.take_profit_pontos, tick_size, digits),
            )
        elif signal == -1:
            bid = close_price - config.fixed_spread_points
            if bid <= float(prev_bar_high):
                continue
            entry_price = normalize_price(bid, tick_size, digits)
            position = PositionState(
                side=-1,
                entry_time=timestamp,
                entry_price=entry_price,
                volume_inicial=config.volume,
                volume_atual=config.volume,
                stop_loss=normalize_price(entry_price + config.stop_loss_pontos, tick_size, digits),
                take_profit=normalize_price(entry_price - config.take_profit_pontos, tick_size, digits),
            )

    if position is not None:
        last = events.iloc[-1]
        trades.append(close_position(position, pd.Timestamp(last["timestamp"]), float(last["close_price"]), "open_at_end", config))

    trades_df = pd.DataFrame(trades)
    if not trades_df.empty:
        trades_df["entry_time"] = pd.to_datetime(trades_df["entry_time"])
        trades_df["exit_time"] = pd.to_datetime(trades_df["exit_time"])
    return trades_df, summarize_trades(trades_df)


def backtest_symbol(
    symbol: str,
    start_date: date,
    end_date: date,
    config: MetodoAgressaoConfig,
    cache_dir: str | Path,
) -> tuple[pd.DataFrame, dict[str, float]]:
    base_events = load_cached_base_events(symbol, start_date, end_date, cache_dir)
    events = aggregate_events(base_events, config)
    bars = build_indicator_bars(events, config.indicator_bar_minutes, config)
    events = attach_indicator_snapshot(events, bars)
    events = attach_daily_movement_context(events)
    symbol_metadata = load_symbol_metadata(cache_dir, symbol)
    return backtest_events(events, config, symbol_metadata)


def build_config(args: argparse.Namespace) -> MetodoAgressaoConfig:
    return MetodoAgressaoConfig(
        volume=args.volume,
        stop_loss_pontos=args.stop_loss,
        take_profit_pontos=args.take_profit,
        hora_inicio=args.hora_inicio,
        minuto_inicio=args.minuto_inicio,
        hora_fim=args.hora_fim,
        minuto_fim=args.minuto_fim,
        usar_filtro_ma=args.usar_filtro_ma,
        periodo_ma=args.periodo_ma,
        metodo_ma=args.metodo_ma,
        price_ma=args.price_ma,
        tolerancia_ma_pontos=args.tolerancia_ma_pontos,
        usar_inclinacao_ma=args.usar_inclinacao_ma,
        min_inclinacao_ma=args.min_inclinacao_ma,
        usar_filtro_adx=args.usar_filtro_adx,
        periodo_adx=args.periodo_adx,
        min_adx_para_tendencia=args.min_adx_para_tendencia,
        exigir_forca_adx=args.exigir_forca_adx,
        usar_filtro_range=args.usar_filtro_range,
        max_range_consolidacao=args.max_range_consolidacao,
        barras_range=args.barras_range,
        usar_filtro_movimento_direcional=args.usar_filtro_movimento_direcional,
        max_movimento_direcional_pct=args.max_movimento_direcional_pct,
        tipo_saldo_agressao=args.tipo_saldo_agressao,
        tempo_calculo_saldo=args.tempo_calculo_saldo,
        saldo_agressao=args.saldo_agressao,
        fixed_spread_points=args.fixed_spread_points,
        point_value_brl=args.point_value_brl,
        aggregation_ms=args.aggregation_ms,
        indicator_bar_minutes=args.indicator_bar_minutes,
    )


def save_outputs(
    trades: pd.DataFrame,
    metrics: dict[str, float],
    config: MetodoAgressaoConfig,
    symbol: str,
    start_date: date,
    end_date: date,
    output_dir: str | Path,
) -> tuple[Path, Path]:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{symbol}_metodo_agressao_{start_date}_{end_date}"
    trades_path = out_dir / f"{stem}_trades.csv"
    metrics_path = out_dir / f"{stem}_summary.csv"
    trades.to_csv(trades_path, index=False, encoding="utf-8-sig")
    pd.DataFrame([{**metrics, **{f"config_{k}": v for k, v in asdict(config).items()}}]).to_csv(
        metrics_path, index=False, encoding="utf-8-sig"
    )
    return trades_path, metrics_path


def main() -> int:
    args = parse_args()
    start_date = parse_date(args.start)
    end_date = parse_date(args.end)
    if start_date > end_date:
        raise ValueError("A data inicial nao pode ser maior que a final.")

    config = build_config(args)
    cache_dir = Path(args.cache_dir)
    if args.refresh_data:
        initialize_mt5(args.terminal_path)
        try:
            saved = update_mt5_cache(args.symbol, start_date, end_date, cache_dir, force_refresh=args.force_refresh)
        finally:
            import MetaTrader5 as mt5

            mt5.shutdown()
        print(f"Cache atualizado. Arquivos processados: {len(saved)}")
    else:
        missing = list_missing_cache_days(args.symbol, start_date, end_date, cache_dir)
        if missing:
            formatted = ", ".join(day.isoformat() for day in missing[:10])
            suffix = "..." if len(missing) > 10 else ""
            raise FileNotFoundError(
                "Cache local incompleto para o periodo solicitado. "
                f"Dias faltantes: {formatted}{suffix}. "
                "Use --refresh-data ou informe --cache-dir com um cache existente."
            )

    trades, metrics = backtest_symbol(args.symbol, start_date, end_date, config, cache_dir)
    trades_path, metrics_path = save_outputs(trades, metrics, config, args.symbol, start_date, end_date, args.output_dir)

    print("Resumo do backtest:")
    for key, value in metrics.items():
        print(f"  {key}: {value}")
    print(f"Trades salvos em: {trades_path.resolve()}")
    print(f"Resumo salvo em: {metrics_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
