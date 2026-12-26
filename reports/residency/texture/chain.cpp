// CPU Vulkan differential harness. Only the null-device compile path accepts RADV.
#include <vulkan/vulkan.hpp>
#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using Words = std::vector<uint32_t>;
using Stage = vk::PipelineStageFlagBits;
using Access = vk::AccessFlagBits;
using Type = vk::DescriptorType;
using Use = vk::BufferUsageFlagBits;
using Layout = vk::ImageLayout;
using Mem = vk::MemoryPropertyFlagBits;
constexpr auto host = Mem::eHostVisible | Mem::eHostCoherent;
constexpr auto shared = host | Mem::eHostCached | Mem::eDeviceLocal;
constexpr auto compute = vk::ShaderStageFlagBits::eCompute;
constexpr auto point = vk::PipelineBindPoint::eCompute;
constexpr auto color = vk::ImageAspectFlagBits::eColor;
constexpr auto ignored = VK_QUEUE_FAMILY_IGNORED;
constexpr auto infinite = UINT64_MAX;

static void require(bool ok, const std::string& msg) {
    if (!ok) throw std::runtime_error(msg);
}

static Words readWords(const std::string& path, size_t bytes = 0) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    auto n = file.tellg();
    require(n > 0 && n <= 8 * 1024 * 1024 && n % 4 == 0, path);
    require(!bytes || size_t(n) == bytes, "size mismatch " + path);
    Words words(n / 4);
    file.seekg(0);
    require(bool(file.read(reinterpret_cast<char*>(words.data()), n)), path);
    return words;
}

struct Kernel {
    vk::UniqueDescriptorSetLayout layout;
    vk::UniquePipelineLayout root;
    vk::UniquePipeline pipeline;

    Kernel(vk::Device dev, const std::string& name, Type input, uint32_t pitch = 0, uint32_t mode = 0,
           Type output = Type::eStorageBuffer) {
        const std::array<vk::DescriptorSetLayoutBinding, 3> spec{{
            {0, Type::eUniformBuffer, 1, compute},
            {1, input, 1, compute},
            {2, output, 1, compute}
        }};
        layout = dev.createDescriptorSetLayoutUnique({{}, spec});
        root = dev.createPipelineLayoutUnique({{}, *layout});
        auto words = readWords(name + ".spv");
        auto shader = dev.createShaderModuleUnique({{}, words.size() * 4, words.data()});
        const std::array<vk::SpecializationMapEntry, 2> entries{{{0, 0, 4}, {1, 4, 4}}};
        const std::array<uint32_t, 2> values{pitch, mode};
        vk::SpecializationInfo constants(2, entries.data(), sizeof(values), values.data());
        vk::PipelineShaderStageCreateInfo stage({}, compute, *shader, "main", pitch ? &constants : nullptr);
        auto result = dev.createComputePipelineUnique({}, {{}, stage, *root});
        require(result.result == vk::Result::eSuccess, "pipeline " + name);
        pipeline = std::move(result.value);
    }
};

struct Device {
    vk::UniqueInstance instance;
    vk::PhysicalDevice adapter;
    vk::UniqueDevice device;
    uint32_t family = 0;
    vk::Queue queue;
    vk::UniqueCommandPool pool;
    std::unique_ptr<Kernel> stock, fused, sample, guest;

    bool direct = std::getenv("DIRECT_IMAGE") != nullptr;

