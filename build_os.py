#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║           PyOS Builder — Bootovatelný Linux ISO Tvůrce           ║
║         Pro 64-bit AMD Ryzen 7 + AMD GPU (VirtualBox ready)      ║
╚══════════════════════════════════════════════════════════════════╝

Tento skript vytvoří plně bootovatelný Linux ISO s grafickým UI.
Podporuje: VirtualBox, QEMU, fyzický USB boot

POŽADAVKY (spouštět na Ubuntu/Debian Linux jako root):
  sudo apt install -y debootstrap squashfs-tools grub-pc-bin grub-efi-amd64-bin
                      xorriso mtools dosfstools

POUŽITÍ:
  sudo python3 build_os.py

Výsledek: ./PyOS-1.0-amd64.iso  (~800 MB)
"""

import os
import sys
import subprocess
import shutil
import time
import urllib.request
import json
from pathlib import Path

# ─────────────────────────────────────────────
#  KONFIGURACE
# ─────────────────────────────────────────────
CONFIG = {
    "os_name":        "PyOS",
    "os_version":     "1.0",
    "os_codename":    "Amber",
    "arch":           "amd64",
    "hostname":       "pyos",
    "username":       "user",
    "password":       "pyos123",
    "root_password":  "root",
    "locale":         "cs_CZ.UTF-8",
    "timezone":       "Europe/Prague",
    "keyboard":       "cz",
    "debian_mirror":  "http://deb.debian.org/debian",
    "debian_suite":   "bookworm",
    "desktop":        "xfce4",          # xfce4 | openbox | lxde
    "work_dir":       "/tmp/pyos_build",
    "output_iso":     "./PyOS-1.0-amd64.iso",
    # Barvy pro terminálový výstup
    "colors": {
        "header":  "\033[95m",
        "blue":    "\033[94m",
        "cyan":    "\033[96m",
        "green":   "\033[92m",
        "yellow":  "\033[93m",
        "red":     "\033[91m",
        "bold":    "\033[1m",
        "end":     "\033[0m",
    }
}

# ─────────────────────────────────────────────
#  POMOCNÉ FUNKCE
# ─────────────────────────────────────────────
C = CONFIG["colors"]

def banner():
    print(f"""
{C['cyan']}{C['bold']}
 ██████╗ ██╗   ██╗ ██████╗ ███████╗
 ██╔══██╗╚██╗ ██╔╝██╔═══██╗██╔════╝
 ██████╔╝ ╚████╔╝ ██║   ██║███████╗
 ██╔═══╝   ╚██╔╝  ██║   ██║╚════██║
 ██║        ██║   ╚██████╔╝███████║
 ╚═╝        ╚═╝    ╚═════╝ ╚══════╝
     {C['yellow']}B U I L D E R  v1.0{C['end']}
{C['cyan']} ──────────────────────────────────
 Bootovatelný Linux ISO tvůrce
 AMD Ryzen 7 + AMD GPU optimized
 Target: VirtualBox / USB boot
 ──────────────────────────────────{C['end']}
