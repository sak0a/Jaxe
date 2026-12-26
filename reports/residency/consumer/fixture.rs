// Filled at run time by replay.py. No driver or asynchronous GPU work.
#![allow(dead_code, unused_variables, unused_imports)]
use std::collections::{BTreeMap, HashMap as FastMap, HashSet as FastSet};
use std::sync::atomic::{AtomicBool, AtomicU8, AtomicU64, Ordering};
use std::sync::{Arc, LazyLock, Mutex, MutexGuard, OnceLock};
use watch::PAGE;
mod host {
    pub use std::collections::{HashMap as FastMap, HashSet as FastSet};
}
#[macro_export]
macro_rules! empty_zone {
    ($name:literal) => {
        ()
    };
}
mod jaxe_tracy {
    pub use crate::{empty_zone as zone, empty_zone as zone_fine};
}
mod vmcalls {
    pub enum Phase {
        Declare,
    }
    pub fn enter(_: Phase) {}
}
mod regions {
    use super::*;
    pub enum Why {
        Final,
        BySize,
    }
    pub fn why(_: usize, _: usize, _: Why) {}
    pub static OWNED: AtomicBool = AtomicBool::new(false);
    pub fn touches_owned(_: usize, _: usize) -> bool {
        OWNED.load(Ordering::Relaxed)
    }
}
mod finals {
    use super::*;
    pub enum Path {
        BySize,
    }
    pub static FINAL: AtomicBool = AtomicBool::new(false);
    pub fn touches(_: usize, _: usize) -> bool {
        FINAL.load(Ordering::Relaxed)
    }
    pub fn refresh(
        _: &(),
        _: usize,
        _: usize,
        _: Path,
        _: impl Fn(usize, usize) -> usize,
    ) -> Option<(Vec<(usize, usize)>, usize)> {
        None
    }
}
mod watch {
    use super::*;
    pub const PAGE: usize = 64 << 10;
    #[derive(Default)]
    pub struct Journal {
        pub written: BTreeMap<usize, u64>,
        pub ahead_asked: u64,
        pub ahead: Vec<(usize, usize)>,
        pub blocked: bool,
    }
    pub fn journal() -> MutexGuard<'static, Journal> {
        static J: LazyLock<Mutex<Journal>> = LazyLock::new(Default::default);
        J.lock().unwrap()
    }
    pub fn ask_once(spans: &[(usize, usize)]) {
        let mut j = journal();
        j.ahead_asked = 7;
        j.ahead.clear();
        if !j.blocked {
            j.ahead
                .extend(spans.iter().map(|&(a, b)| (a / PAGE, b.div_ceil(PAGE))));
        }
    }
    // INSERT WATCH
}
mod shadow {
    use super::*;
    static PREPARED: AtomicU64 = AtomicU64::new(2);
    static MAPPED: [AtomicU64; 4] = [const { AtomicU64::new(0) }; 4];
    const NOT_WATCHED: u8 = 2;
    static SNAPS: Mutex<Vec<(usize, usize, usize)>> = Mutex::new(Vec::new());
    fn give_back(_: Vec<u8>) {
        unreachable!()
    }
    fn race(_: usize, _: impl FnOnce() -> String) {
        unreachable!()
    }
    pub struct Entry {
        pub end: u64,
    }
    pub type Buffers = BTreeMap<(u64, usize), Entry>;
    use visit_runs_scalar as visit_runs;
    // INSERT SHADOW
    pub fn choose(map: &Buffers, address: u64, len: u64) -> u64 {
        holding_span(map, address, address + len).unwrap().0.0
    }
    pub fn publish(gpu: &[u8], was: &[u8], title: &mut [u8]) -> usize {
        let mut runs = Vec::new();
        merge_piece(gpu, was, title, 0, &mut runs);
        runs.iter().map(|r| r.1).sum()
    }
    fn locked<T>(m: &Mutex<T>, _: usize) -> MutexGuard<'_, T> {
        m.lock().unwrap()
    }
    pub fn find(_: u64, _: u64) -> Option<Arc<Shadow>> {
        None
    }
    #[derive(Default)]
    pub struct Card {
        pub has_dirty: AtomicBool,
    }
    #[derive(Default)]
    pub struct Shadow {
        pub start: u64,
        pub len: u64,
        pub card: Option<Card>,
        pub copied: Mutex<Vec<u64>>,
        pub owned: bool,
        pub watched: AtomicU8,
        pub fed: bool,
        mapped: bool,
        id: usize,
        before: Mutex<Option<Vec<u8>>>,
        has_pending: AtomicBool,
        gpu_written: AtomicBool,
        pending: Mutex<Pending>,
        flights: Mutex<Flights>,
        held: (),
        pub card_bytes: Mutex<Vec<u8>>,
    }
    impl Shadow {
        pub fn fresh(start: usize, len: usize) -> Self {
            Self {
                start: start as _,
                len: len as _,
                card: Some(Card::default()),
                copied: Mutex::new(vec![4; len.div_ceil(PAGE)]),
                watched: AtomicU8::new(1),
                card_bytes: Mutex::new(vec![0xaf; len]),
                ..Self::default()
            }
        }
        pub fn unwatched(&self) -> bool {
            self.watched.load(Ordering::Relaxed) == NOT_WATCHED
        }
        pub fn owned_use(&self, _: &HostList, _: u64, _: u64, _: Ask) {
            unreachable!()
        }
        pub fn used_again(&self) {}
        // Model the CPU write into the destination mirror.
        fn copy(&self, lo: usize, hi: usize) -> usize {
            let start = self.start as usize;
            self.card_bytes.lock().unwrap()[lo - start..hi - start]
                .copy_from_slice(&TITLE.lock().unwrap()[lo - BASE..hi - BASE]);
            hi - lo
        }
        // INSERT METHODS
    }
}
use shadow::Shadow;
mod askwhy {
    pub enum Who {
        RootSrvSized,
        RootSrv,
    }
    #[derive(Clone, Copy)]
    pub struct Ask;
    impl Ask {
        pub fn sized(_: Who, _: u64) -> Self {
            Self
        }
        pub fn sizeless(_: Who) -> Self {
            Self
        }
    }
}
use askwhy::{Ask, Who};
#[derive(Default)]
struct MemoRefresher {
    refreshed: FastSet<(usize, usize, usize)>,
    last: (usize, usize, usize),
    refresh_key: (u64, u64),
}
impl MemoRefresher {
    fn refresh(&mut self, list: &HostList, s: &Arc<Shadow>, a: u64, len: u64, ask: Ask) {
        list.deferred()
            .copies
            .push(Step::Refresh(s.clone(), a as _, len as _, ask));
    }
    // INSERT MEMO
}
type ID3D12Resource = ();
type StepFrom = ();
const WHY_RUN: usize = 1;
const WHY_READ: usize = 2;
static CARD_WORK: Mutex<Option<()>> = Mutex::new(Some(()));
static FILL_LATE: [AtomicU64; 4] = [const { AtomicU64::new(0) }; 4];
fn copy_late() -> bool {
    false
}
fn fill_late() -> bool {
    false
}
fn refresh_late() -> bool {
    true
}
#[derive(Default)]
struct Flight {
    back: Vec<(Arc<Shadow>, Vec<(usize, usize)>)>,
    closed: Vec<Closed>,
}
enum Late {
    Run(Flight),
    Write(usize, (), usize, ()),
    Other,
}
#[derive(Default)]
struct Line {
    written: Vec<(usize, usize)>,
    by_copy: Vec<(usize, usize, usize)>,
    line: Vec<Late>,
    in_hand: Vec<(usize, (), usize)>,
}
fn line() -> MutexGuard<'static, Line> {
    static L: LazyLock<Mutex<Line>> = LazyLock::new(Default::default);
    L.lock().unwrap()
}
// INSERT HOST

