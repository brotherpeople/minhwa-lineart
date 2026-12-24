"""민화 선화 변환 서버 (2026-12-09): klein 4B · klein 9B · Qwen 2511 중 골라 민화 → 선화 (학습 없이 그대로).

index.html 과 같은 폴더 구조를 그대로 내보내고(정적 파일), 변환만 이 서버가 한다.
  GET  /api/health   → {"ok": true, "backend": ...}
  GET  /api/models   → 이 컴퓨터 사양과, 모델마다 실행 가능 여부·이유
  POST /api/convert?model=klein4b&seed=42  (본문: PNG/JPEG 그림) → 선화 PNG (입력과 같은 가로세로)

실행기(backend)
  comfy : Windows + NVIDIA GPU. ComfyUI(127.0.0.1:8188)에 그래프를 보낸다 (꺼져 있으면 창 없이 띄움).
  mflux : Apple 실리콘 Mac. mflux 로 klein·Qwen 을 돌린다 (klein 4B 실측: M3 16GB 한 장 약 3분).

처음 시작할 때 사양(RAM, GPU 메모리, 칩)을 보고 돌릴 수 있는 모델만 켠다 (requirements 참고).
설정: 모든 모델이 같은 지시문(PROMPT), seed 42, 약 1MP(16 배수), 4단계.
사용: python klein_server.py [--backend mflux|comfy] [--port 8765]
"""
import argparse
import io
import json
import os
import platform
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from PIL import Image

import upscale

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # index.html 이 있는 폴더
PROMPT = (
    'Convert this Korean folk painting (minhwa) into a clean black-and-white line drawing, to be used as a tracing '
    'template for repainting. This is a faithful tracing task, not a redraw. Trace the original exactly: keep the same '
    'composition, aspect ratio, proportions and position of every object. Do not crop, rotate, zoom or move anything. '
    'Keep the original perspective, even where it looks flat or skewed. Keep the exact number of elements. Reproduce the '
    'existing decorative patterns exactly as they appear; where a surface is plain, leave it blank. Line style: pure '
    'black ink lines on a pure white background, thin, crisp, continuous outlines with even weight. Show interior details '
    'as fine lines. Leave all painted color areas white inside their outlines. Remove all color, gray tones, shading, '
    'gradients, solid black fills, paper grain, stains, creases, background texture, frames and mounts. Do not add, '
    'invent, simplify or reinterpret anything.'
)
NEG = ('color, gray wash, shading, gradient, solid black fill, paper texture, noise, speckles, stains, blur, sketchy strokes, '
       'cross-hatching, added ornaments, extra objects, new patterns, changed composition, text, watermark, frame')
SEED = 42
STEPS = 4


def _prompt_file():
    return os.path.join(data_dir(), 'prompt.json')


def prompt_texts():
    """변환 지시문 (화면 "프롬프트 수정" 에서 바꾼 것). 저장한 것이 없거나 비었으면 기본값 PROMPT·NEG."""
    try:
        with open(_prompt_file(), encoding='utf-8') as f:
            d = json.load(f)
        return (d.get('prompt') or '').strip() or PROMPT, (d.get('neg') or '').strip() or NEG
    except (OSError, ValueError):
        return PROMPT, NEG


def save_prompt_texts(prompt, neg):
    """기본값과 같으면 파일을 지워 기본값을 따르게 한다 (나중에 기본값이 바뀌면 그대로 따라감)."""
    prompt, neg = (prompt or '').strip(), (neg or '').strip()
    p = _prompt_file()
    if (not prompt or prompt == PROMPT) and (not neg or neg == NEG):
        if os.path.exists(p):
            os.remove(p)
        return
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump({'prompt': prompt, 'neg': neg}, f, ensure_ascii=False, indent=1)
    os.replace(p + '.tmp', p)


def default_comfy_dir():
    """변환 엔진(ComfyUI) 위치: MINHWA_COMFY → 패키지 안 engine/ComfyUI."""
    pkg = os.path.join(os.path.dirname(ROOT), 'engine', 'ComfyUI')
    for p in [os.environ.get('MINHWA_COMFY'), pkg]:
        if p and os.path.isdir(p):
            return p
    return pkg


def data_dir(*sub):
    """프로그램이 쓰는 폴더 (모델·기록·임시 파일). 프로그램 폴더는 읽기만 한다."""
    if sys.platform == 'darwin':
        d = os.path.expanduser('~/Library/Application Support/MinhwaLineart')
    else:
        d = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')), 'MinhwaLineart')
    d = os.path.join(d, *sub)
    os.makedirs(d, exist_ok=True)
    return d

