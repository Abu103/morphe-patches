#!/usr/bin/env bash
# Runs INSIDE android-emulator-runner (it sets ANDROID_SERIAL). Invoked as one line:
#   script: bash .github/scripts/capture3051.sh
# The action runs every line of its `script:` input as a separate `sh -c`, so functions, loops and
# variables cannot live in the workflow itself.
set -uo pipefail

OUT=${OUT_DIR:-out}
APKS=${APK_DIR:-apks}
DEV=${DEV_NAME:-a03}
SIZE=${SIZE:-720x1600}
DENSITY=${DENSITY:-280}
KEY=${PCT_KEY:-morphe_enlarge_collapse_button_percentage}
PREFS_FILE=${PREFS_FILE:-morphe_prefs.xml}   # replaced by the real file name found after the first launch
PREF_TYPE=${PREF_TYPE:-int}                  # int | string  (check the setting class in source)
VIDEO_URL=${VIDEO_URL:-https://www.youtube.com/watch?v=aqz-KE-bpKQ}
PCTS=${PCTS:-"100 105 125 150 175 200 250"}
LOAD_WAIT=${LOAD_WAIT:-12}

W=${SIZE%x*}; H=${SIZE#*x}
PX=$((W / 2)); PY=$((W * 9 / 32))   # portrait: centre of the 16:9 player at the top
LX=$((H / 2)); LY=$((W / 2))        # landscape: centre of the screen

mkdir -p "$OUT"
: > "$OUT/status.txt"
: > "$OUT/view-sizes.txt"
printf '| file | variant | view | pct | collapse button WxH | size check |\n|---|---|---|---|---|---|\n' > "$OUT/index-rows.md"
declare -A BASE
note() { echo "$*" | tee -a "$OUT/status.txt"; }
trap 'adb logcat -d > "$OUT/logcat.txt" 2>&1 || true' EXIT

# ---- pure parsers (text on stdin) ----
box_to_wh()   { awk -F'[,-]' 'NF>=4 {print ($3-$1) "x" ($4-$2)}'; }           # "83,0-208,125" -> 125x125
brk_to_wh()   { awk -F'[][,]' 'NF>=6 {print ($5-$2) "x" ($6-$3)}'; }          # "[0,0][125,125]" -> 125x125
pick_visible_box() { grep -E 'TouchImageView\{[0-9a-f]+ V[^ ]* .*player_collapse_button' | head -1 | grep -oE '[0-9]+,[0-9]+-[0-9]+,[0-9]+' | head -1; }
pick_ui_bounds()   { grep -oE 'resource-id="[^"]*player_collapse_button"[^>]*bounds="\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]"' | head -1 | grep -oE '\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]'; }

# ---- device helpers ----
view_wh() {   # collapse button size if it is visible right now, else empty
  local r
  r=$(adb shell dumpsys activity top 2>/dev/null | pick_visible_box | box_to_wh)
  if [ -z "$r" ]; then
    adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
    r=$(adb shell cat /sdcard/ui.xml 2>/dev/null | pick_ui_bounds | brk_to_wh)
  fi
  echo "$r"
}
rotate() { adb shell settings put system accelerometer_rotation 0; adb shell settings put system user_rotation "$1"; sleep 4; }
ensure_controls() {   # $1 x, $2 y : tap until the collapse button is visible (max 6 tries, 2 s apart)
  local i
  for i in 1 2 3 4 5 6; do
    [ -n "$(view_wh)" ] && return 0
    adb shell input tap "$1" "$2"; sleep 2
  done
  return 1
}
pkgs() { adb shell pm list packages -3 | tr -d '\r' | sed 's/^package://' | sort; }
install_target() {   # file -> install; directory -> split install
  if [ -d "$1" ]; then adb install-multiple -r "$1"/*.apk; else adb install -r "$1"; fi
}
write_pref() {   # $1 value
  local body
  if [ "$PREF_TYPE" = string ]; then body="<string name=\"$KEY\">$1</string>"; else body="<int name=\"$KEY\" value=\"$1\" />"; fi
  printf "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n    %s\n</map>\n" "$body" > /tmp/prefs.xml
  adb push /tmp/prefs.xml /data/local/tmp/prefs.xml >/dev/null
  adb shell "mkdir -p /data/data/$PKG/shared_prefs; cp /data/local/tmp/prefs.xml /data/data/$PKG/shared_prefs/$PREFS_FILE; chown -R $UIDGID /data/data/$PKG/shared_prefs; chmod 660 /data/data/$PKG/shared_prefs/$PREFS_FILE; restorecon -R /data/data/$PKG/shared_prefs 2>/dev/null; true"
  adb shell "cat /data/data/$PKG/shared_prefs/$PREFS_FILE" | tee -a "$OUT/prefs-seeded.txt"
}
start_video() {
  adb shell am force-stop "$PKG"; sleep 1
  adb shell am start -W -a android.intent.action.VIEW -d "$VIDEO_URL" "$PKG" >/dev/null || note "WARN launch failed for $PKG"
  sleep "$LOAD_WAIT"
}
shot() { adb exec-out screencap -p > "$OUT/$1"; }
add_row() {  # file variant view pct wh
  local chk="n/a" base exp diff w
  w=${5%%x*}
  if [ -n "$5" ] && [ "$4" != stock ]; then
    base=${BASE["$2-$3"]:-}
    if [ -n "$base" ]; then
      exp=$(( (base * $4 + 50) / 100 )); diff=$(( w > exp ? w - exp : exp - w ))
      if [ "$diff" -le 2 ]; then chk="PASS (expected ~${exp}px)"; else chk="WARN (expected ~${exp}px)"; fi
    fi
  fi
  [ -z "$5" ] && chk="NO BUTTON FOUND"
  echo "| $1 | $2 | $3 | $4 | ${5:-none} | $chk |" >> "$OUT/index-rows.md"
  echo "$DEV $2 $3 $4 ${5:-none} $chk" >> "$OUT/view-sizes.txt"
}

# ---- device setup ----
adb root >/dev/null 2>&1 || true
adb wait-for-device
adb shell wm size "$SIZE"
adb shell wm density "$DENSITY"
adb shell setenforce 0 || true
note "device profile: $DEV $SIZE @ $DENSITY"
note "ABI list: $(adb shell getprop ro.product.cpu.abilist | tr -d '\r')"
note "Android: $(adb shell getprop ro.build.version.release | tr -d '\r')  wm: $(adb shell wm size | tr -d '\r' | tr '\n' ' ')"

if ! adb install -r "$APKS/gms.apk" 2>&1 | tee "$OUT/install-gms.log" | grep -q '^Success'; then
  note "FAIL GmsCore install: $(tail -2 "$OUT/install-gms.log" | tr '\n' ' ')"
fi

captured=0
for target in "$APKS"/clone3051-*.apk "$APKS"/stock*.apk "$APKS"/stock*/; do
  [ -e "$target" ] || continue
  target=${target%/}
  name=$(basename "$target" .apk); variant=${name#clone3051-}
  note "=== variant $variant ($target) ==="
  before=$(pkgs)
  if ! install_target "$target" 2>&1 | tee "$OUT/install-$variant.log" | grep -q '^Success'; then
    note "FAIL install $variant: $(tail -2 "$OUT/install-$variant.log" | tr '\n' ' ')"
    continue
  fi
  PKG=$(comm -13 <(echo "$before") <(pkgs) | head -1)
  [ -n "$PKG" ] || { note "FAIL could not detect package of $variant"; continue; }
  UIDGID=$(adb shell stat -c %u:%g "/data/data/$PKG" | tr -d '\r')
  note "package=$PKG uid:gid=$UIDGID"

  # first launch: creates the app data and the real prefs file; screenshot for diagnosis
  rotate 0
  start_video
  shot "3051-firstrun-$variant-$DEV.png"
  adb shell "ls -l /data/data/$PKG/shared_prefs" 2>&1 | tee "$OUT/prefs-list-$variant.txt"
  found=$(adb shell "ls /data/data/$PKG/shared_prefs" 2>/dev/null | tr -d '\r' | grep -iE 'morphe.*pref|pref' | head -1 || true)
  [ -n "$found" ] && PREFS_FILE=$found
  note "prefs file: $PREFS_FILE"

  if [[ "$name" == stock* ]]; then list="stock"; else list="$PCTS"; fi
  for pct in $list; do
    note "--- $DEV $variant $pct ---"
    adb shell am force-stop "$PKG"
    [ "$pct" != stock ] && write_pref "$pct"
    rotate 0
    start_video
    ensure_controls "$PX" "$PY" || note "WARN no controls (portrait $pct)"
    adb shell input tap "$PX" "$PY"; sleep 1            # pause so the frame and controls stay put
    ensure_controls "$PX" "$PY" || note "WARN no controls after pause (portrait $pct)"
    sleep 1
    f="3051-portrait-$variant-$pct-$DEV.png"; shot "$f"
    wh=$(view_wh); [ "$pct" = 100 ] && [ -n "$wh" ] && BASE["$variant-portrait"]=${wh%%x*}
    add_row "$f" "$variant" portrait "$pct" "$wh"

    rotate 1
    ensure_controls "$LX" "$LY" || note "WARN no controls (fullscreen $pct)"
    sleep 1
    f="3051-fullscreen-$variant-$pct-$DEV.png"; shot "$f"
    wh=$(view_wh); [ "$pct" = 100 ] && [ -n "$wh" ] && BASE["$variant-fullscreen"]=${wh%%x*}
    add_row "$f" "$variant" fullscreen "$pct" "$wh"
    rotate 0
    captured=$((captured + 1))
  done
  adb uninstall "$PKG" >/dev/null 2>&1 || true
done

{
  echo "# #3051 emulator screenshots: $DEV"
  echo
  echo "- Android $(adb shell getprop ro.build.version.release | tr -d '\r') google_apis x86_64 emulator, $SIZE, density $DENSITY"
  echo "- video: $VIDEO_URL (paused, controls shown)"
  echo "- ABI list: $(adb shell getprop ro.product.cpu.abilist | tr -d '\r')"
  echo "- size check: collapse button width vs round(width at 100% x pct/100), tolerance 2 px"
  echo
  cat "$OUT/index-rows.md"
} > "$OUT/index.md"
rm -f "$OUT/index-rows.md"
cat "$OUT/index.md"
[ "$captured" -gt 0 ] || { note "FAIL nothing captured"; exit 1; }
