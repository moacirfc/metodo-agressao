from __future__ import annotations

import argparse
from collections import deque
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
import json

import MetaTrader5 as mt5
import numpy as np
import pandas as pd
import pyarrow.parquet as pq


BUY_FLAG = int(mt5.TICK_FLAG_BUY)
SELL_FLAG = int(mt5.TICK_FLAG_SELL)


@dataclass(frozen=True)
class FluxoRealConfig:
    magic_number: int = 200001
    volume: float = 1.0
    stop_loss_pontos: float = 130.0
    take_profit_pontos: float = 130.0
    hora_inicio: int = 9
    minuto_inicio: int = 3
    hora_fim: int = 16
    minuto_fim: int = 50
    max_operacoes_dia: int = 90
    cooldown_segundos: int = 110
    tipo_saldo_agressao: str = "quantidade"
    tempo_calculo_saldo: int = 6
    saldo_agressao: float = 4.0
    usar_parcial: bool = False
    pontos_parcial: float = 50.0
    volume_parcial: float = 0.5
    usar_break_even: bool = True
    pontos_ativacao_be: float = 95.0
    pontos_garantidos_be: float = 50.0
    spread_padrao: float = 5.0
    fixed_spread_points: float = 5.0
    point_value_brl: float = 0.2
    aggregation_ms: int = 1000


@dataclass
class PositionState:
    side: int
    entry_time: pd.Timestamp
    entry_price: float
    volume_inicial: float
    volume_atual: float
    stop_loss: float
    take_profit: float
    parcial_executada: bool = False
    break_even_executado: bool = False
    parcial_realizada_points: float = 0.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backtest em Python para o EA FluxoRealAntV8 usando cache local de ticks do MT5."
    )
    parser.add_argument("--symbol", default="WIN$N")
    parser.add_argument("--start", required=True, help="Data inicial YYYY-MM-DD.")
    parser.add_argument("--end", required=True, help="Data final YYYY-MM-DD.")
    parser.add_argument(
        "--terminal-path",
        default=r"C:\Program Files\MetaTrader\terminal64.exe",
        help="Caminho do terminal64.exe usado para ler os ticks.",
    )
    parser.add_argument("--output-dir", default="mt5_data")
    parser.add_argument("--cache-dir", default="mt5_cache")
    parser.add_argument("--refresh-data", action="store_true")
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--volume", type=float, default=1.0)
    parser.add_argument("--stop-loss", type=float, default=130.0)
    parser.add_argument("--take-profit", type=float, default=130.0)
    parser.add_argument("--hora-inicio", type=int, default=9)
    parser.add_argument("--minuto-inicio", type=int, default=3)
    parser.add_argument("--hora-fim", type=int, default=16)
    parser.add_argument("--minuto-fim", type=int, default=50)
    parser.add_argument("--max-operacoes-dia", type=int, default=90)
    parser.add_argument("--cooldown-segundos", type=int, default=110)
    parser.add_argument("--tipo-saldo-agressao", choices=("quantidade", "volume", "financeiro"), default="quantidade")
    parser.add_argument("--tempo-calculo-saldo", type=int, default=6)
    parser.add_argument("--saldo-agressao", type=float, default=4.0)
    parser.add_argument("--usar-parcial", action="store_true")
    parser.add_argument("--pontos-parcial", type=float, default=50.0)
    parser.add_argument("--volume-parcial", type=float, default=0.5)
    parser.add_argument("--sem-break-even", action="store_true")
    parser.add_argument("--pontos-ativacao-be", type=float, default=95.0)
    parser.add_argument("--pontos-garantidos-be", type=float, default=50.0)
    parser.add_argument("--spread-padrao", type=float, default=5.0)
    parser.add_argument("--fixed-spread-points", type=float, default=5.0)
    parser.add_argument("--point-value-brl", type=float, default=0.2)
    parser.add_argument("--aggregation-ms", type=int, default=1000)
    return parser.parse_args()


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def normalize_price(price: float, tick_size: float, digits: int) -> float:
    if tick_size <= 0:
        return round(price, digits)
    return round(round(price / tick_size) * tick_size, digits)


def normalize_volume(volume: float, volume_step: float) -> float:
    if volume_step <= 0:
        return volume
    return np.floor(volume / volume_step) * volume_step


