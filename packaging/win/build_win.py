r"""Windows 패키지 만들기: 압축 파일 하나 (Mac 판과 같은 구조).

  민화 선화 변환기 (Windows)/설치.bat            더블클릭 → payload/install.ps1 이 변환 엔진(ComfyUI 포터블 + GGUF 노드)을
                                                 받아 %LOCALAPPDATA%\MinhwaLineart 에 설치하고 바로가기를 만든다
  민화 선화 변환기 (Windows)/읽어주세요.txt
  민화 선화 변환기 (Windows)/payload/install.ps1
  민화 선화 변환기 (Windows)/payload/uninstall.ps1  제거 (설치할 때 프로그램 폴더로 복사하고 "설치된 앱" 에 등록)
  민화 선화 변환기 (Windows)/payload/icon.png
  민화 선화 변환기 (Windows)/payload/app/       index.html, css, js, server

엔진·모델은 넣지 않는다: 엔진은 설치할 때, 모델은 프로그램 안에서 사양에 맞는 것만 내려받는다.
install.ps1 은 UTF-8 BOM + CRLF 로 넣는다 (Windows PowerShell 5.1 이 한글을 읽도록). 설치.bat·읽어주세요.txt 도 CRLF.
사용: python build_win.py --out C:\...\MinhwaLineart-win.zip
"""
import argparse
import os
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
TOP = '민화 선화 변환기 (Windows)/'
BOM = b'\xef\xbb\xbf'


def add(z, arc, data):
    info = zipfile.ZipInfo(TOP + arc, time.localtime()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    z.writestr(info, data)


def crlf(path):
    return open(path, 'rb').read().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--version', default='dev', help='설치 화면·제거 목록에 보일 버전 (예: 1.5)')
    a = ap.parse_args()
    sys.path.insert(0, os.path.dirname(HERE))
    import make_icon
    tmp = tempfile.mkdtemp()
    make_icon.make(tmp)
    with zipfile.ZipFile(a.out, 'w') as z:
        add(z, '설치.bat', crlf(os.path.join(HERE, '설치.bat')))
        add(z, '읽어주세요.txt', crlf(os.path.join(HERE, '읽어주세요.txt')))
        add(z, 'payload/install.ps1', BOM + crlf(os.path.join(HERE, 'install.ps1')).removeprefix(BOM))
        add(z, 'payload/uninstall.ps1', BOM + crlf(os.path.join(HERE, 'uninstall.ps1')).removeprefix(BOM))
        add(z, 'payload/version.txt', a.version.encode())
        add(z, 'payload/icon.png', open(os.path.join(tmp, 'icon.png'), 'rb').read())
        html = open(os.path.join(REPO, 'index.html'), encoding='utf-8').read()
        add(z, 'payload/app/index.html', html.encode('utf-8'))
        for d in ['css', 'js']:
            for f in sorted(os.listdir(os.path.join(REPO, d))):
                add(z, f'payload/app/{d}/{f}', open(os.path.join(REPO, d, f), 'rb').read())
        for f in ['klein_server.py', 'app.py', 'upscale.py']:
            add(z, f'payload/app/server/{f}', open(os.path.join(REPO, 'server', f), 'rb').read())
        add(z, 'payload/app/icon.png', open(os.path.join(tmp, 'icon.png'), 'rb').read())
    print('완료:', a.out, f'{os.path.getsize(a.out) / 1e6:.1f}MB')


if __name__ == '__main__':
    main()
