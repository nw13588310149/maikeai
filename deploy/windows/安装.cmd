@echo off
rem Maike helper installer entry. This file must stay ASCII-only; all Chinese text lives in scripts\*.ps1.
setlocal
set "HERE=%~dp0"
set "PSEXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PSEXE%" set "PSEXE=powershell.exe"
if not exist "%HERE%runtime\python.exe" goto unpack
if not exist "%HERE%scripts\install.ps1" goto unpack
"%PSEXE%" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%HERE%scripts\install.ps1"
exit /b %ERRORLEVEL%

:unpack
rem Started from inside the zip viewer: only this file was extracted. Tell the user to unzip everything first.
rem The message is spelled as code points so that this file needs no encoding.
"%PSEXE%" -NoProfile -Command "Add-Type -AssemblyName System.Windows.Forms; $t = -join ([char[]](35831,20808,25226,21387,32553,21253,25972,20010,35299,21387,20986,26469,65292,20877,21452,20987,35299,21387,20986,26469,30340,25991,20214,22841,37324,30340,12300,23433,35013,12301,12290)); $c = -join ([char[]](33033,23458,21161,25163)); [void][System.Windows.Forms.MessageBox]::Show($t, $c)"
exit /b 1
