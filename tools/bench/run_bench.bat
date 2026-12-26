@echo off
setlocal
rem Optional: set BENCH_WIN_PYTHON to a python.exe with pyvisa/pyserial installed.
set "WIN_PY=%BENCH_WIN_PYTHON%"
if "%WIN_PY%"=="" set "WIN_PY=python"
if not exist "%WIN_PY%" set "WIN_PY=python"
"%WIN_PY%" -u "%~dp0run_bench.py" %*
endlocal
