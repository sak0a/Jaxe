//! CPU-owned pieces of the graphics heap and synchronization for mapped writes.

use std::sync::Mutex;

/// `[from, to)` without the ranges in `skip` (sorted and apart), in order.
/// The final empty exclusion emits any trailing piece. Direct writes can
/// consume each piece while still holding the ownership read lock.
pub(super) fn outside(
    from: usize,
    to: usize,
    skip: &[(usize, usize)],
) -> impl Iterator<Item = (usize, usize)> {
    let mut at = from;
    skip.iter()
        .copied()
        .chain(std::iter::once((to, to)))
        .filter_map(move |(a, b)| {
            let start = at;
            at = at.max(b);
            let end = a.min(to);
            (start < end).then_some((start, end))
        })
}

/// Striped locks over 64 KiB heap segments, acquired in ascending order so
/// concurrent overlapping announcements never interleave.
const STRIPE_COUNT: usize = 256;
const STRIPE_SHIFT: u32 = 16;
static STRIPES: [Mutex<()>; STRIPE_COUNT] = [const { Mutex::new(()) }; STRIPE_COUNT];

fn stripes(a: usize, b: usize) -> [u64; STRIPE_COUNT / 64] {
    let (first, last) = (a >> STRIPE_SHIFT, (b - 1) >> STRIPE_SHIFT);
    if last - first + 1 >= STRIPE_COUNT {
        return [!0; STRIPE_COUNT / 64];
    }
    let mut set = [0u64; STRIPE_COUNT / 64];
    for g in first..=last {
        let i = g % STRIPE_COUNT;
        set[i / 64] |= 1 << (i % 64);
    }
    set
}

fn stripe_order(set: [u64; STRIPE_COUNT / 64]) -> impl Iterator<Item = usize> {
    set.into_iter().enumerate().flat_map(|(w, mut bits)| {
        std::iter::from_fn(move || {
            (bits != 0).then(|| {
                let i = bits.trailing_zeros() as usize;
                bits &= bits - 1;
                w * 64 + i
            })
        })
    })
}

/// Flushes write-combined CPU stores before releasing stripe locks so later
/// writers and subsequent GPU submissions see complete bytes in order.
#[inline]
pub(super) fn store_fence() {
    #[cfg(target_arch = "x86_64")]
    // SAFETY: SSE2 is guaranteed on x86-64.
    unsafe {
        std::arch::x86_64::_mm_sfence();
    }
    #[cfg(not(target_arch = "x86_64"))]
    std::sync::atomic::fence(std::sync::atomic::Ordering::SeqCst);
}

pub(super) fn direct_write(base: usize, a: usize, b: usize, write: impl FnOnce(*mut u8)) {
    let write = || {
        write((base + a) as *mut u8);
        store_fence();
    };
    // Small draw records usually fit one stripe. Compare segment numbers
    // before wrapping them, since a large range can wrap back to its start.
    let first = a >> STRIPE_SHIFT;
    if first == (b - 1) >> STRIPE_SHIFT {
        let _guard = STRIPES[first % STRIPE_COUNT]
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        return write();
    }

    let set = stripes(a, b);
    let mut guards = Vec::with_capacity(set.iter().map(|w| w.count_ones() as usize).sum());
    for i in stripe_order(set) {
        guards.push(STRIPES[i].lock().unwrap_or_else(|e| e.into_inner()));
    }
    write();
    drop(guards);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_cpu_owned_bytes_are_written_once_in_address_order() {
        // Include adjacent exclusions, empty ranges and both clipped ends.
        for mask in 0..256 {
            let skip: Vec<_> = (0..8)
                .filter(|&i| mask & (1 << i) != 0)
                .map(|i| (i, i + 1))
                .collect();
            for from in 0..=8 {
                for to in from..=8 {
                    let mut expected = (from..to).filter(|&i| mask & (1 << i) == 0);
                    for (a, b) in outside(from, to, &skip) {
                        assert!(a < b);
                        for i in a..b {
                            assert_eq!(expected.next(), Some(i));
                        }
                    }
                    assert_eq!(expected.next(), None);
                }
            }
        }
        let near_end = usize::MAX - 16;
        assert_eq!(
            outside(near_end, usize::MAX, &[(near_end + 1, usize::MAX - 1)]).collect::<Vec<_>>(),
            [(near_end, near_end + 1), (usize::MAX - 1, usize::MAX)]
        );
    }

    #[test]
    fn mapped_writes_hold_every_touched_stripe_through_the_callback() {
        const PAGE: usize = 1 << STRIPE_SHIFT;
        const WRAP: usize = PAGE * STRIPE_COUNT;
        for (start, end) in [
            (0, 48),
            (PAGE - 92, PAGE),
            (PAGE - 91, PAGE + 1),
            (WRAP - 1, WRAP + 1),
            (WRAP + 3 * PAGE, WRAP + 3 * PAGE + 1),
            (PAGE, PAGE + WRAP + 1),
        ] {
            let mut calls = 0;
            direct_write(17, start, end, |dst| {
                assert_eq!(dst as usize, 17 + start);
                calls += 1;
                // Check from another thread to avoid relying on recursive mutex behavior.
                std::thread::scope(|scope| {
                    scope.spawn(|| {
                        for i in start / PAGE..=(end - 1) / PAGE {
                            assert!(matches!(
                                STRIPES[i % STRIPE_COUNT].try_lock(),
                                Err(std::sync::TryLockError::WouldBlock)
                            ));
                        }
                    });
                });
            });
            assert_eq!(calls, 1);
        }
    }
}