#[derive(Default)]
struct Batch {
    refreshes: Vec<Gathered>,
    index: FastMap<usize, usize>,
    pages: Option<()>,
}
struct Gathered {
    shadow: Arc<Shadow>,
    from: usize,
    to: usize,
    exact: Vec<(usize, usize)>,
}
impl Batch {
    // INSERT BATCH
}
#[derive(Default)]
struct Deferred {
    copies: Vec<Step>,
    refreshed: FastSet<(usize, usize, usize)>,
}
#[derive(Default)]
struct HostList {
    work: Mutex<Deferred>,
    card_closed: Mutex<Vec<(Arc<Shadow>, usize, usize, Arc<Shadow>)>>,
}
impl HostList {
    fn deferred(&self) -> MutexGuard<'_, Deferred> {
        self.work.lock().unwrap()
    }
    fn fill_chunk(&self, _: usize, _: usize) -> Option<((), u64)> {
        None
    }
    fn refresh_key(&self) -> (u64, u64) {
        (1, 1)
    }
    // INSERT DEFER
    fn run(&self, batch: &mut Batch, planned: &FastMap<usize, Planned>) {
        for step in &self.deferred().copies {
            match step {
                // INSERT RUN
                _ => unreachable!(),
            }
        }
    }
}
fn ask(runs: &[&HostList]) {
    // INSERT ASK
}
const BASE: usize = 1 << 34;
const M: usize = 1 << 20;
const DST: usize = BASE + M;
const FROM: usize = DST + PAGE;
static TITLE: Mutex<Vec<u8>> = Mutex::new(Vec::new());
const END: usize = BASE + 4 * M;
const LIMIT: usize = DST + M / 2;
static BATCH: AtomicBool = AtomicBool::new(false);
fn batch_signals() -> bool {
    BATCH.load(Ordering::Relaxed)
}
fn enabled() -> bool {
    std::env::var("JAXE_FORWARD_EXACT").as_deref() == Ok("1")
}
fn key(s: &Arc<Shadow>) -> usize {
    Arc::as_ptr(s) as usize
}
fn barriers(list: &HostList) -> Option<(usize, Option<usize>)> {
    let l = line();
    blocked_by_steps(&l.written, &l.by_copy, &list.deferred().copies)
}
fn new_case(case: &str, at: usize, n: usize) -> (Arc<Shadow>, Arc<Shadow>, HostList) {
    *watch::journal() = Default::default();
    *CARD_WORK.lock().unwrap() = (case != "work").then_some(());
    finals::FINAL.store(case == "final", Ordering::Relaxed);
    regions::OWNED.store(case == "private", Ordering::Relaxed);
    BATCH.store(case == "batch", Ordering::Relaxed);
    let mut s = Shadow::fresh(BASE, 4 * M);
    let mut d = Shadow::fresh(DST, LIMIT - DST);
    if case != "two-cards" {
        d.card = None
    }
    match case {
        "fed" => s.fed = true,
        "dirty-source" => s
            .card
            .as_ref()
            .unwrap()
            .has_dirty
            .store(true, Ordering::Relaxed),
        "unwatched" => s.watched.store(2, Ordering::Relaxed),
        "unknown" => s.watched.store(0, Ordering::Relaxed),
        "unasked" => watch::journal().blocked = true,
        "never" => s.copied.lock().unwrap()[(at - BASE) / PAGE] = 0,
        "short-map" => s.copied.lock().unwrap().clear(),
        "future" => s.copied.lock().unwrap()[(at - BASE) / PAGE] = 8,
        "stale" => {
            watch::journal().written.insert((at + n - 1) / PAGE, 6);
        }
        _ => {}
    }
    let s = Arc::new(s);
    let d = if case == "same" {
        s.clone()
    } else {
        Arc::new(d)
    };
    if case == "closed" {
        s.closing(BASE, 4 * M)
    } else if case == "pending-gap" {
        s.writing(BASE, at + n - BASE - 1)
    } else {
        s.writing(BASE, 4 * M)
    }
    if case == "busy" {
        d.closing(at, n)
    }
    let l = HostList::default();
    let mut memo = MemoRefresher::default();
    if case == "cpu" {
        l.deferred()
            .copies
            .push(Step::HostRead(at, n, Box::new(|| {})));
    } else {
        let size = if case == "ordinary" { 0 } else { n };
        for _ in 0..2 {
            refresh_root_srv(&mut memo, &l, &d, at as u64, size as u64, n as u64);
            if size == 0 {
                break;
            }
        }
        assert_eq!(l.deferred().copies.len(), 1);
    }
    let sibling = match case {
        "copy-read" => Some(Step::Copy(END, at, 1, ())),
        "write" => Some(Step::GpuWrite(d.clone(), at, n)),
        "other-page" => Some(Step::Refresh(d.clone(), DST, 1, Ask)),
        "also-cpu" => Some(Step::HostRead(at, n, Box::new(|| {}))),
        "fill" => Some(Step::Fill(END, at, 1, ())),
        "run" => Some(Step::Run(Box::new(|| {}))),
        _ => None,
    };
    if let Some(step) = sibling {
        l.deferred().copies.push(step);
    }
    let mut line = line();
    *line = Default::default();
    let mut owner = vec![(key(&s), BASE, END)];
    match case {
        "gap" => owner = vec![(key(&s), BASE, at + 4), (key(&s), at + 5, END)],
        "partial" => owner = vec![(key(&s), BASE, at + n - 1)],
        "multi" => owner.push((key(&d), at, at + 1)),
        "other" => owner.push((42, at, at + 1)),
        "readback" => owner = vec![(0, BASE, END)],
        "in-hand" => line.in_hand.push((at + n - 1, (), 8)),
        "label" => line.line.push(Late::Write(at - 1, (), 4, ())),
        _ => {}
    }
    join_ranges(&mut line.written, owner.iter().map(|&(_, a, b)| (a, b)));
    join_copy_ranges(&mut line.by_copy, owner);
    if case != "absent" {
        let mut flight = Flight::default();
        flight.back.push((s.clone(), vec![(BASE, END)]));
        line.line.push(Late::Run(flight));
    }
    (s, d, l)
}
#[test]
fn controls() {
    let cases = [
        "work",
        "fed",
        "dirty-source",
        "two-cards",
        "batch",
        "unwatched",
        "unknown",
        "unasked",
        "never",
        "short-map",
        "future",
        "stale",
        "final",
        "private",
        "closed",
        "pending-gap",
        "busy",
        "cpu",
        "copy-read",
        "write",
        "other-page",
        "also-cpu",
        "fill",
        "run",
        "gap",
        "partial",
        "multi",
        "other",
        "readback",
        "absent",
        "same",
        "ordinary",
        "landed",
        "label",
        "in-hand",
    ];
    for case in cases {
        let (s, _d, l) = new_case(case, FROM + 1, PAGE);
        plan_card_order(&[&l]);
        let before = barriers(&l);
        if case == "landed" {
            s.copy_back_done(&[(BASE, END)]);
            *line() = Line::default();
        }
        ask(&[&l]);
        let dropped = recheck_plan();
        let steps = l.deferred();
        let kept = planned(&steps.copies[0]);
        drop(steps);
        assert_eq!(kept, case == "ordinary", "{case}");
        if enabled()
            && matches!(
                case,
                "landed"
                    | "final"
                    | "private"
                    | "unasked"
                    | "stale"
                    | "never"
                    | "unknown"
                    | "unwatched"
                    | "closed"
                    | "future"
                    | "pending-gap"
                    | "short-map"
            )
        {
            assert!(before.is_none() && dropped, "{case}");
        }
        match case {
            "landed" | "same" | "ordinary" => assert_eq!(barriers(&l), None, "{case}"),
            "cpu" => assert_eq!(barriers(&l), Some((WHY_READ, Some(16)))),
            "run" => assert_eq!(barriers(&l), Some((WHY_RUN, None))),
            _ => assert!(barriers(&l).is_some(), "{case}"),
        }
    }
    println!(
        "{} planner, coverage, ownership, and fallback controls",
        cases.len()
    );
}

