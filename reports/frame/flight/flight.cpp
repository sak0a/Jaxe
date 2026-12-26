// CPU Vulkan only. Replay a bounded stream of private BC1 flights.
// "scene", "hud" and "present" are buffer consumers, not a graphics API swapchain.
#include <vulkan/vulkan.hpp>
#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <vector>

using U = uint32_t;
using Fence = uint64_t;
using Words = std::vector<U>;
using Usage = vk::BufferUsageFlagBits;
using Type = vk::DescriptorType;
constexpr U blocks = 32768, bytes = blocks * 8, packet = bytes + 16;
constexpr auto compute = vk::ShaderStageFlagBits::eCompute;
constexpr auto point = vk::PipelineBindPoint::eCompute;
constexpr auto all = vk::PipelineStageFlagBits::eAllCommands;
constexpr auto host = vk::MemoryPropertyFlagBits::eHostVisible | vk::MemoryPropertyFlagBits::eHostCoherent;

[[noreturn]] void stop(const std::string& why) {
    // Failure might include a submitted packet. Never reuse that process's pools.
    std::cerr << "stopped: " << why << std::endl;
    std::_Exit(2);
}
void check(bool ok, const std::string& why) { if (!ok) stop(why); }

// Closed vectors with no back-references. Encode known BC1 words as residuals.
U generation(U f) { return 17 * f + 5; }
U sample(U f) { return 103 * f + 41; }
U word(U gen, U i) { return (gen * 0x9e3779b9u) ^ (i * 0x7f4a7c15u + i / 31); }
U rgb(U c) { return ((c >> 11) & 31) | (((c >> 5) & 63) << 8) | ((c & 31) << 16); }
Words records(U gen) {
    Words w((blocks + 256) * 4);
    for (U i = 0; i < blocks; ++i) {
        U pair = word(gen, i * 2), code = word(gen, i * 2 + 1);
        U p = (i + 256) * 4;
        w[p] = rgb(pair);
        w[p + 1] = rgb(pair >> 16);
        w[p + 2] = ((code & 0x55555555u) << 1) | ((code ^ (code >> 1)) & 0x55555555u);
    }
    return w;
}

struct Buffer {
    vk::UniqueDeviceMemory memory;
    vk::UniqueBuffer handle;
    Buffer(vk::Device dev, vk::PhysicalDevice physical, U size, vk::BufferUsageFlags usage) {
        handle = dev.createBufferUnique({{}, size, usage});
        auto req = dev.getBufferMemoryRequirements(*handle);
        auto types = physical.getMemoryProperties();
        for (U i = 0; i < types.memoryTypeCount; ++i) {
            if ((req.memoryTypeBits & (1u << i)) && (types.memoryTypes[i].propertyFlags & host) == host) {
                memory = dev.allocateMemoryUnique({req.size, i});
                dev.bindBufferMemory(*handle, *memory, 0);
                return;
            }
        }
        stop("need coherent CPU memory");
    }
};

struct Row {
    std::string op;
    U frame, gen, slot, serial, input, q;
    Fence signal;
    std::array<Fence, 3> waits;
    explicit Row(const std::string& line) {
        std::istringstream ss(line);
        std::string extra;
        check(bool(ss >> op >> frame >> gen >> slot >> serial >> input >> q >> signal
                       >> waits[0] >> waits[1] >> waits[2]) && !(ss >> extra)
              && frame >= 1 && frame <= 8 && slot < 2 && serial && q < 4, "bad record");
    }
};

struct Slot {
    Buffer raw, asset, base, out;
    vk::DescriptorSet set;
    vk::UniqueCommandPool pool;
    std::vector<vk::CommandBuffer> commands;
    U serial = 0, gen = 0, frame = 0, phase = 0, lastQueue = 0;
    Fence last = 0;

    Slot(vk::Device dev, vk::PhysicalDevice physical, U family, vk::DescriptorSet set, Buffer& shape)
        : raw(dev, physical, (blocks + 256) * 16, Usage::eTransferDst | Usage::eStorageBuffer),
          asset(dev, physical, bytes, Usage::eTransferSrc | Usage::eStorageBuffer),
          base(dev, physical, packet, Usage::eTransferDst | Usage::eTransferSrc),
          out(dev, physical, packet, Usage::eTransferDst), set(set) {
        pool = dev.createCommandPoolUnique({{}, family});
        commands = dev.allocateCommandBuffers({*pool, vk::CommandBufferLevel::ePrimary, 5});
        U binding = 0;
        for (auto buf : {*shape.handle, *raw.handle, *asset.handle}) {
            vk::DescriptorBufferInfo info(buf, 0, VK_WHOLE_SIZE);
            auto type = binding ? Type::eStorageBuffer : Type::eUniformBuffer;
            vk::WriteDescriptorSet write(set, binding++, 0, 1, type, nullptr, &info);
            dev.updateDescriptorSets(write, {});
        }
    }