def initialize_mt5(path: str) -> None:
    if mt5.initialize(path=path):
        return
    code, message = mt5.last_error()
    raise RuntimeError(f"Falha ao inicializar MT5: [{code}] {message}")


def build_cache_file_path(cache_dir: str | Path, symbol: str, current_day: date) -> Path:
    return Path(cache_dir) / symbol / f"{current_day.isoformat()}_base_1s.parquet"


def build_metadata_file_path(cache_dir: str | Path, symbol: str) -> Path:
    return Path(cache_dir) / symbol / "metadata.json"


def build_derived_cache_file_path(
    cache_dir: str | Path,
    symbol: str,
    current_day: date,
    aggregation_ms: int,
    tipo_saldo_agressao: str,
) -> Path:
    return (
        Path(cache_dir)
        / symbol
        / "derived"
        / "v2_prev_candle_filter"
        / f"{aggregation_ms}ms_{tipo_saldo_agressao}"
        / f"{current_day.isoformat()}_events.parquet"
    )


def fetch_ticks_day(symbol: str, current_day: date) -> pd.DataFrame:
    start = datetime.combine(current_day, time.min)
    end = start + timedelta(days=1)
    ticks = mt5.copy_ticks_range(symbol, start, end, mt5.COPY_TICKS_ALL)
    if ticks is None:
        code, message = mt5.last_error()
        raise RuntimeError(
            f"Falha ao carregar ticks de {symbol} em {current_day}: [{code}] {message}"
        )
    return pd.DataFrame(ticks)


def fetch_symbol_metadata(symbol: str) -> dict[str, float | int | str]:
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        raise ValueError(f"Simbolo nao encontrado no terminal: {symbol}")
    return {
        "symbol": symbol,
        "tick_size": float(symbol_info.trade_tick_size or symbol_info.point or 1.0),
        "digits": int(symbol_info.digits),
        "volume_step": float(symbol_info.volume_step or 1.0),
    }


def preprocess_ticks_to_base_events(tick_df: pd.DataFrame) -> pd.DataFrame:
    if tick_df.empty:
        return pd.DataFrame(
            columns=[
                "time_msc",
                "trade_count",
                "net_count",
                "net_volume",
                "net_financial",
                "low_price",
                "high_price",
                "close_price",
                "timestamp",
            ]
        )

    work = tick_df[["time_msc", "last", "flags", "volume_real", "volume"]].copy()
    work = work[work["last"] > 0].copy()
    if work.empty:
        return pd.DataFrame()

    prices = work["last"].to_numpy(dtype="float64")
    flags = work["flags"].to_numpy(dtype="int64")
    side = np.zeros(len(work), dtype=np.int8)

    buy_mask = ((flags & BUY_FLAG) != 0) & ((flags & SELL_FLAG) == 0)
    sell_mask = ((flags & SELL_FLAG) != 0) & ((flags & BUY_FLAG) == 0)
    use_flag_side = bool(buy_mask.any() and sell_mask.any())
    if use_flag_side:
        side[buy_mask] = 1
        side[sell_mask] = -1

    diffs = np.diff(prices, prepend=prices[0])
    side[(side == 0) & (diffs > 0)] = 1
    side[(side == 0) & (diffs < 0)] = -1

    side_series = pd.Series(side, index=work.index, dtype="float64")
    side_series = side_series.replace(0, np.nan).ffill().fillna(0.0)
    work["side"] = side_series.astype("int8")

    volume = work["volume_real"].to_numpy(dtype="float64").copy()
    missing_volume = volume <= 0
    if missing_volume.any():
        volume[missing_volume] = work.loc[missing_volume, "volume"].to_numpy(dtype="float64")
    volume[volume <= 0] = 1.0

    work["signed_count"] = work["side"].astype("float64")
    work["signed_volume"] = volume * work["side"]
    work["signed_financial"] = volume * work["last"] * work["side"]
    work["bucket_msc"] = (work["time_msc"] // 1000) * 1000

    grouped = (
        work.groupby("bucket_msc", sort=True)
        .agg(
            time_msc=("time_msc", "last"),
            trade_count=("time_msc", "size"),
            net_count=("signed_count", "sum"),
            net_volume=("signed_volume", "sum"),
            net_financial=("signed_financial", "sum"),
            low_price=("last", "min"),
            high_price=("last", "max"),
            close_price=("last", "last"),
        )
        .reset_index(drop=True)
    )
    grouped["timestamp"] = pd.to_datetime(grouped["time_msc"], unit="ms")
    return grouped


def update_mt5_cache(
    symbol: str,
    start_date: date,
    end_date: date,
    cache_dir: str | Path,
    force_refresh: bool = False,
) -> list[Path]:
    saved_files: list[Path] = []
    metadata = fetch_symbol_metadata(symbol)
    metadata_path = build_metadata_file_path(cache_dir, symbol)
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=True, indent=2), encoding="utf-8")

    current_day = start_date
    while current_day <= end_date:
        cache_file = build_cache_file_path(cache_dir, symbol, current_day)
        if cache_file.exists() and not force_refresh:
            saved_files.append(cache_file)
            current_day += timedelta(days=1)
            continue

        tick_df = fetch_ticks_day(symbol, current_day)
        base_events = preprocess_ticks_to_base_events(tick_df)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        base_events.to_parquet(cache_file, index=False)
        saved_files.append(cache_file)
        current_day += timedelta(days=1)
    return saved_files


