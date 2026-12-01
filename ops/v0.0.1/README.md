# Persistent guest boundary assets

These assets are an unpublished implementation candidate awaiting separate independent verification.
Credential-free installed Linux qualification complements source tests; it grants no live activation
or provider authority. Real infrastructure and image qualification remain separately gated.

The standalone guest file contract is version 1. It is independent of the frozen worker protocol.
The exact schema and small corpus are mirrored in the control plane with SHA256 pins. Config bytes
are limited to 16 KiB, 4096 nodes and depth 16. Unknown fields, duplicate decoded keys, invalid UTF8,
noncanonical integers/identities/CIDRs and mismatched material digests refuse. Byte quantities are
canonical decimal strings. Production configuration is unsupported. Synthetic provenance supplies
only test data and cannot select an installed bootstrap backend or authorize a live resource.
A future trusted infrastructure composer owns physical provider observations; a digest/serial or
worker signature by itself proves neither encryption nor attachment authority.

The installed root initializer has no device argument, environment override or fixture selector.
It resolves one exact EBS serial/model match, verifies its size (20 GiB trial or 80 GiB, from the config), rejects root ancestry/partitions,
holders/swap/foreign mounts/UUID clones and checks the disk is unused before the first format: it is
the launch's own new volume (by serial) and neither wipefs nor blkid finds any signature. Its bytes are
not checked: a new encrypted EBS volume reads as random data where never written (decision 44).
Only `initialize_blank` permits that format. A root-only flock serializes mutations. Atomic receipt
publication fsyncs the file and parent before `mke2fs` runs. The block descriptor stays pinned while
mke2fs obtains its own exclusive claim. Every recorded `format_intended` is inspection-only on
restart, even if the disk still appears blank. Unknown or contradictory effects hold; no repair
reformats, regenerates keys, deletes customer files or resets a journal.

`adopt_existing` and `adopt_restored` never format. Their immutable birth marker remains historical;
a replacement installation is checked separately. Restored adoption additionally requires explicit
source snapshot/volume/lineage material. An unmounted adoption is inspected read-only with noload
before enabling writes. Missing marker/layout/journal evidence holds. Unknown legacy disks are not
adopted. The actual guest entrypoints must verify provider facts again during later qualification.

Fixed ext4 layout: `/srv/craxii-data/state` binds to `/var/lib/craxii`, `workspaces` to
`/srv/craxii/workspaces`, and `home/craxii` to `/home/craxii`. Required mounts are rw,nosuid,nodev.
The OS-root identity directory is `/var/lib/craxii-worker/identity`, separate from snapshot data.
Empty fallback targets are root-owned and service/model unwritable. The root lineage marker is
0440/root:worker; trusted state is worker0700/files0600; customer home/workspace belong to craxii.
The workspace ACL gives the worker observation access. There is no recursive adoption chown.
Only exact owned fstab entries are reconciled; noauto and bootstrap ordering prevent UUID-only boot
selection before physical identity checks, and nofail keeps them out of early boot (`local-fs.target`): on a
later boot they would otherwise form an ordering cycle with the bootstrap, which runs after the network. A later
boot (a stop and start, C2) matches its receipt by everything but the kernel's device number, which can change.

The root installer starts nothing. It enables the metadata guard (only root reaches the instance
metadata service, from early boot) and the distribution worker, which at boot pulls in, in order:
root first boot (`first-boot.py kit`: user data and AWS's identity traded at the control plane for
the starting kit and a one-use enrollment credential), disk setup, and a fresh
credential (`first-boot.py credential`); the worker then enrolls once and deletes the handoff (B6.6). Distribution runs as craxii-server with
CAP_KILL; the fixed setuid launcher transitions to craxii, clears groups/ambient caps/FDs/env and bounds
descriptors/core dumps. Installed LocalWorkstation composition has no administrative/direct-execution profile.
Root pre-start checks only the worker's own pieces (its users, drive layout, scratch roots, controllers) and writes a
boot/config-bound protected receipt. Rust rechecks the worker's mounts/paths/keys/controllers before canonical writes and new admissions. A one-shot journal creation sentinel holds after an interrupted
first open instead of creating a second empty journal. No model/tool runner is added to distribution.

B6.9 part 4 (decision 47, owner 2026-12-01): the agent owns its machine. Its user `craxii` has passwordless sudo
(`/etc/sudoers.d/90-craxii-agent`); its commands keep the full capability bound and no NoNewPrivs, so it can install
packages, run Docker and servers, start services and change settings. There is no Landlock sandbox, seccomp filter,
per-command network check, on-VM firewall table, apt helper, ACL lock on system tools, or masking of cron/at/user
services. Nothing Craxii relies on depends on the VM behaving: mail ports, inbound traffic, other VMs and our servers
are blocked by AWS (security group and network ACL), the VM has no AWS permissions, the metadata service needs a token
(hop limit 1), and the control plane's fleet meters time, stops the VM at its limits (forcing the stop after 2 minutes)
and stops it at 20 GB out a day.

