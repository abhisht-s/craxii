//! Installed shell scratch. Fixed tmpfs paths, one execution UUID, no arbitrary cleanup path.
use std::fs;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::PathBuf;

// B6.9 part 4 (decision 47): no Landlock file-access sandbox any more; the agent owns its machine.
const BASES: [&str; 3] = ["/tmp", "/var/tmp", "/dev/shm"];

pub fn id(value: &std::ffi::OsStr) -> Result<String, ()> {
    let text = value.to_str().ok_or(())?;
    let parsed = uuid::Uuid::try_parse(text).map_err(|_| ())?;
    if parsed.to_string() != text {
        return Err(());
    }
    Ok(text.to_owned())
}
fn paths(id: &str) -> Vec<PathBuf> {
    BASES
        .iter()
        .map(|p| PathBuf::from(p).join("craxii-tools").join(id))
        .collect()
}
fn parent(path: &std::path::Path) -> Result<(), ()> {
    let m = fs::symlink_metadata(path).map_err(|_| ())?;
    if !m.is_dir() || m.uid() != 0 || m.mode() & 0o7777 != 0o1773 {
        return Err(());
    }
    Ok(())
}
pub fn create(id: &str) -> Result<(), ()> {
    let current = fs::read_to_string("/proc/self/cgroup").map_err(|_| ())?;
    if current.trim() != format!("0::/system.slice/craxii-distribution.service/tools/{id}") {
        return Err(());
    }
    for p in paths(id) {
        parent(p.parent().ok_or(())?)?;
        fs::create_dir(&p).map_err(|_| ())?;
        fs::set_permissions(&p, fs::Permissions::from_mode(0o700)).map_err(|_| ())?;
    }
    Ok(())
}
pub fn verify_empty(id: &str) -> Result<(), ()> {
    let cgroup = PathBuf::from(craxii_server::guest_boundary::storage::TOOLS_CGROUP).join(id);
    let events = fs::read_to_string(cgroup.join("cgroup.events")).map_err(|_| ())?;
    if !events.lines().any(|line| line == "populated 0") {
        return Err(());
    }
    Ok(())
}
pub fn cleanup(id: &str, uid: u32) -> Result<(), ()> {
    for p in paths(id) {
        parent(p.parent().ok_or(())?)?;
        match fs::symlink_metadata(&p) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
            Err(_) => return Err(()),
            Ok(m) => {
                if !m.is_dir()
                    || m.uid() != uid
                    || m.mode() & 0o7777 != 0o700
                    || m.dev() != fs::metadata(p.parent().ok_or(())?).map_err(|_| ())?.dev()
                {
                    return Err(());
                }
            }
        }
        // Rust's Unix remove_dir_all walks descriptor-relative and does not follow symlinks.
        fs::remove_dir_all(p).map_err(|_| ())?;
    }
    Ok(())
}