def load_symbol_metadata(cache_dir: str | Path, symbol: str) -> dict[str, float | int | str]:
    metadata_path = build_metadata_file_path(cache_dir, symbol)
    if not metadata_path.exists():
        raise FileNotFoundError(
            f"Metadados ausentes para {symbol}. Atualize os dados do MT5 antes de rodar o backtest."
        )
    return json.loads(metadata_path.read_text(encoding="utf-8"))


def list_missing_cache_days(
    symbol: str,
    start_date: date,
    end_date: date,
    cache_dir: str | Path,
) -> list[date]:
    missing: list[date] = []
    current_day = start_date
    while current_day <= end_date:
        if not build_cache_file_path(cache_dir, symbol, current_day).exists():
            missing.append(current_day)
        current_day += timedelta(days=1)
    return missing


def load_cached_base_events(
    symbol: str,
    start_date: date,
    end_date: date,
    cache_dir: str | Path,
) -> pd.DataFrame:
    parts: list[pd.DataFrame] = []
    current_day = start_date
    while current_day <= end_date:
        cache_file = build_cache_file_path(cache_dir, symbol, current_day)
        if not cache_file.exists():
            raise FileNotFoundError(
                f"Cache ausente para {symbol} em {current_day}. Atualize os dados do MT5 antes de rodar o backtest."
            )
        parts.append(pq.read_table(cache_file).to_pandas())
        current_day += timedelta(days=1)

    if not parts:
        return pd.DataFrame()

    events = pd.concat(parts, ignore_index=True)
    if "timestamp" in events.columns:
        events["timestamp"] = pd.to_datetime(events["timestamp"])
    return events.sort_values("time_msc").reset_index(drop=True)


def aggregate_base_events(base_events: pd.DataFrame, config: FluxoRealConfig) -> pd.DataFrame:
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
    grouped["minute"] = grouped["timestamp"].dt.floor("min")
    metric_column = {
        "quantidade": "net_count",
        "volume": "net_volume",
        "financeiro": "net_financial",
    }[config.tipo_saldo_agressao]
    grouped["net_aggr"] = grouped[metric_column]
    minute_candles = (
        grouped.groupby("minute", sort=True)
        .agg(
            minute_open=("close_price", "first"),
            minute_close=("close_price", "last"),
        )
        .reset_index()
    )
    minute_candles["prev_candle_side"] = np.sign(
        minute_candles["minute_close"].shift(1) - minute_candles["minute_open"].shift(1)
    ).fillna(0.0)
    grouped = grouped.merge(
        minute_candles[["minute", "prev_candle_side"]],
        on="minute",
        how="left",
    )
    grouped.drop(columns=["minute"], inplace=True)
    return grouped


