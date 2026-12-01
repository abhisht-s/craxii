#!/bin/sh
# Image/isolated guest installation only. No cloud action and nothing started; the worker is enabled to start at
# boot (B6.6), which first fetches the VM's kit.
set -eu
umask 077
fail() { printf '%s\n' isolation_unavailable >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail
[ "$(uname -m)" = x86_64 ] || fail
[ "$#" = 2 ] || fail
case "$2" in *[!a-f0-9]*|'') fail ;; esac
[ "${#2}" = 64 ] || fail
/usr/bin/grep -qx 'ID=ubuntu' /etc/os-release || fail
/usr/bin/grep -qx 'VERSION_ID="24.04"' /etc/os-release || fail
[ -f /sys/fs/cgroup/cgroup.controllers ] || fail
assets=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
release_source=$1
release_id=$2
# Every source artifact must be an ordinary single-link binary; integrity is checked after copying.
for binary in craxii-server craxii-guest-guard craxii-workstation-launcher craxii-workstation-reader; do
  [ -f "$release_source/$binary" ] && [ ! -L "$release_source/$binary" ] || fail
done
for unit in craxii-server.service craxii-distribution.service; do
  if /usr/bin/systemctl is-active --quiet "$unit" || /usr/bin/systemctl is-enabled --quiet "$unit"; then fail; fi
done
for group in craxii-server craxii craxii-observe; do
  /usr/bin/getent group "$group" >/dev/null || /usr/sbin/groupadd --system "$group"
done
/usr/bin/getent passwd craxii-server >/dev/null || /usr/sbin/useradd --system --gid craxii-server --home-dir /var/lib/craxii --no-create-home --shell /usr/sbin/nologin craxii-server
/usr/bin/getent passwd craxii >/dev/null || /usr/sbin/useradd --system --gid craxii --home-dir /home/craxii --no-create-home --shell /bin/bash craxii
/usr/sbin/usermod -G craxii-observe craxii-server
/usr/sbin/usermod -G '' craxii
/usr/bin/passwd -l craxii-server >/dev/null
/usr/bin/passwd -l craxii >/dev/null
[ "$(id -u craxii)" != "$(id -u craxii-server)" ] || fail
[ "$(id -u craxii)" != 0 ] && [ "$(id -u craxii-server)" != 0 ] || fail
[ "$(id -G craxii | wc -w)" -eq 1 ] || fail
/usr/bin/install -d -o root -g root -m 0755 /opt/craxii /opt/craxii/releases
[ ! -e "/opt/craxii/releases/$release_id" ] || fail
/usr/bin/install -d -o root -g root -m 0755 "/opt/craxii/releases/$release_id"
/usr/bin/install -o root -g craxii-server -m 0550 "$release_source/craxii-server" "/opt/craxii/releases/$release_id/craxii-server"
/usr/bin/install -o root -g craxii-server -m 0550 "$release_source/craxii-guest-guard" "/opt/craxii/releases/$release_id/craxii-guest-guard"
/usr/bin/install -o root -g craxii-server -m 4750 "$release_source/craxii-workstation-launcher" "/opt/craxii/releases/$release_id/craxii-workstation-launcher"
/usr/bin/install -o root -g root -m 0111 "$release_source/craxii-workstation-reader" "/opt/craxii/releases/$release_id/craxii-workstation-reader"
actual=$(/usr/bin/sha256sum "/opt/craxii/releases/$release_id/craxii-server")
[ "${actual%% *}" = "$release_id" ] || fail
[ ! -e /opt/craxii/current ] && [ ! -L /opt/craxii/current ] || fail
/bin/ln -s "releases/$release_id" /opt/craxii/current
/usr/bin/install -d -o root -g root -m 0755 /opt/craxii/guest
for asset in bootstrap-data-volume.py security-boundary.py guest-bootstrap.schema.json first-boot.py imds-root-only.nft agent-packages.py; do
  /usr/bin/install -o root -g root -m 0555 "$assets/$asset" "/opt/craxii/guest/$asset"
