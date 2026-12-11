# SIC 8 — Environment Classifier

Proyek ini memakai ESP32, DHT11, dan LDR untuk mengirim data sensor lewat MQTT.
Nilai `light_level` adalah pembacaan ADC relatif (0–4095), bukan pengukuran lux
terkalibrasi. Classifier scikit-learn memprediksi `COOL`, `COMFORTABLE`, atau
`WARM`; hasilnya dikirim kembali ke ESP32 untuk mengendalikan LED/buzzer dan
ditampilkan di dashboard Streamlit. Pomodoro tetap berjalan sebagai fitur
terpisah.

Prediksi ini mengklasifikasikan kondisi lingkungan, bukan mengukur atau
mendiagnosis stres. Label dataset harus ditentukan manusia berdasarkan protokol
pengamatan yang konsisten, bukan dibuat dari ambang `if/else` pada firmware.

## 1. Persiapan komputer

Gunakan Python 3.12 atau versi stabil yang didukung oleh paket di
`requirements.txt`. Dari PowerShell, jalankan di folder proyek:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Jika PowerShell menolak aktivasi environment, panggil executable langsung:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. Siapkan ESP32

1. Isi `WIFI_SSID`, `WIFI_PASSWORD`, dan `TEAM_ID` langsung di bagian
   konfigurasi `main.py`. Gunakan Wi-Fi 2.4 GHz untuk ESP32.
2. `TEAM_ID` di `main.py` harus sama dengan `TEAM_ID` di `ml/config.py`;
   default keduanya adalah `cumihitam`. Broker ESP32 diatur oleh
   `MQTT_SERVER` dan `MQTT_PORT` di `main.py`; sesuaikan dengan broker yang
   dipakai layanan ML.
3. Hubungkan DHT11 ke GPIO 15, modul LDR `AO` ke ADC GPIO 34, tombol ke GPIO 4,
   LED ke GPIO 25/26/27 melalui resistor, dan buzzer ke GPIO 18. Hubungkan
   modul LDR `VCC` ke 3.3 V dan `GND` ke GND ESP32. Untuk modul LDR dengan pin
   `AO`, gunakan output analog modul; tidak perlu menambah resistor eksternal.
   Jika DHT11 tidak memiliki resistor pull-up, pasang sekitar 4.7–10 kΩ antara
   DATA dan 3.3 V.
4. Pastikan board sudah menjalankan MicroPython. Firmware ESP32 yang ada di
   folder hanya diperlukan jika board belum memiliki MicroPython.
5. Hubungkan ESP32 dengan kabel USB data dan cari nama port serialnya, misalnya
   `COM5`. Dari PowerShell:

```powershell
mpremote connect COM5 fs cp main.py :main.py
mpremote connect COM5 reset
mpremote connect COM5 repl
```

Ganti `COM5` dengan port board. Perintah `fs cp` hanya mengunggah `main.py`;
folder ML, dashboard, dataset, dan `.venv` tetap di komputer. Setelah reset,
`main.py` berjalan otomatis. REPL menampilkan log sensor, MQTT, dan status
prediksi. Komputer dan ESP32 harus bisa mengakses broker yang sama.
Firmware yang dipakai sebelumnya sudah memerlukan `umqtt.simple`; jika library
tersebut belum tersedia di board, pasang sekali dengan
`mpremote connect COM5 mip install umqtt.simple` saat board dapat mengakses
internet.

## 3. Kumpulkan dataset nyata

Jalankan collector terpisah untuk tiap sesi pengambilan. Ulangi setidaknya lima
sesi untuk masing-masing label, dengan kondisi dan waktu pengambilan yang
berbeda. Setiap sesi menghasilkan `session_id` tersendiri agar data dari sesi
yang sama tidak bocor sekaligus ke data train dan test. Pastikan kondisi
lingkungan benar-benar diubah dan label diberikan sesuai pengamatan manusia.
Contoh protokol: `COOL` = terasa sejuk, `COMFORTABLE` = terasa nyaman, `WARM` =
terasa hangat. Jangan memakai data simulasi untuk dataset final.

```powershell
python -m ml.collect_dataset --label COOL --count 10
python -m ml.collect_dataset --label COMFORTABLE --count 10
python -m ml.collect_dataset --label WARM --count 10
```

Jalankan perintah satu per satu sambil ESP32 aktif; ulangi setiap perintah lima
kali, sambil menjaga kondisi kelas yang sedang diambil. Totalnya minimal 150
sampel nyata. Collector menyimpan data ke `data/raw/sensor_samples.csv`.
Periksa distribusi dan label sebelum training.

## 4. Train dan evaluasi

```powershell
python -m ml.train_model
```

Program melakukan split train/test berstratifikasi, menampilkan accuracy,
precision, recall, F1-score, classification report dan confusion matrix, lalu
menyimpan model di `artifacts/environment_classifier.joblib`.

## 5. Jalankan inference dan dashboard

Buka dua terminal terpisah di folder proyek. Jalankan inference service di
terminal pertama:

```powershell
python -m ml.inference_service
```

Jalankan dashboard di terminal kedua:

```powershell
streamlit run dashboard/app.py
```

Dashboard live menampilkan pembacaan sensor, prediksi, confidence, dan grafik
historis. Pilih **Uji model manual** untuk menguji model tanpa MQTT; mode itu
hanya menerima nilai manual dan tidak mengirim perintah ke aktuator.

Jika memakai TEAM_ID lain, ubah nilainya di `main.py` dan `ml/config.py`.

Gunakan hanya TEAM_ID unik. Broker contoh bersifat publik dan koneksi MQTT
belum memakai TLS; jangan kirim kredensial atau data sensitif lewat topik itu.
Karena password Wi-Fi sekarang berada di `main.py`, jangan commit atau
membagikan file yang sudah diisi ke repository publik.

## 6. Validasi

Jalankan tes kontrak data:

```powershell
python -m unittest discover -s tests
```

Uji akhir bersama perangkat: ubah kondisi sensor, pastikan CSV berisi data
nyata dengan tiga label, jalankan inference, pastikan LED/buzzer merespons
kelas prediksi, dan pastikan dashboard memperbarui angka serta grafik.
Dokumentasikan wiring, skenario uji, metrik evaluasi, dan demo video 3–7 menit
sesuai panduan Stage 3.
