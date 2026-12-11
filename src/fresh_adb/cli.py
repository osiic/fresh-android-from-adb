"""Command-line interface untuk fresh-android-from-adb."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from . import __version__
from .adb import (
    AdbError,
    PackageEntry,
    ensure_adb_installed,
    get_active_ime_packages,
    get_active_launcher_package,
    get_device_info,
    get_ram_and_storage_snapshot,
    get_top_ram_processes,
    list_devices,
    list_packages,
    resolve_target_serial,
    run_shell,
)
from .safety import build_protected_set, check_package_safety

VALID_ACTIONS = {"KEEP_CRITICAL", "KEEP_ESSENTIAL", "DISABLE", "UNINSTALL", "REVIEW"}
MUTATING_ACTIONS = {"DISABLE", "UNINSTALL"}


def _kb_to_human(kb: int | None) -> str:
    if kb is None:
        return "-"
    mb = kb / 1024
    if mb >= 1024:
        return f"{mb / 1024:.2f} GB"
    return f"{mb:.1f} MB"


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _load_prompt_template() -> str:
    repo_root = Path(__file__).resolve().parents[2]
    prompt_file = repo_root / "prompts" / "analyze-packages.id.md"
    if prompt_file.exists():
        return prompt_file.read_text(encoding="utf-8")
    return (
        "Analisis daftar paket Android berikut. Klasifikasikan setiap paket ke "
        "KEEP_CRITICAL, KEEP_ESSENTIAL, DISABLE, UNINSTALL, atau REVIEW dalam format JSON."
    )


def build_ai_prompt(
    device_info: dict[str, str],
    snapshot: dict[str, Any],
    packages: list[PackageEntry],
    top_ram: list[dict[str, str]],
    protected_map: dict[str, str],
) -> str:
    """Bangun file prompt siap pakai untuk disalin ke AI apa pun."""
    template = _load_prompt_template()
    ram = snapshot.get("ram_kb", {})
    storage = snapshot.get("storage_data_kb", {})

    pkg_lines = []
    for p in packages:
        origin = "SYSTEM" if p.is_system else "USER"
        status = "ENABLED" if p.is_enabled else "DISABLED"
        guard = " [TERLINDUNGI]" if p.package in protected_map else ""
        pkg_lines.append(f"- `{p.package}` ({origin}, {status}){guard}")

    ram_lines = [
        f"- `{item['process']}`: {_kb_to_human(int(item['pss_kb']))}"
        for item in top_ram
    ]

    context_block = [
        "",
        "---",
        "",
        "## Data Perangkat Saat Ini",
        f"- Perangkat: {device_info.get('manufacturer', '')} {device_info.get('model', '')} (`{device_info.get('device', '')}`)",
        f"- Android: {device_info.get('android_version', '')} (SDK {device_info.get('sdk', '')})",
        f"- Total RAM: {_kb_to_human(ram.get('MemTotal'))} | Tersedia: {_kb_to_human(ram.get('MemAvailable'))}",
        f"- Penyimpanan `/data`: Total {_kb_to_human(storage.get('total_kb'))} | Terpakai {_kb_to_human(storage.get('used_kb'))} | Sisa {_kb_to_human(storage.get('available_kb'))}",
        f"- Total Paket Terpasang: {len(packages)}",
        "",
        "### Proses Teratas Pemakan RAM",
        *(ram_lines or ["- (tidak tersedia)"]),
        "",
        "### Daftar Paket Terpasang",
        *pkg_lines,
        "",
    ]
    return template.rstrip() + "\n" + "\n".join(context_block)


def cmd_doctor(args: argparse.Namespace) -> int:
    """Cek ketersediaan ADB, koneksi HP, USB Debugging, RAM, dan penyimpanan."""
    adb_path = ensure_adb_installed()
    print(f"[OK] ADB ditemukan: {adb_path}")

    devices = list_devices()
    if not devices:
        print("[!] Tidak ada HP terhubung.")
        print("    Pastikan kabel USB terpasang dan USB Debugging di HP sudah aktif.")
        return 1

    print(f"[OK] Perangkat terdeteksi ({len(devices)}):")
    for dev in devices:
        print(f"    - {dev.serial} [{dev.state}] {dev.description}")

    serial = resolve_target_serial(args.serial)
    info = get_device_info(serial)
    snap = get_ram_and_storage_snapshot(serial)
    ram = snap.get("ram_kb", {})
    storage = snap.get("storage_data_kb", {})

    print("\nInformasi Perangkat Aktif:")
    print(f"  Model       : {info.get('manufacturer')} {info.get('model')} ({info.get('device')})")
    print(f"  Android     : {info.get('android_version')} (SDK {info.get('sdk')})")
    print(f"  RAM         : {_kb_to_human(ram.get('MemAvailable'))} tersedia / {_kb_to_human(ram.get('MemTotal'))} total")
    print(
        f"  Storage     : {_kb_to_human(storage.get('available_kb'))} sisa / "
        f"{_kb_to_human(storage.get('total_kb'))} total (/data)"
    )
    print("\n[SIAP] Jalankan `./fresh-adb scan` untuk memindai aplikasi.")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    """Pindai semua paket, snapshot RAM/storage, dan hasilkan ai_prompt.md."""
    serial = resolve_target_serial(args.serial)
    out_dir = Path(args.out) if args.out else Path("devices") / serial
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[*] Memindai perangkat {serial}...")
    info = get_device_info(serial)
    packages = list_packages(serial)
    snapshot = get_ram_and_storage_snapshot(serial)
    top_ram = get_top_ram_processes(serial, limit=25)
    active_imes = get_active_ime_packages(serial)
    active_launcher = get_active_launcher_package(serial)
    protected_map = build_protected_set(active_imes, active_launcher)

    baseline_data = {
        "captured_at": _now_iso(),
        "device": info,
        "snapshot": snapshot,
        "top_ram_processes": top_ram,
        "protected_packages": protected_map,
    }
    packages_data = {
        "captured_at": baseline_data["captured_at"],
        "device": info,
        "total_packages": len(packages),
        "packages": [
            {
                "package": p.package,
                "apk_path": p.apk_path,
                "is_system": p.is_system,
                "is_enabled": p.is_enabled,
                "protected": p.package in protected_map,
                "protected_reason": protected_map.get(p.package, ""),
            }
            for p in packages
        ],
    }

    (out_dir / "baseline.json").write_text(
        json.dumps(baseline_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (out_dir / "packages.json").write_text(
        json.dumps(packages_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    prompt_text = build_ai_prompt(info, snapshot, packages, top_ram, protected_map)
    (out_dir / "ai_prompt.md").write_text(prompt_text, encoding="utf-8")

    enabled_cnt = sum(1 for p in packages if p.is_enabled)
    disabled_cnt = len(packages) - enabled_cnt
    print(f"[OK] Total paket: {len(packages)} (aktif: {enabled_cnt}, nonaktif: {disabled_cnt})")
    print(f"[OK] Baseline   : {out_dir / 'baseline.json'}")
    print(f"[OK] Daftar App : {out_dir / 'packages.json'}")
    print(f"[OK] AI Prompt  : {out_dir / 'ai_prompt.md'}")
    print("\nLangkah berikutnya:")
    print(f"  1. Buka `{out_dir / 'ai_prompt.md'}` dan kirim ke AI pilihanmu (atau ke agent di repo ini).")
    print(f"  2. Simpan output JSON dari AI ke `{out_dir / 'debloat-plan.json'}`.")
    print(f"  3. Simulasikan dulu dengan: `./fresh-adb apply {out_dir / 'debloat-plan.json'} --dry-run`")
    return 0


def load_plan(plan_path: Path) -> list[dict[str, Any]]:
    """Baca dan validasi struktur dasar `debloat-plan.json`."""
    raw = json.loads(plan_path.read_text(encoding="utf-8"))
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError("Format plan tidak valid: harus berupa list atau objek dengan field 'items'.")
    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict) or "package" not in item or "action" not in item:
            raise ValueError(f"Item ke-{idx} tidak memiliki field wajib 'package' dan 'action'.")
        action = str(item["action"]).upper().strip()
        if action not in VALID_ACTIONS:
            raise ValueError(f"Aksi '{action}' pada paket '{item['package']}' tidak dikenal.")
        normalized.append(
            {
                "package": str(item["package"]).strip(),
                "action": action,
                "reason": str(item.get("reason", "")).strip(),
                "risk_level": str(item.get("risk_level", "")).strip(),
            }
        )
    return normalized


def _write_restore_files(
    out_dir: Path,
    serial: str,
    actions_taken: list[dict[str, Any]],
) -> tuple[Path, Path]:
    manifest_path = out_dir / "restore-manifest.json"
    script_path = out_dir / "restore.sh"

    manifest = {
        "created_at": _now_iso(),
        "serial": serial,
        "entries": actions_taken,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "#!/usr/bin/env bash",
        "set -e",
        f"# Script rollback otomatis untuk perangkat {serial}",
        "",
    ]
    for entry in actions_taken:
        pkg = entry["package"]
        if entry["action"] == "DISABLE":
            lines.append(f"adb -s {serial} shell pm enable {pkg}")
        elif entry["action"] == "UNINSTALL":
            lines.append(f"adb -s {serial} shell cmd package install-existing {pkg} || true")
    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script_path.chmod(0o755)
    return manifest_path, script_path


def _format_diff_report(
    before: dict[str, Any],
    after: dict[str, Any],
    applied: list[dict[str, Any]],
    blocked: list[dict[str, Any]],
    failed: list[dict[str, Any]],
) -> str:
    b_ram = before.get("ram_kb", {})
    a_ram = after.get("ram_kb", {})
    b_sto = before.get("storage_data_kb", {})
    a_sto = after.get("storage_data_kb", {})

    b_avail_ram = b_ram.get("MemAvailable")
    a_avail_ram = a_ram.get("MemAvailable")
    b_free_sto = b_sto.get("available_kb")
    a_free_sto = a_sto.get("available_kb")

    ram_delta = (
        f"{(a_avail_ram - b_avail_ram) / 1024:+.1f} MB"
        if isinstance(b_avail_ram, int) and isinstance(a_avail_ram, int)
        else "-"
    )
    sto_delta = (
        f"{(a_free_sto - b_free_sto) / 1024:+.1f} MB"
        if isinstance(b_free_sto, int) and isinstance(a_free_sto, int)
        else "-"
    )

    lines = [
        "# Laporan Fresh Android ADB",
        "",
        f"- Waktu: {_now_iso()}",
        f"- Berhasil dieksekusi: {len(applied)} paket",
        f"- Diblokir proteksi keamanan: {len(blocked)} paket",
        f"- Gagal dieksekusi: {len(failed)} paket",
        "",
        "## Perbandingan RAM & Penyimpanan (`/data`)",
        f"- RAM Tersedia: {_kb_to_human(b_avail_ram)} -> {_kb_to_human(a_avail_ram)} ({ram_delta})",
        f"- Storage Sisa: {_kb_to_human(b_free_sto)} -> {_kb_to_human(a_free_sto)} ({sto_delta})",
        "",
    ]
    if applied:
        lines.append("## Paket yang Diproses")
        for item in applied:
            lines.append(f"- `{item['package']}` -> **{item['action']}** ({item.get('reason', '')})")
        lines.append("")
    if blocked:
        lines.append("## Paket Diblokir oleh Proteksi")
        for item in blocked:
            lines.append(f"- `{item['package']}`: {item['block_reason']}")
        lines.append("")
    if failed:
        lines.append("## Paket Gagal Diproses")
        for item in failed:
            lines.append(f"- `{item['package']}`: {item['error']}")
        lines.append("")
    return "\n".join(lines)


def cmd_apply(args: argparse.Namespace) -> int:
    """Eksekusi `debloat-plan.json` dengan proteksi keamanan dan rollback manifest."""
    plan_path = Path(args.plan)
    if not plan_path.exists():
        print(f"[ERROR] File plan tidak ditemukan: {plan_path}", file=sys.stderr)
        return 1

    items = load_plan(plan_path)
    targets = [it for it in items if it["action"] in MUTATING_ACTIONS]
    if not targets:
        print("[INFO] Tidak ada paket dengan aksi DISABLE atau UNINSTALL di file plan.")
        return 0

    serial = resolve_target_serial(args.serial)
    active_imes = get_active_ime_packages(serial)
    active_launcher = get_active_launcher_package(serial)
    protected_map = build_protected_set(active_imes, active_launcher)

    installed_map = {p.package: p for p in list_packages(serial)}
    executable: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []

    for item in targets:
        pkg = item["package"]
        if pkg not in installed_map:
            continue
        safety = check_package_safety(pkg, protected_map)
        if safety.is_protected and not args.force:
            blocked.append({**item, "block_reason": safety.reason})
            continue
        executable.append({**item, "was_system": installed_map[pkg].is_system})

    print(f"[*] Target perangkat : {serial}")
    print(f"[*] Akan diproses    : {len(executable)} paket")
    print(f"[*] Diblokir aman    : {len(blocked)} paket")

    for b in blocked:
        print(f"    [BLOCKED] {b['package']} -> {b['block_reason']}")

    if args.dry_run:
        print("\n[DRY-RUN] Tidak ada perubahan yang dijalankan ke HP:")
        for item in executable:
            pkg = item["package"]
            if item["action"] == "DISABLE":
                cmd_preview = f"pm disable-user --user 0 {pkg}"
            else:
                k_flag = "-k " if args.keep_data else ""
                cmd_preview = f"pm uninstall {k_flag}--user 0 {pkg}"
            print(f"  - {item['action']:9s} {pkg}  ({cmd_preview})")
        return 0

    if not executable:
        print("[INFO] Tidak ada paket yang aman untuk dieksekusi.")
        return 0

    before_snap = get_ram_and_storage_snapshot(serial)
    out_dir = plan_path.parent
    applied: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for item in executable:
        pkg = item["package"]
        action = item["action"]
        if action == "DISABLE":
            shell_cmd = f"pm disable-user --user 0 {pkg}"
        else:
            k_flag = "-k " if args.keep_data else ""
            shell_cmd = f"pm uninstall {k_flag}--user 0 {pkg}"

        try:
            out = run_shell(shell_cmd, serial=serial, timeout=30)
            print(f"  [OK] {action:9s} {pkg} -> {out}")
            applied.append(item)
        except AdbError as exc:
            print(f"  [FAIL] {action:9s} {pkg} -> {exc}")
            failed.append({**item, "error": str(exc)})

    after_snap = get_ram_and_storage_snapshot(serial)
    manifest_path, script_path = _write_restore_files(out_dir, serial, applied)
    report_text = _format_diff_report(before_snap, after_snap, applied, blocked, failed)
    report_path = out_dir / "report.md"
    report_path.write_text(report_text, encoding="utf-8")

    print(f"\n[OK] Manifest rollback : {manifest_path}")
    print(f"[OK] Script rollback   : {script_path}")
    print(f"[OK] Laporan lengkap   : {report_path}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    """Kembalikan paket dari `restore-manifest.json`."""
    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        print(f"[ERROR] File manifest tidak ditemukan: {manifest_path}", file=sys.stderr)
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("entries", [])
    if args.pkg:
        entries = [e for e in entries if e.get("package") == args.pkg]
        if not entries:
            print(f"[INFO] Paket '{args.pkg}' tidak ada di dalam manifest.")
            return 0

    serial = resolve_target_serial(args.serial or manifest.get("serial"))
    print(f"[*] Mengembalikan {len(entries)} paket di perangkat {serial}...")

    for entry in entries:
        pkg = entry["package"]
        action = entry["action"]
        cmd = (
            f"pm enable {pkg}"
            if action == "DISABLE"
            else f"cmd package install-existing {pkg}"
        )
        try:
            out = run_shell(cmd, serial=serial, timeout=30)
            print(f"  [OK] {pkg} -> {out}")
        except AdbError as exc:
            print(f"  [FAIL] {pkg} -> {exc}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fresh-adb",
        description="Toolkit ADB + AI untuk membersihkan bloatware Android secara aman.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--serial", help="Serial perangkat ADB (opsional jika hanya 1 HP).")

    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Cek koneksi ADB, USB Debugging, RAM, dan storage.")
    p_doc.set_defaults(func=cmd_doctor)

    p_scan = sub.add_parser("scan", help="Scan aplikasi terpasang dan buat ai_prompt.md.")
    p_scan.add_argument("--out", help="Folder output (default: devices/<serial>).")
    p_scan.set_defaults(func=cmd_scan)

    p_apply = sub.add_parser("apply", help="Terapkan debloat-plan.json ke perangkat.")
    p_apply.add_argument("plan", help="Path ke file debloat-plan.json.")
    p_apply.add_argument("--dry-run", action="store_true", help="Simulasi tanpa mengubah HP.")
    p_apply.add_argument(
        "--keep-data",
        action="store_true",
        help="Tambahkan flag -k saat uninstall agar data aplikasi tetap disimpan.",
    )
    p_apply.add_argument(
        "--force",
        action="store_true",
        help="Abaikan daftar proteksi keamanan (tidak disarankan).",
    )
    p_apply.set_defaults(func=cmd_apply)

    p_res = sub.add_parser("restore", help="Kembalikan aplikasi dari restore-manifest.json.")
    p_res.add_argument("manifest", help="Path ke file restore-manifest.json.")
    p_res.add_argument("--pkg", help="Kembalikan hanya satu package tertentu.")
    p_res.set_defaults(func=cmd_restore)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except AdbError as exc:
        print(f"[ADB ERROR] {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"[INPUT ERROR] {exc}", file=sys.stderr)
        return 1
