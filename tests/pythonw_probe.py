from pathlib import Path
import os
import sys

name = Path(sys.executable).name
Path(os.environ["TEMP"], f"pythonw_probe_{name}.txt").write_text(
    f"exe={sys.executable}\nargs={sys.argv}\n", encoding="utf-8"
)