# 모델 목록. comfy.files = (models 아래 경로, 내려받을 주소, 바이트). 실행 조건(RAM·GPU GB)은 데스크탑(RAM 32GB, RTX 2070 SUPER 8GB) 기준.
HF = 'https://huggingface.co/'
F_KLEIN_VAE = ('vae/flux2-vae.safetensors', HF + 'Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors', 336213556)
MODELS = {
    'klein4b': {'name': 'klein 4B', 'label': '빠르게', 'time': '약 20초',
                'comfy': {'ram': 15, 'vram': 7.5, 'files': [
                    ('diffusion_models/flux-2-klein-4b-fp8.safetensors',
                     HF + 'black-forest-labs/FLUX.2-klein-4b-fp8/resolve/main/flux-2-klein-4b-fp8.safetensors', 4070624520),
                    ('text_encoders/qwen_3_4b.safetensors',
                     HF + 'Comfy-Org/flux2-klein-4B/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors', 8044982048),
                    F_KLEIN_VAE]},
                'mflux': {'ram': 15, 'time': '약 1~3분', 'config': 'flux2_klein_4b', 'quantize': 8, 'dir': 'klein4b-q8',
                          'repo': 'black-forest-labs/FLUX.2-klein-4B', 'download_gb': 15.5, 'disk_gb': 8.6}},
    'klein9b': {'name': 'klein 9B', 'label': '조금 더 자세히', 'time': '약 45초',
                'comfy': {'ram': 15, 'vram': 7.5, 'files': [
                    ('unet/flux-2-klein-9b-Q4_K_M.gguf',
                     HF + 'unsloth/FLUX.2-klein-9B-GGUF/resolve/main/flux-2-klein-9b-Q4_K_M.gguf', 5673900320),
                    ('text_encoders/qwen_3_8b_fp8mixed.safetensors',
                     HF + 'Comfy-Org/flux2-klein-9B/resolve/main/split_files/text_encoders/qwen_3_8b_fp8mixed.safetensors', 8664848742),
                    F_KLEIN_VAE]},
                'mflux': {'ram': 23, 'time': '약 3~7분', 'config': 'flux2_klein_9b', 'quantize': 4, 'dir': 'klein9b-q4',
                          'repo': 'black-forest-labs/FLUX.2-klein-9B', 'download_gb': 32, 'disk_gb': 10}},
    'qwen':    {'name': 'Qwen 2511', 'label': '정밀하게', 'time': '약 3분',
                'comfy': {'ram': 30, 'vram': 7.5, 'files': [
                    ('unet/qwen-image-edit-2511-Q4_K_M.gguf',
                     HF + 'unsloth/Qwen-Image-Edit-2511-GGUF/resolve/main/qwen-image-edit-2511-Q4_K_M.gguf', 12842830432),
                    ('text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors',
                     HF + 'Comfy-Org/HunyuanVideo_1.5_repackaged/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors',
                     9384670680),
                    ('vae/qwen_image_vae.safetensors',
                     HF + 'Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors', 253806246),
                    ('loras/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors',
                     HF + 'lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors',
                     849608296)]},
                # Mac: 본체는 양자화, 글자 읽는 부분(약 16GB)은 mflux 가 줄이지 않는다. 4단계 Lightning LoRA 를 저장할 때 굳혀 넣는다.
                # 32GB Mac 은 6비트, 48GB 이상은 8비트 (mflux: 6비트 이하는 품질이 더 떨어질 수 있음). Mac 실측 전이라 크기·시간은 추정.
                'mflux': {'ram': 31, 'config': 'qwen_image_edit_2511', 'quantize': 6, 'dir': 'qwen2511-q6',
                          'repo': 'Qwen/Qwen-Image-Edit-2511', 'download_gb': 58, 'disk_gb': 32, 'time': '약 5~15분',
                          'lora': ('lightx2v/Qwen-Image-Edit-2511-Lightning', 'Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors'),
                          'big': {'ram': 47, 'quantize': 8, 'dir': 'qwen2511-q8', 'disk_gb': 38}}},
}


def mflux_req(mid, spec=None):
    """Mac 에서 이 모델의 설정. 메모리가 넉넉하면 'big'(더 높은 비트)을 쓴다."""
    req = MODELS[mid].get('mflux')
    if req and 'big' in req and (spec or SPEC).get('ram_gb', 0) >= req['big']['ram']:
        req = {**req, **req['big']}
    return req


def mflux_model(req, edit=True):
    """mflux 클래스. klein 은 저장(save_model)이 Flux2Klein 에만 있어 저장할 때만 그것을 쓴다 (저장본은 편집 클래스로 읽음)."""
    if req['config'].startswith('qwen'):
        from mflux.models.qwen.variants.edit.qwen_image_edit import QwenImageEdit
        return QwenImageEdit
    from mflux.models.flux2.variants import Flux2Klein, Flux2KleinEdit
    return Flux2KleinEdit if edit else Flux2Klein


def app_models_dir():
    """프로그램이 모델을 내려받아 두는 곳 (MINHWA_MODELS 로 바꿀 수 있음)."""
    if os.environ.get('MINHWA_MODELS'):
        return os.environ['MINHWA_MODELS']
    return os.path.join(data_dir(), 'models')


def find_file(rel, comfy_dir):
    """모델 파일 위치: 프로그램 폴더 → (허용되면) ComfyUI 자체 models 폴더. 없으면 None."""
    for base in [app_models_dir()] + ([os.path.join(comfy_dir, 'models')] if os.environ.get('MINHWA_NO_COMFY_MODELS') != '1' else []):
        p = os.path.join(base, rel)
        if os.path.isfile(p):
            return p
    return None


def gb(n):
    return f'{n / 1e9:.1f}GB'


def size_1mp(w, h, step=16):
    s = (1024 * 1024 / (w * h)) ** 0.5
    return max(step, round(w * s / step) * step), max(step, round(h * s / step) * step)


