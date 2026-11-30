//! B7.4 (decision 48): what a task's tool calls may do on this VM. The VM no longer holds any funded compute
//! window; switched-on time is counted and stopped from outside by the control plane's fleet. What remains is the
//! task's own limits: the right task, each call no longer than its allowed duration, and nothing past the task's
//! deadline (cleanup included).

use std::time::{Duration, Instant};

use crate::domain::WorkId;

/// A tool call the permit refuses.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct PermitDenied;

#[derive(Clone, Debug)]
pub struct WorkPermit {
    pub(crate) central_work: String,
    pub(crate) local_work: WorkId,
    pub(crate) max_duration_ms: u64,
    pub(crate) deadline: Instant,
}

impl WorkPermit {
    /// A call of `duration_ms` for `work`: refused for another task, for a call longer than allowed, and for one that
    /// would not finish before the task's deadline.
    pub fn check(&self, work: WorkId, duration_ms: u64) -> Result<(), PermitDenied> {
        if work != self.local_work
            || duration_ms > self.max_duration_ms
            || self.deadline.saturating_duration_since(Instant::now())
                <= Duration::from_millis(duration_ms)
        {
            return Err(PermitDenied);
        }
        Ok(())
    }
    /// Running tool processes are cleaned up by the task's deadline.
    #[cfg_attr(not(target_os = "linux"), allow(dead_code))]
    pub(crate) fn cleanup_cutoff(&self) -> tokio::time::Instant {
        tokio::time::Instant::from_std(self.deadline)
    }
    /// The task is still within its deadline.
    pub(crate) fn prepare(&self) -> Result<(), PermitDenied> {
        self.check(self.local_work, 1)
    }
    /// The central work id this permit is for.
    #[must_use]
    pub fn central_work(&self) -> &str {
        &self.central_work
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn permit(deadline: Instant) -> WorkPermit {
        WorkPermit {
            central_work: "central".to_owned(),
            local_work: WorkId::generate(),
            max_duration_ms: 1_000,
            deadline,
        }
    }

    #[test]
    fn a_permit_allows_only_its_task_within_its_limits() {
        let p = permit(Instant::now() + Duration::from_secs(60));
        assert!(p.prepare().is_ok());
        assert!(p.check(p.local_work, 1_000).is_ok());
        assert_eq!(p.check(p.local_work, 1_001), Err(PermitDenied));
        assert_eq!(p.check(WorkId::generate(), 1), Err(PermitDenied));
        let late = permit(Instant::now() + Duration::from_millis(500));
        assert_eq!(
            late.check(late.local_work, 1_000),
            Err(PermitDenied),
            "past the deadline"
        );
        let over = permit(Instant::now());
        assert_eq!(over.prepare(), Err(PermitDenied));
    }
}
