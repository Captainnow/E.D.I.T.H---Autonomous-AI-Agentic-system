"""One-time EDITH setup. Double-click to run. Writes setup_log.txt next to this file."""
import os, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(ROOT, "setup_log.txt")
HOME = os.path.expanduser("~")

def log(msg):
    print(msg, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(msg + "\n")

def find(name, *fallbacks):
    p = shutil.which(name)
    if p:
        return p
    for f in fallbacks:
        if os.path.exists(f):
            return f
    return None

def run(cmd, cwd):
    log(f"\n$ {' '.join(cmd)}   (in {cwd})")
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    for line in p.stdout:
        log(line.rstrip())
    p.wait()
    log(f"[exit code {p.returncode}]")
    return p.returncode

def main():
    open(LOG, "w").close()
    log(f"Setup started {time.ctime()} with Python {sys.version.split()[0]}")
    uv = find("uv", os.path.join(HOME, ".local", "bin", "uv.exe"))
    npm = find("npm", r"C:\Program Files\nodejs\npm.cmd")
    node = find("node", r"C:\Program Files\nodejs\node.exe")
    log(f"uv: {uv}\nnode: {node}\nnpm: {npm}")
    if not uv or not npm:
        log("MISSING TOOL: uv or Node.js is not installed. Tell Claude.")
        return 1
    run([node, "-v"], ROOT)
    log("\n=== Installing EDITH (several minutes) ===")
    if run([uv, "sync", "--extra", "desktop", "--extra", "voice",
            "--extra", "edith-desktop", "--extra", "browser"], ROOT) != 0:
        log("FAILED at uv sync")
        return 1
    log("\n=== Installing the HUD frontend ===")
    if run([npm, "install"], os.path.join(ROOT, "frontend")) != 0:
        log("FAILED at npm install")
        return 1
    keys = os.path.join(HOME, ".edith", "cloud-keys.env")
    log(f"\nKeys file present: {os.path.exists(keys)}")
    log("\nSETUP COMPLETE")
    return 0

if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:
        log(f"ERROR: {e!r}")
        rc = 1
    print("\nYou can close this window now." if rc == 0 else "\nSetup hit a problem. Claude can read setup_log.txt.")
    input("Press Enter to close...")