done
# B6.9 part 4: the image's own packages, so only what the agent installs is recorded (and reinstalled on a new VM).
/usr/bin/apt-mark showmanual | /usr/bin/sort -u > /opt/craxii/guest/baseline-packages.list || fail
/bin/chmod 0444 /opt/craxii/guest/baseline-packages.list
printf '%s\n' 'DPkg::Post-Invoke { "/usr/bin/python3 -I -B /opt/craxii/guest/agent-packages.py record || true"; };' > /etc/apt/apt.conf.d/90craxii-agent-packages
/bin/chmod 0644 /etc/apt/apt.conf.d/90craxii-agent-packages
/usr/bin/install -d -o root -g craxii-server -m 0750 /etc/craxii /var/lib/craxii-worker /run/craxii-worker
/usr/bin/install -d -o root -g root -m 0700 /var/lib/craxii-worker/bootstrap
/usr/bin/install -d -o craxii-server -g craxii-server -m 0700 /var/lib/craxii-worker/identity
for unit in craxii-imds-guard.service craxii-first-boot.service craxii-first-boot-credential.service craxii-agent-packages.service; do
  /usr/bin/install -o root -g root -m 0644 "$assets/$unit" "/etc/systemd/system/$unit"
done
# B6.9 part 4: the agent's software folders live on the data drive (bind-mounted at boot). /usr/local ships with
# empty folders only; they move to the data drive, so its mount point starts empty.
/usr/bin/find /usr/local -mindepth 1 \( -type f -o -type b -o -type c -o -type p -o -type s \) -print -quit | /usr/bin/grep -q . && fail
/usr/bin/find /usr/local -mindepth 1 -type l -delete
/usr/bin/find /usr/local -mindepth 1 -depth -type d -empty -delete
# Docker and containerd (if the agent installs them) start only once their folders are on the data drive.
for service in docker containerd; do
  /usr/bin/install -d -o root -g root -m 0755 "/etc/systemd/system/$service.service.d"
  printf '%s\n' '[Unit]' 'RequiresMountsFor=/var/lib/docker /var/lib/containerd' > "/etc/systemd/system/$service.service.d/90-craxii-data.conf"
  /bin/chmod 0644 "/etc/systemd/system/$service.service.d/90-craxii-data.conf"
done
# Docker's and containerd's mount points (the image build itself uses Docker here, and empties them afterwards).
for target in /var/lib/docker /var/lib/containerd; do
  [ ! -L "$target" ] || fail
  /usr/bin/install -d -o root -g root -m 0755 "$target"
done
# Empty root-owned fallback targets only; preserve any existing content by refusing.
for target in /srv/craxii-data /var/lib/craxii /srv/craxii/workspaces /home/craxii /usr/local; do
  [ ! -L "$target" ] || fail
  if [ -d "$target" ]; then [ -z "$(/usr/bin/find "$target" -mindepth 1 -maxdepth 1 -print -quit)" ] || fail; fi
  /usr/bin/install -d -o root -g root -m 0755 "$target"
done
/usr/bin/install -o root -g root -m 0644 "$assets/craxii-guest-bootstrap.service" /etc/systemd/system/craxii-guest-bootstrap.service
/usr/bin/install -o root -g root -m 0644 "$assets/craxii-distribution.service" /etc/systemd/system/craxii-distribution.service
/usr/bin/install -o root -g root -m 0644 "$assets/sysctl.conf" /etc/sysctl.d/90-craxii-guest.conf
/usr/sbin/sysctl --system >/dev/null 2>&1 || fail
observe_gid=$(/usr/bin/getent group craxii-observe | cut -d: -f3)
/usr/bin/mount -o "remount,hidepid=2,gid=$observe_gid" /proc
# B6.9 part 4 (decision 47): the agent owns its machine. Its user gets full admin rights through sudo, with no
# password (the account has none); nothing else is locked or masked for it.
sudoers=/etc/sudoers.d/90-craxii-agent
printf '%s\n' '# Craxii (B6.9 part 4): the agent owns its machine.' 'craxii ALL=(ALL:ALL) NOPASSWD: ALL' > "$sudoers.tmp"
/bin/chmod 0440 "$sudoers.tmp"
/usr/sbin/visudo -cqf "$sudoers.tmp" || fail
/bin/mv -f "$sudoers.tmp" "$sudoers"
/usr/bin/systemctl daemon-reload
/usr/bin/systemd-analyze verify /etc/systemd/system/craxii-distribution.service /etc/systemd/system/craxii-guest-bootstrap.service \
  /etc/systemd/system/craxii-imds-guard.service /etc/systemd/system/craxii-first-boot.service /etc/systemd/system/craxii-first-boot-credential.service \
  /etc/systemd/system/craxii-agent-packages.service >/dev/null 2>&1 || fail
# Nothing is started here. B6.6: at boot the metadata service is closed to every non-root user, then the worker
# starts, pulling in first boot (its kit), disk setup and a fresh enrollment credential, in order.
/usr/bin/systemctl enable craxii-imds-guard.service craxii-distribution.service craxii-agent-packages.service >/dev/null 2>&1 || fail
printf '%s\n' guest_assets_installed_enabled
