// Offline experiment. The only supported executions are on CPU Vulkan.
// Vulkan-Hpp setup adapted from the companion texture residency experiment.
#include <vulkan/vulkan.hpp>
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using Words = std::vector<uint32_t>;
constexpr uint32_t cap = 64;
constexpr uint32_t canary = 0xabcd0123;
constexpr uint32_t count_offset = 4;
constexpr uint32_t args_offset = 16;
constexpr uint32_t stride = sizeof(VkDrawIndexedIndirectCommand);
constexpr uint32_t output_size = args_offset + cap * stride + 4;
static_assert(stride == 20 && offsetof(VkDrawIndexedIndirectCommand, vertexOffset) == 12);

void require(bool ok, const std::string& reason) {
    if (!ok) throw std::runtime_error(reason);
}

Words words(const char* path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    auto n = in.tellg();
    require(n > 0 && n <= 1024 * 1024 && n % 4 == 0, path);
    Words data(n / 4);
    in.seekg(0);
    require(bool(in.read(reinterpret_cast<char*>(data.data()), n)), path);
    return data;
}

enum class Route { Direct, Packed, Gpu };
struct Draw {
    uint32_t indices, instances, first;
    int32_t base;
    uint32_t first_instance;
    bool operator==(const Draw&) const = default;
};
static_assert(sizeof(Draw) == stride);

// Exact identities of frozen fixture objects. No hash-based equivalence.
// A production recorder would need to supply these proofs after prepare().
struct Bindings {
    uint32_t list, pipeline, root, descriptors, attachments, dynamic, index, vertices, generation;
    bool operator==(const Bindings&) const = default;
};
struct Event {
    Draw draw;
    Bindings bound;
    uint32_t serial;
    bool prepared, immutable, known_effects;
    uint32_t extra_effects;
};
struct Fixture {
    Bindings live{1,2,3,4,5,6,7,8,9};
    uint32_t dictionary_epoch = live.generation;
    Words indices;
    std::vector<Draw> dictionary;
    std::vector<Event> events;
};

Fixture fixture(uint32_t n) {
    Fixture f;
    // tools/gpu_replay.py recurring_sequences() emits this synthetic triplet.
    auto data = words("triplet.bin");
    require(data.size() == 15, "triplet");
    for (unsigned j = 0; j < 15; j += 5)
        f.dictionary.push_back({data[j], data[j+1], data[j+2], int32_t(data[j+3]), data[j+4]});
    for (unsigned i = 0; i < 48; ++i) f.indices.push_back(i + 3);
    f.dictionary.insert(f.dictionary.end(), {
        {0, 1, 0, -3, 0}, {3, 0, 0, -3, 0}, {6, 2, 6, 3, 3},
        {3, 1, 45, -3, 7}, {9, 3, 9, 0, 4}
    });
    for (uint32_t i = 0; i < n; ++i)
        f.events.push_back({f.dictionary[i % f.dictionary.size()], f.live, i, true, true, true, 0});
    return f;
}

// Narrow geometry domain of observe.hlsl. Validate every referenced index
// in signed wide arithmetic before submitting any indirect work.
bool fits(const Draw& d, const Words& ib) {
    if (uint64_t(d.first) + d.indices > ib.size() || d.indices % 3 ||
        uint64_t(d.first_instance) + d.instances > 8) return false;
    int64_t first = 0;
    for (uint32_t k = 0; k < d.indices; ++k) {
        int64_t v = int64_t(ib[d.first + k]) + d.base;
        if (k % 3 == 0) first = v;
        if (v < 0 || v >= 48 || v % 3 != k % 3 || v != first + (k % 3)) return false;
    }
    return true;
}

struct Guarded {
    Route route = Route::Direct;
    Words stream;
    std::vector<Draw> packed;
};

