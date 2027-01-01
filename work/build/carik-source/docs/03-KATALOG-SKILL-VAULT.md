---
title: Katalog Lengkap 43 Skill Carik Vault dan Cara Pakainya
date: 2026-11-26
updated: 2026-12-05
type: guide
status: active
tags:
  - panduan-user
  - katalog-skill
  - carik-vault
---

# Katalog Lengkap 43 Skill Carik Vault dan Cara Pakainya

Cara memanggil skill bergantung pada aplikasi. Di Codex Desktop, ketik `$guided-goal` dan pilih **Project**. Di Claude Code Desktop, minta `harness-aware fit`, setujui salinan lokal setelah memeriksanya, lalu coba `/guided-goal` di sesi baru. Di Claude Cowork, pemilik dapat mengunggah ZIP plugin lewat **Plugins → Add → Upload plugin**. Di ChatGPT Work, gunakan Codex Desktop atau minta AI membaca `.agents/skills/guided-goal/SKILL.md` secara langsung. Lihat panduan aplikasi untuk langkah lengkap.

Carik menyediakan 43 skill. Pembagian 40 panduan berbasis teks dan 3 panduan yang memerlukan alat lokal (`pdf-read`, `pdf-ocr`, `pane-management`) hanya menggambarkan alur utama. Misalnya, Anda bisa memeriksa versi Carik lewat teks, tetapi perlu alat untuk membuat pratinjau pembaruan.

## Syarat tiap kegiatan

| Kegiatan | Yang perlu diperiksa sebelum mulai |
| --- | --- |
| Membuka vault, `/orient`, membaca, menulis dan melanjutkan sesi | Cukup akses berkas sesuai kegiatan. Tidak perlu Python, Git, terminal atau Obsidian. Di Windows native gunakan teks saja, sekalipun Python tersedia. Periksa WSL sebagai lingkungan terpisah. |
| Diskusi, presentasi dan dasbor | Agen perlu izin membaca dan menulis berkas teks. Gunakan peramban untuk membuka atau mencetak HTML. Alat daftar tugas tidak wajib. |
| Delegasi | Tier 2 perlu persetujuan dan alat untuk memulai, memantau, mengarahkan serta menghentikan agen. Tanpa itu, jalankan peran bergiliran. Tier 1 perlu izin, macOS Herdr CLI, Python, `jq`, `sandbox-exec` dan pembatasan oleh Reference Monitor yang terbukti berjalan. |
| Memeriksa versi | Baca `.agents/carik-release.json` dan `CHANGELOG.md` bila tersedia. ZIP v1.3.1 tidak memuat riwayat perubahan. Laporkan kekosongan itu atau gunakan catatan rilis dari pemilik. ZIP di `work/inbox/` hanya bahan masukan, seperti rilis GitHub yang diizinkan. |
| Memperbarui | Bahkan pratinjau perlu lingkungan POSIX yang didukung, Python yang bisa dijalankan dan program pembaruan yang sudah diverifikasi keasliannya. Vault Git juga perlu Git yang berfungsi. Periksa sumber, versi, perubahan dan pengecualian. Terapkan hanya dengan persetujuan atas pratinjau itu, `--plan-digest` yang cocok dan cadangan. Jika syarat belum lengkap, laporkan versi dan tunda. Jangan menimpa vault secara manual. |
| Membaca PDF | Daftarkan sumber dahulu. Perlu Python, hasil lulus `pdf_ingest.py doctor`, `pdf2md` yang berfungsi, `pdf-inspector` 0.1.8 yang diverifikasi lewat Cargo dan dukungan opsi CLI yang diperlukan. `pdftotext` dari Poppler hanya cadangan ekstraksi. |
| OCR | Untuk `ocr_required` atau `partial_extraction`, minta izin. Perlu Python, pemeriksaan `doctor` OCR yang lulus, `pdftotext`, `pdftoppm`, Tesseract dan data bahasa yang sesuai. Laporkan alat yang kurang tanpa memasangnya. Jangan mengaku berhasil atau mengutip halaman yang belum dikonversi. |
| `id-prose` | Tinjau manual dahulu. Alat Python bawaan Kelas B (`check_sentences.py --count`, `prose_language_lint.py --rules-only=<ban-list.txt>`, `fact_diff.py`) hanya membantu penilaian. Tinjauan manual tidak membuktikan hasil hitung mesin. |
| Pengaman otomatis | Aplikasi harus mendukung peristiwa yang sesuai, memercayai proyek dan bisa menjalankan pengaman. Pastikan panggilan dan pemblokiran benar-benar terjadi. Python atau konfigurasi saja tidak cukup. Aturan teks tetap berlaku dan penolakan tidak boleh dilewati. |