    explicit Device(bool compile) {
        vk::ApplicationInfo app("resident texture probe", 1, nullptr, 0, VK_API_VERSION_1_3);
        vk::InstanceCreateInfo ci({}, &app);
        const char* layer = "VK_LAYER_KHRONOS_validation";
        const char* ext = VK_EXT_VALIDATION_FEATURES_EXTENSION_NAME;
        vk::ValidationFeatureEnableEXT sync = vk::ValidationFeatureEnableEXT::eSynchronizationValidation;
        vk::ValidationFeaturesEXT features(1, &sync);
        if (!compile && std::getenv("VALIDATE")) {
            ci.setPEnabledLayerNames(layer).setPEnabledExtensionNames(ext);
            ci.pNext = &features;
            std::cout << "Khronos synchronization validation requested\n";
        }
        instance = vk::createInstanceUnique(ci);
        auto adapters = instance->enumeratePhysicalDevices();
        require(adapters.size() == 1, "select one test ICD");
        adapter = adapters.front();
        auto props = adapter.getProperties();
        std::string name = props.deviceName.data();
        require(compile ? name.find("Null hardware (RADV ") == 0
                        : props.deviceType == vk::PhysicalDeviceType::eCpu,
                "refuse unexpected or hardware device");
        std::cout << name << '\n';
        auto families = adapter.getQueueFamilyProperties();
        while (family < families.size() && !(families[family].queueFlags & vk::QueueFlagBits::eCompute))
            ++family;
        require(family < families.size() && adapter.getFeatures().textureCompressionBC, "need BC and compute");
        auto fmt = adapter.getFormatProperties(vk::Format::eBc1RgbaUnormBlock).optimalTilingFeatures;
        auto required = vk::FormatFeatureFlagBits::eSampledImage | vk::FormatFeatureFlagBits::eTransferDst
                      | vk::FormatFeatureFlagBits::eTransferSrc;
        require((fmt & required) == required, "need optimal BC1 transfer and sample");
        const float priority = 1.f;
        vk::DeviceQueueCreateInfo q({}, family, 1, &priority);
        vk::PhysicalDeviceFeatures enabled;
        enabled.textureCompressionBC = true;
        if (direct) {
            require(props.apiVersion >= VK_API_VERSION_1_2 && adapter.getFeatures().shaderStorageImageExtendedFormats,
                    "need extended storage formats for direct image");
            auto flags = adapter.getFormatProperties(vk::Format::eR32G32Uint).optimalTilingFeatures;
            require(bool(flags & vk::FormatFeatureFlagBits::eStorageImage), "no RG32 storage image");
            enabled.shaderStorageImageExtendedFormats = true;
        }
        device = adapter.createDeviceUnique({{}, 1, &q, 0, nullptr, 0, nullptr, &enabled});
        stock = std::make_unique<Kernel>(*device, "stock", Type::eStorageBuffer);
        fused = std::make_unique<Kernel>(*device, "resident", Type::eStorageBuffer);
        sample = std::make_unique<Kernel>(*device, "sample", Type::eSampledImage);
        if (!compile) {
            if (std::getenv("REPLAY_GUEST")) {
                require(props.apiVersion >= VK_API_VERSION_1_3, "guest requires Vulkan 1.3");
                guest = std::make_unique<Kernel>(*device, "guest", Type::eStorageBuffer);
            }
            queue = device->getQueue(family, 0);
            pool = device->createCommandPoolUnique({{}, family});
        }
    }

    vk::UniqueDeviceMemory allocate(vk::MemoryRequirements req, vk::MemoryPropertyFlags flags) {
        auto props = adapter.getMemoryProperties();
        for (uint32_t t = 0; t < props.memoryTypeCount; ++t) {
            if ((req.memoryTypeBits & (1u << t)) && (props.memoryTypes[t].propertyFlags & flags) == flags)
                return device->allocateMemoryUnique({req.size, t});
        }
        throw std::runtime_error("required memory type unavailable on this test driver");
    }
};

struct Buffer {
    vk::Device dev;
    vk::UniqueDeviceMemory memory;
    vk::UniqueBuffer handle;
    size_t bytes;
    bool visible;

