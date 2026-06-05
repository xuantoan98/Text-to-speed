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
