#!/usr/bin/env bash
# کارت NVIDIA را برمی‌گرداند: «nvidia-smi has failed because it couldn't communicate
# with the NVIDIA driver» یعنی درایور هست ولی ماژول کرنلش لود نشده (اغلب بعد از
# آپدیت کرنل یا sleep). این اسکریپت نردبان را می‌رود و آخرش می‌گوید چه شد.
#
#   ./scripts/gpu-recover.sh        # یک بار رمز sudo می‌پرسد، بقیه خودکار
set -uo pipefail
cd "$(dirname "$0")/.."

say()  { printf '%s\n' "$*"; }
ok()   { printf '\033[1;32m✅ %s\033[0m\n' "$*"; }
bad()  { printf '\033[1;31m⛔ %s\033[0m\n' "$*"; }
step() { printf '\n\033[1;35m── %s\033[0m\n' "$*"; }

card() {
  nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null | head -1
}

if nvidia-smi >/dev/null 2>&1; then
  ok "کارت از قبل آماده است: $(card)"
  exit 0
fi

step "وضعیت فعلی"
say "  کرنل:   $(uname -r)"
say "  ماژول nvidia لودشده: $(lsmod 2>/dev/null | grep -c '^nvidia' || true)"
if command -v mokutil >/dev/null 2>&1; then
  sb="$(mokutil --sb-state 2>/dev/null | head -1)"
  [ -n "$sb" ] && say "  Secure Boot: $sb"
fi
say "  خطای smi: $(nvidia-smi 2>&1 | grep -iv '^$' | head -1 | cut -c1-100)"

if ! command -v sudo >/dev/null 2>&1; then
  bad "sudo نیست؛ این اسکریپت باید روی همان ماشینی اجرا شود که کارت دارد."
  exit 2
fi

step "نردبان ترمیم (رمز sudo را یک بار می‌پرسد)"
sudo bash -s <<'EOS'
set -u
echo "  ۱) modprobe nvidia"
modprobe nvidia 2>&1 | tail -2
# ماندگار: ماژول بعد از هر ری‌استارت/آپدیت کرنل خودش لود شود (تا دیگر تکرار نشود)
if lsmod 2>/dev/null | grep -q '^nvidia ' ; then
  echo "nvidia" > /etc/modules-load.d/nvidia.conf && echo "     ثبت شد: /etc/modules-load.d/nvidia.conf"
fi
nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null && exit 0

echo "  ۲) آیا ماژول برای همین کرنل ساخته شده؟"
if command -v dkms >/dev/null 2>&1; then
  dkms status 2>&1 | head -8
else
  echo "     dkms نصب نیست"
fi
MODDIR="/lib/modules/$(uname -r)"
if [ -d "$MODDIR" ]; then
  found="$(find "$MODDIR" -name 'nvidia.ko*' 2>/dev/null | head -3)"
  if [ -n "$found" ]; then echo "     ماژول هست: $found"; else
    echo "     هیچ nvidia.ko برای کرنل $(uname -r) نیست ← درایور برای این کرنل ساخته نشده"
  fi
else
  echo "     پوشهٔ ماژول‌های کرنل $(uname -r) نیست (کرنل تازه آپدیت شده؟)"
fi

echo "  ۳) ساخت ماژول برای کرنل فعلی (dkms autoinstall)"
if command -v dkms >/dev/null 2>&1; then
  dkms autoinstall 2>&1 | tail -5
  depmod -a 2>/dev/null
  modprobe nvidia 2>&1 | tail -2
  nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null && exit 0
fi
exit 1
EOS
rc=$?

if nvidia-smi >/dev/null 2>&1; then
  ok "کارت برگشت: $(card)"
  say "  حالا: ./scripts/studio.sh --gpu-check"
  exit 0
fi

step "ماژول با modprobe/dkms بالا نیامد — درایور برای این کرنل نیست"
if command -v ubuntu-drivers >/dev/null 2>&1; then
  say "  این را بزن (خودش درایور سازگار را نصب می‌کند):"
  say "    sudo ubuntu-drivers install"
else
  pkgs="$(dpkg -l 2>/dev/null | awk '/nvidia-driver-[0-9]/{print $2}' | head -3 | tr '\n' ' ')"
  say "  بستهٔ نصب‌شده: ${pkgs:-هیچ}"
  say "  بعد: sudo apt install --reinstall ${pkgs:-nvidia-driver-550}"
fi
say "  بعد از نصب یک ری‌استارت لازم است:  sudo reboot"
say "  و بعد از بالا آمدن:               ./scripts/studio.sh --gpu-check"
if command -v mokutil >/dev/null 2>&1 && mokutil --sb-state 2>/dev/null | grep -qi enabled; then
  bad "Secure Boot روشن است؛ ماژول NVIDIA بدون امضا لود نمی‌شود."
  say "  در منوی MOK هنگام بوت ثبت کن (sudo mokutil --import /var/lib/shim-signed/mok/MOK.der)"
  say "  یا Secure Boot را در BIOS خاموش کن."
fi
exit 1
