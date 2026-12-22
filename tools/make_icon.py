"""Write packaging/app.ico and packaging/app.svg from osib/appicon.py.  Needs Pillow:  py tools/make_icon.py"""
import io
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QBuffer
from PySide6.QtGui import QGuiApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from osib import appicon  # noqa: E402


def png(size):
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    appicon.image(size).save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


app = QGuiApplication([])
out = ROOT / "packaging"
out.mkdir(exist_ok=True)
frames = [png(n) for n in appicon.SIZES]
frames[-1].save(out / "app.ico", sizes=[(n, n) for n in appicon.SIZES], append_images=frames[:-1])
(out / "app.svg").write_text(appicon.SVG + "\n")