Guarded prepare(const Fixture& f, Route route) {
    if (route == Route::Direct || f.events.empty() || f.events.size() > cap ||
        f.indices.size() != 48 || !f.live.list || !f.live.pipeline || !f.live.root ||
        !f.live.descriptors || !f.live.attachments || !f.live.dynamic || !f.live.index ||
        !f.live.vertices || !f.live.generation) return {};
    Guarded g;
    g.route = route;
    if (route == Route::Gpu) {
        if (f.dictionary_epoch != f.live.generation || f.dictionary.empty() ||
            f.dictionary.size() > cap) return {};
        for (auto& draw : f.dictionary)
            if (!fits(draw, f.indices)) return {};
        g.stream.reserve(4 + f.events.size());
        g.stream = {uint32_t(f.events.size()), uint32_t(f.dictionary.size()),
                    f.live.generation, stride};
    } else {
        g.packed.reserve(f.events.size());
    }
    uint32_t next = 0;
    for (const Event& e : f.events) {
        if (!e.prepared || !e.immutable || !e.known_effects || e.extra_effects ||
            e.bound != f.live || e.serial != next++ || !fits(e.draw, f.indices)) return {};
        if (route == Route::Gpu) {
            auto found = std::find(f.dictionary.begin(), f.dictionary.end(), e.draw);
            if (found == f.dictionary.end()) return {};
            g.stream.push_back(uint32_t(found - f.dictionary.begin()));
        } else if (e.draw.indices && e.draw.instances) {
            g.packed.push_back(e.draw);
        }
    }
    return g;
}

using Stage = vk::PipelineStageFlagBits;
using Access = vk::AccessFlagBits;
using Use = vk::BufferUsageFlagBits;
using Layout = vk::ImageLayout;
using Shader = vk::ShaderStageFlagBits;
using Point = vk::PipelineBindPoint;
using Mem = vk::MemoryPropertyFlagBits;
constexpr auto host = Mem::eHostVisible | Mem::eHostCoherent;
constexpr auto fmt = vk::Format::eR32Uint;
constexpr vk::Extent2D extent(8, 8);
constexpr vk::Rect2D rect({0,0}, extent);
constexpr vk::ImageSubresourceRange range(vk::ImageAspectFlagBits::eColor, 0, 1, 0, 1);
constexpr auto ignored = VK_QUEUE_FAMILY_IGNORED;

struct Device {
    vk::UniqueInstance instance;
    vk::PhysicalDevice adapter;
    vk::UniqueDevice device;
    uint32_t family = 0;
    vk::UniqueCommandPool pool;
    vk::UniqueDescriptorSetLayout layout;
    vk::UniquePipelineLayout kernel, graphics;
    vk::UniquePipeline assemble, draw;

    vk::UniqueShaderModule shader(const char* path) {
        auto data = words(path);
        return device->createShaderModuleUnique({{}, data.size() * 4, data.data()});
    }

    Device(bool compile, bool validation) {
        vk::ApplicationInfo app("indexed run probe", 1, nullptr, 0, VK_API_VERSION_1_3);
        vk::InstanceCreateInfo ci({}, &app);
        const char* layer = "VK_LAYER_KHRONOS_validation";
        const char* ext = VK_EXT_VALIDATION_FEATURES_EXTENSION_NAME;
        vk::ValidationFeatureEnableEXT sync = vk::ValidationFeatureEnableEXT::eSynchronizationValidation;
        vk::ValidationFeaturesEXT features(1, &sync);
        if (validation) {
            ci.setPEnabledLayerNames(layer).setPEnabledExtensionNames(ext);
            ci.pNext = &features;
        }
        instance = vk::createInstanceUnique(ci);
        auto adapters = instance->enumeratePhysicalDevices();
        require(adapters.size() == 1, "select one test ICD");
        adapter = adapters.front();
        auto props = adapter.getProperties();
        std::string name = props.deviceName.data();
        require(compile ? name.starts_with("Null hardware (RADV ")
                        : props.deviceType == vk::PhysicalDeviceType::eCpu,
                "refuse unexpected or hardware device");
        std::cout << name << '\n';
        auto families = adapter.getQueueFamilyProperties();
        auto wanted = vk::QueueFlagBits::eGraphics | vk::QueueFlagBits::eCompute;
        while (family < families.size() && (families[family].queueFlags & wanted) != wanted) ++family;
        auto support = adapter.getFeatures2<vk::PhysicalDeviceFeatures2,
            vk::PhysicalDeviceVulkan12Features, vk::PhysicalDeviceVulkan13Features>();
        require(family < families.size() && props.apiVersion >= VK_API_VERSION_1_3 &&
                props.limits.maxDrawIndirectCount >= cap && adapter.getFeatures().multiDrawIndirect &&
                adapter.getFeatures().drawIndirectFirstInstance &&
                support.get<vk::PhysicalDeviceVulkan12Features>().drawIndirectCount &&
                support.get<vk::PhysicalDeviceVulkan13Features>().dynamicRendering, "missing features");
        const float priority = 1.f;
        vk::DeviceQueueCreateInfo q({}, family, 1, &priority);
        vk::PhysicalDeviceFeatures enabled;
        enabled.multiDrawIndirect = enabled.drawIndirectFirstInstance = true;
        vk::PhysicalDeviceVulkan12Features v12;
        vk::PhysicalDeviceVulkan13Features v13;
        v12.drawIndirectCount = v13.dynamicRendering = true;
        v12.pNext = &v13;
        vk::DeviceCreateInfo info({}, 1, &q, 0, nullptr, 0, nullptr, &enabled);
        info.pNext = &v12;
        device = adapter.createDeviceUnique(info);
        if (!compile) pool = device->createCommandPoolUnique(
            {vk::CommandPoolCreateFlagBits::eResetCommandBuffer, family});
        pipelines();
    }

