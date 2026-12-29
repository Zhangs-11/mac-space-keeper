import argparse
import os
import plistlib
import subprocess
from pathlib import Path

from keeper import HOME, STORE, local_dir

LABEL = "local.mac-space-keeper"
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")


def config(mode):
    return {
        "Label": LABEL,
        "ProgramArguments": ["/usr/bin/python3", "-I", str(STORE / "keeper.py"),
                             "--tick", mode],
        "RunAtLoad": True,
        "StartInterval": 900,
        "StartCalendarInterval": {"Hour": 19, "Minute": 30},
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardErrorPath": str(STORE / "error.log"),
    }


def install(mode):
    os.umask(0o077)
    for folder in (STORE, PLIST.parent):
        folder.mkdir(parents=True, exist_ok=True)
        if not local_dir(folder) or folder.stat().st_mode & 0o022:
            raise PermissionError(folder)
    program = STORE / "keeper.py"
    code = Path(__file__).with_name("keeper.py").read_bytes()
    spec = plistlib.dumps(config(mode))
    for path, data in ((program, code), (PLIST, spec)):
        if path.is_symlink() or (path.exists() and path.read_bytes() != data):
            raise FileExistsError(path)
    for path, data in ((program, code), (PLIST, spec)):
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(data)
    subprocess.run(["/usr/bin/plutil", "-lint", PLIST], check=True)
    domain = f"gui/{os.getuid()}"
    if subprocess.run(["/bin/launchctl", "print", f"{domain}/{LABEL}"],
                      capture_output=True).returncode:
        subprocess.run(["/bin/launchctl", "bootstrap", domain, PLIST], check=True)
    print(f"{domain}/{LABEL} ({mode})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="安装当前用户的 launchd 任务")
    parser.add_argument("mode", choices=["monitor", "auto"])
    install(parser.parse_args().mode)