The agent's one-off commands still run in the worker unit's per-command cgroups (pids4096, memory6GiB, swap0,
CPU2cores, from the guest config) with their command/output/time bounds; NOFILE16384, CORE0; scratch tmpfs1GiB
each/inodes65536 (`/tmp|/var/tmp|/dev/shm/craxii-tools/<uuid>`, TMPDIR set); the model ext4 block quota (12GiB on a
20GiB disk, 64GiB on 80GiB) is set at boot. Programs it keeps running (services, Docker) run outside the worker and
are not limited. The worker unit reserves memory (MemoryMin=256M), has CPUWeight=1000 and OOMScoreAdjust=-900, and
the launcher raises the agent's commands to oom_score_adj 500, so the agent's programs are killed before the worker.

Start-up and boot checks verify only the worker's own pieces; a machine the agent changed (groups, sysctl, mounts
inside its home/workspace, packages, firewall, units, processes outside the commands' cgroup) is never refused.
There is no on-VM failsafe: if first boot or disk setup fails, the worker never signs in and the fleet replaces the
VM after 30 minutes.

What the agent installs survives a move to a new VM (B7.7): Docker's and containerd's data and /usr/local are bind
mounts from the data drive (`system/` on it); an apt hook (`agent-packages.py record`) saves the packages it installed
on purpose (compared with the image's `baseline-packages.list`) and any extra sources and keys; at boot,
`craxii-agent-packages.service` (`restore`, at most 15 minutes, before the worker) installs them again where missing.
The rest of the system drive (other settings, services the agent created) is the image's again after an update.

Tool stdin must be /dev/null and stdout/stderr must be capture pipes; higher inherited descriptors are closed on exec.
Cleanup requires an empty execution cgroup and is bounded by the caller's remaining deadline; root pre-start removes
only canonical scratch UUID folders and leaves anything else (the agent's) alone.

Local observations combine registry cleanup, the commands' cgroup population (B6.9 part 4: not the agent's own programs), durable
receipt/export/uncertainty counts, passive journal checkpoint and current storage health. Missing
visibility is unknown; pending work is busy. These observations supply no drain token, idle timer,
cloud stop, compute authorization or external-effect rollback.

The focused VM runner requires root-owned disposable fixture markers and a matching QEMU SMBIOS
identity. It uses owned sparse images/recorded loop handles only, actual ext4/binds/UID quotas,
private delegated cgroups and a fresh network namespace containing fake metadata addresses.
Its Python SQLite probe is synthetic storage evidence, not Rust SQLite schema qualification.
Kernel probes complement the small parser/phase tests. `backend/tests/guest_installed.rs` is a separate
ignored test harness requiring the exact owned x86 guest and actual shipped systemd pre-start/identity/
delegation policy. It exercises standard Rust runtime and installed launcher composition with synthetic
keys/endpoints, cgroup resource events, scratch, hostile shell, cancellation and integrated observations.
A root fixture controller separately exercises worker interruption and injected observation faults.
`v001_guest_recovery.py` and `v001_guest_storage_edges.py` use only recorded disposable images/loops;
small loop serial/size projections are explicit test injections, never installed CLI configuration.
No local test claims provider encryption or physical EC2 identity proof. No host device, credential/home or Docker socket is
mounted. VM artifacts/evidence stay outside Git. Real AMI/Nitro/encryption and EC2 reboot certification
remain separate. No service activation, infrastructure adapter, migration or worker-wire change is
introduced by these assets.

B7.4 (decision 48) removed the Stage 14 root compute watchdog, its signed bootstrap funding,
receipts and grants. The VM holds no compute window: the control plane's fleet counts its
switched-on time from AWS readings and stops it at the customer's limits, when its worker has
been silent for 10 minutes, or when it sends out too much data. Each tool call is still bounded
by its task (the right task, the call's allowed duration and the task's deadline). B6.9 part 4 removed the
on-VM failsafe poweroff too.

The debug `test-failpoints` worker distribution fixture has an explicit `proxy` action for
signed `proxy_loop_v1` qualification. Its trusted service input supplies `model_proxy`
contract 1 pins (model ID, model/price UUIDs and digests, maximum output tokens), with no
provider endpoint, headers or credentials. The existing root/service-protected input,
installed worker identity, trusted SQLite and guarded work claim are required. The preserved AgentLoop runs with only the signed `run_shell` tool set and
the original five-second tool bound. Model waits poll existing durable controls. Ordinary distribution startup
remains receipt/export-only and readiness unavailable. This fixture is not a production
enablement switch or a live model qualification.
