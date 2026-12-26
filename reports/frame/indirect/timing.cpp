// Cost of recording an already certified, homogeneous run on a CPU Vulkan driver.
// The timing loop never submits. The check mode separately submits and validates.
#define INDIRECT_LIBRARY
#include "probe.cpp"
#include <chrono>
#include <memory>
#include <string>

constexpr uint32_t warmups = 500, batch = 10000, repeats = 9;

// One private command buffer payload, captured after successful preparation.
// This test scopes the allocation to a single live Pass. Never share it with a
// GPU writer or recycle it while a previous submission can reference it.
class Retained {
    const Fixture frozen;
    const Guarded args;
    Pass pass;
public:
    Retained(Device& dev, const Fixture& f)
        : frozen(f), args(prepare(f, Route::Packed)), pass(dev, f) {
        require(args.route == Route::Packed, "invalid cache seed");
        pass.upload(Route::Packed, args);
    }

    bool hit(const Fixture& f) const {
        if (f.live != frozen.live || f.indices != frozen.indices ||
            f.events.size() != frozen.events.size()) return false;
        // The dictionary is never consulted by the packed route.
        for (size_t i = 0; i < f.events.size(); ++i) {
            const auto& e = f.events[i];
            if (e.draw != frozen.events[i].draw || e.serial != i || e.bound != f.live ||
                !e.prepared || !e.immutable || !e.known_effects || e.extra_effects) return false;
        }
        return true;
    }

    // Return before recording anything on a miss. The caller must take
    // the original path with its own up-to-date bindings instead.
    bool record(const Fixture& f, bool submit) {
        if (!hit(f)) return false;
        auto cb = pass.commands();
        cb.begin(vk::CommandBufferBeginInfo{});
        pass.record(cb, Route::Packed, f, args);
        if (submit) {
            pass.finish(cb);
            require(pass.output.read() == expected_output(f, Route::Packed), "cached arguments");
            require(pass.pixels.read() == expected_pixels(f), "cached pixels");
        } else {
            cb.end();
        }
        cb.reset();
        return true;
    }
};

static Fixture dense() {
    auto f = fixture(64);
    for (auto& e : f.events)
        if (!e.draw.indices || !e.draw.instances) e.draw = f.dictionary.front();
    return f;
}

static void check(Device& dev) {
    for (auto route : {Route::Direct, Route::Packed, Route::Gpu})
        replay(dev, dense(), route);
    replay(dev, fixture(64), Route::Direct, "skip");
    Retained dense_cache(dev, dense());
    require(dense_cache.record(dense(), true), "dense hit");
    auto changed = fixture(64);
    Retained cache(dev, changed);
    changed.events.back().draw.first_instance ^= 1u;
    require(!cache.record(changed, true), "expected late miss");
    replay(dev, changed, Route::Direct);
    for (unsigned n : {1u, 3u, 63u, 64u}) {
        auto f = fixture(n);
        Retained cache(dev, f);
        auto miss = [&](auto change) {
            auto other = f;
            change(other);
            require(!cache.record(other, true), "stale hit");
        };
        miss([](auto& t) { ++t.live.generation; });
        miss([](auto& t) { ++t.live.pipeline; });
        miss([](auto& t) { ++t.events.back().draw.first_instance; });
        miss([](auto& t) { ++t.events.back().bound.descriptors; });
        miss([](auto& t) { ++t.events.back().serial; });
        miss([](auto& t) { t.events.back().prepared = false; });
        miss([](auto& t) { t.events.back().immutable = false; });
        miss([](auto& t) { t.events.back().known_effects = false; });
        miss([](auto& t) { t.events.back().extra_effects = 1; });
        miss([](auto& t) { ++t.indices.back(); });
        miss([](auto& t) { t.events.pop_back(); });
        // Change all bindings coherently. A miss must leave the caller free
        // to submit the current run, and the original record must still work.
        for (int field : {0, 1, 2}) {
            auto other = f;
            if (field == 0) ++other.live.generation;
            if (field == 1) ++other.live.pipeline;
            if (field == 2) {
                other.events.front().draw.first_instance ^= 1u;
                require(expected_output(other, Route::Packed) != expected_output(f, Route::Packed),
                        "unchanged argument control");
            }
            for (auto& event : other.events) event.bound = other.live;
            require(!cache.record(other, true), "coherent change accepted");
            replay(dev, other, Route::Direct);
        }
        require(cache.record(f, true), "cold hit");
        require(cache.record(f, true), "repeat hit");
        std::cout << "validated retained " << n << " twice with 11 declines and 3 current direct fallbacks\n";
    }
}

template<typename Work>
void sample(Work work) {
    using namespace std::chrono;
    for (unsigned i = 0; i < warmups; ++i) work();
    for (unsigned r = 0; r < repeats; ++r) {
        auto start = steady_clock::now();
        for (unsigned i = 0; i < batch; ++i) work();
        auto elapsed = duration_cast<nanoseconds>(steady_clock::now() - start).count();
        std::cout << "ns " << elapsed << " runs " << batch << '\n';
    }
}

int main(int argc, char** argv) try {
    require(argc == 3, "timing check|direct|packed|gpu|retained|skip|miss 1|64|dense");
    std::string choice = argv[1];
    Device dev(false, choice == "check");
    if (choice == "check") {
        check(dev);
        return 0;
    }
    bool full = std::string(argv[2]) == "dense";
    unsigned n = full ? 64 : unsigned(std::stoul(argv[2]));
    require(n == 1 || n == 64, "run length");
    auto f = full ? dense() : fixture(n);
    if (choice == "retained") {
        Retained cache(dev, f);
        sample([&] {
            if (!cache.record(f, false)) throw std::runtime_error("cache miss");
        });
        return 0;
    }
    bool skip = choice == "skip";
    std::unique_ptr<Retained> stale;
    if (choice == "miss") {
        auto other = f;
        other.events.back().draw.first_instance ^= 1u;
        stale = std::make_unique<Retained>(dev, other);
    }
    require(choice == "direct" || choice == "packed" || choice == "gpu" || skip || stale, "route");
    auto route = choice == "gpu" ? Route::Gpu : choice == "packed" ? Route::Packed : Route::Direct;
    Pass pass(dev, f);
    sample([&] {
        if (stale && stale->record(f, false)) throw std::runtime_error("false hit");
        auto g = prepare(f, route);
        pass.upload(route, g);
        auto cb = pass.commands();
        cb.begin(vk::CommandBufferBeginInfo{});
        pass.record(cb, route, f, g, false, skip);
        cb.end();
        cb.reset();
    });
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
