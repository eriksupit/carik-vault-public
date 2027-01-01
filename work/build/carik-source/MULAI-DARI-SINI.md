---
title: Mulai dari Sini - Panduan Cepat Carik Vault
date: 2026-11-23
updated: 2026-12-21
type: guide
status: active
tags:
  - panduan
  - mulai-dari-sini
  - carik-vault
---

# Mulai dari Sini

Untuk mencoba satu skill, buka folder utama vault di Codex Desktop, ketik `$guided-goal`, lalu pilih **Project**. Di tab Code Claude Desktop, minta `harness-aware fit`, periksa dan setujui salinan lokal, lalu buka sesi baru dan ketik `/guided-goal`. Di Claude Cowork, hanya pemilik yang boleh mengunggah ZIP plugin melalui **Plugins → Add → Upload plugin**. Di ChatGPT Work, gunakan Codex Desktop atau minta AI membaca `.agents/skills/guided-goal/SKILL.md` dan mengikuti langkahnya.

Selamat datang di **Carik Vault**. Folder ini menyimpan bahan, catatan, konsep, dan hasil kerja Anda dalam format teks terbuka supaya tetap rapi, tahan lama, dan dapat dibaca oleh berbagai aplikasi AI.

**Fungsi Carik.** Carik punya dua fungsi:

- **Knowledge Work:** Carik dipakai untuk riset, menulis, mengolah dokumen, menjadi otak kedua (*second brain*) pengguna untuk menganalisis, dan tugas administratif profesional lintas bidang pekerjaan, tanpa menulis kode. Sebagai otak kedua, Carik adalah kolaborator: pengguna tetap memegang kendali dan keputusan akhir, dan agen boleh mengambil kendali atau keputusan akhir hanya jika pengguna merestuinya.
- **Software Engineering:** Carik dipakai untuk membangun perangkat lunak: menulis kode, alat pengembang, dan mengatur agen. Fungsi ini mencakup seluruh Knowledge Work.

Paket ini menjalankan fungsi Knowledge Work (profil `public`). Software Engineering tersedia dalam paket Carik terpisah berprofil `app-build`.

## Langkah 0: Siapkan Folder Vault di Komputer Anda

Tempatkan dulu folder Carik Vault di lokasi yang aman sebelum membuka aplikasi AI.

1. **Ekstrak berkas ZIP yang Anda unduh.** Di Windows, klik kanan berkas `carik-vault-release.zip` lalu pilih **Extract All**. Di macOS, klik ganda berkas ZIP tersebut sampai muncul folder baru.
2. **Pindahkan folder ke lokasi tetap di luar `Downloads`.** Taruh di folder lokal di luar sinkronisasi awan, misalnya folder `carik-vault` langsung di bawah folder akun macOS (`/Users/<nama-anda>/carik-vault`) atau `C:\carik-vault` di Windows. Folder `Downloads` rawan terhapus saat Anda membersihkan komputer.
3. **Hindari folder sinkronisasi awan aktif.** Jangan menaruh vault di dalam iCloud Desktop/Documents, OneDrive, atau Google Drive Sync. Layanan sinkronisasi otomatis sering memicu konflik berkas ketika agen AI sedang membaca dan menulis. Untuk cadangan ke Google Drive, gunakan skill `backup-drive` yang membuat arsip ZIP secara terkendali.
4. **Kenali berkas `.md`.** Semua catatan di vault ini berformat teks biasa berekstensi `.md` (Markdown). Anda bisa membukanya langsung dengan **Notepad** di Windows atau **TextEdit** di macOS, atau cukup meminta agen AI membacakan dan merangkum isinya.

## 1. Mengenal 2 Zona Folder

Seluruh isi vault terbagi ke dalam dua zona supaya Anda tidak bingung saat membuka folder di Finder maupun File Explorer.

