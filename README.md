# VieNeu TTS App

Web app local cho VieNeu-TTS-v2. App nay wrap cac feature chinh cua SDK `vieneu`:

- Standard local synthesis
- Turbo mode cho CPU/code-switching
- Remote mode cho VieNeu LMDeploy server
- Preset voice selection
- Zero-shot voice cloning bang reference audio
- Emotion style: `natural` va `storytelling`

## Cai Tren May Ca Nhan

Huong dan duoi day uu tien Ubuntu/Debian vi Python he thong thuong bi chan boi PEP 668 (`externally-managed-environment`). Khong cai `vieneu` vao system Python.

### 1. Cai Cong Cu He Thong

```bash
sudo apt update
sudo apt install git python3-full python3.12-venv python3-pip build-essential cmake
```

`build-essential` va `cmake` can thiet neu `llama-cpp-python` phai build wheel tren may cua ban.

### 2. Lay Source Code

Neu source dang nam trong repo hien tai:

```bash
cd /path/to/glowmate
```

Neu clone tu Git:

```bash
git clone <repo-url>
cd glowmate
```

Thu muc app can co dang:

```text
vieneu_tts_app/
  server.py
  requirements.txt
  setup_sdk.sh
  static/
```

### 3. Tao Virtualenv Va Cai SDK

Chay script setup:

```bash
bash vieneu_tts_app/setup_sdk.sh
```

Script nay se:

- Tao virtualenv tai `vieneu_tts_app/.venv`
- Nang cap `pip` trong virtualenv
- Cai dependencies tu `vieneu_tts_app/requirements.txt`

Neu muon chay thu cong:

```bash
python3 -m venv vieneu_tts_app/.venv
vieneu_tts_app/.venv/bin/python -m pip install --upgrade pip
vieneu_tts_app/.venv/bin/python -m pip install -r vieneu_tts_app/requirements.txt
```

Khong dung:

```bash
pip install vieneu
pip install --break-system-packages vieneu
```

### 4. Chay App

```bash
vieneu_tts_app/.venv/bin/python vieneu_tts_app/server.py --host 127.0.0.1 --port 8787
```

Mo trinh duyet:

```text
http://127.0.0.1:8787
```

### 5. Chon Che Do TTS

Trong UI:

- `Standard`: chat luong cao hon, lan dau co the tai model lon tu Hugging Face.
- `Turbo`: nhanh hon, phu hop test CPU/code-switching.
- `Remote`: app chi lam client; model chay tren VieNeu server rieng.

## Remote Mode

Neu co may GPU/server rieng, chay VieNeu server:

```bash
docker run --gpus all -p 23333:23333 -v huggingface_cache:/root/.cache/huggingface pnnbao/vieneu-tts:latest --tunnel
```

Trong app chon `Remote`, sau do dien:

```text
API base: http://localhost:23333/v1
Model: pnnbao-ump/VieNeu-TTS-v2
```

Neu server nam tren may khac, thay `localhost` bang IP/domain cua server.

## Kiem Tra Nhanh

Kiem tra SDK da cai:

```bash
vieneu_tts_app/.venv/bin/python -c "from vieneu import Vieneu; print('vieneu ok')"
```

Kiem tra app co len khong:

```bash
vieneu_tts_app/.venv/bin/python vieneu_tts_app/server.py --host 127.0.0.1 --port 8787
```

Sau do vao `http://127.0.0.1:8787`.

## Loi Thuong Gap

### `externally-managed-environment`

Ban dang cai package vao Python he thong. Cach dung dung la tao virtualenv va goi pip bang Python trong virtualenv:

```bash
python3 -m venv vieneu_tts_app/.venv
vieneu_tts_app/.venv/bin/python -m pip install -r vieneu_tts_app/requirements.txt
```

### `python3 -m venv` bao thieu `ensurepip`

Cai them Python venv support:

```bash
sudo apt install python3-full python3.12-venv python3-pip
```

### Cai `llama-cpp-python` that bai

Cai toolchain build:

```bash
sudo apt install build-essential cmake
```

Sau do chay lai:

```bash
bash vieneu_tts_app/setup_sdk.sh
```

### Lan Dau Synthesize Qua Cham

Day la binh thuong neu app dang tai model/codec tu Hugging Face. Hay dam bao may co ket noi mang va du dung luong dia. Remote mode thuong nhe hon cho may client.

## Chay UI Khong Cai SDK

