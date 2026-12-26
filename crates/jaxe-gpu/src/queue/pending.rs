//! A pending submission belongs to its queue. The registry only tells
//! present which queues to visit.

use std::sync::Mutex;

/// Keep the slot locked until it is unlisted. Otherwise a simultaneous
/// submit can publish its replacement just before we remove its entry.
pub(crate) fn take<T>(
    listed: &Mutex<Vec<usize>>,
    addr: usize,
    slot: &Mutex<Option<T>>,
) -> Option<T> {
    let mut pending = slot.lock().unwrap_or_else(|e| e.into_inner());
    let value = pending.take()?;
    listed
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .retain(|&q| q != addr);
    Some(value)
}

/// The caller holds RELEASING through the liveness check and slot access.
/// Never hold the registry while waiting for the slot. submit_cut locks
/// the slot first and needs the registry to replace an expired submission.
pub(crate) fn take_listed<'a, T: 'a>(
    listed: &Mutex<Vec<usize>>,
    addr: usize,
    slot: impl FnOnce() -> &'a Mutex<Option<T>>,
) -> Option<T> {
    if !listed
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .contains(&addr)
    {
        return None;
    }
    take(listed, addr, slot())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn present_leaves_registry_available_to_a_submit_holding_the_slot() {
        let listed = Mutex::new(vec![1, 2]);
        let slot = Mutex::new(Some(10));
        let mut submit = slot.lock().unwrap();
        let value = take_listed(&listed, 1, || {
            // Finish replacing the old submission at the exact point where
            // present would block on its slot. A lock inversion fails here
            // immediately rather than hanging the test.
            let mut registry = listed.try_lock().expect("present still holds registry");
            registry.retain(|&q| q != 1);
            assert_eq!(submit.replace(11), Some(10));
            registry.push(1);
            drop(submit);
            &slot
        });
        assert_eq!(value, Some(11));
        assert_eq!(*listed.lock().unwrap(), [2]);
        assert!(slot.lock().unwrap().is_none());
    }

    #[test]
    fn present_skips_a_queue_released_since_the_snapshot() {
        let listed = Mutex::new(vec![2]);
        assert_eq!(
            take_listed::<u32>(&listed, 1, || panic!("stale queue")),
            None
        );
        assert_eq!(*listed.lock().unwrap(), [2]);
    }

    #[test]
    fn signal_racing_present_takes_the_submission_once() {
        let listed = Mutex::new(vec![1, 2]);
        let slot = Mutex::new(Some(10));
        let value = take_listed(&listed, 1, || {
            assert_eq!(take(&listed, 1, &slot), Some(10));
            &slot
        });
        assert_eq!(value, None);
        assert_eq!(*listed.lock().unwrap(), [2]);
    }
}
