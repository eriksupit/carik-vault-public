---
title: "Metode Anti-Translationese untuk Prosa Indonesia"
aliases: ["Metode Anti-Translationese untuk Prosa Indonesia"]
date: 2026-07-22
updated: 2026-08-19
created: 2026-07-22T07:00:00+07:00
modified: 2026-08-19T00:05:00+07:00
type: how-to
axis: behavior
tags:
  - translationese
  - writing-style
  - terjemahan
  - sastra
  - keberterimaan
  - burstiness
  - ritme
  - arsitektur-informasi
  - genre-aware
  - meaning-first
  - pronomina
  - taksonomi-11-kategori
status: active
description: "Rasional, taksonomi diagnostik hierarkis, dan basis bukti linguistik untuk menyunting prosa Indonesia agar bebas translationese tanpa merusak makna, kausalitas, atau ragam alami."
sources:
  - "https://ejournal.usd.ac.id/index.php/ijels/article/download/815/60/2539"
  - "https://journal.lppmunindra.ac.id/index.php/Deiksis/article/view/1834"
  - "https://sastra.um.ac.id/wp-content/uploads/2014/02/2-Any-Budiarti-ok.pdf"
  - "https://www.academia.edu/79181073/Pengembangan_Model_Penilaian_Kualitas_Terjemahan"
  - "http://etd.repository.ugm.ac.id/penelitian/detail/178414"
  - "https://www.gramedia.com/literasi/kalimat-tidak-efektif/"
  - "https://www.academia.edu/95562673/"
  - "https://www.researchgate.net/publication/389386162"
  - "https://arxiv.org/abs/2511.12573"
  - "https://arxiv.org/pdf/2310.10076"
  - "https://www.textsight.ai/blog/sentence-length-variance/"
  - "https://quillbot.com/blog/ai-writing-tools/burstiness-and-perplexity/"
  - "Djenar, D. N. (2006). Patterns and variation in the use of personal pronouns in Indonesian news discourse."
  - "Steinhauer, H. (1992). On the Indonesian clitic -nya and its pronominal status."
  - "Li, Y. et al. (2023). Translationese in LLMs: Span-level analysis and polishing."
  - "Guo, Y. et al. (2024). Measuring English accent in multilingual LLM outputs."
---

# Metode Anti-Translationese untuk Prosa Indonesia

Rasional, basis bukti, dan taksonomi diagnostik hierarkis untuk menyunting prosa Indonesia agar bebas *translationese* — pola kalimat, idiom, penanda wacana, dan urutan gagasan yang secara sistematis menyerupai teks hasil mediasi bahasa sumber (terutama bahasa Inggris), bukan bahasa Indonesia yang sejak awal dikarang penutur asli.

Dokumen ini adalah **spesifikasi dan rasional teoretis**; kontrak workflow operasionalnya hidup di skill `id-prose` (`.agents/skills/id-prose/`).

Metode ini turunan dari diagnosis mekanisme di [[2026-07-16-translationese-sastrawi-bahasa-non-english]] dan rancangan empiris di `my-articles/llm-translationese-behavior.md`: model LLM memproses representasi di ruang laten yang didominasi bahasa Inggris, lalu merender ke bahasa Indonesia. Dalam kondisi default atau prompt sastra, model rentan mengaktifkan *template* generik bahasa sumber daripada konvensi autentik bahasa Indonesia.

---

## 1. Prinsip Pengatur: Makna Memimpin, Mesin Menjaga, Native Mengesahkan

Aturan mekanis mengoptimalkan **proksi** (jumlah kata, pengulangan token), bukan **makna**. Memaksa proksi secara membabi-buta merusak prosa (Hukum Goodhart): plafon panjang yang kaku menghasilkan kalimat pendek yang terputus rantai kausalitasnya, staccato, dan hampa. Skrip tidak dapat membaca apakah "dr" dan "dokter" adalah satu rujukan, atau apakah kalimat B masih mengalir logis dari A. Hanya nalar yang bisa memahami proposisi. Namun, nalar model pun rentan luput pada kalimat kepanjangan dan self-audit internal.

Karena itu, beban kerja dibagi menjadi tiga peran:

