import argparse
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import time
from datetime import datetime, timedelta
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


def due(now, state, free):
    slot = now.replace(hour=19, minute=30, second=0, microsecond=0)
    if now < slot:
        slot -= timedelta(days=1)
    previous = state.get("checked")
    if previous is None and slot.date() != now.date():
        previous = state.get("started_at")
        if previous is None:
            return None
    if previous and previous >= slot.timestamp():
        return None
    sunday = slot - timedelta(days=(slot.weekday() + 1) % 7)
    weekly = sunday.timestamp() > previous if previous else slot == sunday
    return slot.timestamp(), (weekly or free < 80) and state.get("attempt_day") != now.date().isoformat()


def save(state):
    temp = STORE / "state.tmp"
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
                           0o600), "w") as out:
        json.dump(state, out, ensure_ascii=False, indent=2)
    temp.replace(STORE / "state.json")


def notify(state, now, key, message):
    if now - state.get(key, 0) >= 21600:
        subprocess.run(["/usr/bin/osascript", "-e",
                        f'display notification "{message}" with title "Mac Space Keeper"'],
                       check=True, timeout=10)
        state[key] = now


def tick(auto):
    state_file = STORE / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    now = datetime.now()
    stamp = now.timestamp()
    current = snapshot()
    previous = state.get("sample", {})
    stressed = current["memory_pressure"] >= 2
    repeated = (stressed and previous.get("memory_pressure", 0) >= 2
                and 600 <= stamp - previous.get("time", 0) <= 1500)
    state.setdefault("started_at", stamp)
    state["sample"] = dict(current, time=stamp, auto=auto)
    save(state)
    task = due(now, state, current["free_gib"])
    if task:
        slot, clean = task
        state["checked"] = slot
        if clean and auto:
            # 先登记本次尝试，避免中断后反复删除。
            entry = {"started": now.isoformat(), "results": {}, "status": "incomplete",
                     "free_gib_before": current["free_gib"]}
            state["attempt_day"] = now.date().isoformat()
            state["history"] = state.get("history", [])[-29:] + [entry]
            save(state)
            for tool, result in maintain(True):
                entry["results"][tool] = result
                save(state)
            entry["free_gib_after"] = snapshot()["free_gib"]
            entry["status"] = "completed"
            current["free_gib"] = entry["free_gib_after"]
            state["sample"]["free_gib"] = current["free_gib"]
        save(state)
    if current["free_gib"] < 50:
        urgent = current["free_gib"] < 20
        notify(state, stamp, "critical" if urgent else "low",
               f"磁盘剩余 {current['free_gib']:.1f} GiB，请检查大文件。")
    if repeated:
        notify(state, stamp, "pressure", "连续两次检测到内存压力较高，请查看活动监视器。")
    save(state)
    return state["sample"]


def scheduled(auto):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not local_dir(STORE) or STORE.stat().st_mode & 0o022:
        raise PermissionError(STORE)
    with os.fdopen(os.open(STORE / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                           0o600), "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "busy"}
        return tick(auto)


def main():
    parser = argparse.ArgumentParser(description="查看磁盘余量和内存压力")
    parser.add_argument("--projects", type=Path, help="只读统计指定目录中的构建文件")
    parser.add_argument("--preview", action="store_true", help="只读检查过期缓存")
    parser.add_argument("--tick", choices=["monitor", "auto"], help="执行一次定时检查")
    args = parser.parse_args()
    if args.tick:
        if args.projects or args.preview:
            parser.error("定时检查不能与只读选项一起使用")
        print(json.dumps(scheduled(args.tick == "auto")))
        return
    data = snapshot()
    if args.preview:
        data["preview"] = dict(maintain(False))
    if args.projects:
        data["project_bytes"] = builds(args.projects)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