- **Zona Kerja Harian (tempat Anda beraktivitas):**
  - `MULAI-DARI-SINI.md` berisi panduan cepat ini.
  - `work/` menampung alur kerja utama dalam 5 laci berurutan: `inbox/` untuk bahan mentah dan masukan awal, `concept/` untuk kerangka dan konsep, `drafts/` untuk draf yang sedang disunting, `canon/` untuk hasil final yang sudah disetujui, serta `archive/` untuk salinan lama dan cadangan ZIP.
  - `notes/` menyimpan catatan lepas dan notulen rapat di `notes/meeting-minutes/` (subfolder ini dibuat otomatis oleh agen saat pertama kali membuat notulen).
  - `raw-kb/` menyimpan bahan referensi asli (seperti PDF, transkrip, atau dokumen sumber di `user-provided/` dan hasil riset agen di `agent-acquired/`) beserta daftarnya di `raw-kb/SOURCES.md`.
  - `handoff/` menyimpan berkas serah-terima untuk menyambung pekerjaan pada sesi berikutnya.
- **Zona Pendukung (referensi dan sistem di belakang layar):**
  - `docs/` berisi pedoman user lengkap: [Cara Kerja dan Diagnosis](docs/01-CARA-KERJA-DAN-DIAGNOSIS.md), [Panduan Harness Populer](docs/02-PANDUAN-HARNESS-POPULER.md), dan [Katalog 43 Skill](docs/03-KATALOG-SKILL-VAULT.md).
  - `writing-style/` berisi pedoman gaya penulisan prosa Bahasa Indonesia.
  - Berkas aturan di akar folder mencakup `AGENTS.md`, `WORKFLOW.md`, `SCOPE.md`, `README.md`, `CARIK-CHARTER.md`, `CREATIVE-LAW.md`, `CLAUDE.md`, serta `ATURAN-LOKAL.md` jika Anda membuat berkas aturan pribadi.
  - Folder teknis mencakup `.agents/`, `.obsidian/`, `.claude/`, `.codex/`, dan `scripts/`. Di macOS Finder, folder berawalan titik seperti `.agents/` dan `.obsidian/` tersembunyi secara bawaan (bila perlu ditampilkan, tekan `Command + Shift + .`). Di Windows File Explorer, folder berawalan titik tampil kasat mata karena Windows memakai atribut Hidden, bukan awalan titik. Anda tidak perlu membuka atau menyunting folder teknis itu secara manual karena agen AI yang membacanya.

## 2. Cara Membuka Vault di Aplikasi AI

