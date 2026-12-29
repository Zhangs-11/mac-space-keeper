import fcntl
import json
import os
import plistlib
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import install
import keeper


class KeeperTest(unittest.TestCase):
    def test_calendar(self):
        sunday = datetime(2026, 12, 27, 19, 30)
        self.assertIsNone(keeper.due(sunday - timedelta(seconds=1), {}, 10))
        self.assertTrue(keeper.due(sunday, {}, 100)[1])
        checked = {"checked": sunday.timestamp()}
        self.assertIsNone(keeper.due(sunday, checked, 5))
        monday = sunday + timedelta(days=1)
        first = {"started_at": (sunday - timedelta(hours=3)).timestamp()}
        self.assertTrue(keeper.due(sunday + timedelta(hours=12), first, 100)[1])
        self.assertFalse(keeper.due(monday, checked, 80)[1])
        self.assertTrue(keeper.due(monday, checked, 79)[1])
        self.assertTrue(keeper.due(monday + timedelta(days=7), checked, 90)[1])
        checked["attempt_day"] = monday.date().isoformat()
        self.assertFalse(keeper.due(monday, checked, 5)[1])

    def test_plist(self):
        for mode in ("auto", "monitor"):
            spec = plistlib.loads(plistlib.dumps(install.config(mode)))
            self.assertEqual(spec["ProgramArguments"][-2:], ["--tick", mode])
            self.assertEqual(spec["StartInterval"], 900)
            self.assertEqual(spec["StartCalendarInterval"], {"Hour": 19, "Minute": 30})

    def test_real_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            logs = root / "_logs"
            subprocess.run(["npm", "--cache", root, "--logs-dir", logs, "cache", "verify"],
                           cwd=root, check=True, capture_output=True)
            files = list(logs.glob("*.log"))
            self.assertTrue(files)
            other = root / "outside"
            other.mkdir()
            copy = other / files[0].name
            copy.write_bytes(files[0].read_bytes())
            (logs / "linked").symlink_to(other)
            (logs / ("2" + files[0].name)).symlink_to(copy)
            pattern = keeper.RULES["npm"][1]
            self.assertEqual(keeper.expired(logs, pattern, time.time()-86400, True)["files"], 0)
            cutoff = time.time() + 1
            self.assertEqual(keeper.expired(logs, pattern, cutoff, False)["files"], len(files))
            self.assertTrue(files[0].exists())
            self.assertEqual(keeper.expired(logs, pattern, cutoff, True)["files"], len(files))
            self.assertFalse(files[0].exists())
            self.assertTrue(copy.is_file())
            self.assertEqual(keeper.expired(logs, pattern, cutoff, True)["files"], 0)

    def test_monitor_and_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            cmd = ["/usr/bin/python3", "-I", Path(keeper.__file__), "--tick", "monitor"]
            env = dict(os.environ, HOME=str(home))
            sample = json.loads(subprocess.check_output(cmd, env=env))
            self.assertFalse(sample["auto"])
            store = home / keeper.STORE.relative_to(keeper.HOME)
            before = (store / "state.json").read_bytes()
            with (store / "lock").open("r+") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(json.loads(subprocess.check_output(cmd, env=env)), {"status":"busy"})
            self.assertEqual(before, (store / "state.json").read_bytes())

    def test_auto_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            cmd = ["/usr/bin/python3", "-I", Path(keeper.__file__), "--tick", "auto"]
            env = dict(os.environ, HOME=str(home))
            for _ in range(2):
                result = json.loads(subprocess.check_output(cmd, env=env))
                self.assertTrue(result["auto"])
            state = json.loads((home / keeper.STORE.relative_to(keeper.HOME) / "state.json").read_text())
            self.assertLessEqual(len(state.get("history", [])), 1)