**Saat berpindah dari v1.3.1:** Hook lama bisa berjalan sebelum pemeriksaan. Mulai di sesi POSIX yang sudah dipastikan aman atau tetap di aplikasi teks tanpa hook. Bandingkan seluruh berkas `.agents/hooks.json`, `.claude/settings.json` dan `.codex/hooks.json` dengan rilis lama yang terverifikasi, meski Git bersih. Hentikan jika ada penyesuaian yang belum ditinjau, perubahan tertunda, tautan atau kepemilikan yang tidak jelas. Pembaruan mengganti berkas utuh. Berkas yang dilindungi lewat `.agents/update-protect.txt` dan dilewati belum berpindah. `fit` tidak mengganti perintah lama. Periksa cadangan dan isi berkas sesudahnya, muat ulang aplikasi dan uji pemblokiran. Nomor versi tidak membuktikan pengaman aktif.

Setiap skill di bawah diberi satu dari tiga label tingkat pakai:

- **`[Harian]`:** skill yang paling sering Anda picu langsung dalam pekerjaan sehari-hari.
- **`[Berkala]`:** skill yang Anda picu saat menghadapi kebutuhan khusus seperti mengolah PDF, membuat diagram, mencadangkan vault, atau memperbarui Carik.
- **`[Otomatis / Koreksi Agen]`:** skill disiplin penalaran dan pencatatan yang umumnya dijalankan agen di latar belakang, atau Anda picu saat ingin mengoreksi ketelitian agen.

## Kelompok 1: Kerja Harian (15 Skill)

### 1. `guided-goal` `[Harian]`
- **Fungsi:** Mewawancarai Anda satu pertanyaan per giliran untuk mengubah ide yang masih kabur menjadi tujuan kerja yang terukur tanpa langsung menulis berkas.
- **Kapan dipakai:** Saat Anda baru mulai dan belum yakin harus mengerjakan apa lebih dulu.
- **Contoh kalimat pemicu:** `"Saya belum tahu mulai dari mana, bantu saya merumuskan tugas ini."`

### 2. `browsing` `[Harian]`
- **Fungsi:** Mencari informasi di web lewat 3 jalur bertahap sesuai kemampuan harness: (1) alat browser bawaan harness bila aktif, (2) jalur kolaboratif bersama user yang membuka URL di browsernya lalu menyalin teks relevan atau menyimpan berkas ke `raw-kb/user-provided/`, atau (3) skrip bantu CLI opsional saat `python3` tersedia. Hasil riset diringkas ke `notes/` dan sumber dicatat ke `raw-kb/SOURCES.md`.
- **Kapan dipakai:** Saat Anda butuh data terbaru dari situs web resmi, artikel, atau dokumen daring.
- **Contoh kalimat pemicu:** `"Cari data terbaru soal regulasi ini di browser, lalu simpan ringkasan dan sumbernya."`

### 3. `split-task` `[Harian]`
- **Fungsi:** Memecah permintaan besar atau rumit menjadi daftar langkah kecil yang berurutan dan mudah dicentang.
- **Kapan dipakai:** Saat sebuah pekerjaan terasa menumpuk dan perlu dipecah menjadi urutan kerja yang jelas.
- **Contoh kalimat pemicu:** `"Pecah jadi langkah semua pekerjaan ini, lalu urutkan dari yang paling penting."`

### 4. `notulen` `[Harian]`
- **Fungsi:** Menyusun catatan rapat terstruktur di `notes/meeting-minutes/YYYY-MM-DD--<topik>.md` yang memisahkan tegas keputusan final dari usulan tertunda.
- **Kapan dipakai:** Setelah rapat, diskusi tim, atau wawancara selesai.
- **Contoh kalimat pemicu:** `"Buat notulen dari catatan diskusi ini, pisahkan keputusan final dan usulan yang masih pending."`