def detect_spec():
    """RAM, GPU 이름·메모리, 칩 종류."""
    spec = {'os': platform.system(), 'machine': platform.machine(), 'ram_gb': 0.0, 'gpu': '', 'vram_gb': 0.0}
    try:
        import psutil
        spec['ram_gb'] = round(psutil.virtual_memory().total / 2 ** 30, 1)
    except Exception:  # noqa: BLE001
        pass
    if sys.platform == 'darwin':
        try:
            spec['gpu'] = subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip()
        except Exception:  # noqa: BLE001
            pass
        spec['vram_gb'] = spec['ram_gb']  # Apple 실리콘은 RAM 을 GPU 와 같이 씀
    else:
        try:
            r = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'],
                               capture_output=True, text=True, timeout=10,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            name, mem = r.stdout.strip().splitlines()[0].rsplit(',', 1)
            spec['gpu'], spec['vram_gb'] = name.strip(), round(float(mem) / 1024, 1)
        except Exception:  # noqa: BLE001
            pass
    return spec


def model_table(backend, spec):
    """모델마다 상태: ready(바로 씀) · download(사양은 되지만 파일이 없음) · blocked(사양 부족). 화면에 그대로 보여 줌."""
    out = []
    for mid, m in MODELS.items():
        req = mflux_req(mid, spec) if backend.name == 'mflux' else m.get(backend.name)
        state, why, need = 'ready', '', 0
        if backend.name == 'mflux':
            if spec['machine'] != 'arm64':
                state, why = 'blocked', 'Apple 실리콘(M1 이상) Mac 이 필요합니다'
            elif spec['ram_gb'] < req['ram']:
                state, why = 'blocked', f"메모리가 {spec['ram_gb']:.0f}GB 라 부족합니다 ({req['ram'] + 1:.0f}GB 이상 필요)"
            elif not os.path.isdir(os.path.join(app_models_dir(), req['dir'])):
                state, need = 'download', int(req['download_gb'] * 1e9)
        else:
            if not spec['gpu']:
                state, why = 'blocked', 'NVIDIA 그래픽 카드가 필요합니다'
            elif spec['vram_gb'] < req['vram']:
                state, why = 'blocked', f"그래픽 카드 메모리가 {spec['vram_gb']:.0f}GB 라 부족합니다 (8GB 이상 필요)"
            elif spec['ram_gb'] < req['ram']:
                state, why = 'blocked', f"메모리가 {spec['ram_gb']:.0f}GB 라 부족합니다 ({req['ram'] + 2:.0f}GB 이상 필요)"
            else:
                need = sum(size for rel, _, size in req['files'] if not find_file(rel, backend.comfy_dir))
                if need:
                    state = 'download'
        total = (int(req['download_gb'] * 1e9) if backend.name == 'mflux' else sum(f[2] for f in req['files'])) if req else 0
        out.append({'id': mid, 'name': m['name'], 'label': m['label'], 'time': req.get('time', m['time']), 'size': gb(total),
                    'state': state, 'available': state == 'ready', 'reason': why, 'need': need, 'need_text': gb(need)})
    return out