fn draw(case: &str, at: usize, request: usize, seed: usize) {
    let (s, d, l) = new_case(case, at, request);
    let n = request.min(LIMIT - at);
    let from = at - BASE;
    let off = at - DST;
    let written = from..from + n;
    let seen = off..off + n;
    let was: Vec<u8> = (0..n).map(|i| ((13 * i + seed) % 251) as u8).collect();
    let mut gpu = was.clone();
    for i in (0..n).step_by(4) {
        gpu[i] ^= 0xff
    }
    s.card_bytes.lock().unwrap()[written.clone()].copy_from_slice(&gpu);
    let mut expected = gpu.clone();
    {
        let mut title = TITLE.lock().unwrap();
        title.resize(4 * M, 0);
        title[written.clone()].copy_from_slice(&was);
        if case == "stale" {
            title[written.end - 1] ^= 0x7f;
            expected[n - 1] ^= 0x7f;
            assert_ne!(expected, gpu, "stale-device fault must be visible");
        }
    }
    watch::journal().written.insert(at / PAGE, 4);
    plan_card_order(&[&l]);
    ask(&[&l]);
    recheck_plan();
    let wait = barriers(&l).is_some();
    let forwarded = enabled() && case == "clean";
    assert_eq!(wait, !forwarded);
    let land = || {
        let mut title = TITLE.lock().unwrap();
        let changed = shadow::publish(&gpu, &was, &mut title[written.clone()]);
        assert_eq!(changed, n.div_ceil(4));
        assert_eq!(&title[written.clone()], &expected);
        s.copy_back_done(&[(BASE, END)]);
        *line() = Default::default();
        changed
    };
    let mut published = if wait { land() } else { 0 };
    let mut batch = Batch::default();
    PLANNED.with(|p| l.run(&mut batch, &p.borrow()));
    let g = batch.refreshes.pop().unwrap();
    assert_eq!(g.exact, [(at, at + n)]);
    let (ranges, cpu, busy) = g.shadow.take_exact(&g.exact);
    assert_eq!(ranges, 1);
    assert_eq!((cpu, busy), if wait { (n, 0) } else { (0, n) });
    assert_eq!(d.writes_pending(), forwarded);
    let copies = CARD_COPIES.with(|c| std::mem::take(&mut *c.borrow_mut()));
    assert_eq!(copies.len(), usize::from(forwarded));
    if forwarded {
        assert_ne!(
            &d.card_bytes.lock().unwrap()[seen.clone()],
            &expected,
            "omitting the device copy is visible"
        );
        assert_eq!(&TITLE.lock().unwrap()[written.clone()], &was);
    }
    let mut device = 0;
    for c in copies {
        assert!(Arc::ptr_eq(&c.src, &s) && Arc::ptr_eq(&c.dst, &d));
        let (a, b, len) = (c.from as usize, c.to as usize, c.len as usize);
        assert_eq!((a, b, len), (from, off, n));
        c.dst.card_bytes.lock().unwrap()[b..b + len]
            .copy_from_slice(&c.src.card_bytes.lock().unwrap()[a..a + len]);
        device += len;
    }
    let closed = closed_ranges(&[&l]);
    assert_eq!(closed.len(), usize::from(forwarded));
    {
        let dest = d.card_bytes.lock().unwrap();
        assert_eq!(&dest[seen.clone()], &expected);
        assert!(
            dest[..off]
                .iter()
                .chain(dest[off + n..].iter())
                .all(|&b| b == 0xaf)
        );
    }
    if forwarded {
        published = land();
        let owners = closed_in_line(&closed).collect::<Vec<_>>();
        assert_eq!(owners, [(key(&s), at, at + n)]);
        {
            let mut line = line();
            line.written.push((at, at + n));
            line.by_copy = owners;
            line.line.push(Late::Run(Flight {
                closed: closed.clone(),
                ..Flight::default()
            }));
        }
        let follow = HostList::default();
        follow.deferred().copies.extend([
            Step::Refresh(d.clone(), at, n, Ask),
            Step::GpuWrite(d.clone(), at, n),
        ]);
        plan_card_order(&[&follow]);
        assert_eq!(barriers(&follow), Some((WHY_READ, Some(17))));
        follow.deferred().copies.remove(0);
        plan_card_order(&[&follow]);
        assert_eq!(barriers(&follow), Some((WHY_READ, None)));
        assert_eq!(d.take_exact(&[(at, at + n)]), (1, 0, n));
        d.copy_back_done(&closed[0].1);
        *line() = Default::default();
        assert_eq!(barriers(&follow), None);
    }
    assert!(!s.writes_pending() && !d.writes_pending());
    assert_eq!(&TITLE.lock().unwrap()[written.clone()], &expected);
    if seed == 0 {
        println!(
            "{case} {n} bytes, conflict wait {}, host copy {cpu}, graphics copy {device}, writer publication {published}",
            usize::from(wait)
        );
    }
    TITLE.lock().unwrap()[from] ^= 0x40;
    assert_eq!(d.take_exact(&[(at, at + n)]), (1, n, 0));
    assert_eq!(d.card_bytes.lock().unwrap()[off], expected[0] ^ 0x40);
}
#[test]
fn view_bytes() {
    let map = shadow::Buffers::from([
        ((BASE as u64, 1), shadow::Entry { end: END as u64 }),
        ((DST as u64, 2), shadow::Entry { end: LIMIT as u64 }),
    ]);
    assert_eq!(
        shadow::choose(&map, BASE as u64, (4 * M) as u64),
        BASE as u64
    );
    assert_eq!(shadow::choose(&map, FROM as u64, 1), DST as u64);
    draw("clean", FROM, PAGE, 0);
    draw("stale", FROM + 1, PAGE, 0);
    for (i, n) in [1, 3, 4, 7, 16, 257, PAGE - 1, PAGE, PAGE + 63, 4 * PAGE]
        .into_iter()
        .enumerate()
    {
        draw("clean", FROM + 13 * i, n, i + 1);
    }
    draw("clean", LIMIT - 257, PAGE, 27);
}

#[test]
fn staged_destination_counterexample() {
    // A published 1, then a GPU write through B restores 0. A device copy
    // into a staged B would leave B's CPU reference at 0.
    let mut title = [1];
    assert_eq!(shadow::publish(&[0], &[0], &mut title), 0);
    assert_eq!(title, [1]);
    // A snapshot of a single backing taken after completion sees the 1.
    assert_eq!(shadow::publish(&[0], &[1], &mut title), 1);
    assert_eq!(title, [0]);
}
