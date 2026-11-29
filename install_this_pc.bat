@echo off
setlocal
set "BMS_APP_DIR=%~dp0"
if "%BMS_APP_DIR:~-1%"=="\" set "BMS_APP_DIR=%BMS_APP_DIR:~0,-1%"

echo ==================================================
echo   BMS Report Server - One-Click PC Setup
echo ==================================================
echo.

:: 1. Check / Install MiKTeX (pdflatex)
where pdflatex >nul 2>&1
if %errorlevel% neq 0 (
    if not exist "%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64\pdflatex.exe" (
        echo [1/4] Installing MiKTeX for LaTeX PDF generation...
        winget install MiKTeX.MiKTeX --accept-package-agreements --accept-source-agreements
    ) else (
        echo [1/4] MiKTeX already installed.
    )
) else (
    echo [1/4] pdflatex already available.
)

:: 2. Add MiKTeX to User PATH + Enable Silent Package Auto-Install
echo [2/4] Configuring MiKTeX PATH and auto-install...
powershell -NoProfile -Command "$d=Join-Path $env:LOCALAPPDATA 'Programs\MiKTeX\miktex\bin\x64'; $p=[Environment]::GetEnvironmentVariable('Path','User'); if((Test-Path $d) -and ($p -notlike '*MiKTeX*')){[Environment]::SetEnvironmentVariable('Path', (@($p,$d)|?{$_}) -join ';', 'User')}"
set "MIKTEX_BIN=%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64"
if exist "%MIKTEX_BIN%\initexmf.exe" (
    "%MIKTEX_BIN%\initexmf.exe" --set-config-value [MPM]AutoInstall=1 >nul 2>&1
)

:: 3. Open Windows Firewall Port 5000 for Wi-Fi Access (requires Admin if not already allowed)
echo [3/4] Allowing port 5000 on Windows Firewall (Wi-Fi access)...
netsh advfirewall firewall show rule name="BMS_Report_Server" >nul 2>&1
if %errorlevel% neq 0 (
    netsh advfirewall firewall add rule name="BMS_Report_Server" dir=in action=allow protocol=TCP localport=5000 >nul 2>&1
    if %errorlevel% neq 0 (
        echo       (Skipped firewall rule - re-run as Administrator if Wi-Fi devices cannot connect.)
    )
)

:: 4. Add Auto-Start Shortcut to Windows Startup (runs minimized on boot, stops on shutdown)
echo [4/4] Setting up auto-start when laptop turns on...
powershell -NoProfile -Command "$d=$env:BMS_APP_DIR; $ws=New-Object -ComObject WScript.Shell; $sc=$ws.CreateShortcut((Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\BMS_Report.lnk')); $sc.TargetPath=(Join-Path $d 'BMS_Report.exe'); $sc.WorkingDirectory=$d; $sc.WindowStyle=7; $sc.Save()"

echo.
echo Setup complete! Starting BMS_Report.exe now...
start "" "%BMS_APP_DIR%\BMS_Report.exe"
pause