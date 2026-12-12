"""Console smoke test used by CI to prove the bundled EXE can OCR text."""
import os, re, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import pytesseract

if not getattr(sys, 'frozen', False):
    raise SystemExit('This smoke test must run as a PyInstaller EXE.')
bundle = Path(sys._MEIPASS)
root = bundle / 'Tesseract-OCR'
exe = root / 'tesseract.exe'
data = root / 'tessdata'
trained = data / 'eng.traineddata'
if not exe.is_file():
    raise SystemExit(f'MISSING_TESSERACT_EXE: {exe}')
if not trained.is_file() or trained.stat().st_size < 100000:
    raise SystemExit(f'MISSING_OR_INVALID_ENG_TRAINEDDATA: {trained}')
os.environ['PATH'] = str(root) + os.pathsep + os.environ.get('PATH', '')
os.environ['TESSDATA_PREFIX'] = str(data)
pytesseract.pytesseract.tesseract_cmd = str(exe)
config = f'--oem 3 --psm 6 --tessdata-dir "{data}"'
langs = pytesseract.get_languages(config=config)
if 'eng' not in langs:
    raise SystemExit(f'ENG_LANGUAGE_NOT_LOADED: {langs}')
img = Image.new('RGB', (900, 180), 'white')
draw = ImageDraw.Draw(img)
try:
    font_path = Path(os.environ.get('WINDIR', r'C:\\Windows')) / 'Fonts' / 'arial.ttf'
    font = ImageFont.truetype(str(font_path), 48)
except OSError:
    font = ImageFont.load_default()
draw.text((25, 45), 'OCR SELF TEST 12345', fill='black', font=font)
text = pytesseract.image_to_string(img, lang='eng', config=config)
compact = re.sub(r'[^A-Z0-9]', '', text.upper())
if 'OCRSELFTEST' not in compact or '12345' not in compact:
    raise SystemExit(f'OCR_RECOGNITION_FAILED: {text!r}')
print('OCR_BUNDLE_TEST_OK')
print('Languages:', ', '.join(langs))
print('Recognized:', text.strip())
