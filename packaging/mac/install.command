#!/bin/bash
# 민화 선화 변환기 — Mac 설치 (Finder 에서 더블클릭하면 터미널에서 실행됩니다).
# 하는 일: 파이썬 3.12 + mflux 를 사용자 폴더에 설치하고, 응용 프로그램 폴더에 "민화 선화 변환기.app" 을 만듭니다.
# 모델은 여기서 받지 않습니다. 프로그램을 열고 "모델" 에서 이 Mac 이 돌릴 수 있는 것만 받습니다.
set -e
NAME="민화 선화 변환기"
SRC="$(cd "$(dirname "$0")" && pwd)"
SUP="$HOME/Library/Application Support/MinhwaLineart"
APPS="/Applications"
[ -w "$APPS" ] || APPS="$HOME/Applications"
APP="$APPS/$NAME.app"

fail() { echo; echo "설치하지 못했습니다: $1"; echo "이 창을 닫으려면 아무 키나 누르세요."; read -r -n 1; exit 1; }

echo "== $NAME 설치"
[ "$(uname -m)" = "arm64" ] || fail "Apple 실리콘(M1 이상) Mac 이 필요합니다. 이 Mac 은 $(uname -m) 입니다."
MEM=$(( $(sysctl -n hw.memsize) / 1073741824 ))
echo "   메모리 ${MEM}GB"
[ "$MEM" -ge 15 ] || fail "메모리가 16GB 이상이어야 합니다 (이 Mac: ${MEM}GB)."

echo "== 1/3 uv (파이썬 관리 도구)"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh || fail "uv 를 설치하지 못했습니다 (인터넷 연결 확인)."
fi

echo "== 2/3 파이썬 3.12 + mflux + 프로그램 창 (몇 분 걸립니다)"
mkdir -p "$SUP"
uv venv --allow-existing --python 3.12 "$SUP/venv" || fail "파이썬 환경을 만들지 못했습니다."
uv pip install --python "$SUP/venv/bin/python" "mflux>=0.24" "pywebview>=6" psutil pillow torch spandrel || fail "패키지를 설치하지 못했습니다."

echo "== 3/3 $APP 만들기"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp -R "$SRC/payload/app" "$APP/Contents/Resources/app"
cat > "$APP/Contents/MacOS/run" <<'EOS'
#!/bin/bash
SUP="$HOME/Library/Application Support/MinhwaLineart"
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
if [ ! -x "$SUP/venv/bin/python" ]; then
  osascript -e 'display alert "민화 선화 변환기" message "설치가 끝나지 않았습니다. 설치.command 를 다시 실행해 주세요."'
  exit 1
fi
exec "$SUP/venv/bin/python" "$RES/app/server/app.py"
EOS
chmod +x "$APP/Contents/MacOS/run"
cat > "$APP/Contents/Info.plist" <<EOP
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>local.minhwa.lineart</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>run</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOP
# 아이콘 (icon.png → AppIcon.icns)
ICS="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$ICS"
for s in 16 32 128 256 512; do
  sips -z $s $s "$SRC/payload/icon.png" --out "$ICS/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$SRC/payload/icon.png" --out "$ICS/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICS" -o "$APP/Contents/Resources/AppIcon.icns" || echo "   (아이콘은 건너뜀)"
xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true
touch "$APP"

echo
echo "설치가 끝났습니다: $APP"
echo "Launchpad 나 응용 프로그램 폴더에서 \"$NAME\" 을 여세요."
echo "처음 열면 왼쪽 \"모델\" 에서 klein 4B 를 내려받습니다 (원본 약 15GB 를 받아 8.6GB 로 줄여 저장)."
open "$APP"
echo "이 창은 닫아도 됩니다."
