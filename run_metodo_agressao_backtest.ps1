$Symbol = 'WIN$N'
$StartDate = '2026-01-01'
$EndDate = '2026-05-08'

$PythonExe = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
  $PythonExe = "python"
}

$ScriptPath = ".\metodo_agressao_backtest.py"
$TerminalPath = "C:\Program Files\MetaTrader\terminal64.exe"
$CacheDir = "..\..\Backtest\mt5_cache"

& $PythonExe $ScriptPath `
  --symbol $Symbol `
  --start $StartDate `
  --end $EndDate `
  --terminal-path $TerminalPath `
  --cache-dir $CacheDir
