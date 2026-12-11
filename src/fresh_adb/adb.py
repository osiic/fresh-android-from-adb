"""Wrapper ADB (Android Debug Bridge) berbasis Python standard library."""

from __future__ import annotations

from dataclasses import dataclass
import re
import shutil
import subprocess
from typing import Iterable


class AdbError(RuntimeError):
    """Kesalahan saat menjalankan perintah ADB atau membaca status perangkat."""


@dataclass(frozen=True)
class ConnectedDevice:
    serial: str
    state: str
    description: str = ""


@dataclass(frozen=True)
class PackageEntry:
    package: str
    apk_path: str
    is_system: bool
    is_enabled: bool


def ensure_adb_installed() -> str:
    """Pastikan binary adb tersedia di PATH."""
    adb_path = shutil.which("adb")
    if not adb_path:
        raise AdbError(
            "Perintah 'adb' tidak ditemukan di PATH. "
            "Install Android Platform Tools terlebih dahulu (mis. `sudo apt install adb`)."
        )
    return adb_path


def run_adb(
    args: Iterable[str],
    serial: str | None = None,
    timeout: int = 30,
) -> str:
    """Jalankan perintah adb dan kembalikan stdout (strip trailing newline)."""
    ensure_adb_installed()
    cmd = ["adb"]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AdbError(f"Perintah ADB timeout setelah {timeout} detik: {' '.join(cmd)}") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise AdbError(f"ADB gagal ({proc.returncode}): {err or 'unknown error'}")

    return proc.stdout.strip()


def run_shell(shell_cmd: str, serial: str | None = None, timeout: int = 30) -> str:
    """Jalankan perintah di dalam `adb shell`."""
    return run_adb(["shell", shell_cmd], serial=serial, timeout=timeout)


def list_devices() -> list[ConnectedDevice]:
    """Kembalikan daftar perangkat yang terdeteksi oleh `adb devices -l`."""
    out = run_adb(["devices", "-l"])
    devices: list[ConnectedDevice] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split(maxsplit=2)
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        desc = parts[2] if len(parts) > 2 else ""
        devices.append(ConnectedDevice(serial=serial, state=state, description=desc))
    return devices


def resolve_target_serial(serial: str | None = None) -> str:
    """Pastikan ada perangkat dengan status 'device' (terotorisasi)."""
    devices = list_devices()
    if not devices:
        raise AdbError(
            "Tidak ada HP terdeteksi. Pastikan kabel USB terpasang dan "
            "USB Debugging di Developer Options sudah aktif."
        )

    if serial:
        for dev in devices:
            if dev.serial == serial:
                if dev.state != "device":
                    raise AdbError(
                        f"Perangkat '{serial}' berstatus '{dev.state}'. "
                        "Jika 'unauthorized', cek layar HP dan izinkan USB Debugging."
                    )
                return serial
        raise AdbError(f"Perangkat dengan serial '{serial}' tidak ditemukan.")

    ready = [d for d in devices if d.state == "device"]
    if not ready:
        states = ", ".join(f"{d.serial} ({d.state})" for d in devices)
        raise AdbError(
            f"Perangkat terdeteksi tapi belum siap: {states}. "
            "Jika berstatus 'unauthorized', buka kunci HP lalu tekan 'Allow USB Debugging'."
        )
    if len(ready) > 1:
        serials = ", ".join(d.serial for d in ready)
        raise AdbError(
            f"Ada lebih dari 1 HP terhubung ({serials}). "
            "Gunakan flag `--serial <SERIAL>` untuk memilih salah satu."
        )
    return ready[0].serial


def get_device_info(serial: str) -> dict[str, str]:
    """Ambil informasi dasar perangkat Android."""
    props = {
        "manufacturer": "ro.product.manufacturer",
        "brand": "ro.product.brand",
        "model": "ro.product.model",
        "device": "ro.product.device",
        "android_version": "ro.build.version.release",
        "sdk": "ro.build.version.sdk",
    }
    info: dict[str, str] = {"serial": serial}
    for key, prop in props.items():
        info[key] = run_shell(f"getprop {prop}", serial=serial).strip()
    return info


