// Vulkan boilerplate adapted from sak0a/Jaxe PR #18,
// reports/next-frame/bc1/probe.cpp (GPL-3.0).
// Run the actual clamp on CPU Vulkan. Emit padded output and budget words
// for the Rust command-list replay. Keep the spare scratch words poisoned.
#include <vulkan/vulkan.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <vector>

static void require(bool valid, const char* message) {
    if (!valid) {
        std::fprintf(stderr, "%s\n", message);
        std::exit(1);
    }
}
#define VK(call) require((call) == VK_SUCCESS, #call)
using Words = std::vector<uint32_t>;

static Words read_words(const char* path) {
    std::ifstream stream(path, std::ios::binary | std::ios::ate);
    auto bytes = stream.tellg();
    require(bytes > 0 && bytes <= 8 * 1024 * 1024 && bytes % 4 == 0, path);
    Words data(bytes / 4);
    stream.seekg(0);
    require(bool(stream.read(reinterpret_cast<char*>(data.data()), bytes)), path);
    return data;
}

struct Buffer {
    VkBuffer buffer;
    VkDeviceMemory memory;
    void* cpu;
    VkDescriptorBufferInfo descriptor;
};

static Buffer upload(VkPhysicalDevice gpu, VkDevice dev, VkBufferUsageFlags usage, const Words& data) {
    Buffer b{};
    VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    info.size = 4 * data.size();
    info.usage = usage;
    VK(vkCreateBuffer(dev, &info, nullptr, &b.buffer));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(dev, b.buffer, &req);
    VkPhysicalDeviceMemoryProperties mem;
    vkGetPhysicalDeviceMemoryProperties(gpu, &mem);
    constexpr auto flags = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    alloc.allocationSize = req.size;
    uint32_t& type = alloc.memoryTypeIndex;
    for (; type < mem.memoryTypeCount; ++type) {
        if ((req.memoryTypeBits & (1u << type)) &&
            (mem.memoryTypes[type].propertyFlags & flags) == flags) break;
    }
    require(type < mem.memoryTypeCount, "no coherent visible memory");
    VK(vkAllocateMemory(dev, &alloc, nullptr, &b.memory));
    VK(vkBindBufferMemory(dev, b.buffer, b.memory, 0));
    VK(vkMapMemory(dev, b.memory, 0, info.size, 0, &b.cpu));
    std::memcpy(b.cpu, data.data(), info.size);
    b.descriptor = {b.buffer, 0, info.size};
    return b;
}


static void check(VkPhysicalDevice gpu, VkDevice dev, uint32_t family, VkDescriptorSetLayout layout,
                  VkPipelineLayout root, VkPipeline pipeline, const uint32_t* row, std::ostream& out, bool consume) {
    constexpr uint32_t poison = 0x9badbabe;
    Words constants{2, 12, 1, 20, 4, 0, 0, 0};
    Words src{poison, poison, poison, poison, poison, row[0], row[1], row[2], poison};
    Words budget(24);
    budget[0] = row[3];
    Words output(40, poison);
    if (consume) {
        // Already checked packed commands, followed by two probe controls.
        // Vulkan has no D3D12 constant-in-command signature. Supply one
        // dynamic uniform offset for each record, plus the two reset probes.
        src.assign(row, row + 32);
        output.assign(115203, 0);
        constants.assign(10 * 64, 0);
        for (unsigned i = 0; i < 10; ++i) {
            uint32_t* c = constants.data() + i * 64;
            c[0] = row[32];
            c[1] = i < 8 ? row[i * 4] : row[33];
            c[2] = 303;
            c[3] = i < 8 ? 0 : i - 7;
            c[4] = 505;
            c[5] = 606;
        }
    }
    Buffer buffers[] = {
        upload(gpu, dev, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, constants),
        upload(gpu, dev, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT, src),
        upload(gpu, dev, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, {0, 0, 0, 0}),
        upload(gpu, dev, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, output),
        upload(gpu, dev, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, budget)
    };
    buffers[0].descriptor.range = 32;
    VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 1},
                                    {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 4}};
    VkDescriptorPoolCreateInfo pool_info{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    pool_info.poolSizeCount = 2;
    pool_info.pPoolSizes = sizes;
    pool_info.maxSets = 1;
    VkDescriptorPool pool;
    VK(vkCreateDescriptorPool(dev, &pool_info, nullptr, &pool));
    VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    alloc.descriptorPool = pool;
    alloc.descriptorSetCount = 1;
    alloc.pSetLayouts = &layout;
    VkDescriptorSet set;
    VK(vkAllocateDescriptorSets(dev, &alloc, &set));
    for (uint32_t i = 0; i < 5; ++i) {
        VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        write.dstSet = set;
        write.dstBinding = i;
        write.descriptorCount = 1;
        write.descriptorType = sizes[i != 0].type;
        write.pBufferInfo = &buffers[i].descriptor;
        vkUpdateDescriptorSets(dev, 1, &write, 0, nullptr);
    }

    VkCommandPoolCreateInfo commands{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    commands.queueFamilyIndex = family;
    VkCommandPool cmd_pool;
    VK(vkCreateCommandPool(dev, &commands, nullptr, &cmd_pool));
    VkCommandBufferAllocateInfo list{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    list.commandBufferCount = 1;
    list.commandPool = cmd_pool;
    VkCommandBuffer cmd;
    VK(vkAllocateCommandBuffers(dev, &list, &cmd));
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    VK(vkBeginCommandBuffer(cmd, &begin));
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    for (unsigned i = 0; i < (consume ? 10u : 1u); ++i) {
        const uint32_t offset = 256 * i;
        vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, root, 0, 1, &set, 1, &offset);
        if (consume && i < 8) {
            const auto part = src.data() + i * 4;
            require(part[1] <= 65535 && part[2] == 1 && part[3] == 1, "invalid dimensions");
            vkCmdDispatchIndirect(cmd, buffers[1].buffer, 16 * i + 4);
        } else {
            vkCmdDispatch(cmd, 1, 1, 1);
        }
        if (consume && i < 9) {
            VkMemoryBarrier next{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            next.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            next.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
            vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                                 VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                                 0, 1, &next, 0, nullptr, 0, nullptr);
        }
    }
    VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    barrier.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
    barrier.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                         0, 1, &barrier, 0, nullptr, 0, nullptr);
    VK(vkEndCommandBuffer(cmd));
    VkQueue queue;
    vkGetDeviceQueue(dev, family, 0, &queue);
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &cmd;
    VK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    VK(vkQueueWaitIdle(queue));

    require(!std::memcmp(buffers[1].cpu, src.data(), src.size() * 4), "source changed");
    for (unsigned index : {3, 4}) {
        if (consume && index == 4) continue;
        out.write(static_cast<const char*>(buffers[index].cpu), buffers[index].descriptor.range);
        require(bool(out), "failed to save results");
    }
    vkDestroyCommandPool(dev, cmd_pool, nullptr);
    vkDestroyDescriptorPool(dev, pool, nullptr);
    for (const auto& b : buffers) {
        vkUnmapMemory(dev, b.memory);
        vkDestroyBuffer(dev, b.buffer, nullptr);
        vkFreeMemory(dev, b.memory, nullptr);
    }

}