    void verify(vk::Device dev) {
        const auto* data = static_cast<const U*>(dev.mapMemory(*out.memory, 0, packet));
        for (U i = 0; i < bytes / 4; ++i)
            if (data[i] != word(generation(frame), i)) stop("BC1 mismatch");
        auto tail = data + bytes / 4;
        check(tail[0] == (frame == 1 ? 0 : word(generation(frame - 1), 0)), "history mismatch");
        check(tail[1] == sample(frame), "input mismatch");
        check(tail[2] == frame && tail[3] == (sample(frame) ^ 0xabcd), "HUD mismatch");
        dev.unmapMemory(*out.memory);
    }
};

void replay(const std::string& fault) {
    vk::ApplicationInfo app("flight", 1, nullptr, 0, VK_API_VERSION_1_2);
    const char* layer = "VK_LAYER_KHRONOS_validation";
    const char* ext = VK_EXT_VALIDATION_FEATURES_EXTENSION_NAME;
    auto sync = vk::ValidationFeatureEnableEXT::eSynchronizationValidation;
    vk::ValidationFeaturesEXT validation(1, &sync);
    vk::InstanceCreateInfo ci({}, &app);
    ci.setPEnabledLayerNames(layer).setPEnabledExtensionNames(ext);
    ci.pNext = &validation;
    auto instance = vk::createInstanceUnique(ci);
    auto adapters = instance->enumeratePhysicalDevices();
    check(adapters.size() == 1, "select just a software ICD");
    auto gpu = adapters[0];
    auto props = gpu.getProperties();
    check(props.deviceType == vk::PhysicalDeviceType::eCpu, "physical device refused");
    auto families = gpu.getQueueFamilyProperties();
    U family = 0;
    while (family < families.size() && !(families[family].queueFlags & vk::QueueFlagBits::eCompute))
        ++family;
    check(family < families.size(), "compute unavailable");
    float priority = 1;
    vk::DeviceQueueCreateInfo qci({}, family, 1, &priority);
    vk::PhysicalDeviceTimelineSemaphoreFeatures timelines(true);
    vk::DeviceCreateInfo dci({}, 1, &qci);
    dci.pNext = &timelines;
    auto device = gpu.createDeviceUnique(dci);
    auto dev = *device;
    auto queue = dev.getQueue(family, 0);
    std::array<vk::UniqueSemaphore, 3> sem;
    vk::SemaphoreTypeCreateInfo timeline(vk::SemaphoreType::eTimeline, 0);
    vk::SemaphoreCreateInfo sci;
    sci.pNext = &timeline;
    for (auto& s : sem) s = dev.createSemaphoreUnique(sci);

    std::array<vk::DescriptorSetLayoutBinding, 3> fields{{
        {0, Type::eUniformBuffer, 1, compute},
        {1, Type::eStorageBuffer, 1, compute},
        {2, Type::eStorageBuffer, 1, compute}
    }};
    auto layout = dev.createDescriptorSetLayoutUnique({{}, fields});
    auto root = dev.createPipelineLayoutUnique({{}, *layout});
    std::ifstream file("decode.spv", std::ios::binary | std::ios::ate);
    auto n = file.tellg();
    check(n > 0 && n <= 1024 * 1024 && n % 4 == 0, "SPIR-V size");
    Words words(n / 4);
    file.seekg(0);
    check(bool(file.read(reinterpret_cast<char*>(words.data()), n)), "SPIR-V read");
    auto module = dev.createShaderModuleUnique({{}, words.size() * 4, words.data()});
    vk::PipelineShaderStageCreateInfo shader({}, compute, *module, "main");
    auto kernel = dev.createComputePipelineUnique({}, {{}, shader, *root});
    check(kernel.result == vk::Result::eSuccess, "pipeline");
    std::array<vk::DescriptorPoolSize, 2> sizes{{{Type::eUniformBuffer, 2}, {Type::eStorageBuffer, 4}}};
    auto pool = dev.createDescriptorPoolUnique({{}, 2, sizes});
    std::array<vk::DescriptorSetLayout, 2> layouts{*layout, *layout};
    auto sets = dev.allocateDescriptorSets({*pool, layouts});
    Buffer shape(dev, gpu, 16, Usage::eUniformBuffer);
    std::memcpy(dev.mapMemory(*shape.memory, 0, 16), &blocks, sizeof(U));
    dev.unmapMemory(*shape.memory);
    Buffer history(dev, gpu, 4, Usage::eTransferSrc | Usage::eTransferDst);
    std::array<std::unique_ptr<Slot>, 2> slots;
    std::array<Fence, 3> sent{};
    U shown = 0, discarded = 0, submitted = 0, serial = 0;
    const std::array<std::string, 7> order{"upload", "decode", "latch", "scene", "hud", "present", "observe"};
    // In case of an uncertain submission or failed wait, exit before reclaiming storage.
    try {
        for (std::string line; std::getline(std::cin, line);) {
            Row r(line);
            if (!slots[r.slot])
                slots[r.slot] = std::make_unique<Slot>(dev, gpu, family, sets[r.slot], shape);
            Slot& slot = *slots[r.slot];
            if (r.op == "upload") {
                check(!slot.serial && r.serial == ++serial && r.frame > shown && r.frame <= shown + 2,
                      "admission");
                dev.resetCommandPool(*slot.pool);
                slot.serial = r.serial;
                slot.frame = r.frame;
                slot.gen = r.gen;
                slot.last = slot.phase = 0;
            }
            check(r.serial == slot.serial && r.frame == slot.frame && r.gen == slot.gen, "wrong lease");
            bool drop = r.op == "discard";
            check(drop ? slot.phase == 2 && r.gen != generation(r.frame) : r.op == order.at(slot.phase),
                  "wrong phase");
            if (slot.phase >= 2 && !drop)
                check(r.frame == shown + 1 && r.input == sample(r.frame)
                      && r.gen == generation(r.frame), "wrong latch");
            else check(!r.input, "early input");
            if (drop || r.op == "observe") {
                check(slot.last == r.signal && slot.lastQueue == r.q, "bad retirement");
                vk::SemaphoreWaitInfo wait({}, 1, &*sem[r.q], &r.signal);
                check(dev.waitSemaphores(wait, 5000000000ull) == vk::Result::eSuccess, "timeout");
                check(dev.getSemaphoreCounterValue(*sem[r.q]) >= r.signal, "not retired");
                if (drop) ++discarded;
                else {
                    slot.verify(dev);
                    ++shown;
                }
                slot.serial = 0;
                continue;
            }
            U phase = slot.phase++;
            if (r.op == "latch") {
                check(r.q == 3 && !r.signal, "CPU signal");
                continue;
            }
            check(r.q < 3 && r.signal == sent[r.q] + 1 && r.waits[r.q] == sent[r.q], "queue order");
            check(!slot.last || r.waits[slot.lastQueue] >= slot.last, "producer dependency");
            auto cmd = slot.commands.at(phase < 2 ? phase : phase - 1);
            cmd.begin({vk::CommandBufferUsageFlagBits::eOneTimeSubmit});
            auto base = *slot.base.handle;
            if (r.op == "upload") {
                auto src = records(r.gen + (fault == "asset"));
                for (U at = 0; at < src.size(); at += 16384) {
                    U count = std::min<U>(src.size() - at, 16384);
                    cmd.updateBuffer(*slot.raw.handle, at * 4, count * 4, src.data() + at);
                }
            } else if (r.op == "decode") {
                cmd.bindPipeline(point, *kernel.value);
                cmd.bindDescriptorSets(point, *root, 0, slot.set, {});
                cmd.dispatch(blocks / 64, 1, 1);
            } else if (r.op == "scene") {
                cmd.copyBuffer(*slot.asset.handle, base, vk::BufferCopy(0, 0, bytes));
                if (r.frame == 1 || fault == "history") cmd.fillBuffer(base, bytes, 4, 0);
                else cmd.copyBuffer(*history.handle, base, vk::BufferCopy(0, bytes, 4));
                cmd.fillBuffer(base, bytes + 4, 4, r.input);
            } else if (r.op == "hud") {
                cmd.copyBuffer(base, *history.handle, vk::BufferCopy(0, 0, 4));
                cmd.fillBuffer(base, bytes + 8, 4, r.frame);
                cmd.fillBuffer(base, bytes + 12, 4, (r.input ^ 0xabcd) + (fault == "hud"));
            } else {
                cmd.copyBuffer(base, *slot.out.handle, vk::BufferCopy(0, 0, packet));
                vk::MemoryBarrier visible(vk::AccessFlagBits::eTransferWrite, vk::AccessFlagBits::eHostRead);
                cmd.pipelineBarrier(vk::PipelineStageFlagBits::eTransfer, vk::PipelineStageFlagBits::eHost, {}, visible, {}, {});
            }
            cmd.end();
            std::vector<vk::Semaphore> depends;
            std::vector<Fence> values;
            std::vector<vk::PipelineStageFlags> stages;
            for (U q = 0; q < 3; ++q) if (r.waits[q]) {
                check(r.waits[q] <= sent[q], "forward wait");
                depends.push_back(*sem[q]);
                values.push_back(r.waits[q]);
                stages.push_back(all);
            }
            vk::TimelineSemaphoreSubmitInfo timelineInfo(U(values.size()), values.data(), 1, &r.signal);
            vk::SubmitInfo info(U(values.size()), depends.data(), stages.data(), 1, &cmd, 1, &*sem[r.q]);
            info.pNext = &timelineInfo;
            queue.submit(info);
            sent[r.q] = slot.last = r.signal;
            slot.lastQueue = r.q;
            ++submitted;
        }
        check(shown == 8 && !slots[0]->serial && (!slots[1] || !slots[1]->serial), "incomplete");
        dev.waitIdle();
    } catch (const std::exception& e) { stop(e.what()); }
    std::cout << "frames=" << shown << " submitted=" << submitted << " discarded=" << discarded
              << " " << props.deviceName.data() << " queues_used=1\n";
}

int main(int argc, char** argv) {
    try { replay(argc == 2 ? argv[1] : "none"); }
    catch (const std::exception& e) { stop(e.what()); }
}
