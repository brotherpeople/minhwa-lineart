"""프로그램 아이콘: 한지색 바탕에 붉은 낙관 모양, 안에 흰 글자 '선'. icon.png(1024) 와 icon.ico 를 만든다.
사용: python make_icon.py <나갈 폴더>
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

FONTS = ['C:/Windows/Fonts/malgunbd.ttf', '/System/Library/Fonts/AppleSDGothicNeo.ttc']


def make(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    S = 1024
    im = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([40, 40, S - 40, S - 40], radius=200, fill=(246, 240, 228, 255))  # 한지
    d.rounded_rectangle([190, 190, S - 190, S - 190], radius=70, fill=(178, 67, 47, 255))  # 낙관 (화면 강조색 #b2432f)
    font = next((ImageFont.truetype(f, 470) for f in FONTS if os.path.exists(f)), ImageFont.load_default())
    box = d.textbbox((0, 0), '선', font=font)
    d.text(((S - (box[2] - box[0])) / 2 - box[0], (S - (box[3] - box[1])) / 2 - box[1]), '선', font=font,
           fill=(255, 255, 255, 255))
    im.save(os.path.join(out_dir, 'icon.png'))
    im.save(os.path.join(out_dir, 'icon.ico'), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == '__main__':
    make(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