    void pipelines() {
        std::array<vk::DescriptorSetLayoutBinding, 3> spec;
        for (uint32_t i = 0; i < 3; ++i)
            spec[i] = vk::DescriptorSetLayoutBinding(i, vk::DescriptorType::eStorageBuffer, 1, Shader::eCompute);
        layout = device->createDescriptorSetLayoutUnique({{}, spec});
        kernel = device->createPipelineLayoutUnique({{}, *layout});
        graphics = device->createPipelineLayoutUnique({});
        auto cs = shader("main.spv"), vs = shader("vertex.spv"), ps = shader("pixel.spv");
        auto result = device->createComputePipelineUnique(
            {}, {{}, {{}, Shader::eCompute, *cs, "main"}, *kernel});
        require(result.result == vk::Result::eSuccess, "compute pipeline");
        assemble = std::move(result.value);
        std::array<vk::PipelineShaderStageCreateInfo, 2> stages{{
            {{}, Shader::eVertex, *vs, "vertex"}, {{}, Shader::eFragment, *ps, "pixel"}
        }};
        vk::PipelineVertexInputStateCreateInfo inputs;
        vk::PipelineInputAssemblyStateCreateInfo ia({}, vk::PrimitiveTopology::eTriangleList);
        vk::Viewport viewport(0,0,8,8,0,1);
        vk::PipelineViewportStateCreateInfo views({}, viewport, rect);
        vk::PipelineRasterizationStateCreateInfo raster;
        raster.lineWidth = 1;
        vk::PipelineMultisampleStateCreateInfo samples;
        vk::PipelineColorBlendAttachmentState mask;
        mask.colorWriteMask = vk::ColorComponentFlagBits::eR;
        vk::PipelineColorBlendStateCreateInfo blend({}, false, vk::LogicOp::eCopy, mask);
        vk::PipelineRenderingCreateInfo dynamic(0, fmt);
        vk::GraphicsPipelineCreateInfo gi({}, stages, &inputs, &ia, nullptr, &views,
                                          &raster, &samples, nullptr, &blend, nullptr, *graphics);
        gi.pNext = &dynamic;
        auto graphics_result = device->createGraphicsPipelineUnique({}, gi);
        require(graphics_result.result == vk::Result::eSuccess, "graphics pipeline");
        draw = std::move(graphics_result.value);
    }

    vk::UniqueDeviceMemory allocate(vk::MemoryRequirements req, vk::MemoryPropertyFlags flags) {
        auto props = adapter.getMemoryProperties();
        for (uint32_t t = 0; t < props.memoryTypeCount; ++t)
            if ((req.memoryTypeBits & (1u << t)) && (props.memoryTypes[t].propertyFlags & flags) == flags)
                return device->allocateMemoryUnique({req.size, t});
        throw std::runtime_error("required memory type unavailable");
    }
};

struct Buffer {
    vk::Device dev;
    vk::UniqueDeviceMemory memory;
    vk::UniqueBuffer handle;
    size_t bytes;
    char* mapped;

    Buffer(Device& ctx, size_t bytes, vk::BufferUsageFlags usage) : dev(*ctx.device), bytes(bytes) {
        handle = dev.createBufferUnique({{}, bytes, usage});
        memory = ctx.allocate(dev.getBufferMemoryRequirements(*handle), host);
        dev.bindBufferMemory(*handle, *memory, 0);
        mapped = static_cast<char*>(dev.mapMemory(*memory, 0, bytes));
        std::memset(mapped, 0, bytes);
    }
    ~Buffer() { dev.unmapMemory(*memory); }
    template<class T> void write(const std::vector<T>& data, size_t off = 0) {
        if (off > bytes || data.size() > (bytes - off) / sizeof(T)) throw std::runtime_error("overflow");
        if (!data.empty()) std::memcpy(mapped + off, data.data(), data.size() * sizeof(T));
    }
    Words read() const {
        Words data(bytes / 4);
        std::memcpy(data.data(), mapped, bytes);
        return data;
    }
    vk::DescriptorBufferInfo binding() const { return {*handle, 0, bytes}; }
};