    Buffer(Device& ctx, size_t bytes, vk::BufferUsageFlags usage, vk::MemoryPropertyFlags flags)
        : dev(*ctx.device), bytes(bytes), visible(bool(flags & Mem::eHostVisible)) {
        handle = dev.createBufferUnique({{}, bytes, usage});
        memory = ctx.allocate(dev.getBufferMemoryRequirements(*handle), flags);
        dev.bindBufferMemory(*handle, *memory, 0);
    }
    void write(const Words& data) {
        require(visible && data.size() * 4 == bytes, "host write shape");
        std::memcpy(dev.mapMemory(*memory, 0, bytes), data.data(), bytes);
        dev.unmapMemory(*memory);
    }
    Words read() {
        require(visible, "private mapping refused");
        Words data(bytes / 4);
        std::memcpy(data.data(), dev.mapMemory(*memory, 0, bytes), bytes);
        dev.unmapMemory(*memory);
        return data;
    }
    vk::DescriptorBufferInfo binding() const { return {*handle, 0, bytes}; }
};

struct Fixture {
    uint32_t w, h, mode, n, bytes;
    std::string key;
    Words records, raw, linear, offsets, replacement;

    Fixture(uint32_t w, uint32_t h, uint32_t mode)
        : w(w), h(h), mode(mode), n(w * h), bytes(n * 8), key(std::to_string(mode)) {
        // This fixture accepts a single full, non-XOR BC1 plane and mip only.
        require(w && h && w <= 4096 && h <= 4096 && n >= 32768 && n <= 262144, "bad-shape");
        require(mode == 0 || mode == 1 || mode == 2 || mode == 5 || mode == 6 ||
                mode == 9 || mode == 10, "bad-shape");
        uint32_t scale = mode ? 1u << (((mode - 1) & 12) / 2) : 1;
        require(mode ? !(w % (8 * scale)) && !(h % (4 * scale)) : w % 32 == 0, "bad-shape");
        records = readWords(key + ".records", size_t(n + 256) * 16);
        raw = readWords(key + ".raw", bytes);
        linear = readWords(key + ".linear", bytes);
        offsets = readWords(key + ".map", n * 4);
        std::vector<bool> used(n);
        for (auto block : offsets) {
            require(block < n && !used[block], "map is not a bijection");
            used[block] = true;
        }
        // Validate history links before the shader is allowed to chase them.
        std::vector<std::array<unsigned, 2>> depth(n + 256);
        for (unsigned i = 0; i < n + 256; ++i) {
            auto links = records[4 * i + 3];
            require(links < 65536 && (i >= 256 || !links), "unexpected history links");
            for (unsigned j = 0; j < 2; ++j) {
                unsigned distance = (links >> (8 * j)) & 255;
                depth[i][j] = distance ? depth[i - distance][j] + 1 : 0;
                require(depth[i][j] < 64, "history too deep");
            }
        }
        require(convert(raw, false) == linear && convert(linear, true) == raw, "layout mismatch");
        replacement = raw;
        for (auto& v : replacement) v ^= 0x7d35a291u;
    }
    Words convert(const Words& input, bool toTiled) const {
        require(input.size() == 2 * n, "layout length");
        Words result(input.size());
        for (uint32_t i = 0; i < n; ++i) {
            size_t src = 2 * (toTiled ? i : offsets[i]);
            size_t dst = 2 * (toTiled ? offsets[i] : i);
            result[dst] = input[src];
            result[dst + 1] = input[src + 1];
        }
        return result;
    }
};

struct Step {
    std::string op;
    unsigned gen;
};
using Plan = std::vector<Step>;
using Plans = std::map<std::string, Plan>;

static Plans readPlans(const Fixture& f) {
    Plans plans;
    std::ifstream file(f.key + ".plan");
    std::string name, op;
    unsigned off, len, gen;
    const std::vector<std::string> order{"gpu", "fallback", "overwrite", "cache", "eager"};
    std::string line, extra, previous;
    size_t index = 0;
    while (std::getline(file, line)) {
        std::istringstream row(line);
        require((row >> name >> op >> off >> len >> gen) && !(row >> extra), "malformed step");
        if (previous != name) {
            require(index < order.size() && name == order[index++], "unexpected case");
            previous = name;
        }
        require(off == 0 && len == f.bytes, "incomplete span");
        plans[name].push_back({op, gen});
    }
    require(file.eof() && index == order.size(), "unexpected planner output");
    return plans;
}