Untuk mulai menulis dan melanjutkan sesi, Anda tidak perlu Python, Git, terminal atau Obsidian. Di Windows native gunakan teks saja, meski Python tersedia. WSL perlu diperiksa terpisah. Akses folder tidak membuktikan pengaman otomatis aktif. Lihat [syarat tiap kegiatan](docs/03-KATALOG-SKILL-VAULT.md#syarat-tiap-kegiatan). Pilih aplikasi AI yang mendukung akses folder lokal, hubungkan folder vault ini sebagai ruang kerja, lalu kirim kalimat pembuka berikut:

> "Baca AGENTS.md lalu jalankan /orient untuk menyiapkan vault baru ini."

Perintah `/orient` adalah satu pintu pengaturan awal saat pertama kali membuka vault: agen membaca 10 berkas aturan inti, memeriksa kesiapan aplikasi AI Anda lewat `harness-aware`, menanyakan identitas agen opsional (nama, bahasa percakapan bawaan, dan gaya sapaan singkat di `.agents/agent-identity.md` yang tetap aman saat pembaruan Carik), menawarkan pengisian `PERSONA-PEMILIK.md` yang bersifat opsional dan pribadi, lalu mencatat tanda selesai di `.agents/Context.md`.

- **ChatGPT Desktop (macOS dan Windows, per 2026-11-26):** ChatGPT versi web di browser tidak dapat membuka folder lokal. Gunakan aplikasi **ChatGPT Desktop**, hubungkan seluruh folder lokal vault ini sebagai ruang kerja, kirim kalimat pembuka di atas, lalu pastikan koneksi lewat Tes Koneksi 10 Detik di bawah. Pengujian langsung pada aplikasi ChatGPT Desktop belum dilakukan terpisah.
- **Claude Cowork (Desktop):** buka aplikasi Claude Desktop, hubungkan seluruh folder lokal vault ini sebagai ruang kerja Cowork, kirim kalimat pembuka di atas, lalu pastikan koneksi lewat Tes Koneksi 10 Detik.
- **Antigravity App:** buka seluruh folder lokal vault ini sebagai workspace di Antigravity App, lalu kirim kalimat pembuka di atas.
- **Aplikasi CLI dan editor kode:** jika Anda memakai Antigravity CLI (`agy`), Claude Code, Codex, OhMyPi/Pi (`omp`), Cursor, Windsurf, Kiro, Zed, atau DeepSeek Harness, buka folder vault ini sebagai direktori proyek dan gunakan kalimat pembuka yang sama.

## 3. Tes Koneksi 10 Detik

Pastikan aplikasi AI benar-benar terhubung ke seluruh folder vault, bukan sekadar menerima satu berkas tempelan.

- **SALAH:** mengunggah satu berkas (misalnya `AGENTS.md` saja) ke chat biasa. Dengan cara ini, agen tidak bisa membaca folder lain dan tidak bisa menyimpan perubahan ke komputer Anda.
- **BENAR:** menghubungkan seluruh folder vault sebagai workspace atau folder proyek.

Kirim kalimat uji cepat ini begitu folder terhubung:

> "Sebutkan daftar folder yang ada di dalam work/ sekarang."

Koneksi berhasil jika agen langsung menjawab lima nama folder yang tepat: `inbox`, `concept`, `drafts`, `canon`, dan `archive`. Jika agen berkata tidak dapat melihat folder atau justru menebak isinya, periksa kembali apakah folder vault sudah terpilih sebagai workspace.

> **Kebiasaan Wajib Harian**
> - **Tutup sesi dengan `closing`.** Sebelum mengakhiri obrolan panjang, katakan `"tutup sesi"` atau `"closing"` supaya agen merangkum posisi kerja dan menyiapkan berkas serah-terima.
> - **Lanjutkan sesi dengan `bootstrap`.** Saat membuka obrolan baru di hari berikutnya, katakan `"lanjutkan sesi"` atau `"bootstrap"` agar agen langsung menyambung dari posisi terakhir.
> - **Simpan aturan pribadi di `ATURAN-LOKAL.md`.** Jika Anda punya kebiasaan atau aturan kerja khusus, taruh di berkas `ATURAN-LOKAL.md` pada akar vault. Berkas ini tidak akan ditimpa saat Carik diperbarui.
> - **Jangan pernah menyimpan data rahasia di vault.** Dilarang menaruh kata sandi, PIN, nomor KTP, rekening atau kartu bank, serta *API key* di catatan mana pun di dalam folder vault.

## 4. Contoh Kalimat Pemicu Sehari-hari

Cukup ketik perintah dalam Bahasa Indonesia biasa. Agen akan membaca skill yang sesuai di `.agents/skills/` dan menjalankannya untuk Anda.

1. **Pengaturan awal vault baru (satu perintah):** `"/orient"` atau `"Pahami vault ini dan siapkan pengaturan awalnya."`
2. **Mulai kerja dan rumuskan tujuan:** `"Saya belum tahu mulai dari mana, bantu saya merumuskan tugas ini."`
3. **Pecah tugas rumit:** `"Pecah jadi langkah semua pekerjaan ini, lalu urutkan dari yang paling penting."`
4. **Buat notulen rapat:** `"Buat notulen dari catatan diskusi ini, pisahkan tegas keputusan final dan usulan yang masih pending."`
5. **Simpan fakta penting lintas sesi:** `"Tolong catat bahwa tenggat laporan kuartal adalah tanggal 25 setiap bulan, simpan sebagai fakta."`
6. **Baca dokumen PDF:** `"Daftarkan PDF saya. Periksa Python dan alat konversi dengan doctor. Kalau lolos, rangkum halaman yang berhasil dikonversi. Minta izin dan periksa alat OCR tersendiri untuk hasil pindai."`
7. **Buat laporan visual atau PDF siap cetak A4:** `"Buat laporan visual dari draf di work/drafts/ lalu jadikan PDF siap cetak A4."`
8. **Tutup sesi dan sambung sesi berikutnya:** `"Tutup sesi hari ini dan buat handoff."` Lalu pada sesi berikutnya: `"Lanjutkan sesi dari handoff terbaru."`
9. **Cadangkan vault ke Drive:** `"Cadangkan vault ini menjadi arsip ZIP supaya siap saya simpan ke Google Drive."`
10. **Periksa versi Carik:** `"Baca .agents/carik-release.json dan catatan rilis jika ada. Jika syarat pembaruan terpenuhi, tunjukkan pratinjau lalu tunggu persetujuan saya."` ZIP di `work/inbox/` hanya masukan. Tanpa Python dan program pembaruan terverifikasi di POSIX yang didukung, tunda pratinjau dan pembaruan. Jangan menyalin rilis baru di atas vault lama.

## 5. Persona Pemilik (Opsional)

Anda boleh menyimpan latar singkat tentang diri Anda di `PERSONA-PEMILIK.md` pada akar vault supaya agen tidak perlu Anda perkenalkan ulang setiap sesi. Vault baru tidak membawa berkas ini, dan pengisiannya boleh dilewati.

> Jika Anda memakai layanan AI online, isi catatan ini dikirim ke penyedia aplikasi saat agen membacanya pada awal setiap sesi. Penyedia dapat menyimpannya. Jangan masukkan data rahasia.

- **Syarat aktif.** Agen hanya membaca atau menawarkan berkas ini bila `.gitignore` di akar vault memuat baris `PERSONA-PEMILIK.md` dan baris `backup-*.zip`. Vault baru sudah memuat keduanya. Bila salah satu baris hilang atau `.gitignore` tidak terbaca, agen bekerja tanpa persona dan menjelaskan alasannya bila Anda memintanya.
- **Cara mengisi.** Jalankan `/owner-persona` atau katakan "Bantu saya mengisi persona pemilik" (lewat skill `owner-persona` di `.agents/skills/owner-persona/SKILL.md`). Agen menampilkan peringatan di atas sebelum bertanya, lalu menanyakan tiga hal yang boleh Anda lewati: "Anda ingin saya panggil apa?", "Pekerjaan atau kegiatan apa yang perlu saya pahami?", dan "Bagian mana yang baru Anda pelajari?" Contoh jawaban aman: "Rani", "mengajar matematika", dan "baru belajar anggaran". Agen hanya menyimpan ringkasan yang Anda setujui, paling besar 1 KiB. Bila vault memakai Git, agen atau Anda harus lebih dulu menjalankan `git check-ignore -v -- PERSONA-PEMILIK.md work/archive/backup-vault-contoh.zip` dari akar vault dan menunjukkan bahwa kedua jalur diabaikan; tanpa bukti itu agen tidak membuat berkasnya.
- **Membuka sesi.** Bila aplikasi Anda tidak membaca aturan vault dengan sendirinya, tetap kirim kalimat pembuka biasa: "Baca AGENTS.md lalu bantu saya memulai pekerjaan hari ini." Anda tidak perlu menyebut persona.
- **Mengubah atau menghapus.** Jalankan `/owner-persona` atau minta agen mengubah atau menghapus berkas ini kapan saja. Agen tidak membuat salinan baru. Penghapusan tidak menghapus isi dari cadangan lama atau riwayat yang mungkin disimpan layanan AI.
- **Hanya untuk vault pribadi.** Profil ini dipakai di vault milik satu orang. Bila Anda menerima vault dari orang lain, pindahkan dulu `PERSONA-PEMILIK.md` yang ikut terbawa keluar dari folder vault sebelum menghubungkannya ke aplikasi AI; Carik tidak menebak asal vault. Saat membagikan vault, buat salinan tanpa `PERSONA-PEMILIK.md` dan tanpa berkas `backup-*.zip`. Cadangan pribadi di Google Drive boleh memuat profil, tetapi jangan dibagikan.

## 6. Mulai Sekarang

Anda tidak perlu menyunting berkas `SCOPE.md` secara manual. Buka folder vault ini di aplikasi AI pilihan Anda, lalu kirim kalimat berikut:

> "Baca AGENTS.md, jalankan /orient untuk menyiapkan identitas agen dan lingkungan vault ini, lalu bantu saya mengisi SCOPE.md."

Untuk pendalaman lebih lanjut, baca tiga berkas pedoman user di folder `docs/`:

- [Cara Kerja Carik Vault dan Diagnosis Kendala](docs/01-CARA-KERJA-DAN-DIAGNOSIS.md)
- [Panduan Memakai Carik Vault di Harness Populer](docs/02-PANDUAN-HARNESS-POPULER.md)
- [Katalog Lengkap 43 Skill Carik Vault dan Cara Pakainya](docs/03-KATALOG-SKILL-VAULT.md)
