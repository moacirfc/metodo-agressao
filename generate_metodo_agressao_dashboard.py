from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "mt5_data"
OUTPUT_PATH = BASE_DIR / "Abrir_Plataforma_Backtest_Metodo_Agressao.html"


def find_latest_summary() -> Path:
    files = list(DATA_DIR.glob("*_metodo_agressao_*_summary.csv"))
    if not files:
        raise FileNotFoundError("Nenhum summary do Metodo Agressao encontrado em mt5_data.")

    def sort_key(path: Path) -> tuple[str, str, float]:
        match = re.search(r"_metodo_agressao_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})_summary\.csv$", path.name)
        if not match:
            return "", "", path.stat().st_mtime
        return match.group(2), match.group(1), path.stat().st_mtime

    return sorted(files, key=sort_key)[-1]


def format_brl(value: float) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def format_pct(value: float) -> str:
    if pd.isna(value):
        return "n/a"
    return f"{value:.2%}"


def build_dashboard(summary_path: Path) -> str:
    trades_path = Path(str(summary_path).replace("_summary.csv", "_trades.csv"))
    summary = pd.read_csv(summary_path).iloc[0].to_dict()
    trades = pd.read_csv(trades_path) if trades_path.exists() else pd.DataFrame()

    if not trades.empty:
        trades["entry_time"] = pd.to_datetime(trades["entry_time"])
        trades["exit_time"] = pd.to_datetime(trades["exit_time"])
        trades["equity"] = trades["result_brl"].cumsum()
        trades["entry_day"] = trades["entry_time"].dt.strftime("%Y-%m-%d")
        trades["entry_month"] = trades["entry_time"].dt.to_period("M").astype(str)

    metrics = {
        "Trades": f"{int(summary.get('trades', 0))}",
        "Resultado": format_brl(float(summary.get("net_result_brl", 0.0))),
        "Media por trade": format_brl(float(summary.get("avg_result_brl", 0.0))),
        "Win rate": format_pct(float(summary.get("win_rate", float("nan")))),
        "Profit factor": f"{float(summary.get('profit_factor', 0.0)):.2f}",
        "Trades por dia": f"{float(summary.get('avg_trade_per_day', 0.0)):.2f}",
    }

    by_reason = []
    by_side = []
    by_month = []
    last_trades = []
    equity_points = []
    daily_points = []
    if not trades.empty:
        by_reason = trades["reason"].value_counts().rename_axis("Motivo").reset_index(name="Trades").to_dict("records")
        by_side = trades["side"].value_counts().rename_axis("Lado").reset_index(name="Trades").to_dict("records")
        by_month = (
            trades.groupby("entry_month", as_index=False)["result_brl"]
            .sum()
            .rename(columns={"entry_month": "Mes", "result_brl": "Resultado"})
            .to_dict("records")
        )
        last_trades = trades.tail(200).copy()
        last_trades["entry_time"] = last_trades["entry_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
        last_trades["exit_time"] = last_trades["exit_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
        last_trades = last_trades.to_dict("records")
        equity_points = trades[["entry_time", "equity"]].assign(
            entry_time=trades["entry_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
        ).to_dict("records")
        daily_points = (
            trades.groupby("entry_day", as_index=False)["result_brl"]
            .sum()
            .rename(columns={"entry_day": "day", "result_brl": "result"})
            .to_dict("records")
        )

    payload = {
        "metrics": metrics,
        "summaryPath": str(summary_path.name),
        "tradesPath": str(trades_path.name),
        "byReason": by_reason,
        "bySide": by_side,
        "byMonth": by_month,
        "lastTrades": last_trades,
        "equityPoints": equity_points,
        "dailyPoints": daily_points,
    }
    payload_json = json.dumps(payload, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Backtest Metodo Agressao</title>
  <style>
    :root {{
      --bg: #f4f6f8;
      --panel: #ffffff;
      --line: #d8dee6;
      --text: #17202a;
      --muted: #667085;
      --accent: #0f766e;
      --bad: #b42318;
      --good: #067647;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: Aptos, "Segoe UI", Arial, sans-serif;
    }}
    .page {{
      max-width: 1440px;
      margin: 0 auto;
      padding: 24px;
      display: grid;
      gap: 18px;
    }}
    header {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
      align-items: start;
      padding-bottom: 8px;
      border-bottom: 1px solid var(--line);
    }}
    h1, h2 {{ margin: 0; }}
    h1 {{ font-size: 1.7rem; }}
    h2 {{ font-size: 1rem; }}
    .muted {{ color: var(--muted); }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 12px;
    }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 16px;
    }}
    .metric span {{
      display: block;
      color: var(--muted);
      font-size: 0.84rem;
      margin-bottom: 8px;
    }}
    .metric strong {{
      font-size: 1.45rem;
      line-height: 1.1;
    }}
    .charts {{
      display: grid;
      grid-template-columns: 1.4fr 1fr;
      gap: 12px;
    }}
    .tables {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }}
    th, td {{
      border-bottom: 1px solid var(--line);
      padding: 8px;
      text-align: left;
      white-space: nowrap;
    }}
    th {{ color: var(--muted); font-weight: 600; }}
    .scroll {{ overflow: auto; max-height: 520px; }}
    svg {{ width: 100%; height: 320px; display: block; }}
    .line {{ fill: none; stroke: var(--accent); stroke-width: 2; }}
    .bar-good {{ fill: var(--good); }}
    .bar-bad {{ fill: var(--bad); }}
    @media (max-width: 980px) {{
      .grid, .charts, .tables {{ grid-template-columns: 1fr; }}
      header {{ display: grid; }}
    }}
  </style>
