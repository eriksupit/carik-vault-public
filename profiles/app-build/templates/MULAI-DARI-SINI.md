---
title: Mulai dari Sini — Panduan Proyek {{PROJECT_NAME}}
date: {{DATE}}
updated: {{DATE}}
type: guide
status: active
tags:
  - carik-vault
  - app-build
  - panduan
---

# Mulai dari Sini — Panduan Proyek **{{PROJECT_NAME}}**

Vault ini disiapkan untuk pengembangan perangkat lunak deterministik (`app-build`) di bawah tata kelola **Carik Charter**.

## Tiga Langkah Memulai

1. **Rumuskan Masalah (`work/research/intake.md`):**
   Catat masalah yang ingin diselesaikan, target pengguna, kriteria keberhasilan, dan batasan teknis di `work/research/intake.md`.
2. **Susun & Setujui Desain (`docs/design/`):**
   Minta agen menyusun dokumen desain di `docs/design/YYYY-MM-DD-<slug>.md` beserta alternatif dan satu rekomendasi. Setujui desain tersebut sebelum membuat rencana implementasi.
3. **Rencanakan, Bangun, dan Verifikasi (`work/implementation-plan/` → `work/build/` → `work/verification/`):**
   Pecah desain menjadi tugas-tugas terukur dengan verifikasi deterministik, bangun kode sumber di `work/build/`, dan catat bukti pengujian di `work/verification/`.

## Persona Pemilik (Opsional)

Anda boleh menyimpan latar singkat tentang diri Anda di `PERSONA-PEMILIK.md` pada akar vault supaya agen tidak perlu Anda perkenalkan ulang setiap sesi. Vault baru tidak membawa berkas ini, dan pengisiannya boleh dilewati.

> Jika Anda memakai layanan AI online, isi catatan ini dikirim ke penyedia aplikasi saat agen membacanya pada awal setiap sesi. Penyedia dapat menyimpannya. Jangan masukkan data rahasia.

- **Syarat aktif.** Agen hanya membaca atau menawarkan berkas ini bila `.gitignore` di akar vault memuat baris `PERSONA-PEMILIK.md` dan baris `backup-*.zip`. Vault baru sudah memuat keduanya. Bila salah satu baris hilang atau `.gitignore` tidak terbaca, agen bekerja tanpa persona dan menjelaskan alasannya bila Anda memintanya.
- **Cara mengisi.** Katakan "Bantu saya mengisi persona pemilik." Agen menampilkan peringatan di atas sebelum bertanya, lalu menanyakan tiga hal yang boleh Anda lewati: "Anda ingin saya panggil apa?", "Pekerjaan atau kegiatan apa yang perlu saya pahami?", dan "Bagian mana yang baru Anda pelajari?" Contoh jawaban aman: "Rani", "mengajar matematika", dan "baru belajar anggaran". Agen hanya menyimpan ringkasan yang Anda setujui, paling besar 1 KiB. Bila vault memakai Git, agen atau Anda harus lebih dulu menjalankan `git check-ignore -v -- PERSONA-PEMILIK.md work/archive/backup-vault-contoh.zip` dari akar vault dan menunjukkan bahwa kedua jalur diabaikan; tanpa bukti itu agen tidak membuat berkasnya.
- **Membuka sesi.** Bila aplikasi Anda tidak membaca aturan vault dengan sendirinya, tetap kirim kalimat pembuka biasa: "Baca AGENTS.md lalu bantu saya memulai pekerjaan hari ini." Anda tidak perlu menyebut persona.
- **Mengubah atau menghapus.** Minta agen mengubah atau menghapus berkas ini kapan saja. Agen tidak membuat salinan baru. Penghapusan tidak menghapus isi dari cadangan lama atau riwayat yang mungkin disimpan layanan AI.
- **Hanya untuk vault pribadi.** Profil ini dipakai di vault milik satu orang. Bila Anda menerima vault dari orang lain, pindahkan dulu `PERSONA-PEMILIK.md` yang ikut terbawa keluar dari folder vault sebelum menghubungkannya ke aplikasi AI; Carik tidak menebak asal vault. Saat membagikan vault, buat salinan tanpa `PERSONA-PEMILIK.md` dan tanpa berkas `backup-*.zip`. Cadangan pribadi di Google Drive boleh memuat profil, tetapi jangan dibagikan.