Words empty_output() {
    Words init(output_size / 4, canary);
    init[count_offset / 4] = 1; // prove that even empty streams overwrite the count
    for (unsigned i = 0; i < cap; ++i) {
        init[args_offset / 4 + 5*i] = 0;
        init[args_offset / 4 + 5*i + 2] = 0;
    }
    return init;
}

struct Pass {
    Device& ctx;
    Buffer stream, table, output, indices, pixels;
    vk::UniqueDeviceMemory memory;
    vk::UniqueImage image;
    vk::UniqueImageView view;
    vk::UniqueDescriptorPool pool;
    vk::DescriptorSet set;
    vk::UniqueCommandBuffer command;

    Pass(Device& ctx, const Fixture& f) : ctx(ctx),
        stream(ctx, 4*(4 + cap), Use::eStorageBuffer),
        table(ctx, 8 + cap * stride, Use::eStorageBuffer),
        output(ctx, output_size, Use::eStorageBuffer | Use::eIndirectBuffer),
        indices(ctx, 48*4, Use::eIndexBuffer), pixels(ctx, 8*8*4, Use::eTransferDst) {
        auto dev = *ctx.device;
        indices.write(f.indices);
        // An unavailable or oversized GPU-only table never blocks direct fallback.
        if (f.dictionary.size() <= cap) {
            table.write(Words{f.dictionary_epoch, uint32_t(f.dictionary.size())});
            table.write(f.dictionary, 8);
        }
        output.write(empty_output());
        auto usage = vk::ImageUsageFlagBits::eColorAttachment | vk::ImageUsageFlagBits::eTransferSrc;
        image = dev.createImageUnique({{}, vk::ImageType::e2D, fmt, {8,8,1}, 1, 1,
                                       vk::SampleCountFlagBits::e1, vk::ImageTiling::eOptimal, usage});
        memory = ctx.allocate(dev.getImageMemoryRequirements(*image), Mem::eDeviceLocal);
        dev.bindImageMemory(*image, *memory, 0);
        view = dev.createImageViewUnique({{}, *image, vk::ImageViewType::e2D, fmt, {}, range});
        vk::DescriptorPoolSize size(vk::DescriptorType::eStorageBuffer, 3);
        pool = dev.createDescriptorPoolUnique({{}, 1, size});
        set = dev.allocateDescriptorSets({*pool, *ctx.layout}).at(0);
        std::array bindings{stream.binding(), table.binding(), output.binding()};
        for (unsigned i = 0; i < 3; ++i) {
            vk::WriteDescriptorSet write(set, i, 0, 1, size.type, nullptr, &bindings[i]);
            dev.updateDescriptorSets(write, {});
        }
        auto buffers = dev.allocateCommandBuffersUnique({*ctx.pool, vk::CommandBufferLevel::ePrimary, 1});
        command = std::move(buffers.at(0));
    }
    vk::CommandBuffer commands() const { return *command; }

    void upload(Route route, const Guarded& g) {
        if (route != g.route) throw std::runtime_error("fallback required");
        if (route == Route::Gpu) stream.write(g.stream);
        if (route == Route::Packed) output.write(g.packed, args_offset);
    }

