//! Scratch offsets and the global UAV barriers that make their reuse safe.

use super::{Hazard, Shape, batch_full, hazard};

pub(super) struct Step {
    pub(super) barrier: bool,
    pub(super) hazard: Option<Hazard>,
    // A private offset or the unchanged title GPU address.
    private: bool,
    at: u64,
}

impl Step {
    pub(super) fn address(&self, base: u64) -> u64 {
        if self.private {
            base + self.at
        } else {
            self.at
        }
    }
}

/// Preserve the recording loop's barriers, including JAXE_RT_BUILD_BARRIERS
/// and the Navi 2x batch limit. Builds between barriers can run concurrently
/// and must have disjoint scratch. DXR leaves no live data in scratch after
/// the build, so each global UAV barrier lets us start again at offset zero.
/// A transition of an individual acceleration structure would not suffice.
pub(super) fn plan(shapes: &[Shape], guard: bool, serial: bool) -> Option<(Vec<Step>, u64)> {
    let mut steps = Vec::with_capacity(shapes.len());
    let mut since = 0;
    let mut next = 0u64;
    let mut peak = 0;
    for (i, shape) in shapes.iter().enumerate() {
        let met = hazard(&shapes[since..i], shape);
        let barrier = i > 0 && (met.is_some() || serial || batch_full(guard, i - since));
        if barrier {
            since = i;
            next = 0;
        }
        let at = shape.scratch.unwrap_or(next);
        if shape.scratch.is_none() {
            next = next.checked_add(shape.need.checked_next_multiple_of(256)?)?;
            peak = peak.max(next);
        }
        steps.push(Step {
            barrier,
            hazard: met,
            private: shape.scratch.is_none(),
            at,
        });
    }
    Some((steps, peak))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn private(i: u64, need: u64) -> Shape {
        Shape {
            top: false,
            dest: (i * 256, 256),
            scratch: None,
            need,
        }
    }

    #[test]
    fn guarded_and_serial_batches_reuse_only_after_a_barrier() {
        let builds: Vec<_> = (0..128).map(|i| private(i, 1 << 20)).collect();
        for (guard, serial, width) in [(true, false, 4), (false, true, 1), (false, false, 128)] {
            let (steps, peak) = plan(&builds, guard, serial).unwrap();
            assert_eq!(peak, width << 20);
            for (i, step) in (0u64..).zip(&steps) {
                assert_eq!(step.barrier, i != 0 && i % width == 0);
                assert_eq!(step.address(0), (i % width) << 20);
                assert_eq!(step.hazard, None);
            }
        }
    }

    #[test]
    fn title_only_and_overflow() {
        assert_eq!(plan(&[], false, false).unwrap().1, 0);
        let title = Shape {
            scratch: Some(0x1000),
            ..private(0, 256)
        };
        let (steps, peak) = plan(
            &[
                title,
                Shape {
                    dest: (256, 256),
                    ..title
                },
            ],
            false,
            false,
        )
        .unwrap();
        assert_eq!(peak, 0);
        assert_eq!(steps[1].hazard, Some(Hazard::Scratch));
        assert!(plan(&[private(0, u64::MAX)], false, false).is_none());
        let huge = [private(0, 1 << 63), private(1, 1 << 63)];
        assert!(plan(&huge, false, false).is_none());
        assert_eq!(plan(&huge, false, true).unwrap().1, 1 << 63);
    }

    #[test]
    fn mixed_builds_match_recording_order_and_never_alias_within_a_group() {
        let mut seed = 42u32;
        let mut random = || {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            seed >> 8
        };
        for _ in 0..64 {
            let shapes: Vec<_> = (0..128)
                .map(|_| Shape {
                    top: random() % 7 == 0,
                    dest: (u64::from(random() % 32) * 256, 256),
                    scratch: (random() % 3 == 0).then(|| 0x10000 + u64::from(random() % 4) * 256),
                    need: u64::from(random() % 1024).max(1),
                })
                .collect();
            for guard in [false, true] {
                for serial in [false, true] {
                    let (steps, peak) = plan(&shapes, guard, serial).unwrap();
                    assert_eq!(steps.len(), shapes.len());
                    let (mut since, mut end, mut largest) = (0, 0, 0);
                    for (i, step) in steps.iter().enumerate() {
                        let met = hazard(&shapes[since..i], &shapes[i]);
                        let split =
                            since < i && (met.is_some() || serial || batch_full(guard, i - since));
                        assert_eq!((step.hazard, step.barrier), (met, split));
                        if split {
                            since = i;
                            end = 0;
                        }
                        if let Some(title) = shapes[i].scratch {
                            assert_eq!(step.address(0x20000), title);
                        } else {
                            assert_eq!(step.address(0x20000), 0x20000 + end);
                            end += shapes[i].need.div_ceil(256) * 256;
                            largest = largest.max(end);
                        }
                    }
                    assert_eq!(peak, largest);
                }
            }
        }
    }
}
