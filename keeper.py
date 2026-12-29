import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

GIB = 1024 ** 3


def snapshot():
    level = subprocess.check_output(
        ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"], text=True
    )
    return {"free_gib": shutil.disk_usage(Path.home()).free / GIB,
            "memory_pressure": int(level)}


def builds(root):
    """仅在手动指定的目录内统计，不跟随符号链接。"""
    def fail(error):
        raise error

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
    args = parser.parse_args()
    data = snapshot()
    if args.projects:
        data["project_bytes"] = builds(args.projects)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