    void record(vk::CommandBuffer cb, Route route, const Fixture& f, const Guarded& g,
                bool omit = false, bool skip_empty = false) {
        if (route != g.route) throw std::runtime_error("fallback required");
        if (route == Route::Gpu) {
            cb.bindPipeline(Point::eCompute, *ctx.assemble);
            cb.bindDescriptorSets(Point::eCompute, *ctx.kernel, 0, set, {});
            cb.dispatch(1,1,1);
            vk::BufferMemoryBarrier ready(Access::eShaderWrite, Access::eIndirectCommandRead,
                                         ignored, ignored, *output.handle, 0, output_size);
            if (!omit) cb.pipelineBarrier(Stage::eComputeShader, Stage::eDrawIndirect, {}, {}, ready, {});
        }
        vk::ImageMemoryBarrier init({}, Access::eColorAttachmentWrite, Layout::eUndefined,
                                    Layout::eColorAttachmentOptimal, ignored, ignored, *image, range);
        cb.pipelineBarrier(Stage::eTopOfPipe, Stage::eColorAttachmentOutput, {}, {}, {}, init);
        vk::RenderingAttachmentInfo color;
        color.imageView = *view;
        color.imageLayout = Layout::eColorAttachmentOptimal;
        color.loadOp = vk::AttachmentLoadOp::eClear;
        color.storeOp = vk::AttachmentStoreOp::eStore;
        color.clearValue.color = vk::ClearColorValue(std::array<uint32_t, 4>{});
        cb.beginRendering({{}, rect, 1, 0, color});
        cb.bindPipeline(Point::eGraphics, *ctx.draw);
        cb.bindIndexBuffer(*indices.handle, 0, vk::IndexType::eUint32);
        if (route == Route::Gpu) {
            cb.drawIndexedIndirectCount(*output.handle, args_offset, *output.handle, count_offset,
                                        uint32_t(f.events.size()), stride);
        } else if (route == Route::Packed) {
            cb.drawIndexedIndirect(*output.handle, args_offset, uint32_t(g.packed.size()), stride);
        } else {
            for (auto& e : f.events) {
                auto d = e.draw;
                if (skip_empty && (!d.indices || !d.instances)) continue;
                cb.drawIndexed(d.indices, d.instances, d.first, d.base, d.first_instance);
            }
        }
        cb.endRendering();
    }

    void finish(vk::CommandBuffer cb) {
        vk::ImageMemoryBarrier done(Access::eColorAttachmentWrite, Access::eTransferRead,
            Layout::eColorAttachmentOptimal, Layout::eTransferSrcOptimal, ignored, ignored, *image, range);
        cb.pipelineBarrier(Stage::eColorAttachmentOutput, Stage::eTransfer, {}, {}, {}, done);
        vk::BufferImageCopy copy(0,0,0, {vk::ImageAspectFlagBits::eColor, 0,0,1}, {}, {8,8,1});
        cb.copyImageToBuffer(*image, Layout::eTransferSrcOptimal, *pixels.handle, copy);
        vk::MemoryBarrier host_read(Access::eTransferWrite | Access::eShaderWrite, Access::eHostRead);
        cb.pipelineBarrier(Stage::eTransfer | Stage::eComputeShader, Stage::eHost, {}, host_read, {}, {});
        cb.end();
        auto queue = ctx.device->getQueue(ctx.family, 0);
        vk::SubmitInfo submit;
        submit.setCommandBuffers(cb);
        queue.submit(submit);
        queue.waitIdle();
    }
};

// CPU oracle consumes the original events, never the ID dictionary.
Words expected_pixels(const Fixture& f) {
    Words image(64);
    for (const Event& e : f.events) {
        auto d = e.draw;
        require(fits(d, f.indices), "unsafe reference");
        for (unsigned k = 0; k < d.indices; k += 3) {
            uint32_t triple = uint32_t(int64_t(f.indices[d.first + k]) + d.base) / 3;
            for (unsigned j = 0; j < d.instances; ++j) {
                unsigned i = d.first_instance + j;
                image[i*8 + triple%8] = 256*(triple + 1) + i;
            }
        }
    }
    return image;
}

Words expected_output(const Fixture& f, Route route) {
    auto output = empty_output();
    if (route == Route::Direct) return output;
    unsigned count = 0;
    for (auto& e : f.events) {
        auto d = e.draw;
        if (d.indices && d.instances) {
            auto start = output.begin() + args_offset / 4 + 5*count++;
            *start++ = d.indices;
            *start++ = d.instances;
            *start++ = d.first;
            *start++ = uint32_t(d.base);
            *start = d.first_instance;
        }
    }
    if (route == Route::Gpu) output[count_offset / 4] = count;
    return output;
}