""")

def log(msg, level="info"):
    icons = {"info": "ℹ", "ok": "✓", "warn": "⚠", "err": "✗", "step": "▶", "build": "⚙"}
    colors_map = {
        "info": C['blue'], "ok": C['green'], "warn": C['yellow'],
        "err": C['red'], "step": C['cyan'], "build": C['header']
    }
    icon = icons.get(level, "•")
    color = colors_map.get(level, "")
    ts = time.strftime("%H:%M:%S")
    print(f"  {color}{C['bold']}[{ts}] {icon}  {msg}{C['end']}")

def progress_bar(label, total=30):
    sys.stdout.write(f"  {C['cyan']}  {label} [")
    for i in range(total):
        time.sleep(0.05)
        sys.stdout.write("█")
        sys.stdout.flush()
    sys.stdout.write(f"] {C['green']}DONE{C['end']}\n")

def run(cmd, check=True, capture=False, chroot=None):
    """Spustí příkaz, volitelně uvnitř chroot."""
    if chroot:
        cmd = f"chroot {chroot} /bin/bash -c {repr(cmd)}"
    if capture:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        return r.stdout.strip()
    else:
        result = subprocess.run(cmd, shell=True)
        if check and result.returncode != 0:
            log(f"Příkaz selhal: {cmd}", "err")
            sys.exit(1)
        return result.returncode

def check_root():
    if os.geteuid() != 0:
        log("Skript musí být spuštěn jako root: sudo python3 build_os.py", "err")
        sys.exit(1)

def check_dependencies():
    log("Kontrola závislostí...", "step")
    deps = {
        "debootstrap": "debootstrap",
        "mksquashfs":  "squashfs-tools",
        "xorriso":     "xorriso",
        "grub-mkimage":"",
        "mkfs.msdos":  "dosfstools",
    }
    missing = []
    for binary, pkg in deps.items():
        if not shutil.which(binary):
            missing.append(pkg)

    if missing:
        log(f"Instaluji chybějící závislosti: {' '.join(missing)}", "warn")
        run(f"apt-get update -qq && apt-get install -y -qq {' '.join(missing)} "
            f"grub-pc-bin grub-efi-amd64-bin mtools")
    log("Všechny závislosti jsou připraveny.", "ok")

# ─────────────────────────────────────────────
#  KROK 1: PŘIPRAVIT ADRESÁŘOVOU STRUKTURU
# ─────────────────────────────────────────────
def setup_dirs():
    log("Připravuji adresářovou strukturu...", "step")
    wd = CONFIG["work_dir"]
    dirs = [
        f"{wd}/chroot",
        f"{wd}/image/live",
        f"{wd}/image/isolinux",
        f"{wd}/image/boot/grub",
        f"{wd}/image/EFI/boot",
        f"{wd}/staging",
    ]
    if os.path.exists(wd):
        log("Čistím předchozí build...", "warn")
        # Bezpečné odchytnutí pokud jsou připojeny bind mounts
        run(f"umount -lf {wd}/chroot/proc {wd}/chroot/sys {wd}/chroot/dev/pts "
            f"{wd}/chroot/dev 2>/dev/null || true", check=False)
        shutil.rmtree(wd, ignore_errors=True)

    for d in dirs:
        os.makedirs(d, exist_ok=True)
    log("Adresářová struktura připravena.", "ok")

# ─────────────────────────────────────────────
#  KROK 2: DEBOOTSTRAP — základ Debian systému
# ─────────────────────────────────────────────
def run_debootstrap():
    log("Stahuji základní Debian systém (debootstrap)...", "step")
    log(f"  Mirror: {CONFIG['debian_mirror']}", "info")
    log(f"  Suite:  {CONFIG['debian_suite']} ({CONFIG['arch']})", "info")

    chroot = f"{CONFIG['work_dir']}/chroot"
    mirror = CONFIG["debian_mirror"]
    suite  = CONFIG["debian_suite"]
    arch   = CONFIG["arch"]

    # První fáze debootstrap
    run(f"debootstrap --arch={arch} --variant=minbase {suite} {chroot} {mirror}")
    log("Debootstrap fáze 1 dokončena.", "ok")

# ─────────────────────────────────────────────
#  KROK 3: KONFIGURACE SYSTÉMU UVNITŘ CHROOT
# ─────────────────────────────────────────────
def configure_system():
    log("Konfiguruju systém uvnitř chroot...", "step")
    wd     = CONFIG["work_dir"]
    chroot = f"{wd}/chroot"

    # Připojit virtuální filesystémy
    run(f"mount --bind /dev     {chroot}/dev")
    run(f"mount --bind /dev/pts {chroot}/dev/pts")
    run(f"mount -t proc  proc   {chroot}/proc")
    run(f"mount -t sysfs sysfs  {chroot}/sys")

    # Zapsat konfigurační skripty dovnitř chroot
    _write_chroot_setup(chroot)

    # Spustit setup skript uvnitř chroot
    log("Instaluji balíčky uvnitř chroot (trvá ~10-20 min)...", "build")
    run(f"chroot {chroot} /bin/bash /tmp/setup.sh")

    # Odpojit
    run(f"umount -lf {chroot}/proc {chroot}/sys {chroot}/dev/pts {chroot}/dev", check=False)
    log("Systémová konfigurace dokončena.", "ok")

def _write_chroot_setup(chroot):
    """Zapíše setup.sh dovnitř chroot filesystému."""
    name     = CONFIG["os_name"]
    hostname = CONFIG["hostname"]
    user     = CONFIG["username"]
    passwd   = CONFIG["password"]
    rootpw   = CONFIG["root_password"]
    locale   = CONFIG["locale"]
    tz       = CONFIG["timezone"]
    kb       = CONFIG["keyboard"]
    desktop  = CONFIG["desktop"]

    setup_script = f"""#!/bin/bash
