@echo off
setlocal
cd /d "%~dp0.." || goto failed
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto run_launcher
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto run_python
echo Install Python 3.10+ from python.org and enable the PATH option.
goto failed

:run_python
python -X utf8 -m agentdeck --open %*
goto done

:run_launcher
py -3 -X utf8 -m agentdeck --open %*

:done
if not errorlevel 1 exit /b 0
:failed
if not defined CI pause
exit /b 1