### 5. `remember` `[Harian]`
- **Fungsi:** Menyimpan satu fakta atau preferensi jangka panjang yang bersumber ke `.agents/memory/` dan memperbarui indeks `.agents/Memory.md`.
- **Kapan dipakai:** Saat ada tanggal tetap, keputusan, nama kontak, atau aturan kerja yang wajib diingat lintas sesi.
- **Contoh kalimat pemicu:** `"Tolong catat bahwa tenggat laporan bulanan jatuh setiap tanggal 25, simpan sebagai fakta."`

### 6. `show-visual` `[Berkala]`
- **Fungsi:** Mengubah catatan, analisis, atau laporan vault menjadi satu berkas `.html` rapi yang siap dibuka di browser secara offline dan siap cetak A4.
- **Kapan dipakai:** Saat hasil kerja teks perlu tampil bersih dan nyaman dibaca oleh atasan, klien, atau tim.
- **Contoh kalimat pemicu:** `"Buat laporan visual dari draf di work/drafts/ agar enak dibaca di browser."`

### 7. `backup-drive` `[Berkala]`
- **Fungsi:** Membuat satu arsip cadangan `.zip` dari vault untuk diunggah ke Google Drive. Penyaringan otomatis berkas sensitif (`.env*`, kredensial, cache) dan penyimpanan otomatis ke `work/archive/` hanya berjalan pada jalur CLI opsional. Pada kompresi manual lewat Finder atau File Explorer tidak ada penyaringan otomatis, sehingga user wajib memastikan tidak menaruh data rahasia di dalam vault.
- **Kapan dipakai:** Setiap selesai tonggak kerja penting atau secara rutin mingguan.
- **Contoh kalimat pemicu:** `"Cadangkan vault ini menjadi arsip ZIP yang siap saya unggah ke Google Drive."`

### 8. `create-carik-skill` `[Berkala]`
- **Fungsi:** Memandu Anda lewat wawancara singkat untuk merancang, menulis, dan menguji skill lokal baru sesuai kebutuhan pribadi Anda.
- **Kapan dipakai:** Saat Anda punya pekerjaan berulang (seperti format laporan rutin atau daftar cek khusus) dan ingin agen selalu mengikuti pola yang sama.
- **Contoh kalimat pemicu:** `"Buat skill baru untuk membantu saya menyusun rekap pengeluaran bulanan."`

### 9. `update-carik` `[Berkala]`
- **Fungsi:** Memeriksa versi lewat teks. Untuk pratinjau dan penerapan, ikuti syarat pembaruan di atas.
- **Kapan dipakai:** Saat versi baru Carik Vault dirilis.
- **Contoh kalimat pemicu:** `"Periksa versi dan syarat pembaruan. Jika terpenuhi, tunjukkan pratinjau dan tunggu persetujuan saya."`

### 10. `owner-persona` `[Berkala]`
- **Fungsi:** Membuat, mengubah, atau menghapus profil opsional `PERSONA-PEMILIK.md` di akar vault lewat wawancara satu pertanyaan per giliran dengan pagar privasi, batas ukuran 1 KiB, dan verifikasi `.gitignore` (100% bebas-Python).
- **Kapan dipakai:** Saat Anda ingin mengenalkan latar singkat Anda kepada agen di vault pribadi, memperbarui isinya, atau menghapusnya langsung di tempat.
- **Contoh kalimat pemicu:** `"/owner-persona"`, `"Isi persona pemilik"`, `"Ubah persona pemilik"`, atau `"Hapus persona pemilik"`.

