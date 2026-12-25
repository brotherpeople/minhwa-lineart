#!/bin/bash
# 민화 선화 변환기 — Mac 설치 (Finder 에서 더블클릭하면 터미널에서 실행됩니다).
# 하는 일: 이전 버전을 먼저 지우고(모델·설정은 기본으로 남김, 제거.command), 파이썬 3.12 + mflux 를 사용자 폴더에
# 새로 설치하고, 응용 프로그램 폴더에 "민화 선화 변환기.app" 을 만듭니다.
# 모델은 여기서 받지 않습니다. 프로그램을 열고 "모델" 에서 이 Mac 이 돌릴 수 있는 것만 받습니다.
set -e
NAME="민화 선화 변환기"
SRC="$(cd "$(dirname "$0")" && pwd)"
SUP="$HOME/Library/Application Support/MinhwaLineart"
APPS="/Applications"
[ -w "$APPS" ] || APPS="$HOME/Applications"
APP="$APPS/$NAME.app"
VERSION="$(cat "$SRC/payload/version.txt" 2>/dev/null || echo dev)"
START=$(date +%s)
elapsed() { local s=$(( $(date +%s) - START )); printf '%d분 %02d초' $((s / 60)) $((s % 60)); }
step() { printf '\033]0;%s 설치 중 - %s (창을 닫지 마세요)\007' "$NAME" "$1"; echo; echo "== $1   (지금까지 $(elapsed))"; }

fail() { echo; echo "설치하지 못했습니다: $1"; echo "이 창을 닫으려면 아무 키나 누르세요."; read -r -n 1; exit 1; }

printf '\033]0;%s 설치 중 (창을 닫지 마세요)\007' "$NAME"
echo "== $NAME $VERSION 설치"
echo "   처음 설치는 인터넷 속도에 따라 5~20분 걸립니다."
echo "   글자가 한동안 그대로여도 멈춘 것이 아닙니다. '설치가 끝났습니다' 가 나올 때까지 이 창을 닫지 마세요."
[ "$(uname -m)" = "arm64" ] || fail "Apple 실리콘(M1 이상) Mac 이 필요합니다. 이 Mac 은 $(uname -m) 입니다."
MEM=$(( $(sysctl -n hw.memsize) / 1073741824 ))
echo "   메모리 ${MEM}GB"
[ "$MEM" -ge 15 ] || fail "메모리가 16GB 이상이어야 합니다 (이 Mac: ${MEM}GB)."

step "1/4 이전 버전 정리"
if [ -d "$SUP" ] || [ -d "/Applications/$NAME.app" ] || [ -d "$HOME/Applications/$NAME.app" ]; then
  OLD="$(cat "$SUP/version.txt" 2>/dev/null || true)"   # v1.5 이전 설치에는 없다 (set -e 로 멈추지 않게)
  echo "   이전 버전${OLD:+($OLD)}이 설치되어 있습니다. 지우고 $VERSION 을(를) 새로 설치합니다."
  echo "   내려받은 모델과 프롬프트 설정은 남겨 두면 새 버전에서 그대로 씁니다."
  read -r -p "   모델과 설정까지 모두 지우고 처음부터 설치할까요? 지우려면 y, 남기려면 그냥 Enter: " ANS
  case "$ANS" in y|Y|yes|ㅛ|예|네) bash "$SRC/제거.command" --from-installer --all; echo "   모두 지웠습니다." ;;
    *) bash "$SRC/제거.command" --from-installer; echo "   이전 버전을 지웠습니다 (모델·설정은 남김)." ;; esac
else
  echo "   처음 설치입니다."
fi

step "2/4 uv (파이썬 관리 도구)"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh || fail "uv 를 설치하지 못했습니다 (인터넷 연결 확인)."
fi

step "3/4 파이썬 3.12 + mflux + PyTorch + 프로그램 창 (약 1GB, 몇 분)"
echo "   (아래에 받는 막대와 숫자가 움직이면 받는 중입니다)"
mkdir -p "$SUP"
uv venv --allow-existing --python 3.12 "$SUP/venv" || fail "파이썬 환경을 만들지 못했습니다."
uv pip install --python "$SUP/venv/bin/python" "mflux>=0.24" "pywebview>=6" psutil pillow torch spandrel || fail "패키지를 설치하지 못했습니다."

step "4/4 $APP 만들기"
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
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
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
echo "$VERSION" > "$SUP/version.txt"
cp "$SRC/제거.command" "$SUP/제거.command" && chmod +x "$SUP/제거.command"   # 설치 폴더를 지워도 지울 수 있게

printf '\033]0;%s 설치 완료\007' "$NAME"
echo
echo "설치가 끝났습니다 ($(elapsed) 걸림): $APP"
echo "Launchpad 나 응용 프로그램 폴더에서 \"$NAME\" 을 여세요."
echo "처음 열면 왼쪽 \"모델\" 에서 klein 4B 를 내려받습니다 (원본 약 15GB 를 받아 8.6GB 로 줄여 저장)."
echo "지울 때는 이 폴더나 \"$SUP\" 의 \"제거.command\" 를 더블클릭하세요."
open "$APP"
echo "이 창은 닫아도 됩니다."