// Reject stale generations and malformed dependencies before recording a batch.
static void validate(const Plan& plan, const std::string& name) {
    const std::map<std::string, std::string> expected = {
        {"gpu", "decode sample"}, {"fallback", "decode sample readback cpu_read"},
        {"overwrite", "decode cpu_write upload sample"},
        {"cache", "decode readback cache_store sample"},
        {"eager", "decode readback cpu_read upload sample"},
        {"cpu", "upload sample"}
    };
    unsigned gen = 1;
    std::string ops;
    for (const Step& step : plan) {
        if (step.op == "cpu_write") ++gen;
        require(step.gen == gen, "bad-generation");
        if (!ops.empty()) ops += " ";
        ops += step.op;
    }
    require(ops == expected.at(name), "bad-order");
}

struct Counts {
    size_t readback = 0, upload = 0, hostRead = 0;
    unsigned waits = 0, waitsBeforeSample = 0;
};

// One private generation per replay. Clear lifetime boundary at the final fence.
// Host data is materialized only for an explicit reader in the trace.
struct Replay {
    Device& ctx;
    const Fixture& f;
    vk::Device dev;
    bool coherent;
    enum class Input { Records, Direct, Blocks, Cpu };
    Buffer shape, pixels, verification;
    std::unique_ptr<Buffer> records, result;
    std::unique_ptr<Buffer> staging, transformed;
    vk::UniqueDeviceMemory backing;
    vk::UniqueImage image;
    vk::UniqueImageView view, blockView;
    vk::UniqueDescriptorPool descriptors;
    vk::UniqueCommandBuffer commands;
    vk::CommandBuffer cmd;
    Counts count;
    Kernel* specialized = nullptr;
    const vk::ImageSubresourceRange range{color, 0, 1, 0, 1};
    const vk::BufferImageCopy region;

    Replay(Device& ctx, const Fixture& f, bool coherent, Input input = Input::Records)
        : ctx(ctx), f(f), dev(*ctx.device), coherent(coherent),
          shape(ctx, 16, Use::eUniformBuffer, host),
          pixels(ctx, f.n * 64, Use::eStorageBuffer, host),
          verification(ctx, f.bytes, Use::eTransferDst, host),
          region(0, 0, 0, {color, 0, 0, 1}, {0, 0, 0}, {4 * f.w, 4 * f.h, 1}) {
        shape.write({f.n, f.w, f.mode, 0});
        bool direct = input == Input::Direct || input == Input::Blocks;
        if (input != Input::Cpu) {
            auto bytes = input == Input::Blocks ? f.bytes : f.records.size() * 4;
            records = std::make_unique<Buffer>(ctx, bytes, Use::eStorageBuffer, host);
            if (!direct)
                result = std::make_unique<Buffer>(ctx, f.bytes, Use::eStorageBuffer | Use::eTransferSrc,
                                                  coherent ? shared : Mem::eDeviceLocal);
        }
        const auto format = vk::Format::eBc1RgbaUnormBlock;
        auto usage = vk::ImageUsageFlagBits::eSampled | vk::ImageUsageFlagBits::eTransferDst |
                     vk::ImageUsageFlagBits::eTransferSrc;
        vk::ImageCreateFlags flags;
        if (direct) {
            flags = vk::ImageCreateFlagBits::eMutableFormat | vk::ImageCreateFlagBits::eExtendedUsage |
                    vk::ImageCreateFlagBits::eBlockTexelViewCompatible;
            usage = vk::ImageUsageFlagBits::eSampled | vk::ImageUsageFlagBits::eStorage |
                    vk::ImageUsageFlagBits::eTransferSrc;
            auto props = ctx.adapter.getImageFormatProperties2(
                {format, vk::ImageType::e2D, vk::ImageTiling::eOptimal, usage, flags}).imageFormatProperties;
            require(props.maxExtent.width >= 4 * f.w && props.maxExtent.height >= 4 * f.h,
                    "direct image extent");
        }
        image = dev.createImageUnique({flags, vk::ImageType::e2D, format, region.imageExtent, 1, 1,
                                       vk::SampleCountFlagBits::e1, vk::ImageTiling::eOptimal, usage});
        backing = ctx.allocate(dev.getImageMemoryRequirements(*image), Mem::eDeviceLocal);
        dev.bindImageMemory(*image, *backing, 0);
        auto makeView = [&](vk::Format fmt, vk::ImageUsageFlagBits subset) {
            vk::ImageViewUsageCreateInfo viewUsage(subset);
            vk::ImageViewCreateInfo info({}, *image, vk::ImageViewType::e2D, fmt, {}, range);
            if (direct) info.pNext = &viewUsage;
            return dev.createImageViewUnique(info);
        };
        view = makeView(format, vk::ImageUsageFlagBits::eSampled);
        if (direct) blockView = makeView(vk::Format::eR32G32Uint, vk::ImageUsageFlagBits::eStorage);
        std::array<vk::DescriptorPoolSize, 4> sizes{{
            {Type::eUniformBuffer, 3}, {Type::eStorageBuffer, 5},
            {Type::eSampledImage, 1}, {Type::eStorageImage, 1}
        }};
        descriptors = dev.createDescriptorPoolUnique({{}, 3, sizes});
        begin();
    }

