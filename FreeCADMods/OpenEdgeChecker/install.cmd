@echo off
rem ============================================================
rem  OpenEdgeChecker - deploy this folder into FreeCAD Mod dir
rem
rem  Usage:  install.cmd [version]
rem          version defaults to 1-1  (FreeCAD 1.1.x)
rem          e.g.  install.cmd 1-0  ->  %APPDATA%\FreeCAD\v1-0\Mod
rem
rem  Deploy target is derived from %APPDATA%, so no admin rights
rem  are needed. Close FreeCAD before running, restart it after.
rem ============================================================
setlocal

set "SRC=%~dp0"
set "VER=%~1"
if "%VER%"=="" set "VER=1-1"
set "DST=%APPDATA%\FreeCAD\v%VER%\Mod\OpenEdgeChecker"

echo Source : %SRC%
echo Target : %DST%
echo.

if not exist "%DST%" mkdir "%DST%"

robocopy "%SRC%" "%DST%" /E /XD __pycache__ .git /XF *.pyc load_log.txt /NFL /NDL /NJH /NJS /NP
if errorlevel 8 (
    echo.
    echo [FAILED] robocopy returned an error. Check the paths above.
    exit /b 1
)

echo.
echo [OK] OpenEdgeChecker deployed.
echo      Restart FreeCAD, then look for:
echo        - toolbar button  "OpenEdgeChecker" in the main toolbar area
echo        - menu entry      Tools - OpenEdgeChecker
exit /b 0
