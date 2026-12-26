"""Probe the unmodified host landing and frame gate rules from a trusted checkout."""
from pathlib import Path
import subprocess as sp
import tempfile

GPU = Path(__file__).resolve().parents[3] / "crates/jaxe-gpu/src"


def extract(source, name):
    marker = f"\nfn {name}("
    if source.count(marker) != 1:
        raise ValueError(f"review boundary for {name}")
    start = source.index(marker)
    return source[start:source.index("\n}", start) + 2]


PROBE = """
#[test]
fn an_unrelated_future_flight_can_hold_a_title_signal() {
    // Graphical flight of frame n has reached 12. Compute for n+1 is at 6 of 7.
    let drawn = Some((0, 12));
    let future = Some((1, 7));
    let ready = [12, 6];
    assert_eq!(landable([drawn, None].into_iter(), ready), 2);
    assert_eq!(landable([drawn, future, None].into_iter(), ready), 1);
    assert_eq!(landable([drawn, future, None].into_iter(), [12, 7]), 3);
    assert_eq!(landable([drawn, future, None].into_iter(), [11, 7]), 0);
}

#[test]
fn native_target_at_default_depth_still_permits_one_unfinished_present_copy() {
    for (setting, expected) in [(None, 7), (Some("0"), 7), (Some("1"), 8),
                               (Some("2"), 7), (Some("3"), 6)] {
        let depth = u64::from(frames_in_flight(setting));
        assert_eq!(target(8, depth), expected);
        assert_eq!(target(0, depth), 0);
    }
}
"""

if __name__ == "__main__":
    host = (GPU / "host.rs").read_text()
    schedule = (GPU / "host/frame_schedule.rs").read_text()
    src = extract(host, "landable") + extract(host, "frames_in_flight") + extract(schedule, "target")
    with tempfile.TemporaryDirectory() as work:
        (Path(work) / "landing.rs").write_text(src + PROBE)
        sp.run(["rustc", "--edition=2024", "--test", "landing.rs"], cwd=work, check=True)
        sp.run(["./landing"], cwd=work, check=True)
