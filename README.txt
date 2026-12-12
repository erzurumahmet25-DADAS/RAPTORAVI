KO FARM & LOOT TRACKER V1 - OCR BUNDLE TESTLI KAYNAK PAKETI
==========================================================

Bu ZIP hazir EXE degildir. GitHub Actions, Windows ortaminda once Tesseract motoru ve eng.traineddata dosyasini kurar, sonra OCR test EXE'sini olusturup GERCEKTEN CALISTIRIR. Bu test basarisiz olursa ana uygulama EXE'si olusturulmaz ve artifact yayinlanmaz.

GITHUB'A YUKLEME
1. ZIP'i bilgisayara cikartin.
2. KO_Farm_Loot_V1 klasorunun ICINDEKI dosya/klasorleri GitHub repository kok dizinine yukleyin. .github klasoru dahil olmalidir.
3. GitHub > Actions > Build and test Windows EXE akisinin tamamlanmasini bekleyin.
4. Yalnizca workflow yesil (success) olursa Actions calisma sayfasindaki Artifacts bolumunden KO-Farm-Loot-V1-Windows-TESTED dosyasini indirin.
5. Artifact ZIP'inin icinden KO_Farm_Loot_V1.exe dosyasini cikartin.

OCR HATASI ICIN YAPILAN DEGISIKLIKLER
- Tesseract'in kuruldugu klasor sabit varsayilmiyor; workflow kurulumdan sonra gercek tesseract.exe yolunu buluyor.
- Tesseract-OCR klasorunun tamami (DLL'ler ve tessdata dahil) tek EXE'ye ekleniyor.
- Uygulama baslangicinda eng.traineddata varligi ve boyutu kontrol ediliyor.
- TESSDATA_PREFIX tessdata klasorune ayarlaniyor ve --tessdata-dir acikca veriliyor.
- Windows runner'da ayri bir smoke-test EXE'si uretiliyor. Paketlenmis EXE icinde Tesseract dil listesi yukleniyor ve sentetik bir metin OCR ile okunuyor.
- Smoke test basarisiz olursa workflow hata veriyor; ana uygulama artifact'i yayinlanmiyor.

NOTLAR
- GitHub Actions'in yesil olmasi, OCR paketinin GitHub Windows runner'inda gercekten test edildigini gosterir. Kullanici bilgisayarinda oyun goruntusunun okunmasi yine ekran kalitesi, font ve secilen alana baglidir.
- Program verileri %LOCALAPPDATA%\\KOFarmLootTracker altinda saklanir.
