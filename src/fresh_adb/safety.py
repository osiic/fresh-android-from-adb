"""Daftar proteksi paket kritis agar perangkat tetap aman dan tidak bootloop."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


# Paket inti OS Android yang wajib dipertahankan.
CORE_ANDROID_PACKAGES: frozenset[str] = frozenset(
    {
        "android",
        "com.android.systemui",
        "com.android.settings",
        "com.android.phone",
        "com.android.server.telecom",
        "com.android.providers.settings",
        "com.android.providers.telephony",
        "com.android.providers.contacts",
        "com.android.providers.media",
        "com.android.providers.media.module",
        "com.android.providers.downloads",
        "com.android.providers.userdictionary",
        "com.android.packageinstaller",
        "com.google.android.packageinstaller",
        "com.android.permissioncontroller",
        "com.google.android.permissioncontroller",
        "com.android.shell",
        "com.android.externalstorage",
        "com.android.documentsui",
        "com.google.android.documentsui",
        "com.android.webview",
        "com.google.android.webview",
        "com.android.networkstack",
        "com.google.android.networkstack",
        "com.android.wifi",
        "com.android.bluetooth",
        "com.android.keychain",
        "com.android.inputdevices",
        "com.samsung.android.app.dressroom",
    }
)

# Layanan Google inti yang dipertahankan secara default agar Play Store,
# login akun, notifikasi push, dan aplikasi perbankan tetap berfungsi normal.
CORE_GOOGLE_PACKAGES: frozenset[str] = frozenset(
    {
        "com.google.android.gms",
        "com.google.android.gsf",
        "com.android.vending",
        "com.google.android.ext.services",
        "com.google.android.ext.shared",
        "com.google.android.syncadapters.contacts",
        "com.google.android.syncadapters.calendar",
    }
)


@dataclass(frozen=True)
class SafetyCheckResult:
    package: str
    is_protected: bool
    reason: str = ""


def build_protected_set(
    active_imes: Iterable[str] = (),
    active_launcher: str | None = None,
) -> dict[str, str]:
    """Bangun peta {package_name: alasan_proteksi} untuk seluruh paket dilindungi."""
    protected: dict[str, str] = {}
    for pkg in CORE_ANDROID_PACKAGES:
        protected[pkg] = "Paket inti sistem Android (risiko bootloop/error fatal)"
    for pkg in CORE_GOOGLE_PACKAGES:
        protected[pkg] = "Layanan Google inti (Play Services / Play Store)"
    for pkg in active_imes:
        if pkg:
            protected[pkg] = "Keyboard (IME) aktif di perangkat"
    if active_launcher:
        protected[active_launcher] = "Launcher (home screen) aktif di perangkat"
    return protected


def check_package_safety(
    package: str,
    protected_map: dict[str, str],
) -> SafetyCheckResult:
    """Cek apakah suatu paket masuk daftar proteksi."""
    if package in protected_map:
        return SafetyCheckResult(
            package=package,
            is_protected=True,
            reason=protected_map[package],
        )
    return SafetyCheckResult(package=package, is_protected=False)
