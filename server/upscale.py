"""선화 4배 확대: Real-CUGAN 4x conservative (bilibili, https://github.com/bilibili/ailab/tree/main/Real-CUGAN).

AI 가 약 1MP 로 그린 선화는 크게 키우면 가장자리 계단이 물결처럼 보인다. 이 모델(5.6MB)로 먼저 4배 키우면
선이 매끈해진다 (확대 AI 9가지 비교에서 가장 매끈하고 세부도 잘 살림, 2026-12-24).
Windows 는 ComfyUI 노드(ImageUpscaleWithModel)로 그래픽 카드에서 돌리고, Mac 은 여기서 PyTorch + spandrel 로 돌린다.
"""
import os
import zipfile

ZIP_URL = 'https://github.com/bilibili/ailab/releases/download/Real-CUGAN/updated_weights.zip'
ZIP_SIZE = 54001450
MEMBER = 'updated_weights/up4x-latest-conservative.pth'
SIZE = 5636403
NAME = 'upscale_models/up4x-latest-conservative.pth'  # ComfyUI 가 찾는 폴더 이름


def ensure(models_dir):
    """모델 파일이 없으면 공식 묶음(54MB)을 받아 하나만 꺼낸다. 받지 못하면 None → 확대 없이 진행."""
    import urllib.request
    dst = os.path.join(models_dir, NAME)
    if os.path.isfile(dst) and os.path.getsize(dst) == SIZE:
        return dst
    tmp = dst + '.zip.part'
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        req = urllib.request.Request(ZIP_URL, headers={'User-Agent': 'minhwa-lineart'})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        if os.path.getsize(tmp) != ZIP_SIZE:
            raise RuntimeError(f'크기가 맞지 않습니다 ({os.path.getsize(tmp)} / {ZIP_SIZE})')
        with zipfile.ZipFile(tmp) as z, open(dst + '.part', 'wb') as f:
            f.write(z.read(MEMBER))
        os.replace(dst + '.part', dst)
        return dst
    except Exception as e:  # noqa: BLE001
        print('확대 모델 받기 실패 (확대 없이 진행):', e)
        return None
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


_model = {}


def upscale4(img, path, tile=512, halo=32):  # ComfyUI 노드와 같은 조각 크기
    """PIL → 4배 키운 PIL L (Mac 은 그래픽 칩, 없으면 CPU). 메모리를 아끼려고 조각마다 돌리고 가장자리 halo 는 버린다."""
    import numpy as np
    import spandrel
    import torch
    from PIL import Image
    dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
    if path not in _model:
        _model[path] = spandrel.ModelLoader().load_from_file(path).eval().to(dev)
    net = _model[path]
    x = torch.from_numpy(np.asarray(img.convert('RGB'), np.float32) / 255).permute(2, 0, 1)[None]
    _, _, h, w = x.shape
    out = np.empty((h * 4, w * 4), np.float32)
    with torch.no_grad():
        for y0 in range(0, h, tile):
            for x0 in range(0, w, tile):
                y1, x1 = min(h, y0 + tile), min(w, x0 + tile)
                t0, l0 = max(0, y0 - halo), max(0, x0 - halo)
                t1, l1 = min(h, y1 + halo), min(w, x1 + halo)
                y = net(x[:, :, t0:t1, l0:l1].to(dev)).clamp(0, 1)[0].mean(0).cpu().numpy()  # 선화라 세 색은 평균
                out[y0 * 4:y1 * 4, x0 * 4:x1 * 4] = y[(y0 - t0) * 4:(y1 - t0) * 4, (x0 - l0) * 4:(x1 - l0) * 4]
    return Image.fromarray((out * 255 + 0.5).astype(np.uint8), 'L')
