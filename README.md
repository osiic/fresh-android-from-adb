# fresh-android-from-adb

Toolkit **ADB + AI** berbahasa Indonesia untuk membersihkan HP Android tanpa root ("fresh Android") agar **RAM lebih lega** dan **penyimpanan lebih lapang**, sambil menjaga aplikasi penting dan komponen inti sistem tetap aman dari bootloop.

## Kenapa Pakai Ini?
- **Tanpa Root**: Bekerja melalui `adb shell` untuk `user 0`.
- **Siap Pakai dengan AI Mana Saja**: Perintah `scan` menghasilkan `ai_prompt.md` + `packages.json` yang tinggal disalin ke ChatGPT, Claude, Gemini, atau agent AI di repo ini.
- **Aman Secara Default**: Paket inti Android OS, **Google Play Services (`com.google.android.gms`)**, **Play Store (`com.android.vending`)**, **Keyboard aktif**, dan **Launcher aktif** otomatis dilindungi dari penghapusan.
- **Bisa Rollback 1 Perintah**: Setiap eksekusi otomatis membuat `restore-manifest.json` dan `restore.sh` untuk mengembalikan aplikasi jika dibutuhkan.

## Prasyarat
- **Python 3.10+** (tanpa install library tambahan)
- **ADB (`android-platform-tools`)**:
  - Ubuntu/Linux Mint/Debian: `sudo apt update && sudo apt install -y adb`
  - macOS (Homebrew): `brew install android-platform-tools`

---

## Cara Pakai (Langkah demi Langkah)

### 1. Aktifkan USB Debugging di HP
1. Buka **Settings (Pengaturan)** -> **About Phone (Tentang Ponsel)**.
2. Ketuk **Build Number** 7 kali sampai muncul pesan *Developer mode enabled*.
3. Masuk ke **Settings** -> **System** -> **Developer Options**.
4. Aktifkan **USB Debugging**.
5. Colokkan HP ke PC via kabel USB, lalu tekan **Allow / Izinkan** saat muncul popup *Allow USB debugging* di layar HP.

### 2. Cek Koneksi ADB & Kondisi Awal HP
```bash
./fresh-adb doctor
```
Perintah ini memastikan `adb` terbaca, HP terotorisasi, dan menampilkan model HP, versi Android, sisa RAM, serta sisa penyimpanan `/data`.

### 3. Scan Semua Aplikasi & Buat Prompt AI
```bash
./fresh-adb scan
```
Output akan tersimpan di `devices/<SERIAL>/`:
- `baseline.json` — snapshot RAM, proses teratas pemakan RAM, dan penyimpanan awal.
- `packages.json` — daftar lengkap aplikasi sistem & user beserta status aktif/nonaktif.
- `ai_prompt.md` — **prompt siap pakai** yang sudah berisi konteks HP + daftar aplikasi.

### 4. Analisis Aplikasi dengan AI
1. Buka `devices/<SERIAL>/ai_prompt.md` dan kirim isinya ke AI pilihanmu (atau minta langsung AI agent di repo ini untuk membacanya).
2. Tambahkan preferensi pribadimu kalau ada (misal: *"Saya butuh WhatsApp, BCA Mobile, dan Gojek; sisanya yang tidak penting bersihkan saja"*).
3. Simpan hasil JSON dari AI ke `devices/<SERIAL>/debloat-plan.json` (lihat contoh format di [examples/sample-plan.json](examples/sample-plan.json)).

### 5. Simulasi Dulu (`--dry-run`) Sebelum Eksekusi
```bash
./fresh-adb apply devices/<SERIAL>/debloat-plan.json --dry-run
```
Perintah ini **tidak mengubah apa pun** di HP—hanya menampilkan daftar paket yang akan di-`DISABLE` / `UNINSTALL` serta paket yang otomatis diblokir oleh proteksi keamanan.

### 6. Jalankan Pembersihan
```bash
./fresh-adb apply devices/<SERIAL>/debloat-plan.json
```
> Tambahkan `--keep-data` jika ingin menyimpan data aplikasi saat `uninstall`.

Setelah selesai, cek `devices/<SERIAL>/report.md` untuk melihat perbandingan **RAM & penyimpanan sebelum vs sesudah**.

### 7. Mengembalikan Aplikasi (Rollback)
Jika ada aplikasi yang ternyata masih dibutuhkan:
```bash
# Kembalikan 1 aplikasi tertentu
./fresh-adb restore devices/<SERIAL>/restore-manifest.json --pkg com.contoh.app

# Atau kembalikan semua aplikasi dari sesi tersebut
./fresh-adb restore devices/<SERIAL>/restore-manifest.json
```

---

## Struktur Proyek
- `fresh-adb` — CLI entrypoint utama
- `src/fresh_adb/` — modul inti (`adb.py`, `safety.py`, `cli.py`)
- `prompts/analyze-packages.id.md` — template prompt AI
- `examples/sample-plan.json` — contoh file rencana debloat
- `tests/` — unit test (`python3 -m unittest discover -s tests -v`)