* **Agent (Memimpin) — Pemilik MAKNA**: Memahami proposisi, rantai kausal/temporal, dan relasi aktor; menjaga, menjembatani, dan merekonstruksi kalimat. Agent menggerakkan setiap keputusan suntingan.
* **Checker Script (Pembantu) — Penjaga PERMUKAAN & Telemetri (Class B Advisory)**: Menandai sinyal permukaan (lima kelas Kadensi Prosa, kandidat batas atas `≥26` kata atau `>20` naratif, `long-dominance`, `CV`, staircase, repeat-opener, kalke terdaftar) serta peringatan *review* (kepadatan kata fungsi, konstruksi *cleft*, kepadatan demonstrativa, verba gerak metaforis, pembuka kontras/tujuan, *framing colon*). Semua temuan skrip bersifat **Class B advisory** (selalu keluar `0` pada peringatan) — detektor asap, bukan perintah blokir.
* **Native Reader (Pengesah) — Validasi Akhir**: Mengesahkan kelayakan register dan ritme alami.

> **Makna mengalahkan metrik.** Semua tanda dari skrip (termasuk batas panjang) boleh di-override oleh agent dengan alasan berbasis makna. Status Exit-0 pada skrip hanyalah lantai minimal permukaan, bukan bukti bahwa penyuntingan telah selesai.

---

## 2. Empat Invarian yang Wajib Dijaga

Penyuntingan mengubah **gaya dan struktur interferensi**, tanpa pernah merusak empat hal berikut:

1. **Fakta**: Entitas, tanggal, angka, kutipan, urutan peristiwa, dan sitasi identik (diverifikasi via `fact_diff.py`).
2. **Peta Makna**: Proposisi utuh + rantai sebab-akibat + relasi aktor + derajat kepastian (*hedging*). Mengurangi panjang tidak boleh membuang informasi atau mengubah klaim probabilitas menjadi kepastian mutlak.
3. **Ritme Fraktal**: Kurva tempo pada lima skala (intra-kalimat, antar-kalimat, intra-paragraf, antar-paragraf, dan busur wacana keseluruhan).
4. **Arsitektur Informasi**: Pesan berkembang dari yang sudah diketahui (*given*) menuju informasi baru (*new*) melalui pengungkapan progresif (*progressive disclosure*).

---

## 3. Kadensi Prosa 5 Kelas & Gerbang Genre (Heuristik Advisory)

Panjang kalimat adalah **heuristik operasional berbasis fungsi** di bawah prinsip **Kadensi Prosa (*Prose Cadence*)**, bukan kuota keras:

* **Lima kelas fungsional:** `1–2 kata` (**ekspresif**), `3–5 kata` (**pendek**), `6–10 kata` (**menengah**), `11–15 kata` (**panjang**), dan `16–25 kata` (**eksplanasi** — kehilangan makna/syarat bila dipotong). Kalimat `≥26 kata` ditandai sebagai kandidat tinjau batas atas (`OVER`).
* **Pencampuran intra-paragraf:** hindari deretan kalimat seragam di kelas `11–15` dan `16–25` (termasuk paragraf pendek 2–3 kalimat) agar *CV* tidak datar dan pembaca tidak kehabisan napas.
* **Gerbang genre:**
  * **Naratif / Adegan / Aksi** $\rightarrow$ Utamakan $\le 20$ kata (sinyal tinjau `>20`). Penyakit utamanya adalah over-elaborasi sastrawi dan metafora abstrak; kalimat ramping dan tindakan konkret adalah obatnya.
  * **Ekspositoris / Sinopsis / Analitis** $\rightarrow$ Rentang eksplanasi hingga `25` kata (`≥26` kandidat tinjau). Klausa subordinatif (`yang`, aposisi berkoma, `ketika`, `sehingga`, `sedangkan`) adalah **alat asli bahasa Indonesia** untuk kepadatan dan kohesi konseptual. Jangan memenggal kalimat subordinatif bersih menjadi fragmen kopula pendek yang kaku. Tunduk pada [[prose-writing-style]] sebagai lapisan otoritatif.

---

## 4. Taksonomi Diagnostik Hierarkis (11 Kategori dalam 3 Tier Diperkokoh)

