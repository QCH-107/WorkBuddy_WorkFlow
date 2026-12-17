@echo off
rem Headless runner for ue_fix_unfused_bones.py (UE editor must be CLOSED first).
rem Flow P-SKM-PURGE-EXTRA-BONES v1.0 -- SOP: ../docs/04_*.md (keep this .bat ASCII-only)
rem Set DRY_RUN=True inside the .py first if you only want the S0-S2 diagnosis plan.
rem Edit UE / PROJ below to match your machine; PY is resolved relative to this .bat.
setlocal
set "UE=D:\Epic\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
set "PROJ=D:\UE_Projects\MetaHumanFactory\MetaHumanFactory.uproject"
set "PY=%~dp0ue_fix_unfused_bones.py"
if not exist "%UE%" (echo UE not found: %UE% & exit /b 1)
if not exist "%PROJ%" (echo Project not found: %PROJ% & exit /b 1)
if not exist "%PY%" (echo Script not found: %PY% & exit /b 1)
"%UE%" "%PROJ%" -run=pythonscript -script="%PY%" -unattended -nosplash -nopause
echo exit code: %ERRORLEVEL%
