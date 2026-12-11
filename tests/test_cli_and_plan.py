"""Unit test untuk parsing ADB, scan, apply (--dry-run), dan restore."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fresh_adb import adb, cli
from fresh_adb.adb import PackageEntry


class TestAdbParsingAndCli(unittest.TestCase):
    def test_parse_meminfo_and_df(self) -> None:
        mem_sample = (
            "MemTotal:        8000000 kB\n"
            "MemFree:          500000 kB\n"
            "MemAvailable:    3200000 kB\n"
            "Cached:          1800000 kB\n"
        )
        mem = adb.parse_meminfo(mem_sample)
        self.assertEqual(mem["MemTotal"], 8000000)
        self.assertEqual(mem["MemAvailable"], 3200000)

        df_sample = (
            "Filesystem     1K-blocks     Used Available Use% Mounted on\n"
            "/dev/block/dm-5 110000000 45000000  65000000  41% /data\n"
        )
        df = adb.parse_df_data(df_sample)
        self.assertEqual(df["total_kb"], 110000000)
        self.assertEqual(df["available_kb"], 65000000)

    def test_scan_generates_baseline_packages_and_ai_prompt(self) -> None:
        fake_packages = [
            PackageEntry("com.android.systemui", "/system/priv-app/SystemUI.apk", True, True),
            PackageEntry("com.google.android.gms", "/product/priv-app/GmsCore.apk", True, True),
            PackageEntry("com.bloat.promo", "/data/app/promo.apk", False, True),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch("fresh_adb.cli.resolve_target_serial", return_value="FAKE123"),
                patch(
                    "fresh_adb.cli.get_device_info",
                    return_value={
                        "serial": "FAKE123",
                        "manufacturer": "Xiaomi",
                        "model": "Redmi Note",
                        "device": "sweet",
                        "android_version": "13",
                        "sdk": "33",
                    },
                ),
                patch("fresh_adb.cli.list_packages", return_value=fake_packages),
                patch(
                    "fresh_adb.cli.get_ram_and_storage_snapshot",
                    return_value={
                        "ram_kb": {"MemTotal": 6000000, "MemAvailable": 2000000},
                        "storage_data_kb": {"total_kb": 100000000, "used_kb": 40000000, "available_kb": 60000000},
                    },
                ),
                patch("fresh_adb.cli.get_top_ram_processes", return_value=[{"process": "com.bloat.promo", "pss_kb": "102400"}]),
                patch("fresh_adb.cli.get_active_ime_packages", return_value={"com.google.android.inputmethod.latin"}),
                patch("fresh_adb.cli.get_active_launcher_package", return_value="com.miui.home"),
            ):
                rc = cli.main(["scan", "--out", tmpdir])

            self.assertEqual(rc, 0)
            out = Path(tmpdir)
            self.assertTrue((out / "baseline.json").exists())
            self.assertTrue((out / "packages.json").exists())
            self.assertTrue((out / "ai_prompt.md").exists())

            pkgs_json = json.loads((out / "packages.json").read_text(encoding="utf-8"))
            self.assertEqual(pkgs_json["total_packages"], 3)
            prompt_text = (out / "ai_prompt.md").read_text(encoding="utf-8")
            self.assertIn("com.bloat.promo", prompt_text)
            self.assertIn("[TERLINDUNGI]", prompt_text)

    def test_apply_dry_run_blocks_protected_and_does_not_mutate(self) -> None:
        fake_packages = [
            PackageEntry("com.google.android.gms", "/product/priv-app/GmsCore.apk", True, True),
            PackageEntry("com.bloat.promo", "/data/app/promo.apk", False, True),
        ]
        plan = {
            "items": [
                {"package": "com.google.android.gms", "action": "UNINSTALL", "reason": "test"},
                {"package": "com.bloat.promo", "action": "UNINSTALL", "reason": "bloat"},
            ]
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            plan_path = Path(tmpdir) / "debloat-plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")

            with (
                patch("fresh_adb.cli.resolve_target_serial", return_value="FAKE123"),
                patch("fresh_adb.cli.get_active_ime_packages", return_value=set()),
                patch("fresh_adb.cli.get_active_launcher_package", return_value=None),
                patch("fresh_adb.cli.list_packages", return_value=fake_packages),
                patch("fresh_adb.cli.run_shell") as mock_shell,
            ):
                rc = cli.main(["apply", str(plan_path), "--dry-run"])

            self.assertEqual(rc, 0)
            mock_shell.assert_not_called()

    def test_restore_invokes_expected_adb_commands(self) -> None:
        manifest = {
            "serial": "FAKE123",
            "entries": [
                {"package": "com.example.disabled", "action": "DISABLE"},
                {"package": "com.example.removed", "action": "UNINSTALL"},
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            m_path = Path(tmpdir) / "restore-manifest.json"
            m_path.write_text(json.dumps(manifest), encoding="utf-8")

            with (
                patch("fresh_adb.cli.resolve_target_serial", return_value="FAKE123"),
                patch("fresh_adb.cli.run_shell", return_value="Success") as mock_shell,
            ):
                rc = cli.main(["restore", str(m_path)])

            self.assertEqual(rc, 0)
            called_cmds = [c.args[0] for c in mock_shell.call_args_list]
            self.assertEqual(
                called_cmds,
                [
                    "pm enable com.example.disabled",
                    "cmd package install-existing com.example.removed",
                ],
            )


if __name__ == "__main__":
    unittest.main()
