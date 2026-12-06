@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || goto :failed

if "%~1"=="" goto :checkEnvironment
if /I "%~1"=="demo" goto :checkEnvironment
echo Использование: start.bat [demo]
goto :failed

:checkEnvironment
set "BOOKING_VENV_PY=.venv\Scripts\python.exe"
set "BOOKING_VERSION_CHECK=import sys; sys.exit(0 if sys.version_info[:2] >= (3, 12) else 1)"
if exist "%BOOKING_VENV_PY%" (
    "%BOOKING_VENV_PY%" -c "%BOOKING_VERSION_CHECK%" >nul 2>&1
    if not errorlevel 1 goto :dependencies
)

call :findPython
if defined BOOKING_PYTHON goto :createEnvironment

echo Python 3.12 или новее не найден. Устанавливаю Python 3.14 через WinGet.
where winget.exe >nul 2>&1
if errorlevel 1 goto :downloadPython
winget install --id Python.Python.3.14 --exact --source winget --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
if not errorlevel 1 goto :verifyPython

:downloadPython
call :findPython
if defined BOOKING_PYTHON goto :createEnvironment
echo Загружаю установщик Python 3.14.9 с python.org.
rem SHA-256 from the Python.Python.3.14 manifest in microsoft/winget-pkgs.
powershell.exe -NoProfile -NonInteractive -Command ^
    "$ErrorActionPreference = 'Stop';" ^
    "$arch = $env:PROCESSOR_ARCHITEW6432; if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE };" ^
    "$packages = @{ AMD64 = @('python-3.14.9-amd64.exe', 'A247A0B612244A803F507B39FB7121E3602E4160D59C3B99D98E735289C53394'); ARM64 = @('python-3.14.9-arm64.exe', '4508E6A54C69566B8FAEC461D84D85EEBEE65C39A15EB910BC2AD873D09B022B'); x86 = @('python-3.14.9.exe', '55616C5B63219F66AEB79D3053DC8A8D770C29DA8A15AB6FF8CB36412FDA654B') };" ^
    "$package = $packages[$arch]; if (-not $package) { throw 'Unsupported CPU architecture.' };" ^
    "$installer = Join-Path ([IO.Path]::GetTempPath()) ('BookingPython-' + [Guid]::NewGuid().ToString() + '.exe');" ^
    "try { Invoke-WebRequest -UseBasicParsing -Uri ('https://www.python.org/ftp/python/3.14.9/' + $package[0]) -OutFile $installer;" ^
    "if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne $package[1]) { throw 'Python installer checksum mismatch.' };" ^
    "if ((Get-AuthenticodeSignature -LiteralPath $installer).Status -ne 'Valid') { throw 'Python installer signature verification failed.' };" ^
    "$result = Start-Process -FilePath $installer -ArgumentList '/quiet','InstallAllUsers=0','PrependPath=0','Include_launcher=0','Include_test=0','AssociateFiles=0','Shortcuts=0' -Wait -PassThru;" ^
    "if ($result.ExitCode -notin @(0, 3010)) { throw ('Python installer exit code ' + $result.ExitCode) }" ^
    "} finally { Remove-Item -LiteralPath $installer -ErrorAction SilentlyContinue }"
if errorlevel 1 goto :failed

:verifyPython
call :findPython
if not defined BOOKING_PYTHON (
    echo Установка завершилась, но Python не найден. Откройте новый терминал и повторите запуск.
    goto :failed
)

:createEnvironment
echo Подготавливаю виртуальное окружение...
"%BOOKING_PYTHON%" %BOOKING_PYTHON_ARGS% -m venv ".venv"
if errorlevel 1 goto :failed

:dependencies
"%BOOKING_VENV_PY%" -m pip --disable-pip-version-check install --no-input -r requirements.txt
if errorlevel 1 goto :failed
"%BOOKING_VENV_PY%" -m pip --disable-pip-version-check check
if errorlevel 1 goto :failed
"%BOOKING_VENV_PY%" -m booking.setup_local
if errorlevel 1 goto :failed
if /I "%~1"=="demo" (
    "%BOOKING_VENV_PY%" -m flask --app booking seed-demo
    if errorlevel 1 goto :failed
)

echo Откройте http://127.0.0.1:5000 в браузере. Для остановки нажмите Ctrl+C.
"%BOOKING_VENV_PY%" -m booking
if errorlevel 1 goto :failed
exit /b 0

:findPython
set "BOOKING_PYTHON="
set "BOOKING_PYTHON_ARGS="
for %%V in (314 313 312) do (
    if not defined BOOKING_PYTHON call :probe "%LocalAppData%\Programs\Python\Python%%V\python.exe"
)
if defined BOOKING_PYTHON exit /b 0

where py.exe >nul 2>&1
if not errorlevel 1 (
    py.exe -3 -c "%BOOKING_VERSION_CHECK%" >nul 2>&1
    if not errorlevel 1 (
        set "BOOKING_PYTHON=py.exe"
        set "BOOKING_PYTHON_ARGS=-3"
        exit /b 0
    )
)
for /f "delims=" %%P in ('where python.exe 2^>nul') do (
    if not defined BOOKING_PYTHON if /I not "%%P"=="%LocalAppData%\Microsoft\WindowsApps\python.exe" call :probe "%%P"
)
exit /b 0

:probe
if not exist "%~1" exit /b 0
"%~1" -c "%BOOKING_VERSION_CHECK%" >nul 2>&1
if not errorlevel 1 set "BOOKING_PYTHON=%~1"
exit /b 0

:failed
echo Запуск остановлен. Проверьте сообщение выше и повторите запуск.
pause
exit /b 1