### 11. `incident` `[Berkala]`
- **Fungsi:** Mencatat kesalahan yang berulang sebagai aturan kerja. Agen menanyakan kapan kesalahan muncul, tindakan apa yang harus diambil, dan bagaimana hasilnya diperiksa. Setelah Anda setuju, agen menyimpan aturan di `.agents/incidents/INC-NNNN-*.md` dan memperbarui daftar aktif di `.agents/Incidents.md`. Anda juga bisa meminta agen meninjau atau menutup insiden.
- **Kapan dipakai:** Saat agen mengulangi kesalahan dan Anda ingin sesi berikutnya mengikuti aturan yang sudah disepakati.
- **Contoh kalimat pemicu:** `"/incident"` atau `"Catat insiden: agen meninjau draf sebelum memastikan berkas mana yang saya maksud."`
- **Batas pengaman:** Pencatatan dan pembacaan aturan tidak memerlukan Python atau terminal. Di aplikasi tanpa hook, agen membaca aturan sebagai teks dan tidak ada pemblokiran otomatis. Di CLI atau editor yang menjalankan hook `PreToolUse` dengan Python, pemblokiran hanya berlaku jika panggilan alat cocok dengan kondisi teknis perintah atau jalur yang telah Anda setujui. Catatan teks biasa tidak memblokir tindakan.

### 12. `harness-aware` `[Berkala]`
- **Fungsi:** Agen mengenali aplikasi yang aktif dan membaca satu kartu referensi tanpa mengubah berkas. Mode `harness-aware fit` memeriksa sembilan aspek kecocokan, lalu meminta persetujuanmu untuk setiap perubahan lokal, termasuk catatan di `.agents/harness/<host>.md`. Kedua mode bisa berjalan tanpa Python.
- **Kapan dipakai:** Saat memulai sesi atau berganti aplikasi. Gunakan `fit` jika ingin memeriksa dan menyesuaikan vault dengan aplikasi itu.
- **Contoh kalimat pemicu:** `"Cek harness: aplikasi apa ini?"` atau `"Jalankan harness-aware fit dan tunjukkan usulan perubahannya."`

### 13. `discuss` `[Harian]`
- **Fungsi:** Mencatat pilihan, alasan, dan perubahan pendapat sejak awal diskusi di `.agents/sessions/YYYY-MM-DD--<topik>-scratchpad.md`. Di akhir diskusi, agen merumuskan tujuan dan cara memeriksa hasilnya.
- **Kapan dipakai:** Saat Anda ingin menimbang beberapa gagasan. Izin mencatat belum berarti izin menjalankan keputusan.
- **Contoh kalimat pemicu:** "Mari kita bahas pilihan jadwal pelatihan."

### 14. `create-presentation` `[Harian]`
- **Fungsi:** Menyusun slide beserta sumbernya dalam satu berkas `work/drafts/YYYY-MM-DD--<topik>-presentation.html` yang bisa Anda buka tanpa internet.
- **Kapan dipakai:** Saat Anda perlu memaparkan gagasan, bukan membagikan laporan. Setujui kerangka, tampilan, dan lokasi berkas sebelum agen menulis. Periksa pratinjau sebelum menyimpan PDF.
- **Contoh kalimat pemicu:** "Buat presentasi untuk rapat pengurus."

### 15. `task-dashboard` `[Harian]`
- **Fungsi:** Menampilkan tujuan, status pekerjaan, bukti, dan riwayat perubahan di `.agents/sessions/YYYY-MM-DD--<id-sesi>-task-dashboard.html`.
- **Kapan dipakai:** Minta tampilan ini setelah menyetujui tujuan sesi. Agen memperbarui berkas saat ada perkembangan. Tekan **Reload** di peramban untuk melihatnya. Untuk menyimpan daftar tugas, gunakan `split-task`.
- **Contoh kalimat pemicu:** "Tampilkan perkembangan pekerjaan sesi ini di dasbor."

## Kelompok 2: Tuas Penalaran Inti (5 Skill)

### 16. `clarify` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Menghentikan penulisan berkas ketika ada kalimat rancu, konteks kurang, atau tafsir ganda, lalu mengajukan pertanyaan penentu sebelum bertindak.
- **Kapan dipakai:** Saat Anda ingin memastikan agen tidak menebak-nebak instruksi yang masih belum lengkap.
- **Contoh kalimat pemicu:** `"Jangan menebak, klarifikasi dulu bagian yang masih rancu sebelum mulai menulis."`