</head>
<body>
  <main class="page">
    <header>
      <div>
        <h1>Metodo Agressao</h1>
        <div class="muted">Backtest em ticks agregados do mini indice B3</div>
      </div>
      <div class="muted" id="source"></div>
    </header>

    <section class="grid" id="metrics"></section>

    <section class="charts">
      <div class="panel">
        <h2>Curva de Equity</h2>
        <svg id="equity"></svg>
      </div>
      <div class="panel">
        <h2>Resultado Diario</h2>
        <svg id="daily"></svg>
      </div>
    </section>

    <section class="tables">
      <div class="panel">
        <h2>Saidas por motivo</h2>
        <div id="byReason"></div>
      </div>
      <div class="panel">
        <h2>Trades por lado</h2>
        <div id="bySide"></div>
      </div>
      <div class="panel">
        <h2>Resultado mensal</h2>
        <div id="byMonth"></div>
      </div>
    </section>

    <section class="panel">
      <h2>Ultimos trades</h2>
      <div class="scroll" id="lastTrades"></div>
    </section>
  </main>

  <script>
    const data = {payload_json};

    document.getElementById("source").textContent = `${{data.summaryPath}} / ${{data.tradesPath}}`;
    document.getElementById("metrics").innerHTML = Object.entries(data.metrics)
      .map(([k, v]) => `<div class="panel metric"><span>${{k}}</span><strong>${{v}}</strong></div>`)
      .join("");

    function table(rows) {{
      if (!rows.length) return '<p class="muted">Sem dados.</p>';
      const keys = Object.keys(rows[0]);
      const head = keys.map(k => `<th>${{k}}</th>`).join("");
      const body = rows.map(row => `<tr>${{keys.map(k => `<td>${{formatCell(row[k])}}</td>`).join("")}}</tr>`).join("");
      return `<table><thead><tr>${{head}}</tr></thead><tbody>${{body}}</tbody></table>`;
    }}

    function formatCell(value) {{
      if (typeof value === "number") return value.toLocaleString("pt-BR", {{ maximumFractionDigits: 2 }});
      if (typeof value === "boolean") return value ? "sim" : "nao";
      return value ?? "";
    }}

    document.getElementById("byReason").innerHTML = table(data.byReason);
    document.getElementById("bySide").innerHTML = table(data.bySide);
    document.getElementById("byMonth").innerHTML = table(data.byMonth);
    document.getElementById("lastTrades").innerHTML = table(data.lastTrades);

    function drawLine(svgId, points, xKey, yKey) {{
      const svg = document.getElementById(svgId);
      const width = svg.clientWidth || 600;
      const height = 320;
      const pad = 34;
      svg.setAttribute("viewBox", `0 0 ${{width}} ${{height}}`);
      if (!points.length) {{
        svg.innerHTML = `<text x="${{pad}}" y="${{height / 2}}" fill="#667085">Sem dados</text>`;
        return;
      }}
      const ys = points.map(p => Number(p[yKey]));
      const minY = Math.min(...ys, 0);
      const maxY = Math.max(...ys, 0);
      const spanY = Math.max(maxY - minY, 1);
      const x = i => pad + (points.length === 1 ? 0 : i * (width - 2 * pad) / (points.length - 1));
      const y = v => height - pad - ((v - minY) / spanY) * (height - 2 * pad);
      const path = points.map((p, i) => `${{i ? "L" : "M"}} ${{x(i).toFixed(2)}} ${{y(Number(p[yKey])).toFixed(2)}}`).join(" ");
      const zeroY = y(0);
      svg.innerHTML = `
        <line x1="${{pad}}" y1="${{zeroY}}" x2="${{width - pad}}" y2="${{zeroY}}" stroke="#d8dee6"/>
        <path class="line" d="${{path}}"/>
      `;
    }}

    function drawBars(svgId, points) {{
      const svg = document.getElementById(svgId);
      const width = svg.clientWidth || 420;
      const height = 320;
      const pad = 34;
      svg.setAttribute("viewBox", `0 0 ${{width}} ${{height}}`);
      if (!points.length) {{
        svg.innerHTML = `<text x="${{pad}}" y="${{height / 2}}" fill="#667085">Sem dados</text>`;
        return;
      }}
      const ys = points.map(p => Number(p.result));
      const minY = Math.min(...ys, 0);
      const maxY = Math.max(...ys, 0);
      const spanY = Math.max(maxY - minY, 1);
      const zeroY = height - pad - ((0 - minY) / spanY) * (height - 2 * pad);
      const barW = Math.max(2, (width - 2 * pad) / points.length - 2);
      const bars = points.map((p, i) => {{
        const value = Number(p.result);
        const x = pad + i * ((width - 2 * pad) / points.length);
        const y = height - pad - ((value - minY) / spanY) * (height - 2 * pad);
        const top = Math.min(y, zeroY);
        const h = Math.max(Math.abs(zeroY - y), 1);
        const cls = value >= 0 ? "bar-good" : "bar-bad";
        return `<rect class="${{cls}}" x="${{x.toFixed(2)}}" y="${{top.toFixed(2)}}" width="${{barW.toFixed(2)}}" height="${{h.toFixed(2)}}"/>`;
      }}).join("");
      svg.innerHTML = `<line x1="${{pad}}" y1="${{zeroY}}" x2="${{width - pad}}" y2="${{zeroY}}" stroke="#d8dee6"/>${{bars}}`;
    }}

    drawLine("equity", data.equityPoints, "entry_time", "equity");
    drawBars("daily", data.dailyPoints);
  </script>
</body>
</html>
"""


def main() -> int:
    summary_path = find_latest_summary()
    OUTPUT_PATH.write_text(build_dashboard(summary_path), encoding="utf-8")
    print(f"Dashboard salvo em: {OUTPUT_PATH.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
