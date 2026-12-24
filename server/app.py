"""민화 선화 변환기 — 데스크탑 프로그램 (2026-12-09).

브라우저 대신 프로그램 창(pywebview)에 index.html 화면을 띄우고, 변환 서버(klein_server)는 안에서 같이 돈다.
창을 닫으면 서버와 (이 프로그램이 띄운) ComfyUI 도 함께 꺼진다.
  Windows: ComfyUI 로 변환 (꺼져 있으면 창 없이 띄움). 패키지는 packaging/win/build_win.py
  Mac    : mflux 로 변환. 패키지는 packaging/mac/build_mac.py
실행: pythonw app.py
창 없이(pythonw·.app) 돌 때는 출력과 오류를 데이터 폴더의 app.log 에 남긴다.
"""
import base64
import io
import os
import socket
import sys
import threading

import numpy as np
import webview
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import klein_server  # noqa: E402

TITLE = '민화 선화 변환기'


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def render_big(png, w, h, level):
    """모델 결과(약 1MP 선화)를 w×h 로 키워 화면과 같은 방식(진하기 등고선, 1px 부드러운 가장자리)으로 다시 그린다.
    수억 화소도 되도록 몇백 줄씩 나눠 그린다. 화면은 키운 뒤 흐리지만, 여기서는 원래 크기에서 같은 만큼(0.4px) 흐린 뒤 키운다."""
    a = 1 - np.asarray(Image.open(io.BytesIO(png)).convert('L'), np.float32) / 255
    a = np.minimum(1, a / max(1e-3, float(np.quantile(a, 0.995))))  # 그림마다 진하기를 상위 0.5% 기준으로
    k = np.exp(-0.5 * (np.arange(-2, 3) / 0.4) ** 2)
    k /= k.sum()
    for ax in (0, 1):
        p = np.pad(a, [(2, 2) if i == ax else (0, 0) for i in (0, 1)], mode='edge')
        a = sum(k[i] * np.take(p, range(i, i + a.shape[ax]), axis=ax) for i in range(5))
    src = Image.fromarray(a.astype(np.float32), 'F')
    sx, sy = src.width / w, src.height / h
    out = np.empty((h, w), np.uint8)
    step = max(16, 4_000_000 // w)
    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        t0, t1 = max(0, y0 - 1), min(h, y1 + 1)  # 기울기 계산에 위아래 한 줄씩 더
        b = np.asarray(src.resize((w, t1 - t0), Image.BICUBIC, box=(0, t0 * sy, src.width, t1 * sy)), np.float32)
        gy, gx = np.gradient(b)
        ink = np.clip(0.5 + (b - level) / (np.hypot(gx, gy) + 1e-4), 0, 1)
        out[y0:y1] = (255 * (1 - ink[y0 - t0:y0 - t0 + y1 - y0]) + 0.5).astype(np.uint8)
    return Image.fromarray(out, 'L')


class Api:
    """화면(js)에서 부르는 기능: PNG 저장은 운영체제 저장 창으로."""

    def __init__(self):
        self._window = None

    def _ask_path(self, name):
        path = self._window.create_file_dialog(webview.SAVE_DIALOG, save_filename=name,
                                              file_types=('PNG 그림 (*.png)',))
        if not path:
            return ''
        path = path if isinstance(path, str) else path[0]
        return path if path.lower().endswith('.png') else path + '.png'

    def save_png(self, data_url, name):
        path = self._ask_path(name)
        if path:
            with open(path, 'wb') as f:
                f.write(base64.b64decode(data_url.split(',', 1)[1]))
        return path

    def save_big(self, data_url, name, w, h, level):
        """모델 결과를 받아 고른 크기로 다시 그려 저장 (300dpi 로 적어 둔다)."""
        path = self._ask_path(name)
        if path:
            render_big(base64.b64decode(data_url.split(',', 1)[1]), int(w), int(h), float(level)).save(
                path, dpi=(300, 300), compress_level=3)
        return path


def _log_to_file():
    # pythonw 는 출력이 NUL 에 붙어 isatty() 가 참으로 나오기도 해서 이름으로도 본다
    if (sys.stdout is None or sys.stderr is None or 'pythonw' in os.path.basename(sys.executable).lower()
            or not sys.stdout.isatty()):
        f = open(os.path.join(klein_server.data_dir(), 'app.log'), 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = f
        import time
        print()
        print(time.strftime('== %Y-%m-%d %H:%M:%S 시작'), sys.platform, sys.version.split()[0])


def main():
    _log_to_file()
    backend = klein_server.make_backend()
    port = free_port()
    srv = klein_server.start_server(backend, port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=lambda: _safe(lambda: _preload(backend)), daemon=True).start()

    api = Api()
    api._window = webview.create_window(TITLE, f'http://127.0.0.1:{port}/index.html', js_api=api,
                                       width=1400, height=900, min_size=(900, 600))
    try:
        icon = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'icon.ico')
        webview.start(icon=icon if os.path.exists(icon) else None)
    finally:
        srv.shutdown()
        backend.stop()


def _preload(backend):
    """창이 뜨는 동안 미리 준비: Windows 는 변환 엔진을 띄우고, Mac 은 이미 받은 모델 하나를 메모리에 올린다."""
    if backend.name == 'comfy':
        backend.load()
        return
    ready = [m['id'] for m in klein_server.model_table(backend, klein_server.SPEC) if m['state'] == 'ready']
    if ready:
        backend.load(ready[0])


def _safe(f):
    try:
        f()
    except Exception as e:  # noqa: BLE001
        print('준비 실패:', e, file=sys.stderr)


if __name__ == '__main__':
    main()
