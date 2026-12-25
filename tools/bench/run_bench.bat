@echo off
setlocal
set "WIN_PY=<WINDOWS-PYTHON>"
if not exist "%WIN_PY%" set "WIN_PY=python"
"%WIN_PY%" -u "%~dp0run_bench.py" %*
endlocal
