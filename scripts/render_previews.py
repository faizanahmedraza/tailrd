"""Dev helper: render every layout preview PNG into a folder. Usage: render_previews.py <folder>"""

import sys
import time
from pathlib import Path

from tailrd.render.engine import TemplateRegistry
from tailrd.render.preview import layout_preview_png

registry = TemplateRegistry()
folder = Path(sys.argv[1])
for manifest in registry.list("cv"):
    for lang in ("de", "en"):
        start = time.time()
        png = layout_preview_png(registry, manifest.id, lang, folder)  # type: ignore[arg-type]
        print(manifest.id, lang, f"{len(png) // 1024} KB", f"{time.time() - start:.1f}s")
