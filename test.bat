@echo off
REM ============================================================
REM  nuntui-proposals - local test launcher
REM  Double-click this file. No GitHub needed for options 1-3.
REM ============================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set PYTHONUTF8=1

REM --- find a Python (python, then the py launcher) ---
set "PY=python"
where python >nul 2>nul || set "PY=py"

set "SAMPLE=proposals\acme-demo\acme-demo.json"
set "BASENAME=Nuntui-Propuesta-AcmeDemo"

:menu
cls
echo ==============================================
echo    nuntui-proposals  -  local test launcher
echo ==============================================
echo.
echo   [1] Render the sample proposal      (opens PDF)
echo   [2] Open both surface demos         (browser)
echo   [3] Simulate the PR gate            (base vs head, no GitHub)
echo   [4] All of the above
echo   [Q] Quit
echo.
set "choice="
set /p "choice=Choose 1-4 or Q: "
if /i "%choice%"=="1" goto render
if /i "%choice%"=="2" goto demos
if /i "%choice%"=="3" goto gate
if /i "%choice%"=="4" goto all
if /i "%choice%"=="Q" goto end
goto menu

:render
echo.
echo --- Rendering %SAMPLE% ...
%PY% scripts\build_proposal.py "%SAMPLE%" --out _render
if errorlevel 1 ( echo. & echo [!] Render failed - see the error above. & pause & goto menu )
echo --- Opening PDF ...
start "" "_render\%BASENAME%\%BASENAME%.pdf"
echo Done.
if "%RUNALL%"=="1" goto :eof
pause
goto menu

:demos
echo.
echo --- Opening the two surface demos in your browser ...
REM demos live in Desktop\NUNTUI\ ; survive being moved up/down a folder
set "DEMODIR="
if exist "..\proposal-review-demo.html" set "DEMODIR=.."
if exist "..\..\proposal-review-demo.html" set "DEMODIR=..\.."
if "%DEMODIR%"=="" (
  echo [!] Demos not found nearby. They live in Desktop\NUNTUI\proposal-review-*.html
) else (
  start "" "%DEMODIR%\proposal-review-demo.html"
  start "" "%DEMODIR%\proposal-review-editor-demo.html"
  echo Done. Click the approver chips: watch 0/3 -^> 3/3 -^> Ship unlock.
)
if "%RUNALL%"=="1" goto :eof
pause
goto menu

:gate
echo.
echo --- Simulating the PR gate: render BASE (on main) vs HEAD (the PR revision)
echo     BASE = current price 4,500   HEAD = bumped to 5,200
echo.
if not exist "_render" mkdir "_render"
REM build a HEAD copy with the price bumped (mirrors "U2 raised the price")
REM .NET WriteAllText -> UTF-8 with NO BOM (Set-Content -Encoding UTF8 adds a BOM that breaks json)
powershell -NoProfile -Command ^
  "$c = (Get-Content '%SAMPLE%' -Raw) -replace '4,500','5,200' -replace '2,250','2,600'; [System.IO.File]::WriteAllText(\"$pwd\_render\_head.json\", $c, (New-Object System.Text.UTF8Encoding $false))"
echo --- Rendering BASE ...
%PY% scripts\build_proposal.py "%SAMPLE%" --out "_render\base"
if errorlevel 1 ( echo [!] BASE render failed. & pause & goto menu )
echo --- Rendering HEAD ...
%PY% scripts\build_proposal.py "_render\_head.json" --out "_render\head"
if errorlevel 1 ( echo [!] HEAD render failed. & pause & goto menu )
echo --- Opening BOTH PDFs - this is exactly what a reviewer compares ...
start "" "_render\base\%BASENAME%\%BASENAME%.pdf"
start "" "_render\head\%BASENAME%\%BASENAME%.pdf"
echo Done. Compare the rendered docs side by side - never a raw JSON diff.
if "%RUNALL%"=="1" goto :eof
pause
goto menu

:all
set "RUNALL=1"
call :render
call :demos
call :gate
set "RUNALL="
echo.
echo === All tests launched. ===
pause
goto menu

:end
endlocal
