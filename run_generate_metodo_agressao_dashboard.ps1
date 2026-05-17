$PythonExe = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
  $PythonExe = "python"
}

$ScriptPath = ".\generate_metodo_agressao_dashboard.py"

& $PythonExe $ScriptPath