def ensure_derived_cache_day(
    symbol: str,
    current_day: date,
    config: FluxoRealConfig,
    cache_dir: str | Path,
) -> Path:
    base_file = build_cache_file_path(cache_dir, symbol, current_day)
    if not base_file.exists():
        raise FileNotFoundError(
            f"Cache base ausente para {symbol} em {current_day}. Atualize os dados do MT5 antes de rodar o backtest."
        )

    derived_file = build_derived_cache_file_path(
        cache_dir, symbol, current_day, config.aggregation_ms, config.tipo_saldo_agressao
    )
    if derived_file.exists() and derived_file.stat().st_mtime >= base_file.stat().st_mtime:
        return derived_file

    base_events = pq.read_table(base_file).to_pandas()
    if "timestamp" in base_events.columns:
        base_events["timestamp"] = pd.to_datetime(base_events["timestamp"])
    derived_events = aggregate_base_events(base_events, config)
    derived_file.parent.mkdir(parents=True, exist_ok=True)
    derived_events.to_parquet(derived_file, index=False)
    return derived_file


def iter_cached_events_by_day(
    symbol: str,
    start_date: date,
    end_date: date,
    config: FluxoRealConfig,
    cache_dir: str | Path,
):
    current_day = start_date
    while current_day <= end_date:
        derived_file = ensure_derived_cache_day(symbol, current_day, config, cache_dir)
        events = pq.read_table(derived_file).to_pandas()
        if "timestamp" in events.columns:
            events["timestamp"] = pd.to_datetime(events["timestamp"])
        yield current_day, events
        current_day += timedelta(days=1)


def infer_trade_prices(close_price: float, low_price: float, high_price: float) -> dict[str, float]:
    return {"close": close_price, "low": low_price, "high": high_price}


def close_position(
    position: PositionState,
    exit_time: pd.Timestamp,
    exit_price: float,
    reason: str,
    config: FluxoRealConfig,
) -> dict[str, float | str | pd.Timestamp]:
    signed_points = (exit_price - position.entry_price) * position.side
    final_leg_points = signed_points * position.volume_atual
    gross_points = position.parcial_realizada_points + final_leg_points
    spread_cost_points = config.fixed_spread_points * position.volume_inicial
    net_points = gross_points - spread_cost_points
    result_brl = net_points * config.point_value_brl
    return {
        "entry_time": position.entry_time,
        "exit_time": exit_time,
        "side": "BUY" if position.side == 1 else "SELL",
        "entry_price": position.entry_price,
        "exit_price": exit_price,
        "volume_inicial": position.volume_inicial,
        "volume_final": position.volume_atual,
        "partial_executed": position.parcial_executada,
        "breakeven_executed": position.break_even_executado,
        "gross_points": gross_points,
        "spread_cost_points": spread_cost_points,
        "result_brl": result_brl,
        "reason": reason,
    }


def maybe_execute_partial(
    position: PositionState,
    prices: dict[str, float],
    config: FluxoRealConfig,
    volume_step: float,
) -> None:
    if not config.usar_parcial or position.parcial_executada:
        return

    lucro_pontos = (prices["close"] - position.entry_price) * position.side
    if lucro_pontos < config.pontos_parcial:
        return

    volume_fechar = normalize_volume(position.volume_atual * config.volume_parcial, volume_step)
    if volume_fechar <= 0 or volume_fechar >= position.volume_atual:
        return

    position.parcial_realizada_points += lucro_pontos * volume_fechar
    position.volume_atual -= volume_fechar
    position.parcial_executada = True


def maybe_execute_break_even(
    position: PositionState,
    prices: dict[str, float],
    config: FluxoRealConfig,
    tick_size: float,
    digits: int,
) -> None:
    if not config.usar_break_even or position.break_even_executado:
        return

    lucro_pontos = (prices["close"] - position.entry_price) * position.side
    if lucro_pontos < config.pontos_ativacao_be:
        return

    if position.side == 1:
        novo_stop = normalize_price(position.entry_price + config.pontos_garantidos_be, tick_size, digits)
    else:
        novo_stop = normalize_price(position.entry_price - config.pontos_garantidos_be, tick_size, digits)

    position.stop_loss = novo_stop
    position.break_even_executado = True


