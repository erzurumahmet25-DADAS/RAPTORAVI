@echo off
chcp 65001 >nul
setlocal
where git >nul 2>nul
if errorlevel 1 (
  echo Git bulunamadi. Once https://git-scm.com/download/win adresinden Git kurun.
  pause
  exit /b 1
)
echo Bu dosya KO_Farm_Loot_V1 kaynak klasorunun icinden calistirilmalidir.
echo GitHub'da bos bir repository olusturun ve HTTPS adresini kopyalayin.
set /p REPO=GitHub repository HTTPS adresini yapistirin: 
if "%REPO%"=="" (
  echo Repository adresi bos birakildi.
  pause
  exit /b 1
)
git config user.name >nul 2>nul
if errorlevel 1 (
  set /p GITNAME=Commit icin adiniz: 
  git config user.name "%GITNAME%"
)
git config user.email >nul 2>nul
if errorlevel 1 (
  set /p GITEMAIL=Commit icin e-posta adresiniz: 
  git config user.email "%GITEMAIL%"
)
git init
if errorlevel 1 goto fail
git add -A
if errorlevel 1 goto fail
git commit -m "KO Farm Loot Tracker V1"
if errorlevel 1 goto fail
git branch -M main
git remote remove origin >nul 2>nul
git remote add origin "%REPO%"
if errorlevel 1 goto fail
git push -u origin main
if errorlevel 1 goto fail
echo.
echo Yukleme tamamlandi. GitHub repository > Actions bolumunden derlemeyi takip edin.
pause
exit /b 0
:fail
echo.
echo Yukleme basarisiz. Git hata mesajini kontrol edin. GitHub giris/izin penceresi acilabilir.
pause
exit /b 1