set -e
export DEBIAN_FRONTEND=noninteractive
export LANG=C

# ── Základní nastavení ──────────────────────
echo "{hostname}" > /etc/hostname
echo "127.0.1.1  {hostname}" >> /etc/hosts

# ── Locale a Timezone ───────────────────────
echo "en_US.UTF-8 UTF-8" > /etc/locale.gen
echo "{locale} UTF-8" >> /etc/locale.gen
apt-get install -y locales
locale-gen
update-locale LANG=en_US.UTF-8
ln -sf /usr/share/zoneinfo/{tz} /etc/localtime
echo "{tz}" > /etc/timezone

# ── APT sources ─────────────────────────────
cat > /etc/apt/sources.list << 'SOURCES'
deb http://deb.debian.org/debian bookworm main contrib non-free non-free-firmware
deb http://security.debian.org/debian-security bookworm-security main contrib non-free
deb http://deb.debian.org/debian bookworm-updates main contrib non-free
SOURCES

apt-get update -qq

# ── Kernel a bootloader ─────────────────────
apt-get install -y linux-image-amd64 live-boot systemd-sysv

# ── Síťové nástroje ─────────────────────────
apt-get install -y network-manager net-tools wireless-tools curl wget

# ── Desktop Environment ({desktop}) ─────────
apt-get install -y --no-install-recommends \
    {desktop} \
    lightdm lightdm-gtk-greeter \
    xorg xserver-xorg-video-amdgpu xserver-xorg-video-radeon \
    xserver-xorg-video-vesa xserver-xorg-input-libinput \
    plymouth plymouth-themes \
    pulseaudio pavucontrol \
    fonts-liberation fonts-dejavu \
    bash-completion sudo nano vim htop \
    file-roller thunar-archive-plugin \
    mousepad ristretto \
    firefox-esr \
    nemo \
    alacritty || true

# ── Fallback — pokud desktop selhal, nainstaluj openbox ──
which startxfce4 2>/dev/null || apt-get install -y openbox tint2 feh pcmanfm lxterminal

# ── AMD GPU podpora ─────────────────────────
apt-get install -y firmware-amd-graphics mesa-vulkan-drivers \
    libgl1-mesa-dri libglx-mesa0 2>/dev/null || true

# ── Systémové nástroje ──────────────────────
apt-get install -y \
    gparted \
    gedit \
    evince \
    eog \
    galculator \
    xfce4-terminal || true

# ── Uživatel ────────────────────────────────
useradd -m -s /bin/bash -G sudo,audio,video,plugdev,netdev {user} 2>/dev/null || true
echo "{user}:{passwd}" | chpasswd
echo "root:{rootpw}" | chpasswd

# ── Autologin do grafického prostředí ────────
mkdir -p /etc/lightdm/lightdm.conf.d
cat > /etc/lightdm/lightdm.conf.d/50-autologin.conf << 'LDM'
[Seat:*]
autologin-user={user}
autologin-user-timeout=0
user-session={desktop.replace('4', '') if '4' in '{desktop}' else '{desktop}'}
LDM

# ── Live boot uživatel bez hesla sudo ────────
echo "{user} ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/live-user

