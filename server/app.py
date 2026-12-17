"""민화 선화 변환기 — 데스크탑 프로그램 (2026-12-09).

브라우저 대신 프로그램 창(pywebview)에 index.html 화면을 띄우고, 변환 서버(klein_server)는 안에서 같이 돈다.
창을 닫으면 서버와 (이 프로그램이 띄운) ComfyUI 도 함께 꺼진다.
  Windows: ComfyUI 로 변환 (꺼져 있으면 창 없이 띄움). 패키지는 packaging/win/build_win.py
  Mac    : mflux 로 변환. 패키지는 packaging/mac/build_mac.py
실행: pythonw app.py
창 없이(pythonw·.app) 돌 때는 출력과 오류를 데이터 폴더의 app.log 에 남긴다.
"""
import base64
import os
import socket
import sys
import threading

import webview

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import klein_server  # noqa: E402

TITLE = '민화 선화 변환기'


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Api:
    """화면(js)에서 부르는 기능: PNG 저장은 운영체제 저장 창으로."""

    def __init__(self):
        self._window = None

    def save_png(self, data_url, name):
        path = self._window.create_file_dialog(webview.SAVE_DIALOG, save_filename=name,
                                              file_types=('PNG 그림 (*.png)',))
        if not path:
            return ''
        path = path if isinstance(path, str) else path[0]
        if not path.lower().endswith('.png'):
            path += '.png'
        with open(path, 'wb') as f:
            f.write(base64.b64decode(data_url.split(',', 1)[1]))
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