def _parse_pm_list_packages(output: str) -> dict[str, str]:
    """Parse output `pm list packages -f` menjadi {package: apk_path}."""
    result: dict[str, str] = {}
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:") :]
        if "=" in body:
            apk_path, pkg = body.rsplit("=", 1)
            result[pkg.strip()] = apk_path.strip()
        else:
            result[body.strip()] = ""
    return result


def list_packages(serial: str) -> list[PackageEntry]:
    """Ambil semua paket terpasang beserta status system/user dan enabled/disabled."""
    all_pkgs = _parse_pm_list_packages(run_shell("pm list packages -f", serial=serial, timeout=60))
    sys_pkgs = set(_parse_pm_list_packages(run_shell("pm list packages -s", serial=serial, timeout=60)).keys())
    disabled_pkgs = set(_parse_pm_list_packages(run_shell("pm list packages -d", serial=serial, timeout=60)).keys())

    entries: list[PackageEntry] = []
    for pkg in sorted(all_pkgs):
        entries.append(
            PackageEntry(
                package=pkg,
                apk_path=all_pkgs[pkg],
                is_system=pkg in sys_pkgs,
                is_enabled=pkg not in disabled_pkgs,
            )
        )
    return entries


def get_active_ime_packages(serial: str) -> set[str]:
    """Deteksi paket keyboard (IME) yang sedang aktif/terdaftar."""
    try:
        out = run_shell("ime list -s", serial=serial)
    except AdbError:
        return set()
    pkgs: set[str] = set()
    for line in out.splitlines():
        line = line.strip()
        if "/" in line:
            pkgs.add(line.split("/", 1)[0].strip())
    return pkgs


def get_active_launcher_package(serial: str) -> str | None:
    """Deteksi paket launcher default yang menangani HOME intent."""
    try:
        out = run_shell(
            "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME",
            serial=serial,
        )
    except AdbError:
        return None
    for line in reversed(out.splitlines()):
        line = line.strip()
        if "/" in line and not line.startswith("priority="):
            return line.split("/", 1)[0].strip()
    return None


def parse_meminfo(meminfo_text: str) -> dict[str, int]:
    """Parse `/proc/meminfo` menjadi nilai dalam KB."""
    wanted = ("MemTotal", "MemFree", "MemAvailable", "Cached", "SwapTotal", "SwapFree")
    stats: dict[str, int] = {}
    for line in meminfo_text.splitlines():
        for key in wanted:
            if line.startswith(f"{key}:"):
                match = re.search(r"(\d+)", line)
                if match:
                    stats[key] = int(match.group(1))
    return stats


def parse_df_data(df_text: str) -> dict[str, int]:
    """Parse `df -k /data` menjadi total_kb, used_kb, available_kb."""
    lines = [ln.strip() for ln in df_text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return {}
    parts = lines[-1].split()
    # Format umum: Filesystem 1K-blocks Used Available Use% Mounted on
    if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit() and parts[3].isdigit():
        return {
            "total_kb": int(parts[1]),
            "used_kb": int(parts[2]),
            "available_kb": int(parts[3]),
        }
    return {}


def get_ram_and_storage_snapshot(serial: str) -> dict[str, object]:
    """Ambil snapshot RAM (`/proc/meminfo`) dan penyimpanan (`/data`)."""
    mem_raw = run_shell("cat /proc/meminfo", serial=serial)
    df_raw = run_shell("df -k /data", serial=serial)
    return {
        "ram_kb": parse_meminfo(mem_raw),
        "storage_data_kb": parse_df_data(df_raw),
    }


def get_top_ram_processes(serial: str, limit: int = 20) -> list[dict[str, str]]:
    """Ambil proses teratas pemakan RAM dari `dumpsys meminfo`."""
    try:
        out = run_shell("dumpsys meminfo", serial=serial, timeout=45)
    except AdbError:
        return []

    results: list[dict[str, str]] = []
    in_pss_section = False
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("Total PSS by process:"):
            in_pss_section = True
            continue
        if in_pss_section:
            if not stripped:
                if results:
                    break
                continue
            # Contoh baris: "184,320K: com.whatsapp (pid 1234 / activities)"
            match = re.match(r"^([\d,]+)K:\s+([^\s(]+)", stripped)
            if match:
                results.append(
                    {
                        "pss_kb": match.group(1).replace(",", ""),
                        "process": match.group(2),
                    }
                )
                if len(results) >= limit:
                    break
    return results