def check_server_exit(
    position: PositionState,
    event_time: pd.Timestamp,
    prices: dict[str, float],
    config: FluxoRealConfig,
) -> dict[str, float | str | pd.Timestamp] | None:
    if position.side == 1:
        stop_hit = prices["low"] <= position.stop_loss
        take_hit = prices["high"] >= position.take_profit
    else:
        stop_hit = prices["high"] >= position.stop_loss
        take_hit = prices["low"] <= position.take_profit

    if stop_hit and take_hit:
        return close_position(position, event_time, position.stop_loss, "stop_loss_same_tick", config)
    if stop_hit:
        return close_position(position, event_time, position.stop_loss, "stop_loss", config)
    if take_hit:
        return close_position(position, event_time, position.take_profit, "take_profit", config)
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
    config: FluxoRealConfig,
    symbol_metadata: dict[str, float | int | str],
    state: dict[str, object] | None = None,
) -> tuple[pd.DataFrame, dict[str, float]]:
    tick_size = float(symbol_metadata["tick_size"])
    digits = int(symbol_metadata["digits"])
    volume_step = float(symbol_metadata["volume_step"])

    if state is None:
        trades: list[dict[str, float | str | pd.Timestamp]] = []
        position: PositionState | None = None
        ultimo_dia: date | None = None
        operacoes_dia = 0
        ultima_operacao_msc = -10**18
        aggression_window: deque[tuple[int, float, int]] = deque()
        rolling_aggression = 0.0
        rolling_ticks = 0
    else:
        trades = state["trades"]
        position = state["position"]
        ultimo_dia = state["ultimo_dia"]
        operacoes_dia = state["operacoes_dia"]
        ultima_operacao_msc = state["ultima_operacao_msc"]
        aggression_window = state["aggression_window"]
        rolling_aggression = state["rolling_aggression"]
        rolling_ticks = state["rolling_ticks"]

    for row in events.itertuples(index=False):
        timestamp: pd.Timestamp = row.timestamp
        event_day = timestamp.date()
        if event_day != ultimo_dia:
            ultimo_dia = event_day
            operacoes_dia = 0
            aggression_window.clear()
            rolling_aggression = 0.0
            rolling_ticks = 0

        prices = infer_trade_prices(row.close_price, row.low_price, row.high_price)

        if position is not None:
            closed = check_server_exit(position, timestamp, prices, config)
            if closed is not None:
                trades.append(closed)
                position = None
                ultima_operacao_msc = row.time_msc

        minute_of_day = timestamp.hour * 60 + timestamp.minute
        trading_minutes = config.hora_inicio * 60 + config.minuto_inicio
        end_minutes = config.hora_fim * 60 + config.minuto_fim
        if not (trading_minutes <= minute_of_day <= end_minutes):
            continue

        aggression_window.append((int(row.time_msc), float(row.net_aggr), int(row.trade_count)))
        rolling_aggression += float(row.net_aggr)
        rolling_ticks += int(row.trade_count)

        limit_msc = int(row.time_msc) - config.tempo_calculo_saldo * 1000
        while aggression_window and aggression_window[0][0] < limit_msc:
            _, expired_aggr, expired_ticks = aggression_window.popleft()
            rolling_aggression -= expired_aggr
            rolling_ticks -= expired_ticks

        if position is not None:
            maybe_execute_partial(position, prices, config, volume_step)
            maybe_execute_break_even(position, prices, config, tick_size, digits)
            continue

        if operacoes_dia >= config.max_operacoes_dia:
            continue
        if row.time_msc - ultima_operacao_msc < config.cooldown_segundos * 1000:
            continue
        if rolling_ticks < 10:
            continue

        if rolling_aggression >= config.saldo_agressao and int(row.prev_candle_side) == 1:
            entry_price = normalize_price(prices["close"], tick_size, digits)
            position = PositionState(
                side=1,
                entry_time=timestamp,
                entry_price=entry_price,
                volume_inicial=config.volume,
                volume_atual=config.volume,
                stop_loss=normalize_price(entry_price - config.stop_loss_pontos, tick_size, digits),
                take_profit=normalize_price(entry_price + config.take_profit_pontos, tick_size, digits),
            )
            operacoes_dia += 1
            ultima_operacao_msc = row.time_msc
        elif rolling_aggression <= -config.saldo_agressao and int(row.prev_candle_side) == -1:
            entry_price = normalize_price(prices["close"], tick_size, digits)
            position = PositionState(
                side=-1,
                entry_time=timestamp,
                entry_price=entry_price,
                volume_inicial=config.volume,
                volume_atual=config.volume,
                stop_loss=normalize_price(entry_price + config.stop_loss_pontos, tick_size, digits),
                take_profit=normalize_price(entry_price - config.take_profit_pontos, tick_size, digits),
            )
            operacoes_dia += 1
            ultima_operacao_msc = row.time_msc

    next_state = {
        "trades": trades,
        "position": position,
        "ultimo_dia": ultimo_dia,
        "operacoes_dia": operacoes_dia,
        "ultima_operacao_msc": ultima_operacao_msc,
        "aggression_window": aggression_window,
        "rolling_aggression": rolling_aggression,
        "rolling_ticks": rolling_ticks,
    }
    trades_df = pd.DataFrame(trades)
    if not trades_df.empty:
        trades_df["entry_time"] = pd.to_datetime(trades_df["entry_time"])
        trades_df["exit_time"] = pd.to_datetime(trades_df["exit_time"])
    return trades_df, next_state