int main(int argc, char** argv) {
    bool consume = argc == 5 && std::strcmp(argv[4], "consume") == 0;
    require(argc == 4 || consume, "usage: clamp file.spv input output [consume]");
    const auto shader = read_words(argv[1]);
    const auto rows = read_words(argv[2]);
    const unsigned step = consume ? 34 : 4;
    require(rows.size() % step == 0, "wrong input row length");
    std::ofstream out(argv[3], std::ios::binary);
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo create{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    create.pApplicationInfo = &app;
    VkInstance instance;
    VK(vkCreateInstance(&create, nullptr, &instance));
    VkPhysicalDevice gpu;
    uint32_t count = 1;
    VK(vkEnumeratePhysicalDevices(instance, &count, &gpu));
    require(count == 1, "select one ICD");
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    require(256 % props.limits.minUniformBufferOffsetAlignment == 0, "uniform alignment");
    std::printf("%s\n", props.deviceName);

    require(props.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU, "select a CPU ICD");
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, nullptr);
    std::vector<VkQueueFamilyProperties> families(count);
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, families.data());
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_COMPUTE_BIT)) ++family;
    require(family < count, "no compute queue");
    float priority = 1.0f;
    VkDeviceQueueCreateInfo queue{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    queue.queueCount = 1;
    queue.pQueuePriorities = &priority;
    queue.queueFamilyIndex = family;
    VkDeviceCreateInfo device{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    device.queueCreateInfoCount = 1;
    device.pQueueCreateInfos = &queue;
    VkDevice dev;
    VK(vkCreateDevice(gpu, &device, nullptr, &dev));

    VkDescriptorSetLayoutBinding bindings[5]{};
    for (uint32_t i = 0; i < 5; ++i) {
        bindings[i].binding = i;
        bindings[i].descriptorCount = 1;
        bindings[i].descriptorType = i ? VK_DESCRIPTOR_TYPE_STORAGE_BUFFER : VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
        bindings[i].stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
    }
    VkDescriptorSetLayoutCreateInfo descriptors{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    descriptors.bindingCount = 5;
    descriptors.pBindings = bindings;
    VkDescriptorSetLayout layout;
    VK(vkCreateDescriptorSetLayout(dev, &descriptors, nullptr, &layout));
    VkPipelineLayoutCreateInfo info{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    info.setLayoutCount = 1;
    info.pSetLayouts = &layout;
    VkPipelineLayout root;
    VK(vkCreatePipelineLayout(dev, &info, nullptr, &root));
    VkShaderModuleCreateInfo module{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    module.codeSize = shader.size() * 4;
    module.pCode = shader.data();
    VkShaderModule code;
    VK(vkCreateShaderModule(dev, &module, nullptr, &code));
    VkComputePipelineCreateInfo pipeline{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    pipeline.layout = root;
    pipeline.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    pipeline.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
    pipeline.stage.module = code;
    pipeline.stage.pName = "main";
    VkPipeline p;
    VK(vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &pipeline, nullptr, &p));

    for (size_t i = 0; i < rows.size(); i += step)
        check(gpu, dev, family, layout, root, p, &rows[i], out, consume);
    out.close();
    require(bool(out), "failed to flush results");
    vkDestroyPipeline(dev, p, nullptr);
    vkDestroyShaderModule(dev, code, nullptr);
    vkDestroyPipelineLayout(dev, root, nullptr);
    vkDestroyDescriptorSetLayout(dev, layout, nullptr);
    vkDestroyDevice(dev, nullptr);
    vkDestroyInstance(instance, nullptr);
}