### 17. `brave` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Mendorong agen menuntaskan pekerjaan berulang kali hingga syarat selesai terpenuhi tanpa jalan pintas atau tambalan setengah jadi, mengelompokkan hambatan (mandiri, eksternal, atau khusus pemilik dengan eskalasi 4 bagian), serta menyinkronkan `### Adaptive TODO` yang disetujui.
- **Kapan dipakai:** Saat tugas bertahap mulai melebar atau perlu beberapa putaran hingga syarat selesai benar-benar tuntas.
- **Contoh kalimat pemicu:** `"Kerjakan sampai tuntas tanpa jalan pintas sampai seluruh bagiannya selesai."` atau `"Jangan berhenti sampai syarat selesai terpenuhi."`

### 18. `confidence` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Memastikan agen hanya menyampaikan klaim atau rencana substantif berdasarkan rubrik bukti primer yang terverifikasi (berhenti dan menyebut celah bila tak ada cek sah yang tersisa).
- **Kapan dipakai:** Saat Anda ingin menguji apakah angka, fakta, atau kesimpulan agen benar-benar ditopang bukti.
- **Contoh kalimat pemicu:** `"Kamu yakin dengan angka ini? Cek lagi datanya dari berkas sumber."`

### 19. `recommend` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Menyaring pilihan lewat perbandingan kelebihan, risiko, dan kecocokan, lalu menutup pada satu rekomendasi terbaik tanpa melempar menu opsi yang membingungkan.
- **Kapan dipakai:** Saat Anda punya dua atau lebih pilihan dan butuh satu keputusan terbaik beserta alasannya.
- **Contoh kalimat pemicu:** `"Dari dua pendekatan ini, pilihkan yang terbaik dan jelaskan alasannya."`

### 20. `simplify` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Memilih perubahan atau struktur paling sederhana yang tetap lengkap tanpa membuang syarat penting maupun verifikasi.
- **Kapan dipakai:** Saat rancangan, dokumen, atau alur yang disusun agen terasa terlalu rumit.
- **Contoh kalimat pemicu:** `"Jangan bikin ribet, sederhanakan strukturnya supaya lebih ringkas."`

## Kelompok 3: Integritas dan Eksekusi (3 Skill)

### 21. `anti-sycophancy` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Mencegah agen asal mengiyakan pendapat Anda; agen wajib memeriksa bukti primer dan berani menyanggah bila ada premis yang keliru.
- **Kapan dipakai:** Saat Anda ingin masukan jujur atas gagasan, rencana, atau draf Anda.
- **Contoh kalimat pemicu:** `"Jangan asal setuju, cek dulu buktinya dan beri penilaian jujur atas rencana ini."`

### 22. `define-goal` `[Harian]`
- **Fungsi:** Merumuskan blok `## Goal Contract` di awal percakapan (plus `### Adaptive TODO` terpisah bila butuh 3 langkah atau lebih) berisi tujuan, syarat selesai, cara evaluasi, dan hal di luar cakupan sebelum pekerjaan dimulai.
- **Kapan dipakai:** Sebelum memulai tugas besar atau multi-langkah agar arah kerja tidak melenceng.
- **Contoh kalimat pemicu:** `"Tentukan goal dulu sebelum kita mulai menulis laporan ini."`

### 23. `debate` `[Berkala]`
- **Fungsi:** Menggelar evaluasi multi-perspektif dengan sudut pandang kritis (red-team) untuk menguji keputusan strategis atau memecah kebuntuan setelah kesalahan berulang.
- **Kapan dipakai:** Saat menghadapi keputusan berisiko tinggi atau ketika dua kali perbaikan tetap gagal.
- **Contoh kalimat pemicu:** `"Gelar forum debat untuk menguji rencana ini dari berbagai sudut pandang."`

## Kelompok 4: Kontinuitas Sesi Bebas-Python (6 Skill)

### 24. `bootstrap` `[Harian]`
- **Fungsi:** Melanjutkan sesi kerja dari pasangan berkas serah-terima terbaru di `handoff/`, `SCOPE.md`, `.agents/Memory.md`, dan catatan log terbaru.
- **Kapan dipakai:** Setiap kali membuka obrolan baru untuk menyambung pekerjaan sebelumnya.
- **Contoh kalimat pemicu:** `"Lanjutkan sesi dari handoff terbaru."`

