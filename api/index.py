"""Vercel giriş noktası: bütün istekler (vercel.json -> rewrites) buradaki uygulamaya gelir."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from web.uygulama import app  # noqa: E402,F401
