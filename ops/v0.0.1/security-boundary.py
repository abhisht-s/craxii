#!/usr/bin/python3
"""Typed installation/verification helper. No command, UID or firewall text passthrough."""
import importlib.util
import grp
import os
from pathlib import Path
import pwd
import stat
import sys
import uuid

spec=importlib.util.spec_from_file_location('bootstrap',Path(__file__).with_name('bootstrap-data-volume.py'))
b=importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
ROOT=Path('/sys/fs/cgroup/system.slice/craxii-distribution.service')

def remove_scratch(parent,name):
    """No symlink following, recursion, absolute descendant paths or depth-sized FD stack.

    Called only after the model UID is empty and nested mounts were rejected. Names and
    iterators use memory bounded by the verified tmpfs inode limit, including hostile depth.
    """
    base=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    current=None
    try:
        current=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=base)
        device=os.fstat(current).st_dev
        stack=[];entries=iter(os.listdir(current));visited=0
        while True:
            entry=next(entries,None)
            if entry is None:
                if not stack:
                    os.close(current);current=None
                    os.rmdir(name,dir_fd=base)
                    return
                previous=os.open('..',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=current)
                os.close(current);current=previous
                child,entries=stack.pop();os.rmdir(child,dir_fd=current)
                continue
            visited+=1;b.require(visited<=65536,'isolation_unavailable')
            info=os.stat(entry,dir_fd=current,follow_symlinks=False)
            b.require(info.st_dev==device,'isolation_unavailable')
            if stat.S_ISDIR(info.st_mode):
                child=os.open(entry,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=current)
                b.require(os.fstat(child).st_dev==device,'isolation_unavailable')
                stack.append((entry,entries));os.close(current);current=child
                entries=iter(os.listdir(current))
            else:os.unlink(entry,dir_fd=current)
    finally:
        if current is not None:os.close(current)
        os.close(base)

def account(name):
    p=pwd.getpwnam(name)
    b.require(p.pw_uid!=0 and p.pw_gid!=0 and p.pw_gid==grp.getgrnam(name).gr_gid,'isolation_unavailable')
    return p

def verify(c):
    # B6.9 part 4 (decision 47): the agent owns its machine (full admin rights), so nothing about the agent's
    # environment is checked or refused here: only that the worker's and the agent's users are what the worker relies
    # on. Groups, sysctl, mounts, firewall rules, masked units and files the agent owns or installs are the agent's.
    worker,model=account('craxii-server'),account('craxii')
    b.require(worker.pw_uid!=model.pw_uid and worker.pw_gid!=model.pw_gid and worker.pw_shell=='/usr/sbin/nologin' and model.pw_dir=='/home/craxii','isolation_unavailable')