    void begin() {
        commands = std::move(dev.allocateCommandBuffersUnique({*ctx.pool, vk::CommandBufferLevel::ePrimary, 1})[0]);
        cmd = *commands;
        cmd.begin({vk::CommandBufferUsageFlagBits::eOneTimeSubmit});
    }

    void finish() {
        cmd.end();
        auto fence = dev.createFenceUnique({});
        vk::SubmitInfo submit;
        submit.setCommandBuffers(cmd);
        ctx.queue.submit(submit, *fence);
        require(dev.waitForFences(*fence, true, infinite) == vk::Result::eSuccess, "completion");
    }

    void barrier(Stage src, vk::AccessFlags from, vk::PipelineStageFlags dst, vk::AccessFlags to) {
        vk::MemoryBarrier b(from, to);
        cmd.pipelineBarrier(src, dst, {}, b, {}, {});
    }

    void transition(Layout from, Layout to, Stage src, vk::AccessFlags access, Stage dst, Access next) {
        vk::ImageMemoryBarrier b(access, next, from, to, ignored, ignored, *image, range);
        cmd.pipelineBarrier(src, dst, {}, {}, {}, b);
    }

    void bind(Kernel& k, bool consumer, bool guest = false) {
        auto set = dev.allocateDescriptorSets({*descriptors, *k.layout}).front();
        const auto b0 = shape.binding();
        const bool direct = blockView && !consumer;
        vk::DescriptorBufferInfo t0, u0;
        if (!consumer) t0 = (guest ? result : records)->binding();
        if (!direct) u0 = (guest ? *transformed : (consumer ? pixels : *result)).binding();
        vk::DescriptorImageInfo storage;
        if (direct) storage = vk::DescriptorImageInfo({}, *blockView, Layout::eGeneral);
        vk::DescriptorImageInfo sampled({}, *view, Layout::eShaderReadOnlyOptimal);
        std::array<vk::WriteDescriptorSet, 3> writes{{
            {set, 0, 0, 1, Type::eUniformBuffer, nullptr, &b0},
            {set, 1, 0, 1, consumer ? Type::eSampledImage : Type::eStorageBuffer,
             consumer ? &sampled : nullptr, consumer ? nullptr : &t0},
            {set, 2, 0, 1, direct ? Type::eStorageImage : Type::eStorageBuffer,
             direct ? &storage : nullptr, direct ? nullptr : &u0}
        }};
        dev.updateDescriptorSets(writes, {});
        cmd.bindPipeline(point, *k.pipeline);
        cmd.bindDescriptorSets(point, *k.root, 0, set, {});
    }