### 25. `closing` `[Harian]`
- **Fungsi:** Menutup sesi kerja dengan rapi: menulis rekap sesi ke `notes/`, memperbarui fakta di `.agents/Memory.md`, mencatat log sesi, menyegarkan `SCOPE.md` bila berubah, dan membuat `handoff` bila pekerjaan masih berlanjut.
- **Kapan dipakai:** Setiap selesai sesi kerja panjang atau sebelum berpindah hari.
- **Contoh kalimat pemicu:** `"Tutup sesi hari ini dan siapkan catatan untuk dilanjut besok."`

### 26. `handoff` `[Berkala]`
- **Fungsi:** Membuat pasangan berkas serah-terima (`HANDOFF-*.md` dan `INITIAL-PROMPT-*.txt`) di folder `handoff/` tanpa bergantung pada Python.
- **Kapan dipakai:** Saat Anda ingin khusus membuat paket serah-terima untuk obrolan baru atau berpindah aplikasi AI.
- **Contoh kalimat pemicu:** `"Buat handoff agar pekerjaan ini bisa saya sambung di sesi berikutnya."`

### 27. `session-log` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Mencatat peristiwa penting dan posisi kerja di `.agents/Context.md` serta koreksi dan pelajaran di `.agents/Lessons.md`.
- **Kapan dipakai:** Saat agen mulai melenceng dari jalur atau ketika Anda ingin menyegarkan konteks sesi.
- **Contoh kalimat pemicu:** `"Refresh konteks dari log sesi terbaru agar kita kembali ke jalur."`

### 28. `orient` `[Otomatis / Koreksi Agen]`
- **Fungsi:** Menjalankan pengaturan awal terpadu 5 tugas pada kontak pertama atau saat `/orient` dipanggil: membaca 10 berkas aturan inti (43 skill publik dan alur 5 folder), memeriksa lingkungan aplikasi AI lewat `harness-aware`, mengatur identitas agen opsional di `.agents/agent-identity.md`, menjalankan `owner-persona` opsional secara aman, dan mencatat status ringkas di `.agents/Context.md`.
- **Kapan dipakai:** Otomatis pada obrolan perdana di vault baru, atau saat Anda berpindah aplikasi AI, memperbarui Carik, atau ingin meninjau ulang pengaturan awal vault.
- **Contoh kalimat pemicu:** `"/orient"` atau `"Pahami vault ini dulu lewat orientasi awal."`

### 29. `scratchpad` `[Harian]`
- **Fungsi:** Menjaga catatan diskusi hidup di `.agents/sessions/YYYY-MM-DD--<topik>-scratchpad.md` ketika obrolan eksploratif meluas.
- **Kapan dipakai:** Saat diskusi sudah berjalan beberapa putaran dan memunculkan beberapa keputusan yang saling berkaitan.
- **Contoh kalimat pemicu:** `"Catat poin obrolan dan keputusan kita sejauh ini ke scratchpad."`

## Kelompok 5: Bahasa Indonesia dan Format Terbuka (3 Skill)

### 30. `id-prose` `[Harian]`
- **Fungsi:** Meninjau secara manual dan merombak teks Bahasa Indonesia yang kaku, terasa seperti terjemahan Inggris, atau melanggar struktur S-P-O-K berdasarkan `writing-style/prose-writing-style.md`.
- **Kapan dipakai:** Saat draf laporan, artikel, atau surat masih terasa kaku dan butuh bahasa Indonesia yang mengalir alami.
- **Contoh kalimat pemicu:** `"Cek kalimat kaku dan bersihkan kalke pada draf ini agar bahasanya mengalir alami."`

### 31. `markdown` `[Berkala]`
- **Fungsi:** Membuat dan merapikan catatan Markdown bergaya Obsidian lengkap dengan frontmatter YAML, tautan antarcatatan (`[[...]]`), kotak sorotan (*callout*), dan tag.
- **Kapan dipakai:** Saat Anda ingin merapikan struktur dokumen panjang atau menyambungkan beberapa catatan terkait.
- **Contoh kalimat pemicu:** `"Rapikan catatan ini dengan format Markdown yang bersih dan tambahkan tautan antarcatatan."`

### 32. `canvas` `[Berkala]`
- **Fungsi:** Membuat dan menyunting peta konsep atau diagram visual berformat terbuka `.canvas` (JSON Canvas) dengan tata letak node yang rapi dan tidak tumpang tindih.
- **Kapan dipakai:** Saat Anda ingin memetakan alur kerja, struktur gagasan, atau hubungan antartopik secara visual.
- **Contoh kalimat pemicu:** `"Buat peta konsep format canvas dari kerangka proyek di work/concept/."`