Taksonomi sebelas kategori dari `my-articles/llm-translationese-behavior.md` distrukturkan secara hierarkis ke dalam tiga tier operasional (L1, L2, L3) dengan penajaman morfosintaksis dan tuturan lisan:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                   TAKSONOMI DIAGNOSTIK ANTI-TRANSLATIONESE v4               │
├─────────────────────────────────────────────────────────────────────────────┤
│ TIER L1: LEKSIKAL, KOLOKASI, KATA FUNGSI & TUTURAN LISAN                    │
│   ├── CALQUE: Idiom beku terjemahan harfiah ("pada akhir hari" -> intinya)   │
│   ├── NONNATIVE-COLLOCATION: Pasangan kata artifisial ("legitimasi regional")│
│   ├── ANGLO-LITERARY-METAPHOR: Template sastra sumber ("sejarah menyaksikan")│
│   ├── FUNCTION-WORD-CARRYOVER: Paket preposisi boros ("dalam kaitannya dgn")│
│   ├── PRAGMATIC-DIALOGUE-CALQUE: Kalke percakapan/sulih suara ("dengar kawan")│
│   └── ASPECT-PLEONASM: Pleonasme aspek beruntun ("telah selesai", "sedang") │
├─────────────────────────────────────────────────────────────────────────────┤
│ TIER L2: SINTAKSIS, VALENSI, DIATESIS & STRUKTUR INFORMASI                  │
│   ├── AGENTIVE-PASSIVE-CALQUE: Pasif "di- oleh P1/P2" -> Pasif Tipe 2       │
│   ├── APPLICATIVE-VALENCY: Preposisi parasitik verba ("membahas tentang")   │
│   ├── ABSTRACT-SUBJECT: Subjek abstrak diberi agensi aktif manusia tak wajar│
│   ├── EXCESSIVE-NOMINALIZATION: Penumpukan kata benda tindakan beku         │
│   ├── SOURCE-SYNTAX-CARRYOVER: Kerangka klausa / modifier mengekor Inggris  │
│   └── SOURCE-INFORMATION-STRUCTURE: Konstruksi focus/cleft mekanis           │
├─────────────────────────────────────────────────────────────────────────────┤
│ TIER L3: WACANA, REFERENSI & ASIMETRI PRONOMINA-ANIMASI                     │
│   ├── SOURCE-DISCOURSE-PATTERN: Kisi konektor penanda wacana kaku/berulang   │
│   ├── SOURCE-REFERENCE-MAPPING: Obral penanda "sebuah" / "tersebut" mekanis  │
│   └── SOURCE-PRONOUN/ANIMACY: Pemetaan "it" -> "dia/ia" pada benda/sistem;   │
│        (Aturan: Tandai dia/ia nonmanusia; lindungi dia/ia insani & klitik nya)│
└─────────────────────────────────────────────────────────────────────────────┘
```

### Tabel Rincian Pola Diagnostik

| Tier | Kategori | Target Audit | Pola Translationese | Versi Native Indonesia |
|---|---|---|---|---|
| **L1** | `CALQUE` | Idiom/verba gerak metaforis beku | *Dia membuat jalannya ke pintu.* / *Banyak orang datang ke AI.* | *Dia berjalan ke pintu.* / *Banyak orang memakai AI.* |
| **L1** | `NONNATIVE-COLLOCATION` | Pasangan kata modern janggal | *Ongkos perbaikan ini adalah 2 file.* | *Perbaikan ini mengubah 2 file.* |
| **L1** | `ANGLO-LITERARY-METAPHOR` | Template citraan generik abstrak | *Kemerdekaan menemukan suaranya.* | *Rakyat menyuarakan kemerdekaan.* |
| **L1** | `FUNCTION-WORD-CARRYOVER` | Paket kata fungsi/preposisi | *dalam rangka untuk mencapai...* | *untuk mencapai...* |
| **L1** | `PRAGMATIC-DIALOGUE-CALQUE` | Kalke percakapan/sulih suara | *Jangan main-main denganku, kawan.* | *Jangan cari gara-gara.* |
| **L1** | `ASPECT-PLEONASM` | Tumpukan penanda aspek | *Proyek ini telah selesai dikerjakan.* | *Proyek ini selesai dikerjakan.* |
| **L2** | `AGENTIVE-PASSIVE-CALQUE` | Pasif agen P1/P2 asing | *Laporan telah disusun oleh saya.* | *Laporan sudah saya susun.* |
| **L2** | `APPLICATIVE-VALENCY` | Preposisi verba transitif | *Buku ini membahas tentang AI.* | *Buku ini membahas AI.* |
| **L2** | `ABSTRACT-SUBJECT` | Agensi aktif pada nomina abstrak | *Pengumuman itu menciptakan kepanikan.* | *Setelah pengumuman itu, warga panik.* |
| **L2** | `EXCESSIVE-NOMINALIZATION` | Tindakan dibekukan jadi nomina | *Pelaksanaan pembacaan menjadi penanda...* | *Soekarno membacakan..., lalu... dimulai.* |
| **L2** | `SOURCE-SYNTAX-CARRYOVER` | Struktur klausa mengekor sumber | *Dengan teks di tangannya, dia berdiri...* | *Dia membawa teks itu lalu berdiri...* |
| **L2** | `SOURCE-INFO-STRUCTURE` | Fokus cleft mekanis | *Apa yang membuat X penting adalah Y.* | *X penting karena Y.* |
| **L3** | `SOURCE-DISCOURSE-PATTERN` | Kisi transisi buatan | *Selain itu... Sementara itu... Di sisi lain...* | Biarkan kohesi logis mengalir alami |
| **L3** | `SOURCE-REFERENCE-MAPPING` | Pemetaan artikel/demonstrativa | *sebuah keputusan... keputusan tersebut...* | *keputusan itu...* atau tanpa artikel |
| **L3** | `SOURCE-PRONOUN/ANIMACY` | Pronomina persona pada nonmanusia | *Sistem membaca data. Dia mengirim hasil.* | *Sistem membaca data, lalu mengirim hasil.* |

---

## 5. Sistem Pronomina, Animasi, dan Antropomorfisme (Djenar 2006; Steinhauer 1992)

Perbedaan mendasar antara tipologi bahasa Inggris dan Indonesia pada pronomina:
1. **Bahasa Inggris** memiliki pronomina netral-nonmanusia berproduktivitas tinggi (*it*).
2. **Bahasa Indonesia** tidak memiliki padanan langsung satu kata untuk *it*. Pronomina `ia` dan `dia` secara inheren membawa fitur semantis [+insani / human] (Djenar, 2006).

Maka, pemetaan `English it` $\rightarrow$ `Indonesian dia/ia` pada referen nonmanusia (*dokumen, algoritma, sistem, organisasi*) adalah **kesalahan terjemahan struktural**.

### Peta Strategi Rujukan Nonmanusia yang Sah

```
ANTESEDEN NONMANUSIA
        │
        ├── Zero anaphora / Pelesapan subjek (Klausa serial)
        │   Sistem membaca data, lalu mengirimkan hasil.
        │
        ├── Pengulangan Nomina (Repeat NP)
        │   Sistem membaca data. Sistem kemudian memprosesnya.
        │
        ├── Restrukturisasi Pasif / Keadaan
        │   Setelah data dibaca, hasil dikirimkan.
        │
        ├── Demonstrativa wajar (jika deiktik nyata)
        │   Hal ini / Dokumen itu
        │
        └── Klitik -nya (Sah untuk manusia maupun benda - Steinhauer 1992)
            Mesin rusak karena motornya terlalu panas.