    void decode(bool eager, bool omitBarrier = false) {
        records->write(f.records);
        bind(eager ? *ctx.stock : (specialized ? *specialized : *ctx.fused), false);
        if (omitBarrier) require(std::getenv("VALIDATE"), "validation required");
        cmd.dispatch((f.n + 63) / 64, 1, 1);
        if (omitBarrier) return;
        // Keep the result in the device domain unless a CPU read is requested.
        barrier(Stage::eComputeShader, Access::eShaderWrite, Stage::eTransfer, Access::eTransferRead);
    }

    Words materialize(bool eager) {
        std::unique_ptr<Buffer> download;
        if (coherent) {
            barrier(Stage::eComputeShader, Access::eShaderWrite, Stage::eHost, Access::eHostRead);
        } else {
            download = std::make_unique<Buffer>(ctx, f.bytes, Use::eTransferDst, host);
            cmd.copyBuffer(*result->handle, *download->handle, vk::BufferCopy(0, 0, f.bytes));
            count.readback += f.bytes;
            barrier(Stage::eTransfer, Access::eTransferWrite, Stage::eHost, Access::eHostRead);
        }
        finish();
        ++count.waits;
        auto data = (coherent ? *result : *download).read();
        count.hostRead += f.bytes;
        begin();
        return eager ? data : f.convert(data, true);
    }

    void upload(const Words& raw) {
        staging = std::make_unique<Buffer>(ctx, f.bytes, Use::eTransferSrc, host);
        staging->write(f.convert(raw, false));
        count.upload += f.bytes;
    }

    // Companion guest compute replaces each decoded dword by (word + 1) mod 2^32.
    // The added device-local hop exercises the handoff. It is not a speedup.
    void runGuest() {
        require(ctx.guest && !staging && f.bytes % (64 * 4) == 0, "guest shape");
        transformed = std::make_unique<Buffer>(ctx, f.bytes, Use::eStorageBuffer | Use::eTransferSrc,
                                               Mem::eDeviceLocal);
        barrier(Stage::eComputeShader, Access::eShaderWrite, Stage::eComputeShader, Access::eShaderRead);
        bind(*ctx.guest, false, true);
        cmd.dispatch(f.bytes / (64 * 4), 1, 1);
        barrier(Stage::eComputeShader, Access::eShaderWrite, Stage::eTransfer, Access::eTransferRead);
    }

    void consume() {
        count.waitsBeforeSample = count.waits;
        transition(Layout::eUndefined, Layout::eTransferDstOptimal, Stage::eTopOfPipe, {},
                   Stage::eTransfer, Access::eTransferWrite);
        auto& payload = transformed ? *transformed : (staging ? *staging : *result);
        cmd.copyBufferToImage(*payload.handle,
                              *image, Layout::eTransferDstOptimal, region);
        transition(Layout::eTransferDstOptimal, Layout::eShaderReadOnlyOptimal,
                   Stage::eTransfer, Access::eTransferWrite, Stage::eComputeShader, Access::eShaderRead);
        sample();
    }

    void writeImage(Kernel& kernel, bool blocks, bool omitBarrier = false) {
        require(blockView && !result && !staging && !transformed, "direct image must have no scratch");
        records->write(blocks ? f.raw : f.records);
        transition(Layout::eUndefined, Layout::eGeneral, Stage::eTopOfPipe, {},
                   Stage::eComputeShader, Access::eShaderWrite);
        bind(kernel, false);
        cmd.dispatch((f.n + 63) / 64, 1, 1);
        if (omitBarrier) {
            require(std::getenv("VALIDATE"), "validation required");
            cmd.copyImageToBuffer(*image, Layout::eGeneral, *verification.handle, region);
            return;
        }
        transition(Layout::eGeneral, Layout::eShaderReadOnlyOptimal,
                   Stage::eComputeShader, Access::eShaderWrite, Stage::eComputeShader, Access::eShaderRead);
        sample();
    }