## Kelompok 6: Media dan Dokumen (3 Skill)

### 33. `pdf-read` `[Berkala]`
- **Fungsi:** Mendaftarkan berkas PDF di `raw-kb/` ke `raw-kb/SOURCES.md` dan mengonversinya menjadi turunan teks Markdown sebelum isinya dibaca atau dikutip. Konversi hanya setelah `pdf_ingest.py doctor` lulus dan semua syarat PDF di atas terpenuhi.
- **Kapan dipakai:** Setiap kali Anda menaruh berkas PDF berbasis teks baru di `raw-kb/user-provided/` pada lingkungan yang memiliki `python3` dan alat PDF lokal.
- **Contoh kalimat pemicu:** `"Baca PDF yang baru saya taruh di raw-kb/user-provided/ lalu ubah ke Markdown."`

### 34. `pdf-ocr` `[Berkala]`
- **Fungsi:** Mengekstrak teks dari berkas PDF hasil pindai (gambar) yang mengembalikan status `ocr_required` atau `partial_extraction` dari `pdf-read` menjadi turunan Markdown bersumber. Ikuti syarat izin dan pemeriksaan alat OCR di atas.
- **Kapan dipakai:** Ketika berkas PDF di `raw-kb/` ternyata hasil scan gambar sehingga ditolak `pdf-read` dengan status `ocr_required` atau `partial_extraction`.
- **Contoh kalimat pemicu:** `"PDF ini hasil scan, tolong proses dengan OCR agar teksnya bisa dibaca."`

### 35. `make-pdf` `[Berkala]`
- **Fungsi:** Mengubah catatan atau laporan vault menjadi PDF siap cetak A4 dengan membuat halaman visual HTML lewat `show-visual` terlebih dahulu, lalu mengekspornya ke PDF setelah Anda setujui.
- **Kapan dipakai:** Saat hasil final di `work/drafts/` atau `work/canon/` siap dikirimkan atau dicetak sebagai dokumen PDF A4.
- **Contoh kalimat pemicu:** `"Jadikan laporan di work/canon/ ini sebagai PDF siap cetak A4."`

## Kelompok 7: Memahami dan Merumuskan Masalah (6 Skill)

### 36. `plain-language` `[Harian]`

Saat laporan penuh istilah teknis, minta penjelasan yang tetap memuat angka dan batasan penting: “Jelaskan dengan bahasa sederhana, tanpa jargon.”

### 37. `restate-goal` `[Harian]`

Sebelum agen mulai bekerja, cocokkan pemahamannya dengan maksud Anda: “Ulangi dengan bahasamu sendiri. Apa yang kamu tangkap?”

### 38. `catch-up` `[Harian]`

Setelah jeda, periksa hasil terbaru dan keputusan yang masih menunggu Anda: “Apa yang berubah sejak pesan saya tadi?”

### 39. `reframe-problem` `[Berkala]`

Jika rumusan masalah terlalu umum, minta agen membandingkannya dengan kasus serupa di bidang lain: “Bingkai ulang masalah ini. Cari padanan konsep yang lebih tepat.”

### 40. `sharpen-brief` `[Harian]`

Perjelas ukuran keberhasilan tanpa menambah pekerjaan: “Pertajam permintaan ini, perdalam tanpa melebar.”

### 41. `test-premise` `[Berkala]`

Jika beberapa cara gagal, periksa anggapan yang mendasari semuanya: “Kenapa gagal berulang? Uji premisnya.”

## Kelompok 8: Delegasi Non-Coding (2 Skill)