# ── Customizace desktopu ─────────────────────
mkdir -p /home/{user}/.config
mkdir -p /home/{user}/Desktop

cat > /home/{user}/Desktop/README.txt << 'README'
Vítejte v {name}!
================
Tento systém byl postaven Python skriptem PyOS Builder.
Verze: {CONFIG['os_version']} ({CONFIG['os_codename']})

Pro přihlášení:
  Uživatel: {user}
  Heslo:    {passwd}
  Root:     {rootpw}

README

chown -R {user}:{user} /home/{user}

# ── Plymouth boot theme ──────────────────────
plymouth-set-default-theme -R bgrt 2>/dev/null || true

# ── Enable services ──────────────────────────
systemctl enable lightdm 2>/dev/null || true
systemctl enable NetworkManager 2>/dev/null || true

# ── Cleanup ──────────────────────────────────
apt-get autoremove -y -qq
apt-get clean
rm -rf /var/lib/apt/lists/*
rm -f /tmp/setup.sh
echo "=== Setup dokončen ==="
"""

    setup_path = os.path.join(chroot, "tmp", "setup.sh")
    with open(setup_path, "w") as f:
        f.write(setup_script)
    os.chmod(setup_path, 0o755)

# ─────────────────────────────────────────────
#  KROK 4: SQUASHFS — komprimovaný root fs
# ─────────────────────────────────────────────
def create_squashfs():
    log("Vytvářím komprimovaný squashfs obraz...", "step")
    wd     = CONFIG["work_dir"]
    chroot = f"{wd}/chroot"
    sqfs   = f"{wd}/image/live/filesystem.squashfs"

    run(f"mksquashfs {chroot} {sqfs} -comp xz -e boot -noappend")
    size_mb = os.path.getsize(sqfs) // (1024*1024)
    log(f"Squashfs vytvořen: {size_mb} MB", "ok")

# ─────────────────────────────────────────────
#  KROK 5: KOPÍROVÁNÍ KERNELU A INITRD
# ─────────────────────────────────────────────
def copy_kernel():
    log("Kopíruji kernel a initrd...", "step")
    wd     = CONFIG["work_dir"]
    chroot = f"{wd}/chroot"
    boot   = f"{wd}/image/live"

    # Najít kernel a initrd
    vmlinuz = sorted(Path(f"{chroot}/boot").glob("vmlinuz-*"))
    initrd  = sorted(Path(f"{chroot}/boot").glob("initrd.img-*"))

    if not vmlinuz or not initrd:
        log("Kernel nebo initrd nenalezen!", "err")
        sys.exit(1)

    shutil.copy(str(vmlinuz[-1]),  f"{boot}/vmlinuz")
    shutil.copy(str(initrd[-1]),   f"{boot}/initrd.img")
    log(f"Kernel: {vmlinuz[-1].name}", "ok")
    log(f"Initrd: {initrd[-1].name}", "ok")

# ─────────────────────────────────────────────
#  KROK 6: GRUB BOOTLOADER
# ─────────────────────────────────────────────
def setup_grub():
    log("Nastavuji GRUB bootloader (BIOS + UEFI)...", "step")
    wd   = CONFIG["work_dir"]
    name = CONFIG["os_name"]
    ver  = CONFIG["os_version"]

    # GRUB konfigurace
    grub_cfg = f"""
set default=0
set timeout=5

insmod all_video
insmod gfxterm
insmod png

terminal_output gfxterm

set menu_color_normal=cyan/black
set menu_color_highlight=white/cyan

menuentry "{name} {ver} — Live Boot (AMD Ryzen 7 ready)" {{
    linux  /live/vmlinuz boot=live quiet splash \
           amdgpu.dc=1 amdgpu.dpm=1 \
           radeon.si_support=0 amdgpu.si_support=1 \
           radeon.cik_support=0 amdgpu.cik_support=1 \
           console=tty1 loglevel=3
    initrd /live/initrd.img
}}

menuentry "{name} {ver} — Bezpečný režim (nomodeset)" {{
    linux  /live/vmlinuz boot=live nomodeset quiet splash
    initrd /live/initrd.img
}}

menuentry "{name} {ver} — Debug (verbose)" {{
    linux  /live/vmlinuz boot=live
    initrd /live/initrd.img
}}

menuentry "Vypnout počítač" {{
    halt
}}

menuentry "Restartovat" {{
    reboot
}}
"""

    grub_dir = f"{wd}/image/boot/grub"
    with open(f"{grub_dir}/grub.cfg", "w") as f:
        f.write(grub_cfg)

    # ISOLINUX jako fallback
    isolinux_cfg = f"""
DEFAULT live
LABEL live
  MENU LABEL {name} {ver} Live
  KERNEL /live/vmlinuz
  APPEND initrd=/live/initrd.img boot=live quiet splash
TIMEOUT 50
"""
    iso_dir = f"{wd}/image/isolinux"
    with open(f"{iso_dir}/isolinux.cfg", "w") as f:
        f.write(isolinux_cfg)

    # Zkopírovat isolinux.bin pokud existuje
    for src in ["/usr/lib/ISOLINUX/isolinux.bin",
                "/usr/lib/syslinux/modules/bios/ldlinux.c32"]:
        if os.path.exists(src):
            shutil.copy(src, iso_dir)

    log("GRUB konfigurace zapsána.", "ok")

# ─────────────────────────────────────────────
#  KROK 7: SESTAVENÍ ISO
# ─────────────────────────────────────────────
def build_iso():
    log("Sestavuji finální ISO obraz...", "step")
    wd      = CONFIG["work_dir"]
    output  = CONFIG["output_iso"]
    name    = CONFIG["os_name"]
    ver     = CONFIG["os_version"]
    img_dir = f"{wd}/image"

    # Zkontrolovat grub-mkrescue / xorriso
    grub_cmd = "grub-mkrescue" if shutil.which("grub-mkrescue") else None

    if grub_cmd:
        log("Používám grub-mkrescue pro hybridní ISO (BIOS+UEFI)...", "info")
        run(f'{grub_cmd} -o "{output}" "{img_dir}" '
            f'-- -volid "{name}-{ver}" 2>/dev/null')
    else:
        log("Používám xorriso...", "info")
        # Přímý xorriso build — BIOS + UEFI
        efi_img = f"{wd}/efi.img"
        run(f"dd if=/dev/zero of={efi_img} bs=1M count=4")
        run(f"mkfs.msdos -F 12 {efi_img}")
        run(f"mcopy -si {efi_img} {img_dir}/EFI ::")

        grub_efi = ("/usr/lib/grub/x86_64-efi/monolithic/grubx64.efi"
                    if os.path.exists("/usr/lib/grub/x86_64-efi/monolithic/grubx64.efi")
                    else "")

        xorriso_cmd = (
            f'xorriso -as mkisofs '
            f'-iso-level 3 '
            f'-volid "{name}-{ver}" '
            f'-full-iso9660-filenames '
            f'-R -J --joliet-long '
        )
        if os.path.exists(f"{img_dir}/isolinux/isolinux.bin"):
            xorriso_cmd += (
                f'-b isolinux/isolinux.bin '
                f'-no-emul-boot -boot-load-size 4 -boot-info-table '
                f'--eltorito-catalog isolinux/boot.cat '
            )
        if os.path.exists(efi_img):
            xorriso_cmd += (
                f'-eltorito-alt-boot '
                f'-e --interval:appended_partition_2:all:: '
                f'-no-emul-boot -isohybrid-gpt-basdat '
                f'--append_partition 2 0xef {efi_img} '
            )
        xorriso_cmd += (
            f'-output "{output}" '
            f'"{img_dir}"'
        )
        run(xorriso_cmd)

    if os.path.exists(output):
        size_mb = os.path.getsize(output) // (1024*1024)
        log(f"ISO vytvořen: {output} ({size_mb} MB)", "ok")
    else:
        log("ISO soubor nebyl vytvořen!", "err")
        sys.exit(1)

# ─────────────────────────────────────────────
#  KROK 8: VIRTUALBOX POKYNY
# ─────────────────────────────────────────────
def print_virtualbox_guide():
    output = CONFIG["output_iso"]
    user   = CONFIG["username"]
    passwd = CONFIG["password"]
    name   = CONFIG["os_name"]

    print(f"""
{C['cyan']}{C['bold']}
╔══════════════════════════════════════════════════════════════════════╗
║                    ISO SESTAVEN ÚSPĚŠNĚ!                            ║
╚══════════════════════════════════════════════════════════════════════╝{C['end']}

{C['green']}{C['bold']}ISO soubor:{C['end']} {output}

{C['yellow']}{C['bold']}══ NASTAVENÍ VIRTUALBOXU ══════════════════════════════════════════════{C['end']}

  1. Otevři VirtualBox → Nový
  2. Jméno: {name}
  3. Typ: Linux, Verze: Debian (64-bit)
  4. RAM: min. 2048 MB (doporučeno 4096 MB)
  5. Disk: 20 GB (dynamicky alokovaný)

  {C['cyan']}Nastavení VM → Systém:{C['end']}
    ✓ Základní deska: Enable I/O APIC
    ✓ Procesor: 2–4 CPU jader
    ✓ Pořadí boot: Optická mechanika → Hard Disk

  {C['cyan']}Nastavení VM → Displej:{C['end']}
    ✓ Video paměť: 128 MB
    ✓ Grafický kontroler: VMSVGA nebo VBoxSVGA
    ✓ Enable 3D Acceleration: ✓

  {C['cyan']}Nastavení VM → Úložiště:{C['end']}
    ✓ Přidat optický disk → vybrat: {output}

  {C['cyan']}Nastavení VM → Síť:{C['end']}
    ✓ Adaptér 1: NAT nebo Bridged

  6. Klikni Spustit → systém nabootuje do desktopu!

{C['yellow']}{C['bold']}══ PŘIHLÁŠENÍ ══════════════════════════════════════════════════════════{C['end']}

  Uživatel: {C['green']}{user}{C['end']}
  Heslo:    {C['green']}{passwd}{C['end']}

{C['yellow']}{C['bold']}══ USB BOOT (fyzický počítač) ═══════════════════════════════════════════{C['end']}

  # Linux:
  sudo dd if={output} of=/dev/sdX bs=4M status=progress oflag=sync

  # Windows (PowerShell jako admin):
  # Použij Rufus nebo balenaEtcher

{C['yellow']}{C['bold']}══ QEMU TEST (rychlý test bez VirtualBoxu) ═════════════════════════════{C['end']}

  qemu-system-x86_64 -m 2048 -cdrom {output} -boot d \\
    -cpu host -enable-kvm -vga virtio \\
    -display sdl 2>/dev/null || \\
  qemu-system-x86_64 -m 2048 -cdrom {output} -boot d

{C['cyan']}{C['bold']}══════════════════════════════════════════════════════════════════════{C['end']}
""")

# ─────────────────────────────────────────────
#  HLAVNÍ FUNKCE
# ─────────────────────────────────────────────
def main():
    banner()
    check_root()

    steps = [
        ("Kontrola závislostí",            check_dependencies),
        ("Příprava adresářů",              setup_dirs),
        ("Stažení základního systému",     run_debootstrap),
        ("Konfigurace a instalace balíčků",configure_system),
        ("Vytvoření squashfs obrazu",      create_squashfs),
        ("Kopírování kernelu",             copy_kernel),
        ("Nastavení GRUB bootloaderu",     setup_grub),
        ("Sestavení ISO",                  build_iso),
    ]

    total = len(steps)
    for i, (label, func) in enumerate(steps, 1):
        print(f"\n{C['bold']}{C['yellow']}[{i}/{total}] {label}...{C['end']}")
        start = time.time()
        func()
        elapsed = time.time() - start
        log(f"  → Hotovo za {elapsed:.1f}s", "ok")

    print_virtualbox_guide()

if __name__ == "__main__":
    main()