class Downloader:
    """모델 파일 내려받기 (한 번에 하나). .part 로 받다가 끊기면 이어받고, 크기가 맞으면 제 이름으로 바꾼다."""

    def __init__(self):
        self.lock = threading.Lock()
        self.st = {'active': False, 'model': None, 'done': 0, 'total': 0, 'file': '', 'error': '', 'finished': False}
        self.cancel = threading.Event()

    def status(self):
        with self.lock:
            return dict(self.st)

    def start(self, mid, backend):
        with self.lock:
            if self.st['active']:
                raise RuntimeError('다른 모델을 내려받는 중입니다')
            self.st = {'active': True, 'model': mid, 'done': 0, 'total': 0, 'file': '', 'error': '', 'finished': False}
        self.cancel.clear()
        target = self._run_mflux if backend.name == 'mflux' else self._run_files
        threading.Thread(target=target, args=(mid, backend), daemon=True).start()

    def _set(self, **k):
        with self.lock:
            self.st.update(k)

    def _run_files(self, mid, backend):
        import shutil
        try:
            base = app_models_dir()
            files = [f for f in MODELS[mid]['comfy']['files'] if not find_file(f[0], backend.comfy_dir)]
            total = sum(f[2] for f in files)
            have = sum(os.path.getsize(os.path.join(base, f[0]) + '.part') for f in files
                       if os.path.exists(os.path.join(base, f[0]) + '.part'))
            os.makedirs(base, exist_ok=True)
            free = shutil.disk_usage(base).free
            if free < total - have + 2e9:
                raise RuntimeError(f'디스크 공간이 부족합니다 (필요 {gb(total - have + 2e9)}, 남은 공간 {gb(free)})')
            self._set(total=total, done=have)
            done_before = 0
            for rel, url, size in files:
                dst = os.path.join(base, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                part = dst + '.part'
                self._set(file=os.path.basename(rel))
                for attempt in range(6):  # 끊기면 이어받기로 다시
                    got = os.path.getsize(part) if os.path.exists(part) else 0
                    if got >= size:
                        break
                    try:
                        req = urllib.request.Request(url, headers={'Range': f'bytes={got}-', 'User-Agent': 'minhwa-lineart'})
                        with urllib.request.urlopen(req, timeout=60) as r, open(part, 'ab' if got else 'wb') as f:
                            if got and r.status != 206:  # 서버가 이어받기를 안 받아 주면 처음부터
                                f.seek(0); f.truncate(); got = 0
                            while True:
                                if self.cancel.is_set():
                                    raise InterruptedError
                                chunk = r.read(1 << 20)
                                if not chunk:
                                    break
                                f.write(chunk)
                                got += len(chunk)
                                self._set(done=done_before + got)
                    except InterruptedError:
                        raise
                    except Exception as e:  # noqa: BLE001
                        if attempt == 5:
                            raise RuntimeError(f'{os.path.basename(rel)} 받기 실패: {e}')
                        time.sleep(5 * (attempt + 1))
                if os.path.getsize(part) != size:
                    raise RuntimeError(f'{os.path.basename(rel)} 크기가 맞지 않습니다 ({os.path.getsize(part)} / {size})')
                os.replace(part, dst)
                done_before += size
            self._set(active=False, finished=True, done=total)
        except InterruptedError:
            self._set(active=False, error='취소했습니다 (받은 부분은 남겨 두어 다음에 이어받습니다)')
        except Exception as e:  # noqa: BLE001
            self._set(active=False, error=str(e))

    def _run_mflux(self, mid, backend):
        """Mac: mflux 로 원본을 받아 양자화해 저장. 받는 양은 Hugging Face 캐시 폴더 크기로 잰다."""
        import shutil
        try:
            req = mflux_req(mid)
            total = int(req['download_gb'] * 1e9)
            base = app_models_dir()
            os.makedirs(base, exist_ok=True)
            free = shutil.disk_usage(base).free
            if free < total + req['disk_gb'] * 1e9 + 2e9:
                raise RuntimeError(f"디스크 공간이 부족합니다 (필요 {gb(total + req['disk_gb'] * 1e9 + 2e9)}, 남은 공간 {gb(free)})")
            self._set(total=total, file=req['repo'])
            cache = os.path.join(os.path.expanduser('~/.cache/huggingface/hub'), 'models--' + req['repo'].replace('/', '--'))
            stop = threading.Event()

            def measure():
                while not stop.is_set():
                    n = 0
                    for dp, _, fs in os.walk(cache):
                        for f in fs:
                            try:
                                n += os.path.getsize(os.path.join(dp, f))
                            except OSError:
                                pass
                    self._set(done=min(n, total))
                    time.sleep(2)
            threading.Thread(target=measure, daemon=True).start()
            try:
                from mflux.models.common.config import ModelConfig
                extra = {}
                if req.get('lora'):  # 4단계로 끝내는 LoRA 를 받아 저장본에 굳혀 넣는다
                    from huggingface_hub import hf_hub_download
                    extra = {'lora_paths': [hf_hub_download(*req['lora'])], 'lora_scales': [1.0]}
                m = mflux_model(req, edit=False)(model_config=getattr(ModelConfig, req['config'])(), quantize=req['quantize'], **extra)
                self._set(file='저장 중')
                part = os.path.join(base, req['dir'] + '.part')  # 다 저장한 뒤에 이름을 바꿔, 중간에 끊긴 저장본을 쓰지 않게
                shutil.rmtree(part, ignore_errors=True)
                m.save_model(part)
                del m
                os.replace(part, os.path.join(base, req['dir']))
            finally:
                stop.set()
            shutil.rmtree(cache, ignore_errors=True)  # 줄인 저장본만 쓰므로 원본(약 15GB)은 지운다
            self._set(active=False, finished=True, done=total)
        except Exception as e:  # noqa: BLE001
            self._set(active=False, error=str(e))


DOWNLOADER = Downloader()


class _MfluxSteps:
    """mflux 콜백: 한 단계를 다 그릴 때마다 진행 상태를 올린다 (mlx 스레드에서 불림)."""

    def call_in_loop(self, t, seed, prompt, latents, config, time_steps):
        import mlx.core as mx
        mx.eval(latents)  # MLX 는 늦게 계산하므로 여기서 끝내야 '다 그린 단계' 가 맞다 (뒤의 eval 은 그냥 지나감)
        PROGRESS.set(step=t + 1, steps=config.num_inference_steps)

    def call_after_loop(self, seed, prompt, latents, config):
        PROGRESS.set(stage='decode')


class MfluxBackend:
    """Apple 실리콘용. 고른 모델 하나만 메모리에 둔다 (바꾸면 앞의 것을 내림)."""
    name = 'mflux'

    def __init__(self):
        self.model, self.loaded = None, None
        self._lock = threading.Lock()  # 미리 준비(app.py)와 변환이 겹쳐 모델을 두 번 올리지 않게
        # MLX 는 스레드마다 계산 흐름(Stream)이 따로라, 한 스레드에서 올린 모델을 다른 스레드에서 돌리면
        # "There is no Stream(cpu, 0) in current thread" 로 실패한다. 올리기·변환을 모두 이 스레드 하나에서 한다.
        from concurrent.futures import ThreadPoolExecutor
        self._mlx = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mlx')

    def load(self, mid='klein4b'):
        with self._lock:
            self._mlx.submit(self._load, mid).result()

    def _load(self, mid):
        if self.loaded == mid:
            return
        from mflux.models.common.config import ModelConfig
        self.model, self.loaded = None, None
        import gc
        gc.collect()
        req = mflux_req(mid)
        cfg = getattr(ModelConfig, req['config'])()
        path = os.path.join(app_models_dir(), req['dir'])
        if not os.path.isdir(path):  # 몰래 내려받지 않는다: 화면의 "모델" 에서 받게 함
            raise RuntimeError(f"{MODELS[mid]['name']} 모델이 없습니다. 왼쪽 \"모델\" 에서 먼저 내려받아 주세요.")
        self.model = mflux_model(req)(model_config=cfg, model_path=path)
        self.model.callbacks.register(_MfluxSteps())  # 그리기 단계 k/4 를 화면 진행 막대로
        self.loaded = mid

    def stop(self):
        pass

    def convert(self, img, mid='klein4b', seed=SEED):
        with self._lock:
            return self._mlx.submit(self._convert, img, mid, seed).result()

    def _convert(self, img, mid, seed):
        if self.loaded != mid:
            PROGRESS.set(stage='prepare')
        self._load(mid)
        PROGRESS.set(stage='sample', step=0)  # 단계마다 _MfluxSteps 가 올리고, 다 그리면 'decode'
        W, H = size_1mp(*img.size)
        tmp = os.path.join(data_dir(), f'_in_{uuid.uuid4().hex}.png')
        img.resize((W, H), Image.LANCZOS).save(tmp)
        try:
            out = self.model.generate_image(seed=seed, prompt=prompt_texts()[0], image_paths=[tmp], width=W, height=H,
                                            num_inference_steps=STEPS, guidance=1.0)
        finally:
            os.remove(tmp)
        pil = getattr(out, 'image', out)  # mflux GeneratedImage 는 .image 에 PIL 그림을 둔다
        if not isinstance(pil, Image.Image):
            buf = os.path.join(data_dir(), f'_out_{uuid.uuid4().hex}.png')
            out.save(path=buf)
            pil = Image.open(buf).copy()
            os.remove(buf)
        PROGRESS.set(stage='decode', step=STEPS)
        up = upscale.ensure(app_models_dir())  # 선화 4배 확대 (모델을 못 받았거나 PyTorch 가 없으면 확대 없이)
        if up:
            try:
                return upscale.upscale4(pil, up)
            except Exception as e:  # noqa: BLE001
                print('확대 실패 (확대 없이 진행):', e)
        return pil


class ComfyBackend:
    """Windows: ComfyUI 에 모델별 그래프를 보낸다."""
    name = 'comfy'
    URL = 'http://127.0.0.1:8188'

    def __init__(self, comfy_dir):
        self.comfy_dir, self.proc, self.last = comfy_dir, None, None
        self.input_dir = os.path.join(comfy_dir, 'input')  # 이미 떠 있는 ComfyUI 는 자기 input·output 폴더를 쓴다
        self.output_dir = os.path.join(comfy_dir, 'output')
        self._lock = threading.Lock()

    def _up(self):
        try:
            urllib.request.urlopen(self.URL + '/system_stats', timeout=2)
            return True
        except Exception:  # noqa: BLE001
            return False

    def load(self, mid=None):
        """ComfyUI 가 꺼져 있으면 창 없이 띄우고 준비될 때까지 기다린다 (처음 약 20초)."""
        with self._lock:
            if self._up():
                return
            PROGRESS.set(stage='start')
            self.input_dir, self.output_dir = data_dir('comfy', 'input'), data_dir('comfy', 'output')
            root = os.path.dirname(self.comfy_dir)
            log = open(os.path.join(data_dir(), 'comfy_app.log'), 'w', encoding='utf-8')
            self.proc = subprocess.Popen(
                [os.path.join(root, 'python_embeded', 'python.exe'), '-s', os.path.join('ComfyUI', 'main.py'),
                 '--windows-standalone-build', '--disable-auto-launch', '--listen', '127.0.0.1', '--port', '8188',
                 '--disable-pinned-memory', '--extra-model-paths-config', self._extra_yaml(),
                 '--input-directory', self.input_dir, '--output-directory', self.output_dir,
                 '--temp-directory', data_dir('comfy'), '--user-directory', data_dir('comfy', 'user')],
                cwd=root, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
            t0 = time.time()
            while not self._up():
                if self.proc.poll() is not None or time.time() - t0 > 180:
                    raise RuntimeError('변환 엔진을 띄우지 못했습니다 (' + os.path.join(data_dir(), 'comfy_app.log') + ' 확인)')
                time.sleep(1)

    @staticmethod
    def _extra_yaml():
        """ComfyUI 가 프로그램 모델 폴더(app_models_dir)도 찾게 하는 설정 파일."""
        base = app_models_dir()
        os.makedirs(base, exist_ok=True)
        p = os.path.join(os.path.dirname(base), 'extra_model_paths.yaml')
        with open(p, 'w', encoding='utf-8') as f:
            f.write('minhwa:\n  base_path: ' + json.dumps(base) + '\n'
                    '  diffusion_models: diffusion_models\n  unet: unet\n  text_encoders: text_encoders\n'
                    '  clip: text_encoders\n  vae: vae\n  loras: loras\n  upscale_models: upscale_models\n')
        return p

    def stop(self):
        """이 프로그램이 띄운 ComfyUI 만 끈다."""
        if self.proc and self.proc.poll() is None:
            self.proc.kill()

    def _free(self):
        """모델을 바꿀 때 앞 모델을 RAM·GPU 에서 내린다 (klein + Qwen 을 함께 두면 RAM 32GB 를 넘김)."""
        req = urllib.request.Request(self.URL + '/free', json.dumps({'unload_models': True, 'free_memory': True}).encode(),
                                     {'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=60)
        time.sleep(2)

    @staticmethod
    def _klein(img, W, H, prefix, seed, unet, clip, gguf):
        return {
            '1': ({'class_type': 'UnetLoaderGGUF', 'inputs': {'unet_name': unet}} if gguf else
                  {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet, 'weight_dtype': 'default'}}),
            '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': clip, 'type': 'flux2', 'device': 'default'}},
            '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'flux2-vae.safetensors'}},
            '4': {'class_type': 'LoadImage', 'inputs': {'image': img}},
            '5': {'class_type': 'ImageScale', 'inputs': {'image': ['4', 0], 'upscale_method': 'lanczos',
                                                         'width': W, 'height': H, 'crop': 'disabled'}},
            '6': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['2', 0], 'text': prompt_texts()[0]}},
            '7': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['6', 0]}},
            '8': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['5', 0], 'vae': ['3', 0]}},
            '9': {'class_type': 'ReferenceLatent', 'inputs': {'conditioning': ['6', 0], 'latent': ['8', 0]}},
            '10': {'class_type': 'ReferenceLatent', 'inputs': {'conditioning': ['7', 0], 'latent': ['8', 0]}},
            '11': {'class_type': 'EmptyFlux2LatentImage', 'inputs': {'width': W, 'height': H, 'batch_size': 1}},
            '12': {'class_type': 'Flux2Scheduler', 'inputs': {'steps': STEPS, 'width': W, 'height': H}},
            '13': {'class_type': 'RandomNoise', 'inputs': {'noise_seed': seed}},
            '14': {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'euler'}},
            '15': {'class_type': 'CFGGuider', 'inputs': {'model': ['1', 0], 'positive': ['9', 0], 'negative': ['10', 0], 'cfg': 1.0}},
            '16': {'class_type': 'SamplerCustomAdvanced', 'inputs': {'noise': ['13', 0], 'guider': ['15', 0], 'sampler': ['14', 0],
                                                                     'sigmas': ['12', 0], 'latent_image': ['11', 0]}},
            '17': {'class_type': 'VAEDecode', 'inputs': {'samples': ['16', 0], 'vae': ['3', 0]}},
            '18': {'class_type': 'SaveImage', 'inputs': {'images': ['17', 0], 'filename_prefix': prefix}},
        }

    @staticmethod
    def _qwen(img, W, H, prefix, seed):
        return {
            '1': {'class_type': 'UnetLoaderGGUF', 'inputs': {'unet_name': 'qwen-image-edit-2511-Q4_K_M.gguf'}},
            '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen_2.5_vl_7b_fp8_scaled.safetensors',
                                                          'type': 'qwen_image', 'device': 'default'}},
            '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'qwen_image_vae.safetensors'}},
            '4': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['1', 0], 'shift': 3.1}},
            '5': {'class_type': 'CFGNorm', 'inputs': {'model': ['4', 0], 'strength': 1.0}},
            '6': {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': ['5', 0], 'strength_model': 1.0,
                                                                   'lora_name': 'Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors'}},
            '7': {'class_type': 'LoadImage', 'inputs': {'image': img}},
            '8': {'class_type': 'ImageScale', 'inputs': {'image': ['7', 0], 'upscale_method': 'lanczos',
                                                         'width': W, 'height': H, 'crop': 'disabled'}},
            '9': {'class_type': 'TextEncodeQwenImageEditPlus', 'inputs': {'clip': ['2', 0], 'vae': ['3', 0], 'image1': ['8', 0],
                                                                          'prompt': prompt_texts()[0]}},
            '10': {'class_type': 'TextEncodeQwenImageEditPlus', 'inputs': {'clip': ['2', 0], 'vae': ['3', 0], 'image1': ['8', 0],
                                                                           'prompt': prompt_texts()[1]}},
            '11': {'class_type': 'FluxKontextMultiReferenceLatentMethod', 'inputs': {'conditioning': ['9', 0],
                                                                                     'reference_latents_method': 'index_timestep_zero'}},
            '12': {'class_type': 'FluxKontextMultiReferenceLatentMethod', 'inputs': {'conditioning': ['10', 0],
                                                                                     'reference_latents_method': 'index_timestep_zero'}},
            '13': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['8', 0], 'vae': ['3', 0]}},
            '14': {'class_type': 'KSampler', 'inputs': {'model': ['6', 0], 'positive': ['11', 0], 'negative': ['12', 0],
                                                        'latent_image': ['13', 0], 'seed': seed, 'steps': 4, 'cfg': 1.0,
                                                        'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
            '15': {'class_type': 'VAEDecode', 'inputs': {'samples': ['14', 0], 'vae': ['3', 0]}},
            '16': {'class_type': 'SaveImage', 'inputs': {'images': ['15', 0], 'filename_prefix': prefix}},
        }

    def _graph(self, mid, img, W, H, prefix, seed):
        if mid == 'klein4b':
            g = self._klein(img, W, H, prefix, seed, 'flux-2-klein-4b-fp8.safetensors', 'qwen_3_4b.safetensors', False)
        elif mid == 'klein9b':
            g = self._klein(img, W, H, prefix, seed, 'flux-2-klein-9b-Q4_K_M.gguf', 'qwen_3_8b_fp8mixed.safetensors', True)
        else:
            g = self._qwen(img, W, H, prefix, seed)
        # 선화 4배 확대. 모델을 못 받았거나, 따로 떠 있던 ComfyUI(우리 모델 폴더를 모름)면 확대 없이
        if upscale.ensure(app_models_dir()) and (self.proc or os.path.isfile(os.path.join(self.comfy_dir, 'models', upscale.NAME))):
            save = next(v for v in g.values() if v['class_type'] == 'SaveImage')
            g['90'] = {'class_type': 'UpscaleModelLoader', 'inputs': {'model_name': os.path.basename(upscale.NAME)}}
            g['91'] = {'class_type': 'ImageUpscaleWithModel', 'inputs': {'upscale_model': ['90', 0], 'image': save['inputs']['images']}}
            save['inputs']['images'] = ['91', 0]
        return g

    def convert(self, img, mid='klein4b', seed=SEED):
        self.load()
        if self.last and self.last != mid:
            self._free()
        self.last = mid
        W, H = size_1mp(*img.size)
        name = f'klein_srv_{uuid.uuid4().hex}.png'
        img.save(os.path.join(self.input_dir, name))
        graph = self._graph(mid, name, W, H, 'klein_srv/out', seed)
        sampler = next(k for k, v in graph.items() if v['class_type'] in ('SamplerCustomAdvanced', 'KSampler'))
        decode = next(k for k, v in graph.items() if v['class_type'] == 'VAEDecode')
        cid, stop = uuid.uuid4().hex, threading.Event()

        def watch():  # 진행 신호: 샘플러 전 = 모델 읽기, 샘플러 단계 k/4, VAE 복원 = 마무리
            try:
                for m in ws_messages('127.0.0.1', 8188, cid, stop):
                    t, d = m.get('type'), m.get('data', {})
                    if t == 'executing' and d.get('node') == sampler:
                        PROGRESS.set(stage='sample')
                    elif t == 'executing' and d.get('node') == decode:
                        PROGRESS.set(stage='decode', step=STEPS)
                    elif t == 'progress' and d.get('node') in (sampler, None):
                        PROGRESS.set(stage='sample', step=d.get('value', 0), steps=d.get('max', STEPS))
            except Exception:  # noqa: BLE001  진행 표시가 안 돼도 변환은 계속
                pass
        th = threading.Thread(target=watch, daemon=True)
        th.start()
        time.sleep(0.3)
        req = urllib.request.Request(self.URL + '/prompt', json.dumps({'prompt': graph, 'client_id': cid}).encode(),
                                     {'Content-Type': 'application/json'})
        try:
            pid = json.load(urllib.request.urlopen(req, timeout=30))['prompt_id']
            return self._wait(pid, name)
        finally:
            stop.set()

    def _wait(self, pid, name):
        t0 = time.time()
        while time.time() - t0 < 900:
            h = json.load(urllib.request.urlopen(f'{self.URL}/history/{pid}', timeout=30))
            if pid in h:
                files = [im for o in h[pid].get('outputs', {}).values() for im in o.get('images', [])]
                os.remove(os.path.join(self.input_dir, name))
                if not files:
                    raise RuntimeError('ComfyUI 변환 실패: ' + json.dumps(h[pid].get('status', {}), ensure_ascii=False)[:500])
                f = files[0]
                p = os.path.join(self.output_dir, f['subfolder'], f['filename'])
                out = Image.open(p).copy()
                os.remove(p)
                return out
            time.sleep(0.5)
        raise TimeoutError('ComfyUI 응답 없음 (15분)')


class Progress:
    """지금 변환의 진행 상태 (화면이 /api/progress 로 0.5초마다 읽는다)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset(None)

    def reset(self, model):
        with self.lock:
            self.d = {'active': model is not None, 'model': model, 'stage': 'prepare', 'step': 0, 'steps': STEPS,
                      'start': time.time()}

    def set(self, **k):
        with self.lock:
            self.d.update(k)

    def get(self):
        with self.lock:
            d = dict(self.d)
        d['elapsed'] = round(time.time() - d.pop('start'), 1)
        return d


PROGRESS = Progress()


def ws_messages(url_host, port, client_id, stop):
    """ComfyUI 웹소켓(/ws)의 JSON 메시지를 차례로 내준다 (표준 라이브러리만, 서버→클라이언트 텍스트 프레임만 읽음)."""
    import base64
    import socket
    import struct
    sock = socket.create_connection((url_host, port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f'GET /ws?clientId={client_id} HTTP/1.1\r\nHost: {url_host}:{port}\r\nUpgrade: websocket\r\n'
                  f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
    buf = b''
    while b'\r\n\r\n' not in buf:
        buf += sock.recv(4096)
    buf = buf.split(b'\r\n\r\n', 1)[1]
    sock.settimeout(1)

    def need(n):
        nonlocal buf
        while len(buf) < n:
            if stop.is_set():
                raise EOFError
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise EOFError
            buf += chunk
        out, buf = buf[:n], buf[n:]
        return out

    try:
        while not stop.is_set():
            b0, b1 = need(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', need(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', need(8))[0]
            data = need(n)
            if b0 & 0x0F == 1:  # 텍스트 (그림 미리보기 같은 바이너리는 건너뜀)
                try:
                    yield json.loads(data.decode('utf-8'))
                except ValueError:
                    pass
            elif b0 & 0x0F == 8:
                return
    except EOFError:
        return
    finally:
        sock.close()


BACKEND = None
SPEC = {}
LOCK = threading.Lock()  # 변환은 한 번에 하나 (GPU·메모리 보호)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, fmt, *args):
        if '/api/' in str(args[0] if args else ''):
            sys.stderr.write(time.strftime('%H:%M:%S ') + (fmt % args) + '\n')

    def _json(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith('/api/health'):
            return self._json(200, {'ok': True, 'backend': BACKEND.name})
        if self.path.startswith('/api/download/status'):
            return self._json(200, DOWNLOADER.status())
        if self.path.startswith('/api/prompt'):
            p, n = prompt_texts()
            return self._json(200, {'prompt': p, 'neg': n, 'default_prompt': PROMPT, 'default_neg': NEG})
        if self.path.startswith('/api/convert/result'):
            return self._result()
        if self.path.startswith('/api/progress'):
            return self._json(200, PROGRESS.get())
        if self.path.startswith('/api/models'):
            return self._json(200, {'spec': SPEC, 'models': model_table(BACKEND, SPEC)})
        return super().do_GET()

    def do_POST(self):
        if self.path.startswith('/api/prompt'):
            try:
                d = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
                p, n = str(d.get('prompt', '')), str(d.get('neg', ''))
                if len(p) > 6000 or len(n) > 3000:
                    return self._json(400, {'error': '프롬프트가 너무 깁니다'})
                save_prompt_texts(p, n)
            except (ValueError, OSError) as e:
                return self._json(400, {'error': str(e)})
            p, n = prompt_texts()
            return self._json(200, {'prompt': p, 'neg': n, 'default_prompt': PROMPT, 'default_neg': NEG})
        if self.path.startswith('/api/download/cancel'):
            DOWNLOADER.cancel.set()
            return self._json(200, {'ok': True})
        if self.path.startswith('/api/download'):
            mid = parse_qs(urlparse(self.path).query).get('model', [''])[0]
            row = next((m for m in model_table(BACKEND, SPEC) if m['id'] == mid), None)
            if not row or row['state'] != 'download':
                return self._json(400, {'error': f'{mid}: 내려받을 수 없는 상태입니다 ({row["state"] if row else "없는 모델"})'})
            try:
                DOWNLOADER.start(mid, BACKEND)
            except RuntimeError as e:
                return self._json(409, {'error': str(e)})
            return self._json(200, {'ok': True})
        if not self.path.startswith('/api/convert'):
            return self._json(404, {'error': 'not found'})
        try:
            q = parse_qs(urlparse(self.path).query)
            seed = int(q.get('seed', [SEED])[0])
            mid = q.get('model', ['klein4b'])[0]
            row = next((m for m in model_table(BACKEND, SPEC) if m['id'] == mid), None)
            if not row or not row['available']:
                return self._json(400, {'error': f"{mid}: " + (row['reason'] if row else '없는 모델')})
            n = int(self.headers.get('Content-Length', 0))
            img = Image.open(io.BytesIO(self.rfile.read(n))).convert('RGB')
            # 변환은 몇 분 걸릴 수 있어 요청을 붙잡고 있지 않는다 (Mac 창(WebKit)은 오래 걸린 요청을 'Load failed' 로 끊음).
            # 작업 번호를 바로 돌려주고, 화면이 /api/convert/result?job= 로 끝났는지 묻는다.
            job = uuid.uuid4().hex
            JOBS[job] = {'state': 'run'}
            threading.Thread(target=_convert_job, args=(job, img, mid, seed), daemon=True).start()
            return self._json(200, {'job': job})
        except Exception as e:  # noqa: BLE001
            self._json(500, {'error': f'{type(e).__name__}: {e}'})

    def _result(self):
        job = parse_qs(urlparse(self.path).query).get('job', [''])[0]
        r = JOBS.get(job)
        if r is None:
            return self._json(404, {'error': '없는 작업입니다'})
        if r['state'] == 'run':
            return self._json(202, {'state': 'run'})
        JOBS.pop(job, None)
        if r['state'] == 'error':
            return self._json(500, {'error': r['error']})
        self.send_response(200)
        self.send_header('Content-Type', 'image/png')
        self.send_header('Content-Length', str(len(r['png'])))
        self.send_header('X-Convert-Seconds', r['sec'])
        self.end_headers()
        self.wfile.write(r['png'])


JOBS = {}  # 작업 번호 → {'state': run|done|error, ...}


def _convert_job(job, img, mid, seed):
    try:
        t0 = time.time()
        with LOCK:
            PROGRESS.reset(mid)
            try:
                out = BACKEND.convert(img, mid, seed)
            finally:
                PROGRESS.set(active=False)
        out = out.convert('L')  # 4배 확대한 선화 (약 16MP). 매끈한 선은 화면(js/app.js)과 저장(app.py)이 다시 그린다
        if out.width < img.width:  # 확대 모델을 못 받은 경우
            out = out.resize(img.size, Image.BICUBIC)
        buf = io.BytesIO()
        out.save(buf, 'PNG')
        JOBS[job] = {'state': 'done', 'png': buf.getvalue(), 'sec': f'{time.time() - t0:.1f}'}
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        JOBS[job] = {'state': 'error', 'error': f'{type(e).__name__}: {e}'}


def make_backend(backend=None, comfy_dir=None):
    backend = backend or ('mflux' if sys.platform == 'darwin' else 'comfy')
    return MfluxBackend() if backend == 'mflux' else ComfyBackend(comfy_dir or default_comfy_dir())


def start_server(backend, port=8765):
    """사양을 확인하고 서버를 만들어 돌려준다 (serve_forever 는 부른 쪽에서)."""
    global BACKEND, SPEC
    BACKEND, SPEC = backend, detect_spec()
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--backend', choices=['mflux', 'comfy'], default=None)
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--comfy-dir', default=None)
    a = ap.parse_args()
    be = make_backend(a.backend, a.comfy_dir)
    srv = start_server(be, a.port)
    print('사양:', SPEC, flush=True)
    for m in model_table(be, SPEC):
        print(f"  {m['name']}: " + {'ready': '사용 가능', 'download': f"내려받기 필요 ({m['need_text']})",
                                     'blocked': '사용 불가 - ' + m['reason']}[m['state']], flush=True)
    print(f'민화 선화 변환기 ({be.name}): 브라우저에서 http://127.0.0.1:{a.port}/ 을 여세요.', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
