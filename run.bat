@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Divar Price Tracker

rem ===========================================================================
rem  پیدا کردن پایتون.
rem
rem  چرا فقط به `python` تکیه نمی‌کنیم: روی این سیستم `python` روی PATH ویندوز
rem  نبود، در حالی که پایتون‌های ۳٫۱۱ / ۳٫۱۲ / ۳٫۱۴ نصب‌اند. اگر فقط `where
rem  python` را چک کنیم، لانچر برای کاربری که پایتون دارد ولی روی PATH نیست
rem  پیام «پایتون نصب نیست» می‌دهد — که غلط است.
rem
rem  ترتیب: لانچر `py` (مطمئن‌ترین روی ویندوز) ← `python` ← مسیرهای نصب شناخته‌شده.
rem ===========================================================================
set "PY="
call :try py
call :try python
call :try "C:\Python314\python.exe"
call :try "C:\Python313\python.exe"
call :try "C:\Python312\python.exe"
call :try "C:\Python311\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY goto :nopython
goto :run

:try
rem %~1 = مسیر یا نام مفسر، بدون گیومه
if defined PY exit /b
"%~1" -c "import sys;sys.exit(0 if sys.version_info>=(3,8) else 1)" >nul 2>nul
if errorlevel 1 exit /b
set "PY=%~1"
exit /b

:nopython
echo.
echo   [x] Python 3.8 یا بالاتر پیدا نشد.
echo.
echo   از https://www.python.org/downloads/ نصب کن و در صفحهٔ نصب تیک
echo   "Add python.exe to PATH" را بزن. بعد این فایل را دوباره اجرا کن.
echo.
pause
exit /b 1

:run
set "ARGS=%*"
if "%ARGS%"=="" set "ARGS=--serve"

echo.
echo   مفسر پایتون : %PY%
echo   توقف        : Ctrl + C
echo.
echo   نمونهٔ دیگر با آرگومان:
echo     run.bat --scan --category mobile-phones --pages 3
echo     run.bat --scan --q "آيفون 13" --min-margin 15
echo.

rem اگر داشبوردی از قبل بالاست، خودِ پایتون تشخیص می‌دهد و نمونهٔ دوم را بالا
rem نمی‌آورد (پورت اشغال را با هدر X-Divar-Tracker می‌شناسد). پس نیازی به
rem بررسی پورت در همین فایل نیست.
"%PY%" divar_tracker.py %ARGS%

echo.
echo   --- متوقف شد ---
pause