void replay(Device& dev, const Fixture& f, Route route, std::string mode = "") {
    for (const auto& event : f.events)
        require(fits(event.draw, f.indices), "invalid fixture geometry");
    auto g = prepare(f, route);
    require(g.route == route, "unexpected decline");
    Pass pass(dev, f);
    if (mode == "wrong-order") std::swap(g.stream.at(4), g.stream.at(6));
    if (mode == "short-count") --g.stream[0];
    if (mode == "invalid-id") g.stream[5] = g.stream[1];
    if (mode == "stale") pass.table.write(Words{f.dictionary_epoch + 1});
    if (mode == "over-count") g.stream[0] = cap + 1;
    if (mode == "over-table") g.stream[1] = cap + 1;
    if (mode == "bad-stride") g.stream[3] = 24;
    pass.upload(route, g);
    auto cb = pass.commands();
    cb.begin(vk::CommandBufferBeginInfo{});
    pass.record(cb, route, f, g, mode == "omit", mode == "skip");
    if (mode == "omit") {
        cb.end();
        return;
    }
    pass.finish(cb);
    auto args = pass.output.read();
    auto image = pass.pixels.read();
    if (mode == "invalid-id" || mode == "stale" || mode == "over-count" ||
        mode == "over-table" || mode == "bad-stride") {
        auto rejected = empty_output();
        rejected[count_offset / 4] = 0;
        require(args == rejected && image == Words(64), "malformed stream executed");
    } else if (!mode.empty() && mode != "skip") {
        require(args != expected_output(f, route) && image != expected_pixels(f), "escaped control " + mode);
    } else {
        require(args == expected_output(f, route), "argument bytes");
        require(image == expected_pixels(f), "pixels");
    }
    if (!mode.empty()) std::cout << "detected " << mode << '\n';
}

void declines(Device& dev) {
    unsigned tests = 0;
    auto reject = [&](Fixture f, bool gpu_only = false) {
        require(prepare(f, Route::Gpu).route == Route::Direct, "unsafe GPU path");
        if (!gpu_only) require(prepare(f, Route::Packed).route == Route::Direct, "unsafe packed path");
        ++tests;
    };
    auto base = fixture(3);
    for (auto k : {&Bindings::list, &Bindings::pipeline, &Bindings::root,
                   &Bindings::descriptors, &Bindings::attachments, &Bindings::dynamic,
                   &Bindings::index, &Bindings::vertices, &Bindings::generation}) {
        auto f = base;
        ++(f.events[1].bound.*k);
        reject(f);
    }
    for (auto k : {&Event::prepared, &Event::immutable, &Event::known_effects}) {
        auto f = base;
        f.events[1].*k = false;
        reject(f);
    }
    auto f = base;
    f.events[1].extra_effects = 1;
    reject(f);
    replay(dev, f, prepare(f, Route::Gpu).route);
    f = base;
    std::swap(f.events[1], f.events[2]);
    reject(f);
    reject(fixture(0));
    reject(fixture(65));
    f = base;
    f.dictionary.resize(cap + 1);
    reject(f, true);
    replay(dev, f, prepare(f, Route::Gpu).route);
    f = base;
    f.dictionary.back().first = UINT32_MAX;
    reject(f, true);
    f = base;
    f.dictionary_epoch++;
    reject(f, true);
    f = base;
    f.dictionary[0].base++;
    reject(f, true);
    f = base;
    f.indices[0] = UINT32_MAX;
    reject(f);
    for (auto d : std::vector<Draw>{{UINT32_MAX,1,1,0,0},{3,1,UINT32_MAX,0,0},
                                   {3,UINT32_MAX,0,0,1},{3,1,0,0,UINT32_MAX},
                                   {3,1,0,INT32_MIN,0},{3,1,0,INT32_MAX,0},
                                   {3,1,46,0,0},{2,1,0,-3,0}}) {
        f = base;
        f.events[1].draw = d;
        f.dictionary[1] = d;
        reject(f);
    }
    std::cout << "declines " << tests << " and two direct fallbacks rendered\n";
}

#ifndef INDIRECT_LIBRARY
int main(int argc, char** argv) try {
    require(argc == 2, "expected compile, omit or replay");
    std::string mode(argv[1]);
    require(mode == "compile" || mode == "omit" || mode == "replay", "unknown mode");
    Device dev(mode == "compile", mode != "compile");
    if (mode == "compile") return 0;
    if (mode == "omit") {
        replay(dev, fixture(3), Route::Gpu, mode);
        return 0;
    }
    declines(dev);
    for (auto n : {1u,3u,7u,31u,32u,33u,63u,64u,2u}) {
        auto f = fixture(n);
        if (n == 2) {
            f.events[0].draw = f.dictionary[3];
            f.events[1].draw = f.dictionary[4];
        }
        for (auto route : {Route::Direct, Route::Packed, Route::Gpu})
            replay(dev, f, route);
        std::cout << "direct packed gpu N=" << n
                  << " M=" << prepare(f, Route::Packed).packed.size() << '\n';
    }
    for (auto fault : {"wrong-order", "short-count", "invalid-id", "stale",
                       "over-count", "over-table", "bad-stride"})
        replay(dev, fixture(3), Route::Gpu, fault);
    std::cout << "passed indexed runs\n";
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
#endif