    void sample() {
        bind(*ctx.sample, true);
        cmd.dispatch((4 * f.w + 7) / 8, (4 * f.h + 7) / 8, 1);
        barrier(Stage::eComputeShader, Access::eShaderWrite, Stage::eHost, Access::eHostRead);
    }

    Words audit(const Words& expected) {
        // Test-only observation after all production steps. Counted separately.
        transition(Layout::eShaderReadOnlyOptimal, Layout::eTransferSrcOptimal,
                   Stage::eComputeShader, Access::eShaderRead, Stage::eTransfer, Access::eTransferRead);
        cmd.copyImageToBuffer(*image, Layout::eTransferSrcOptimal, *verification.handle, region);
        barrier(Stage::eTransfer, Access::eTransferWrite, Stage::eHost, Access::eHostRead);
        finish();
        require(verification.read() == expected, "encoded blocks mismatch");
        return pixels.read();
    }

    Words run(const Plan& plan, const std::string& name, const std::string& negative = "") {
        validate(plan, name);
        const bool eager = name == "eager";
        Words raw = name == "cpu" ? f.raw : Words{};
        for (const Step& step : plan) {
            if (step.op == "decode") decode(eager);
            else if (step.op == "readback") raw = materialize(eager);
            else if (step.op == "cpu_read" || step.op == "cache_store") {
                if (negative == "bad-read") raw.at(0) ^= 1;
                require(raw == f.raw, "bad-read");
            } else if (step.op == "cpu_write") {
                // A fresh allocation replaces the whole generation. The old
                // result remains pinned through final completion.
                raw = f.replacement;
            } else if (step.op == "upload") upload(raw);
            else if (step.op == "sample") consume();
            else throw std::runtime_error("unknown step");
        }
        const bool read = eager || name == "cache" || name == "fallback";
        const bool uploaded = eager || name == "cpu" || name == "overwrite";
        require(count.upload == (uploaded ? f.bytes : 0) &&
                count.readback == (read && !coherent ? f.bytes : 0) &&
                count.hostRead == (read ? f.bytes : 0) && count.waits == unsigned(read) &&
                count.waitsBeforeSample == unsigned(eager || name == "cache"), "unexpected transfers");
        return audit(name == "overwrite" ? f.convert(f.replacement, false) : f.linear);
    }
};

