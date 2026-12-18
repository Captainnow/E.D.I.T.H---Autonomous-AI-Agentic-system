"""Double-click to start EDITH (no console window)."""
import os, subprocess
root = os.path.dirname(os.path.abspath(__file__))
subprocess.Popen([os.path.join(root, ".venv", "Scripts", "pythonw.exe"), "-m", "edith.edith_desktop", "--open"], cwd=root)
