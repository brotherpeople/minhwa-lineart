r"""Mac 패키지 만들기 (Windows 에서도 만들 수 있음): 압축 파일 하나.

  민화 선화 변환기 (Mac)/설치.command      더블클릭 → 파이썬·mflux 설치 + /Applications/민화 선화 변환기.app 생성
  민화 선화 변환기 (Mac)/제거.command        더블클릭 → 앱·파이썬 환경 지우기 (모델은 물어보고, 기본은 남김)
  민화 선화 변환기 (Mac)/읽어주세요.txt
  민화 선화 변환기 (Mac)/payload/app/      index.html, css, js, server
  민화 선화 변환기 (Mac)/payload/icon.png

실행 권한(755)은 zip 안에 직접 적는다 (Windows 에서 만들어도 Mac 에서 바로 실행되게).
사용: python build_mac.py --out C:\...\MinhwaLineart-mac.zip
"""
import argparse
import os
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
TOP = '민화 선화 변환기 (Mac)/'


def add(z, arc, data, mode=0o644):
    info = zipfile.ZipInfo(TOP + arc, time.localtime()[:6])
    info.create_system = 3  # Unix: 권한을 external_attr 로 읽게
    info.external_attr = (0o100000 | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    z.writestr(info, data)


def lf(path):
    return open(path, 'rb').read().replace(b'\r\n', b'\n')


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
        add(z, '설치.command', lf(os.path.join(HERE, 'install.command')), 0o755)
        add(z, '제거.command', lf(os.path.join(HERE, 'uninstall.command')), 0o755)
        add(z, '읽어주세요.txt', lf(os.path.join(HERE, '읽어주세요.txt')))
        add(z, 'payload/version.txt', a.version.encode())
        add(z, 'payload/icon.png', open(os.path.join(tmp, 'icon.png'), 'rb').read())
        html = open(os.path.join(REPO, 'index.html'), encoding='utf-8').read()
        add(z, 'payload/app/index.html', html.encode('utf-8'))
        for d in ['css', 'js']:
            for f in sorted(os.listdir(os.path.join(REPO, d))):
                add(z, f'payload/app/{d}/{f}', open(os.path.join(REPO, d, f), 'rb').read())
        for f in ['klein_server.py', 'app.py', 'upscale.py']:
            add(z, f'payload/app/server/{f}', lf(os.path.join(REPO, 'server', f)))
        add(z, 'payload/app/icon.png', open(os.path.join(tmp, 'icon.png'), 'rb').read())
    print('완료:', a.out, f'{os.path.getsize(a.out) / 1e6:.1f}MB')


if __name__ == '__main__':
    main()