def prepare(c):
    verify(c)
    host=b.LinuxHost(c); disk=b.select(host,c)
    host.verify_filesystem(disk); host.verify_layout(disk)
    receipt=b.decode(b.read_safe(b.INTENTS/(c['bootstrap_operation_id']+'.json')))
    b.require(receipt.get('phase')=='layout_verified' and receipt.get('config_sha256')==b.digest(c),'layout_unavailable')
    worker=account('craxii-server')
    b.require(Path('/sys/fs/cgroup/cgroup.controllers').is_file(),'isolation_unavailable')
    for name in ['cpu','memory','pids']:
        b.require(name in (ROOT/'cgroup.controllers').read_text().split(),'isolation_unavailable')
    # DelegateSubgroup places the supervisor away from the subtree-controller parent.
    b.require(not (ROOT/'cgroup.procs').read_text().strip(),'isolation_unavailable')
    # The old service cgroup was killed before a restart; the previous commands' scratch folders are removed. B6.9 part
    # 4: the agent may run programs of its own (services, Docker) and may have changed these folders: anything that
    # isn't one of our scratch folders is left alone, never refused.
    for base in ['/tmp','/var/tmp','/dev/shm']:
        parent=Path(base)/'craxii-tools'
        if not parent.is_dir() or parent.is_symlink(): continue
        for path in parent.iterdir():
            try: ours=str(uuid.UUID(path.name))==path.name
            except ValueError: ours=False
            info=path.lstat()
            if not (ours and stat.S_ISDIR(info.st_mode) and info.st_uid==account('craxii').pw_uid and info.st_dev==parent.stat().st_dev): continue
            if any(m['target'].startswith(str(path)+'/') or m['target']==str(path) for m in host.mounts()): continue
            remove_scratch(parent,path.name)
    (ROOT/'cgroup.subtree_control').write_text('+cpu +memory +pids')
    tools=ROOT/'tools'
    if not tools.exists(): tools.mkdir()
    # Decision 45: the agent's limits come from the verified guest config.
    r=c['resources']
    for name,value in [('pids.max',str(r['pids'])),('memory.max',r['memory_bytes']),('memory.swap.max','0'),('cpu.max',f"{r['cpu_quota_us']} {r['cpu_period_us']}")]:
        (tools/name).write_text(value)
        b.require((tools/name).read_text().strip()==value,'isolation_unavailable')
    (tools/'cgroup.subtree_control').write_text('+cpu +memory +pids')
    os.chown(tools,worker.pw_uid,worker.pw_gid)
    # Tool UID cannot modify cgroup parent, controls or migration handles.
    for path in [tools,tools/'cgroup.procs',tools/'cgroup.subtree_control']:
        os.chown(path,worker.pw_uid,worker.pw_gid)
        os.chmod(path,0o700 if path==tools else 0o600)
    # The worker cannot read root-only bootstrap intents. Publish only the verified phase,
    # bound to this boot and exact config, through the already protected read-only receipt.
    record={'version':1,'config_sha256':b.digest(c),'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'storage_phase':'layout_verified'}
    ready=Path('/run/craxii-worker/security-ready.json')
    if ready.exists(): b.require(b.decode(b.read_safe(ready,0o440))==record,'isolation_unavailable')
    else: b.atomic_record(ready,record,0o440,worker.pw_gid)

def configure(c):
    host=b.LinuxHost(c); disk=b.select(host,c);host.verify_filesystem(disk);host.verify_layout(disk)
    # The agent's storage quota follows the data disk's size (decision 45): KiB blocks and inodes from the guest config.
    blocks,inodes=str(int(c['resources']['disk_quota_bytes'])//1024),str(c['resources']['inode_quota'])
    b.command(['/usr/sbin/setquota','--user','craxii',blocks,blocks,inodes,inodes,'/srv/craxii-data'])
    # Internal ext4 quota files are created by mkfs; no quotacheck over an active journal.
    b.command(['/usr/sbin/quotaon','--user','/srv/craxii-data'],allowed=(0,1))
    # B6.9 part 4: a 1 GiB reserve in the worker's state, released by the worker if the agent fills the drive (with
    # Docker, as root, outside its quota), so it keeps working. Made only with room to spare; never fails the boot.
    reserve=Path('/var/lib/craxii/reserve.bin')
    if not reserve.exists() and not reserve.is_symlink():
        v=os.statvfs('/var/lib/craxii')
        if v.f_bavail*v.f_frsize>2*(1<<30):
            fd=None
            try:
                fd=os.open(reserve,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
                os.posix_fallocate(fd,0,1<<30)
                worker=account('craxii-server')
                os.fchown(fd,worker.pw_uid,worker.pw_gid)
            except OSError:
                reserve.unlink(missing_ok=True)
            finally:
                if fd is not None: os.close(fd)
    # B6.9 part 4: no on-VM firewall rules (the agent has admin rights; the AWS-side rules are what count). The image's
    # kernel settings are defaults the agent may change.
    b.command(['/usr/sbin/sysctl','--load','/etc/sysctl.d/90-craxii-guest.conf'],allowed=(0,1,255))
    group=grp.getgrnam('craxii-observe').gr_gid
    b.command(['/usr/bin/mount','-o',f'remount,hidepid=2,gid={group}','/proc'])
    for target in ['/tmp','/var/tmp','/dev/shm']:
        # The commands' scratch space: a size-limited tmpfs, set up at every boot. B6.9 part 4: if the agent changed how
        # the folder is mounted, a fresh tmpfs goes on top rather than refusing to start.
        existing=[m for m in host.mounts() if m['target']==target]
        if len(existing)==1 and existing[0]['fs']=='tmpfs':
            b.command(['/usr/bin/mount','-o',f"remount,rw,nosuid,nodev,size={int(c['resources']['temp_bytes'])},nr_inodes=65536",target])
        else:
            b.command(['/usr/bin/mount','-t','tmpfs','-o',f"rw,nosuid,nodev,size={int(c['resources']['temp_bytes'])},nr_inodes=65536,mode=1777",'tmpfs',target])
        scratch=Path(target)/'craxii-tools'
        if not scratch.exists():
            scratch.mkdir(mode=0o1773)
            os.chown(scratch,0,account('craxii-server').pw_gid)
            scratch.chmod(0o1773)
    # /run is volatile: recreate only the worker's own runtime folder through a pinned root-owned parent.
    parent=b.safe_open('/run',0o755,directory=True)
    try:
        try:
            os.mkdir('craxii-worker',mode=0o750,dir_fd=parent)
            os.chown('craxii-worker',0,account('craxii-server').pw_gid,dir_fd=parent,follow_symlinks=False)
        except FileExistsError:pass
        fd=os.open('craxii-worker',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent)
        try:
            info=os.fstat(fd)
            mode=stat.S_IMODE(info.st_mode)
            b.require(info.st_uid==0 and info.st_gid==account('craxii-server').pw_gid and mode in (0o700,0o750),'isolation_unavailable')
            if mode==0o700:
                # Root unit UMask0077 narrows mkdir0750. Only its empty, root-owned
                # interrupted creation may be completed; never rewrite foreign content.
                b.require(not os.listdir(fd),'isolation_unavailable')
                os.fchmod(fd,0o750)
        finally:os.close(fd)
    finally:os.close(parent)
    verify(c)

def main():
    b.require(os.geteuid()==0 and sys.argv[1:] in (['configure'],['prepare'],['verify']),'isolation_unavailable')
    b.require(os.uname().machine=='x86_64','isolation_unavailable')
    bytes_=b.read_safe(b.CONFIG,0o640)
    b.command([b.GUARD,'validate'],stdin=bytes_)
    c=b.decode(bytes_)
    b.require(c['provenance']['kind']=='trusted_infrastructure','isolation_unavailable')
    if sys.argv[1]=='configure': configure(c)
    elif sys.argv[1]=='prepare': prepare(c)
    else: verify(c)
if __name__=='__main__':
    try: main()
    except b.Hold as e: print(e.code,file=sys.stderr);sys.exit(1)
    except BaseException as e: print('isolation_unavailable',type(e).__name__,file=sys.stderr);sys.exit(1)