static void verify(Device& ctx, const Fixture& f, const std::string& negative) {
    auto plans = readPlans(f);
    if (negative == "bad-generation") plans.at("overwrite").back().gen = 1;
    if (negative == "bad-order") std::reverse(plans.at("gpu").begin(), plans.at("gpu").end());
    for (const auto& entry : plans) validate(entry.second, entry.first);
    Plan control{{"upload", 1}, {"sample", 1}};
    Words pixels = Replay(ctx, f, false, Replay::Input::Cpu).run(control, "cpu");
    Fixture changed(f);
    changed.raw = f.replacement;
    changed.linear = f.convert(changed.raw, false);
    Words next = Replay(ctx, changed, false, Replay::Input::Cpu).run(control, "cpu");
    require(pixels != next, "consumer cannot distinguish generations");
    Kernel special(*ctx.device, "special", Type::eStorageBuffer, f.w, f.mode);
    if (ctx.direct) {
        for (bool blocks : {false, true}) {
            Kernel writer(*ctx.device, blocks ? "blocks" : "direct", Type::eStorageBuffer,
                          f.w, f.mode, Type::eStorageImage);
            Replay r(ctx, f, false, blocks ? Replay::Input::Blocks : Replay::Input::Direct);
            r.writeImage(writer, blocks);
            require(r.audit(f.linear) == pixels, "direct image mismatch");
            std::cout << "direct image layout=" << f.mode << " source=" << (blocks ? "blocks" : "records")
                      << " input_bytes=" << r.records->bytes << " result_bytes=0 image_copy=0 passed\n";
        }
    }
    Words incremented, guestPixels;
    if (ctx.guest) {
        Fixture ref(f);
        for (auto& word : ref.raw) ++word;
        incremented = ref.linear = f.convert(ref.raw, false);
        guestPixels = Replay(ctx, ref, false, Replay::Input::Cpu).run(control, "cpu");
        require(guestPixels != pixels, "guest change invisible");
    }
    for (bool coherent : {false, true}) {
        if (ctx.guest) {
            Replay handoff(ctx, f, coherent);
            handoff.specialized = &special;
            handoff.decode(false);
            handoff.runGuest();
            handoff.consume();
            const auto& c = handoff.count;
            require(!c.waits && !c.upload && !c.readback && !c.hostRead, "unexpected host handoff");
            require(handoff.audit(incremented) == guestPixels, "guest output mismatch");
            std::cout << "guest wrap layout=" << f.mode << " shared=" << coherent << " passed\n";
        }
        {
            Replay fixed(ctx, f, coherent);
            fixed.specialized = &special;
            require(fixed.run(plans.at("gpu"), "gpu") == pixels, "specialized mismatch");
            std::cout << "specialized layout=" << f.mode << " shared=" << coherent << " passed\n";
        }
        for (const auto& [name, plan] : plans) {
            Replay replay(ctx, f, coherent);
            auto result = replay.run(plan, name, negative);
            if (negative == "bad-pixel") result.back() ^= 1;
            require(result == (name == "overwrite" ? next : pixels), "bad-pixel");
            const auto& c = replay.count;
            std::cout << "layout=" << f.mode << " bytes=" << f.bytes
                      << " backing=" << (coherent ? "shared" : "staged") << " route=" << name
                      << " readback=" << c.readback << " upload=" << c.upload << " cpu_read=" << c.hostRead
                      << " waits_before=" << c.waitsBeforeSample << " waits=" << c.waits
                      << " audit_bytes=" << f.bytes + result.size() * 4 << '\n';
        }
    }
}

int main(int argc, char** argv) {
    const std::string action = argc == 2 ? argv[1] : "";
    try {
        bool compile = action == "compile";
        Device ctx(compile);
        if (action == "missing-image-barrier" && ctx.direct) {
            Fixture f(256, 128, 0);
            Kernel writer(*ctx.device, "blocks", Type::eStorageBuffer, f.w, f.mode, Type::eStorageImage);
            Replay r(ctx, f, false, Replay::Input::Blocks);
            r.writeImage(writer, true, true);
            r.cmd.end();
            return 0; // Record only. Never submit the negative control.
        }
        if (action == "missing-barrier") {
            Fixture f(256, 128, 0);
            Replay r(ctx, f, false);
            r.decode(false, true);
            r.consume();
            r.cmd.end();
            return 0; // Record only. Never submit the negative control.
        }
        if (action == "bad-shape") Fixture(255, 256, 9);
        std::ifstream list("cases");
        unsigned w, h, mode, cases = 0;
        while (list >> w >> h >> mode) {
            if (compile) {
                Kernel fixed(*ctx.device, "special", Type::eStorageBuffer, w, mode);
                if (ctx.direct) {
                    Kernel direct(*ctx.device, "direct", Type::eStorageBuffer, w, mode, Type::eStorageImage);
                    Kernel blocks(*ctx.device, "blocks", Type::eStorageBuffer, w, mode, Type::eStorageImage);
                }
            } else {
                verify(ctx, Fixture(w, h, mode), action);
            }
            ++cases;
        }
        if (compile && cases == 7) return 0;
        require(cases == 7 && action == "replay", "invalid run");
        std::cout << "all routes passed\n";
        return 0;
    } catch (const std::exception& e) {
        if (action.compare(0, 4, "bad-") == 0 && action == e.what()) {
            std::cout << "detected " << action << '\n';
            return 2;
        }
        std::cerr << "failure: " << e.what() << '\n';
        return 1;
    }
}