def backtest_symbol(
    symbol: str,
    start_date: date,
    end_date: date,
    config: FluxoRealConfig,
    cache_dir: str | Path,
) -> tuple[pd.DataFrame, dict[str, float]]:
    symbol_metadata = load_symbol_metadata(cache_dir, symbol)
    state: dict[str, object] | None = None
    trades_df = pd.DataFrame()
    for _, events in iter_cached_events_by_day(symbol, start_date, end_date, config, cache_dir):
        trades_df, state = backtest_events(events, config, symbol_metadata, state)

    if state is not None and state["position"] is not None:
        state["trades"].append(
            close_position(
                state["position"],
                state["position"].entry_time,
                state["position"].entry_price,
                "open_at_end",
                config,
            )
        )
        trades_df = pd.DataFrame(state["trades"])
        if not trades_df.empty:
            trades_df["entry_time"] = pd.to_datetime(trades_df["entry_time"])
            trades_df["exit_time"] = pd.to_datetime(trades_df["exit_time"])

    return trades_df, summarize_trades(trades_df)


def build_config(args: argparse.Namespace) -> FluxoRealConfig:
    return FluxoRealConfig(
        volume=args.volume,
        stop_loss_pontos=args.stop_loss,
        take_profit_pontos=args.take_profit,
        hora_inicio=args.hora_inicio,
        minuto_inicio=args.minuto_inicio,
        hora_fim=args.hora_fim,
        minuto_fim=args.minuto_fim,
        max_operacoes_dia=args.max_operacoes_dia,
        cooldown_segundos=args.cooldown_segundos,
        tipo_saldo_agressao=args.tipo_saldo_agressao,
        tempo_calculo_saldo=args.tempo_calculo_saldo,
        saldo_agressao=args.saldo_agressao,
        usar_parcial=args.usar_parcial,
        pontos_parcial=args.pontos_parcial,
        volume_parcial=args.volume_parcial,
        usar_break_even=not args.sem_break_even,
        pontos_ativacao_be=args.pontos_ativacao_be,
        pontos_garantidos_be=args.pontos_garantidos_be,
        spread_padrao=args.spread_padrao,
        fixed_spread_points=args.fixed_spread_points,
        point_value_brl=args.point_value_brl,
        aggregation_ms=args.aggregation_ms,
    )


def save_outputs(
    trades: pd.DataFrame,
    metrics: dict[str, float],
    config: FluxoRealConfig,
    symbol: str,
    start_date: date,
    end_date: date,
    output_dir: str | Path,
) -> tuple[Path, Path]:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{symbol}_fluxoreal_{start_date}_{end_date}"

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
    if args.refresh_data:
        initialize_mt5(args.terminal_path)
        try:
            update_mt5_cache(args.symbol, start_date, end_date, args.cache_dir, force_refresh=args.force_refresh)
        finally:
            mt5.shutdown()
    trades, metrics = backtest_symbol(args.symbol, start_date, end_date, config, args.cache_dir)

    trades_path, metrics_path = save_outputs(
        trades, metrics, config, args.symbol, start_date, end_date, args.output_dir
    )

    print(f"Trades: {int(metrics['trades'])}")
    print(f"Resultado liquido: R$ {metrics['net_result_brl']:.2f}")
    print(f"Resultado medio: R$ {metrics['avg_result_brl']:.2f}")
    print(f"Win rate: {metrics['win_rate']:.2%}" if pd.notna(metrics["win_rate"]) else "Win rate: n/a")
    print(f"Profit factor: {metrics['profit_factor']:.2f}" if pd.notna(metrics["profit_factor"]) else "Profit factor: n/a")
    print(f"Trades CSV: {trades_path.resolve()}")
    print(f"Summary CSV: {metrics_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