Server van co the len UI bang Python he thong:

```bash
python3 vieneu_tts_app/server.py --host 127.0.0.1 --port 8787
```

Nhung khi bam synthesize, app se bao can cai SDK `vieneu`.

## Model và độ chính xác (precision)

`mode: standard` chạy VieNeu-TTS v3 Turbo (ONNX trên CPU). Mặc định **int8** (`DEFAULT_PRECISION` trong `server.py`): nhanh hơn fp32, model nhỏ hơn 4 lần, nhưng cần CPU có AVX-VNNI hoặc AVX-512 VNNI (máy không có VNNI thì int8 có thể méo tiếng; kiểm tra: `grep -o -m1 'avx_vnni\|avx512_vnni' /proc/cpuinfo`).

- Đổi cả server về fp32: thêm `Environment=VIENEU_PRECISION=fp32` vào `~/.config/systemd/user/vieneu-tts.service`, rồi `systemctl --user daemon-reload && systemctl --user restart vieneu-tts.service`.
- Đổi cho một request: gửi `"precision": "fp32"` hoặc `"int8"` (server nạp thêm model, tốn thêm RAM).
- `GET /api/health` trả `{"ok": true, "precision": "..."}`; kết quả `/api/synthesize` có `precision`.
- `mode: turbo` là bản turbo cũ v1/v2 (GGUF), không phải v3 Turbo. `emotion` không có tác dụng với v3 Turbo.

## Chuẩn hóa text bằng VAI-1.3 (tùy chọn)

Trước khi đọc, Viettel VAI-1.3 viết số, ký hiệu và viết tắt tiếng Việt thành chữ ("$80,000" → "tám mươi nghìn đô la", "Q.7" → "quận bảy", "năm 2019" → "năm hai nghìn không trăm mười chín") và có thể thêm dấu phẩy cho chỗ ngắt hơi. Mọi từ khác giữ nguyên. Cơ chế port từ `remotion-test` (branch `feat/vai-llm-integration`).

Bật:

1. `cp .env.example .env` rồi điền `VAI_API_KEY` (không commit `.env`).
2. Đặt `"enabled": true` trong `config/llm-routing.json`. File được đọc lại mỗi request, không cần restart; riêng `.env` chỉ nạp khi server khởi động.

Tắt: `"enabled": false`, hoặc gửi `"normalize": "off"` cho một request. Khi tắt, server chạy y như trước.

| File | Vai trò |
|---|---|
| `config/llm-routing.json` | Bật/tắt, tùy chọn tác vụ `textNormalize`, cấu hình provider |
| `llm/vai_provider.py` | Adapter OpenAI-chat: timeout, retry, sửa JSON, log |
| `llm/router.py` | Định tuyến, health check (cache 60 giây), fallback |
| `llm/normalize.py` | Prompt, chia lô, kiểm tra kết quả, cache |
| `prompts/vai/text-normalize.md` | Prompt tiếng Việt |
| `tests/test_llm.py` | 25 test với server VAI giả lập |

API:

- `POST /api/synthesize` trả thêm `spoken_text` (text thật sự đã đọc) và `text_normalization` (`provider`, `reason`, `changed`, `corrections`, `usage`, `problems`).
- `POST /api/normalize` `{"text": "..."}`: chỉ chuẩn hóa, không đọc. Dùng để xem trước.
- `GET /api/llm/status`: đang bật hay không, `.env` đã đủ chưa.

Cơ chế an toàn:

- **Fallback:** routing tắt, thiếu `.env`, health check lỗi, hoặc VAI lỗi thì TTS đọc text gốc.
- **Retry:** tối đa 2 lần cho timeout, mất mạng, 408, 429, 5xx. Không retry 400, 401, 403.
- **Kiểm tra kết quả:** đúng số đoạn; không còn chữ số hay ký hiệu; giữ ít nhất 95% từ thường của bản gốc; không dài thêm quá mức cần để viết số thành chữ; bị cắt do hết token. Lỗi thì gửi lại cho VAI sửa, tối đa 2 vòng, dừng sớm nếu VAI lặp đúng lỗi cũ. Vẫn lỗi thì **bỏ kết quả, đọc text gốc** của lô đó.
- **Log:** mỗi request ghi một dòng vào `logs/llm-usage.jsonl` (token, thời gian, số lần thử, mã lỗi), không ghi khóa API.

Chạy test:

```bash
.venv/bin/python -m unittest discover -s tests -v
```
