//! Installed tool stdio policy. B6.9 part 4 (decision 47): the agent owns its machine, so there is no system-call
//! filter any more (it blocked Docker, netlink and systemd tooling); only the descriptors a command starts with are
//! still checked.
use nix::libc;

/// A caller must not supply journald/socket-activation/uring descriptors as tool stdio.
/// Higher descriptors are all CLOEXEC before bash, closing SCM_RIGHTS and inherited-ring paths.
pub fn verify_stdio() -> Result<(), ()> {
    for fd in 0..=2 {
        let mut info = std::mem::MaybeUninit::<libc::stat>::uninit();
        if unsafe { libc::fstat(fd, info.as_mut_ptr()) } != 0 {
            return Err(());
        }
        let info = unsafe { info.assume_init() };
        let valid = if fd == 0 {
            info.st_mode & libc::S_IFMT == libc::S_IFCHR && info.st_rdev == libc::makedev(1, 3) // /dev/null
        } else {
            info.st_mode & libc::S_IFMT == libc::S_IFIFO
        };
        if !valid {
            return Err(());
        }
    }
    Ok(())
}
