//! Host scheduling probe. The Python runner inserts pinned Jaxe source.
//! Empty telemetry, synthetic detached handles and one manual GPU completion.
#![allow(dead_code, unused_imports, unused_variables)]
use std::cell::{Cell, RefCell};
use std::ffi::c_void;
use std::sync::{
    Arc, Barrier, Condvar, Mutex, MutexGuard,
    atomic::{AtomicU64, AtomicUsize, Ordering},
    mpsc,
};
use std::time::Instant;
type This = *const ();
type HRESULT = i32;
const S_OK: i32 = 0;
const E_INVALIDARG: i32 = -1;
static AHEAD: AtomicUsize = AtomicUsize::new(0);
static MERGE: AtomicUsize = AtomicUsize::new(1);
static WORKER: AtomicUsize = AtomicUsize::new(0);
static PHASE: AtomicUsize = AtomicUsize::new(0);
static PAUSED: Barrier = Barrier::new(2);
static RESUME: Barrier = Barrier::new(2);
thread_local! {
    static CONTENDER:RefCell<Option<mpsc::Sender<bool>>>=RefCell::new(None);
}
fn observe(stop: bool) {
    if let Some(tx) = CONTENDER.take() {
        tx.send(stop).unwrap();
    }
}
fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    // Measure only whether the real lock is held at this exact interleaving.
    if CONTENDER.with_borrow(|x| x.is_some())
        && matches!(m.try_lock(), Err(std::sync::TryLockError::WouldBlock))
    {
        observe(true);
    }
    m.lock().unwrap_or_else(|e| e.into_inner())
}
fn pause(stage: usize) {
    if PHASE.load(Ordering::SeqCst) == stage {
        PAUSED.wait();
        RESUME.wait();
    }
}
mod object {
    pub type This = super::This;
}
mod framewaits {
    pub enum Call {
        Signal,
    }
    pub fn call(_: Call) {}
    pub fn signalled(_: usize, _: u64) {}
    pub fn reached(_: usize, _: u64) {}
}
mod submitzones {
    pub enum Place {
        Join,
        Signal,
        Most,
    }
    pub fn enter(_: Place) {}
    pub fn to(_: Place) {
        super::pause(3)
    }
}
mod submitahead {
    pub fn on() -> bool {
        super::AHEAD.load(super::Ordering::SeqCst) != 0
    }
    pub fn busy() -> bool {
        false
    }
    pub fn push_call(_: impl FnOnce()) {
        unreachable!()
    }
}
mod tracing {
    macro_rules! debug {
        ($($t:tt)*) => {};
    }
    pub(crate) use debug;
}
mod queues {
    pub fn for_kind(kind: usize) -> usize {
        kind
    }
}
mod dlssfg {
    pub fn submitted(_: &[super::This]) {}
}
mod list {
    use super::*;
    pub struct Detached(pub usize);
    impl Detached {
        pub fn host(&self) -> &Self {
            self
        }
        pub fn ends_at_write(&self) -> bool {
            false
        }
    }
    pub fn cut_list(_: This) -> bool {
        false
    }
    pub fn detach(lists: &[This]) -> (Vec<Detached>, Vec<usize>) {
        (
            lists.iter().map(|&l| Detached(l as usize)).collect(),
            (0..lists.len()).collect(),
        )
    }
    pub fn recycle(_: Vec<Detached>, _: &[usize]) {
        unreachable!()
    }
    pub fn tables_done(_: &[This]) {
        unreachable!()
    }
    pub fn detach_parts(_: &[This]) -> Vec<(Vec<usize>, Vec<Detached>, Vec<usize>)> {
        unreachable!()
    }
    pub fn host_lists_of(_: This) -> Vec<&'static Detached> {
        unreachable!()
    }
}
mod fence {
    use super::*;
    pub struct FenceRef(usize);
    impl FenceRef {
        pub fn retain(f: This) -> Self {
            Self(f as usize)
        }
        pub fn as_this(&self) -> This {
            self.0 as This
        }
    }
    struct Fence {
        value: AtomicU64,
        waiters: Mutex<Vec<(u64, usize)>>,
        changed: Condvar,
    }
    static F: Fence = Fence {
        value: AtomicU64::new(0),
        waiters: Mutex::new(Vec::new()),
        changed: Condvar::new(),
    };
    fn fence(_: This) -> &'static Fence {
        &F
    }
    fn wake_address(_: *const c_void) {}
    fn set_event(_: usize) {}
    pub fn value() -> u64 {
        F.value.load(Ordering::Acquire)
    }
    // FENCE
}
mod queue {
    use super::*;
    // MODULE
    struct Queue {
        kind: usize,
        held: Mutex<Vec<Held>>, // SLOT
    }
    enum Held {
        Signal(fence::FenceRef, u64),
        Value(usize),
        Run(Vec<list::Detached>, Vec<usize>, [u64; 2]),
    }
    struct Ahead;
    impl Ahead {
        fn push(_: This, _: &[This], _: Instant) {
            WORKER.fetch_add(1, Ordering::SeqCst);
        }
    }
    pub enum Releaser {
        Present,
        Fence,
        Queue,
    }
    static RELEASE: Mutex<()> = Mutex::new(());
    fn releasing(_: Releaser) -> MutexGuard<'static, ()> {
        lock(&RELEASE)
    }
    fn waiting_add(_: usize) {
        unreachable!()
    }
    pub fn release_held(_: bool, _: Releaser) {} // WAITING_NONEMPTY is false
    static Q: std::sync::OnceLock<Queue> = std::sync::OnceLock::new();
    fn queue(this: This) -> &'static Queue {
        assert_eq!(this as usize, 1);
        Q.get_or_init(|| Queue {
            kind: 0,
            held: Default::default(),
            pending: Default::default(),
        })
    }
    fn submit_stats_on() -> bool {
        true
    }
    fn merge_on() -> bool {
        MERGE.load(Ordering::SeqCst) != 0
    }
    fn merge_cut_first() -> bool {
        true
    }
    fn merge_window() -> std::time::Duration {
        std::time::Duration::ZERO
    }
    static SUBMIT_STATS: [AtomicU64; 9] = [const { AtomicU64::new(0) }; 9];
    static MERGE_MERGED: AtomicU64 = AtomicU64::new(0);
    static MERGE_EXPIRED: AtomicU64 = AtomicU64::new(0);
    static MERGE_HELD: AtomicU64 = AtomicU64::new(0);
    static MERGE_FLUSHED: AtomicU64 = AtomicU64::new(0);
    // QUEUE
    pub fn idle() {
        #[cfg(ordered)]
        assert!(queue(1usize as This).pending.get().is_none());
        assert!(lock(&PENDING_QUEUES).is_empty());
    }
    pub fn enqueue() {
        submit_cut(1usize as This, &[10usize as This]);
    }
    pub fn present() {
        flush_all_pending();
    }
    pub fn send_signal() {
        assert_eq!(signal(1usize as This, 7usize as This, 42), S_OK);
    }
    pub fn dispatching() {
        assert!(RELEASE.try_lock().is_ok());
        #[cfg(ordered)]
        if merge_on() {
            // A nested same-thread signal would try this same slot.
            let slot = queue(1usize as This).pending.get().unwrap();
            assert!(matches!(
                slot.try_lock(),
                Err(std::sync::TryLockError::WouldBlock)
            ));
        }
        // GLOBAL
    }
}
mod host {
    use super::*;
    pub mod sendprep {
        pub fn title_signal(_: usize) {}
        pub fn execute(_: &super::Host, _: &[super::This], _: usize, _: usize) -> bool {
            false
        }
    }
    pub type HostList = list::Detached;
    type Backs = Vec<(Arc<()>, Vec<(usize, usize)>)>;
    struct Sent {
        number: u64,
        queue: usize,
        fence: u64,
        card: (),
        back: Backs,
        closed: (),
        backs: Vec<(usize, usize)>,
        touch: (),
        layers: (),
        sent_at: (),
        writes: Vec<(usize, usize, usize, u64)>,
    }
    struct Flight {
        number: u64,
        queue: usize,
        fence: u64,
        lists: Vec<list::Detached>,
        order: Vec<usize>,
        card: (),
        back: Backs,
        closed: (),
        backs: Vec<(usize, usize)>,
        touch: (),
        layers: (),
        sent_at: (),
    }
    enum Late {
        Run(Flight),
        Write(usize, usize, usize, u64),
        Signal(fence::FenceRef, u64),
    }
    struct Line {
        line: Vec<Late>,
        written: Vec<(usize, usize)>,
        by_copy: Vec<(usize, usize, usize)>,
        lists: usize,
        settling: bool,
    }
    static LINE: Mutex<Line> = Mutex::new(Line {
        line: Vec::new(),
        written: Vec::new(),
        by_copy: Vec::new(),
        lists: 0,
        settling: false,
    });
    static RELAY_MOVED: Condvar = Condvar::new();
    const LATE_MOST: usize = 128;
    const WHY_MOST: usize = 0;
    static LATE_STATS: [AtomicU64; 15] = [const { AtomicU64::new(0) }; 15];
    fn closed_in_line(_: &()) -> impl Iterator<Item = (usize, usize, usize)> {
        std::iter::empty()
    }
    fn in_air_changed(_: &[(usize, usize)], _: &[(usize, usize, usize)]) {}
    fn late_threads() {}
    pub fn late() -> bool {
        true
    }
    fn relay_wait(_: usize, _: impl Fn(&Line) -> bool) {
        unreachable!()
    }
    // HOST
    pub struct Host {
        submitted: Mutex<[u64; 2]>,
    }
    static H: Host = Host {
        submitted: Mutex::new([0; 2]),
    };
    pub fn host() -> Option<&'static Host> {
        Some(&H)
    }
    impl Host {
        pub fn execute(&self, _: &[&HostList]) {
            unreachable!()
        }
        fn submit<'a>(
            &'a self,
            runs: &[&HostList],
            late: bool,
            own: bool,
            queue: usize,
            _: [u64; 2],
            unique: bool,
        ) -> Option<(MutexGuard<'a, [u64; 2]>, Sent)> {
            assert!(late && !own && unique);
            assert_eq!(runs.len(), 1);
            queue::dispatching();
            pause(1);
            // SUBMITTED
            submitted[queue] += 1;
            let sent = Sent {
                number: 1,
                queue,
                fence: submitted[queue],
                card: (),
                back: vec![],
                closed: (),
                backs: vec![],
                touch: (),
                layers: (),
                sent_at: (),
                writes: vec![],
            };
            pause(2);
            Some((submitted, sent))
        }
        // EXECUTE
    }
    pub fn reset(settling: bool) {
        let mut state = line();
        assert!(state.line.is_empty());
        state.settling = settling;
        state.lists = 0;
        fence::set(7usize as This, 0);
        *H.submitted.lock().unwrap() = [0; 2];
    }
    pub fn orders() -> Vec<char> {
        line()
            .line
            .iter()
            .map(|event| match event {
                Late::Signal(..) => 'S',
                Late::Run(..) => 'R',
                _ => unreachable!(),
            })
            .collect()
    }
    pub fn land(value: u64) {
        let mut l = line();
        l.settling = false;
        let n = landable(
            l.line.iter().map(|event| match event {
                Late::Run(f) => Some((f.queue, f.fence)),
                _ => None,
            }),
            [value; 2],
        );
        for event in l.line.drain(..n) {
            if let Late::Signal(fence, value) = event {
                fence::set(fence.as_this(), value);
            }
        }
    }
    pub fn locked() -> bool {
        H.submitted.try_lock().is_err()
    }
}
#[test]
fn signal_visibility() {
    // Default worker ownership bypasses the synchronous merge slot.
    AHEAD.store(1, Ordering::SeqCst);
    queue::enqueue();
    assert_eq!(WORKER.load(Ordering::SeqCst), 1);
    queue::idle();
    AHEAD.store(0, Ordering::SeqCst);
    // No merge and sendprep declining makes submission immediate.
    MERGE.store(0, Ordering::SeqCst);
    queue::enqueue();
    queue::send_signal();
    queue::idle();
    assert_eq!(host::orders(), ['R', 'S']);
    host::land(1);
    MERGE.store(1, Ordering::SeqCst);
    for settling in [false, true] {
        for phase in [1, 2, 3] {
            host::reset(settling);
            PHASE.store(phase, Ordering::SeqCst);
            queue::enqueue();
            assert!(host::orders().is_empty());
            let (tx, rx) = mpsc::channel();
            std::thread::scope(|scope| {
                scope.spawn(queue::present);
                PAUSED.wait();
                assert_eq!(host::locked(), phase != 1);
                scope.spawn(move || {
                    CONTENDER.set(Some(tx));
                    queue::send_signal();
                    observe(false);
                });
                let blocked = rx.recv().unwrap();
                let during = fence::value();
                let order = host::orders();
                RESUME.wait();
                println!(
                    "phase={phase} settling={settling} blocked={blocked}, fence={during}, line={order:?}"
                );
                assert_eq!(blocked, cfg!(ordered));
                let direct = !cfg!(ordered) && phase < 3 && !settling;
                assert_eq!(during, if direct { 42 } else { 0 });
            });
            let early = !cfg!(ordered) && phase < 3;
            let expected = if early {
                if settling { vec!['S', 'R'] } else { vec!['R'] }
            } else {
                vec!['R', 'S']
            };
            assert_eq!(host::orders(), expected);
            host::land(0);
            assert_eq!(fence::value(), if early { 42 } else { 0 });
            host::land(1);
            assert_eq!(fence::value(), 42);
            assert!(host::orders().is_empty());
        }
    }
    // Reverse race. Signal claims A and enters submit. Present must not
    // miss the dispatch merely because the slot was emptied earlier.
    for phase in [1, 2, 3] {
        host::reset(false);
        PHASE.store(phase, Ordering::SeqCst);
        queue::enqueue();
        let (tx, rx) = mpsc::channel();
        std::thread::scope(|scope| {
            scope.spawn(queue::send_signal);
            PAUSED.wait();
            scope.spawn(move || {
                CONTENDER.set(Some(tx));
                queue::present();
                observe(false);
            });
            let blocked = rx.recv().unwrap();
            RESUME.wait();
            println!("reverse phase={phase} present blocked={blocked}");
            assert_eq!(blocked, cfg!(ordered));
        });
        assert_eq!(host::orders(), ['R', 'S']);
        host::land(1);
    }
}
