FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Tool biner (4 Des 2026): ffmpeg + Node.js 20 LTS + faster-whisper.
# python:3.11-slim TIDAK membawa curl/ca-certificates/gnupg — pasang dulu
# (dibutuhkan script setup nodesource), baru Node. Blender SENGAJA tidak
# dipasang (keputusan owner 3 Des 2026 masih menggantung).
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl ca-certificates gnupg fontconfig \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
# Browser lokal (3 Des 2026): Playwright + Chromium ARM64 untuk panel
# browser di chatroom. Chromium jalan sebagai root -> --no-sandbox dipakai
# saat launch (lihat app/browser_local.py). Browser disimpan di dalam
# image (/ms-playwright), BUKAN di volume — profil per akun yang persisten
# tinggal di /app/data/browser_profiles.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN python -m playwright install-deps chromium && python -m playwright install chromium
COPY . .
# Remotion karaoke (4 Des 2026): proyek + font kanon di-vendor ke image.
# node_modules TIDAK ikut konteks Docker (lihat .dockerignore) — install
# saat build. Font: Fredoka Bold/SemiBold + Baloo 2 Regular/Bold/ExtraBold
# (OFL, gratis) dari remotion-domang/fonts/ -> /usr/share/fonts.
COPY remotion-domang/fonts/*.ttf /usr/share/fonts/truetype/domang/
RUN fc-cache -f && fc-list | grep -i "fredoka" && fc-list | grep -i "baloo 2"
RUN cd /app/remotion-domang && npm ci --no-audit --no-fund
# Piper TTS (5 Des 2026, TEST — perintah owner): 9 model suara Inggris
# medium (~63 MB per file) dari rhasspy/piper-voices diunduh saat build
# ke /app/piper-voices/ — TIDAK masuk repo git supaya repo publik tidak
# membengkak; diunduh ulang tiap build dari HuggingFace (butuh jaringan
# saat build — sama seperti npm di atas). Satu model per karakter
# (pemetaan TES di app/vo.py PIPER_VOICES) — BUKAN voice terkunci Domang.
# KOREKSI 5 Des 2026: "lessac" yang dulu dipasang sebagai suara LAKI-LAKI
# ternyata PEREMPUAN (pembicara Catherine Byers, Blizzard 2013) — modelnya
# DIHAPUS dari daftar ini dan pemetaannya dibangun ulang dari pengukuran
# nada (median F0, YIN + autokorelasi, dari sampel resmi piper-samples):
# laki-laki joe 93 / norman 102 / john 114 / mike 120 / bryce 129 Hz,
# sam 147 Hz (suara non-biner by design — androgini, untuk Ganesha bayi);
# perempuan kathleen 147 / amy 187 / hifi_tts_92 207 Hz. Model
# multi-speaker (arctic, libritts, vctk, dsb.) TIDAK dipakai — kode tidak
# punya dukungan --speaker. Lisensi: CC0/domain publik kecuali
# hifi_tts_92 (CC BY 4.0 — butuh atribusi) dan amy (Mimic3 — per repo).
# DITOLAK: ryan + hfc_male/hfc_female (CC BY-NC-SA — non-komersial,
# bertentangan dengan target monetisasi YPP channel). Repo piper-voices
# berlisensi MIT (frontmatter README di HuggingFace).
RUN mkdir -p /app/piper-voices && cd /app/piper-voices && \
    for m in joe bryce hifi_tts_92 mike john kathleen amy norman sam; do \
      curl -fsSL -o "en_US-$m-medium.onnx" \
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/$m/medium/en_US-$m-medium.onnx" && \
      curl -fsSL -o "en_US-$m-medium.onnx.json" \
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/$m/medium/en_US-$m-medium.onnx.json"; \
    done && ls -la /app/piper-voices/ && \
    for m in joe bryce hifi_tts_92 mike john kathleen amy norman sam; do \
      test -s "/app/piper-voices/en_US-$m-medium.onnx" || exit 1; \
    done
ENV HAFIZTECH_DB=/app/data/hafiztech.db
ENV HAFIZTECH_HOST=0.0.0.0
ENV HAFIZTECH_PORT=8000
RUN mkdir -p /app/data
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host ${HAFIZTECH_HOST:-0.0.0.0} --port ${HAFIZTECH_PORT:-8000}"]