```

### Heuristik Audit Pronomina
* **Prosa Literal/Ekspositoris**: Wajib menandai `dia/ia` yang beranteseden nonmanusia.
* **Klitik `-nya`**: Dilarang melarang atau menghapus `-nya` hanya karena merujuk pada benda/nonmanusia.
* **Preservasi Manusia & Sastra**: `ia` dan `dia` adalah sah untuk manusia di seluruh genre, serta tokoh fabel fiksi.

---

## 6. Arsitektur Siklus Penyuntingan 9 Langkah (`id-prose`)

Kontrak operasional aktif berjalan melalui **siklus 9 langkah `id-prose`** (`.agents/skills/id-prose/SKILL.md`), 100% bebas-Python sebagai jalur utama dengan skrip pembantu Class B opsional (*fail-open*):

```mermaid
flowchart TD
    S1[Langkah 1: Kunci Mode, Baseline & Register Semiformal-Kolokial] --> S2[Langkah 2: Peta Makna D02, Snapshot Baseline & Asersi Regresi]
    S2 --> S3[Langkah 3: Browsing Oracle Berarah Tandingan & Aman Privasi]
    S3 --> S4[Langkah 4: Catat Pasangan Pola ke notes/korpus-id-prose/ + Readback]
    S4 --> S5[Langkah 5: Rekonstruksi Kohesif vs Baseline Tetap]
    S5 --> S6[Langkah 6: Cold Review, Counterfactual D03-D04, Diff & Skrip Class B Opsional]
    S6 --> S7{Langkah 7: Sudah Sempurna?}
    S7 -- Cacat terperbaiki --> S3
    S7 -- Maks 3 putaran tanpa bukti baru --> STALLED[STALLED]
    S7 -- Bersih --> S8[Langkah 8: 5 Gerbang Kualitatif G1-G5]
    S8 --> S9[Langkah 9: Serahkan Teks Final + Jejak + Belajar Bertingkat]
