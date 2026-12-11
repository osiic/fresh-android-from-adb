"""Unit test untuk modul proteksi keamanan paket."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fresh_adb.safety import build_protected_set, check_package_safety


class TestSafety(unittest.TestCase):
    def test_core_android_and_google_packages_are_protected(self) -> None:
        protected = build_protected_set()
        for pkg in (
            "android",
            "com.android.systemui",
            "com.android.settings",
            "com.android.phone",
            "com.google.android.gms",
            "com.google.android.gsf",
            "com.android.vending",
            "com.samsung.android.app.dressroom",
        ):
            res = check_package_safety(pkg, protected)
            self.assertTrue(res.is_protected, f"{pkg} seharusnya dilindungi")

    def test_dynamic_ime_and_launcher_are_protected(self) -> None:
        protected = build_protected_set(
            active_imes={"com.google.android.inputmethod.latin"},
            active_launcher="com.miui.home",
        )
        self.assertTrue(check_package_safety("com.google.android.inputmethod.latin", protected).is_protected)
        self.assertTrue(check_package_safety("com.miui.home", protected).is_protected)
        self.assertFalse(check_package_safety("com.facebook.appmanager", protected).is_protected)


if __name__ == "__main__":
    unittest.main()
