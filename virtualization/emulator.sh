#!/bin/sh
# Start a clean headless Android phone and wait until it is ready. Needs the Android SDK and /dev/kvm.
#
#   virtualization/emulator.sh start NAME [API]    creates the phone if needed; -wipe-data at every start
#   virtualization/emulator.sh stop
#
# adb and the emulator console listen on 127.0.0.1 only. Do not publish them: they have no authentication.
set -eu
sdk=${ANDROID_HOME:?set ANDROID_HOME}
PATH=$sdk/cmdline-tools/latest/bin:$sdk/platform-tools:$sdk/emulator:$PATH
# Without it avdmanager and the emulator can look in different places, for example when XDG_CONFIG_HOME is set.
export ANDROID_AVD_HOME="${ANDROID_AVD_HOME:-$HOME/.android/avd}"
mkdir -p "$ANDROID_AVD_HOME"
command=${1:-}

case $command in
  start)
    name=$2 api=${3:-35}
    [ -w /dev/kvm ] || { echo "/dev/kvm non accessibile: senza KVM Android è inutilizzabile." >&2; exit 1; }
    image="system-images;android-$api;google_apis;x86_64"
    yes | sdkmanager --licenses >/dev/null || true
    sdkmanager --install emulator platform-tools "platforms;android-$api" "$image" >/dev/null
    emulator -list-avds | grep -qx "$name" || echo no | avdmanager create avd -n "$name" -k "$image" -d pixel_6
    log=${EMULATOR_LOG:-/tmp/emulator-$name.log}
    nohup emulator -avd "$name" -wipe-data -no-window -no-audio -no-boot-anim -no-snapshot \
      -gpu swiftshader_indirect -memory 3072 -cores 2 -partition-size "${EMULATOR_DISK_MB:-6144}" -no-metrics >"$log" 2>&1 &
    pid=$!
    sleep 5
    kill -0 $pid 2>/dev/null || { echo "L'emulatore non è partito:" >&2; tail -30 "$log" >&2; exit 1; }
    if ! timeout 420 sh -c 'adb wait-for-device; until [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d "\r")" = 1 ]; do sleep 2; done'; then
      echo "Android non si è avviato:" >&2; tail -30 "$log" >&2; exit 1
    fi
    # The shared storage is mounted a little after the boot is declared complete.
    timeout 60 sh -c 'until adb shell ls /sdcard/DCIM >/dev/null 2>&1; do sleep 1; done'
    for scale in window_animation_scale transition_animation_scale animator_duration_scale; do
      adb shell settings put global $scale 0
    done
    # Otherwise "Messages isn't responding" covers the screen and that app receives no more SMS. Android closes it instead.
    adb shell settings put global hide_error_dialogs 1
    adb shell input keyevent 82
    echo "Android $(adb shell getprop ro.build.version.release | tr -d '\r') pronto." ;;
  stop)
    adb emu kill || true
    timeout 60 sh -c 'while adb get-state >/dev/null 2>&1; do sleep 1; done' ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