```

* **Langkah 1–2 (Baseline & Diagnosis):** Mengunci mode tugas, *fixed baseline* (`D01`), register default **semiformal-kolokial**, peta makna tingkat pernyataan (`D02`), *baseline snapshot* (sebaran 5 kelas Kadensi Prosa, `CV`, kalke/AI-tell, pengulangan dekat, jembatan kalimat/paragraf), dan daftar *regression assertion* per temuan.
* **Langkah 3–4 (Oracle & Korpus):** Menelusuri penggunaan Indonesia autentik secara aman privasi dengan *contrary search* wajib untuk *span* pemicu, lalu mencatat pasangan **ditolak → dipakai + konteks + alasan** (Field 1–5) ke `notes/korpus-id-prose/<kategori>.md` (diindeks oleh `notes/korpus-id-prose/INDEX.md`) dengan verifikasi baca ulang sebelum menyunting.
* **Langkah 5–7 (Rekonstruksi, Uji Dua Lapis & Putaran):** Merekonstruksi kalimat ke sintaksis berterima Indonesia (cek logika tuturan S-P-O-K, elipsis/*zero anaphora*, inversi P-S, topikalisasi, Pasif Tipe 2), lalu menjalankan *blind/cold review*, uji *counterfactual* dua arah (`D03`–`D04`), perbandingan *before/after diff*, serta skrip pembantu opsional Class B (`check_sentences.py`, `prose_language_lint.py`, `fact_diff.py`, dan `scripts/prose_style_audit.py` bila tersedia). Setiap cacat yang dapat diperbaiki kembali ke Langkah 3 (bukan melompat ke Langkah 5), dibatasi maksimal 3 putaran buntu (`STALLED`).
* **Langkah 8–9 (Gerbang G1–G5 & Belajar Bertingkat):** Menilai lima gerbang kualitatif (`G1 Content` s.d. `G5 Process`), menyerahkan teks final beserta jejak ringkas, serta menyalurkan pembelajaran berulang lewat arsitektur *bounded context* tiga lapis: *deterministic offload* (`universal-calques.txt` / `frasa-terlarang.txt`), korpus berkategori (`notes/korpus-id-prose/`), dan konsolidasi berplafon menuju pembaruan `SKILL.md` atas persetujuan pemilik.

---

## 7. Cross-Harness Governance

Spesifikasi dan skill ini dirancang portabel dan dapat dieksekusi lintas runtime CLI maupun desktop tanpa bergantung pada direktori global atau Python:
* Sumber kanonis skill berada di `.agents/skills/id-prose/` beserta `references/` dan `scripts/` (opsional, Class B *fail-open*).
* Pedoman lokal di `writing-style/` dan korpus di `notes/korpus-id-prose/` berstatus milik pengguna (`protected_user_paths`), sehingga pembaruan rilis hulu tidak menimpa kustomisasi lokal vault anak.