### 42. `subagents-management` `[Berkala]`
- **Fungsi:** Mengoordinasikan subagent bawaan aplikasi desktop/IDE (Antigravity Desktop/IDE, Claude Code CLI/tab Code secara *advisory-only*, ChatGPT Work `collaboration`, dan Orca Desktop) untuk riset dan tinjauan dokumen non-coding lewat roster yang disetujui pemilik, *Session Brief*, posisi awal independen, dan audit berkas menyeluruh tanpa Python maupun Git. Pada aplikasi yang tidak didukung (misalnya Claude Cowork atau ChatGPT Desktop standar), skill ini turun jujur ke alur berurutan Tier 3 (`enforcement_achieved = honor`, batas chat baru) tanpa mengklaim kerja multi-agen.
- **Kapan dipakai:** Saat tugas riset atau tinjauan dokumen perlu dibagi antara pemeriksa sumber dan penulis draf pada aplikasi desktop/IDE yang didukung.
- **Contoh kalimat pemicu:** `"Usulkan delegasi tim riset dan penyunting untuk memeriksa dokumen di raw-kb/ lalu menyusun draf di work/drafts/."`

### 43. `pane-management` `[Berkala]`
- **Fungsi:** Menjalankan tim *peer-brain* terisolasi OS (`sandbox-exec`) di macOS Herdr CLI (`omp`, `pi`, `agy`) untuk audit dokumen atau tinjauan kritis berisiko tinggi pada vault non-Git (`git_delivery: "none"`) maupun Git, dengan batas tulis terpisah dan persetujuan eksplisit pemilik sebelum peluncuran. Skill ini bersifat *Progressive Enhancement* opsional di macOS Herdr (butuh `sandbox-exec`, `python3`, `jq` dan Reference Monitor yang aktif); di luar macOS Herdr, skill mengarahkan ke `subagents-management` atau turun jujur ke alur berurutan Tier 3.
- **Kapan dipakai:** Saat Anda memakai macOS Herdr CLI dan membutuhkan tinjauan independen berisolasi OS untuk proposal hibah, laporan penting, atau dokumen kebijakan.
- **Contoh kalimat pemicu:** `"Siapkan pane untuk audit proposal di work/drafts/ terhadap sumber di raw-kb/."`

## 3 Alur Kerja Gabungan (Playbook Harian)

Ketiga rangkaian berikut memadukan beberapa skill sekaligus untuk pekerjaan nyata yang paling sering ditemui.

### Playbook 1: Olah PDF -> Draf -> Laporan PDF A4
1. Taruh berkas PDF rujukan di `raw-kb/user-provided/`, lalu kirim `"Baca PDF di raw-kb/user-provided/ dan rangkum poin pentingnya"` (`pdf-read`, atau `pdf-ocr` bila muncul status `ocr_required` atau `partial_extraction`). Langkah olah PDF lokal ini membutuhkan `python3` dan alat PDF lokal; jika pemeriksaan alat gagal, tunda konversi atau daftarkan transkrip dari pemilik sebagai sumber terpisah.
2. Minta agen menyusun draf di `work/drafts/` berdasarkan rangkuman tersebut, lalu haluskan bahasanya dengan `"Cek kalimat kaku dan rapikan draf ini"` (`id-prose`).
3. Setelah isi Anda setujui dan dipindah ke `work/canon/`, tutup dengan `"Buat laporan visual lalu jadikan PDF siap cetak A4"` (`show-visual` -> `make-pdf`).

### Playbook 2: Rapat -> Notulen -> Pecah Tugas
1. Tempel catatan kasar atau transkrip rapat di percakapan, lalu kirim `"Buat notulen rapat dan pisahkan keputusan final dari usulan pending"` (`notulen`).
2. Simpan tenggat atau kesepakatan penting yang muncul dengan `"Simpan tenggat dan keputusan ini sebagai fakta"` (`remember`).
3. Ubah keputusan final menjadi rencana eksekusi dengan `"Pecah keputusan rapat tadi jadi langkah kerja berurutan"` (`split-task`).

### Playbook 3: Tutup Sesi -> Sambung Besok
1. Menjelang selesai bekerja, kirim `"Tutup sesi hari ini dan siapkan handoff"` (`closing` yang mencakup `remember`, `session-log`, dan `handoff`).
2. Jika ada perubahan besar hari itu, tambahkan `"Cadangkan vault ini menjadi arsip ZIP"` (`backup-drive`).
3. Keesokan harinya di obrolan baru (atau di aplikasi AI lain), cukup kirim `"Lanjutkan sesi dari handoff terbaru"` (`bootstrap`) agar pekerjaan langsung tersambung dari titik terakhir.
