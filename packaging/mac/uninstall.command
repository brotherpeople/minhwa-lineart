#!/bin/bash
# 민화 선화 변환기 — Mac 제거 (Finder 에서 더블클릭).
# 혼자 실행: 앱과 파이썬 환경을 지우고, 모델과 설정까지 지울지 묻는다 (기본: 남김).
# 설치가 부를 때(--from-installer): 묻지 않고 지운다. --all 이면 모델까지.
NAME="민화 선화 변환기"
SUP="$HOME/Library/Application Support/MinhwaLineart"
FROM=0; ALL=0
for a in "$@"; do
  case "$a" in --from-installer) FROM=1 ;; --all) ALL=1 ;; esac
done

if [ "$FROM" = 0 ]; then
  printf '\033]0;%s 제거\007' "$NAME"
  echo "== $NAME 제거"
  if [ ! -d "$SUP" ] && [ ! -d "/Applications/$NAME.app" ] && [ ! -d "$HOME/Applications/$NAME.app" ]; then
    echo "   설치되어 있지 않습니다."; exit 0
  fi
  MODELS=$(du -sh "$SUP/models" 2>/dev/null | cut -f1)
  echo "   앱과 파이썬 환경을 지웁니다."
  echo "   내려받은 모델(${MODELS:-0B})과 프롬프트 설정은 남겨 두면, 다시 설치할 때 그대로 씁니다."
  read -r -p "   모델과 설정까지 모두 지울까요? 지우려면 y, 남기려면 그냥 Enter: " ANS
  case "$ANS" in y|Y|yes|ㅛ|예|네) ALL=1 ;; esac
fi

# 1. 켜져 있는 프로그램을 끈다
if pgrep -f "MinhwaLineart/venv/bin/python" >/dev/null 2>&1; then
  echo "   켜져 있는 프로그램을 끕니다..."
  osascript -e "quit app \"$NAME\"" >/dev/null 2>&1 || true
  sleep 2
  pkill -f "MinhwaLineart/venv/bin/python" 2>/dev/null || true
  sleep 1
fi

# 2. 파일
rm -rf "/Applications/$NAME.app" "$HOME/Applications/$NAME.app"
if [ "$ALL" = 1 ]; then
  echo "   앱, 파이썬 환경, 모델, 설정을 모두 지웁니다..."
  rm -rf "$SUP"
else
  rm -rf "$SUP/venv" "$SUP/version.txt" "$SUP/제거.command"
fi

if [ "$FROM" = 0 ]; then
  echo
  if [ "$ALL" = 1 ]; then echo "$NAME 을(를) 모두 지웠습니다."
  else echo "$NAME 을(를) 지웠습니다. 모델과 설정은 $SUP 에 남아 있습니다."; fi
  echo "이 창은 닫아도 됩니다."
fi
