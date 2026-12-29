import argparse
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

GIB = 1024 ** 3
HOME = Path.home().resolve()
STORE = HOME / "Library/Application Support/mac-space-keeper"
RULES = {
    "npm": (".npm/_logs", r"[\dT_:.-]+Z-debug-\d+\.log", r"npm|npx"),
    "pip": ("Library/Caches/pip/http-v2", r"[a-f0-9]{56}(\.body)?", r"pip[\d.]*"),
    "go": ("Library/Caches/go-build", r"[a-f0-9]{64}-[ad]", r"go|compile|link"),
    "brew": ("Library/Caches/Homebrew/downloads", r"[a-f0-9]{64}--.+", r"brew"),
}


def busy(pattern):
    result = subprocess.run(
        ["/usr/bin/pgrep", "-u", str(os.getuid()), "-f",
         rf"(^|/|[[:space:]])({pattern})([[:space:]]|$)"],
        stdout=subprocess.DEVNULL
    )
    result.returncode in (0, 1) or result.check_returncode()
    return result.returncode == 0


def local_dir(path):
    return (path.is_dir() and path.resolve(strict=True) == path
            and path.stat().st_uid == os.getuid()
            and path.stat().st_dev == HOME.stat().st_dev)


def fail(error):
    raise error


def expired(root, pattern, cutoff, apply):
    count = size = 0
    # 通过已打开的目录操作文件，不跟随子目录链接。
    for _, dirs, names, fd in os.fwalk(root, onerror=fail):
        dirs[:] = [name for name in dirs if stat.S_ISDIR(
            (s := os.stat(name, dir_fd=fd, follow_symlinks=False)).st_mode)
            and s.st_dev == os.fstat(fd).st_dev and s.st_uid == os.getuid()]
        for name in names:
            if not re.fullmatch(pattern, name):
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.getuid()
                    or max(info.st_atime, info.st_mtime, info.st_ctime) >= cutoff):
                continue
            if apply:
                os.unlink(name, dir_fd=fd)
            count += 1
            size += info.st_blocks * 512
    return {"files": count, "allocated_bytes": size}


def maintain(apply):
    cutoff = time.time() - 30 * 86400
    for key, (relative, pattern, process) in RULES.items():
        root = HOME / relative
        if not local_dir(root):
            yield key, "absent_or_unsafe"
        elif busy(process):
            yield key, "busy"
        else:
            yield key, expired(root, pattern, cutoff, apply)

    root = HOME / ".cache/uv"
    uv = shutil.which("uv", path="/opt/homebrew/bin:/usr/local/bin")
    if not uv or not local_dir(root) or not (root / "CACHEDIR.TAG").is_file():
        yield "uv", "absent_or_unsafe"
    elif busy("uv|uvx") or busy(re.escape(str(root)) + "/.*"):
        yield "uv", "busy"
    elif not apply:
        yield "uv", "prune_available"
    else:
        subprocess.run([uv, "--no-config", "cache", "prune", "--cache-dir", root],
                       check=True, timeout=120, cwd=HOME,
                       env={"HOME": str(HOME), "PATH": "/usr/bin:/bin"})
        yield "uv", "prune_completed"


def snapshot():
    level = subprocess.check_output(
        ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"], text=True
    )
    return {"free_gib": shutil.disk_usage(Path.home()).free / GIB,
            "memory_pressure": int(level)}


def builds(root):
    """仅在手动指定的目录内统计，不跟随符号链接。"""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    result = {}
    for parent, dirs, _ in os.walk(root, onerror=fail):
        for name in dirs.copy():
            path = Path(parent) / name
            if name in {".git", ".venv"} or path.is_symlink() or path.is_mount():
                dirs.remove(name)
            elif name in {"node_modules", ".next", "dist"}:
                dirs.remove(name)
                usage = subprocess.check_output(["/usr/bin/du", "-skx", path], text=True)
                result[str(path)] = int(usage.split()[0]) * 1024
    return dict(sorted(result.items(), key=lambda pair: -pair[1]))


def main():
    parser = argparse.ArgumentParser(description="查看磁盘余量和内存压力")
    parser.add_argument("--projects", type=Path, help="只读统计指定目录中的构建文件")
    parser.add_argument("--preview", action="store_true", help="只读检查过期缓存")
    args = parser.parse_args()
    data = snapshot()
    if args.preview:
        data["preview"] = dict(maintain(False))
    if args.projects:
        data["project_bytes"] = builds(args.projects)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
