// Compile a BC1 compute pipeline on Mesa null hardware, or dispatch on the CPU ICD.
// Invocation: probe compile file.spv | probe check file.spv input expected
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

static bool check(VkPhysicalDevice gpu, VkDevice dev, uint32_t family, VkDescriptorSetLayout layout,
                  VkPipelineLayout root, VkPipeline pipeline, const Words& src, Words expected) {
    require(expected.size() % 2 == 0 && expected.size() <= 2 * 262144, "bad output length");
    const auto count = static_cast<uint32_t>(expected.size() / 2);
    const auto rows = count + 256;
    require(src.size() == rows * 4 || src.size() == rows * 3 ||
            src.size() == rows * 2 + (rows + 1) / 2, "bad input length");
    constexpr uint32_t poison = 0x9badbabe;
    expected.resize(expected.size() + 128, poison);
    const Words blank(expected.size(), poison);
    Buffer buffers[] = {
        upload(gpu, dev, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, {count, 0, 0, 0}),
        upload(gpu, dev, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, src),
        upload(gpu, dev, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, blank)
    };
    VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1},
                                    {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 2}};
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
    for (uint32_t i = 0; i < 3; ++i) {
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
    vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, root, 0, 1, &set, 0, nullptr);
    vkCmdDispatch(cmd, (count + 63) / 64, 1, 1);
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
    bool ok = std::memcmp(buffers[2].cpu, expected.data(), expected.size() * 4) == 0;
    vkDestroyCommandPool(dev, cmd_pool, nullptr);
    vkDestroyDescriptorPool(dev, pool, nullptr);
    for (const auto& b : buffers) {
        vkUnmapMemory(dev, b.memory);
        vkDestroyBuffer(dev, b.buffer, nullptr);
        vkFreeMemory(dev, b.memory, nullptr);
    }
    return ok;
}

int main(int argc, char** argv) {
    const bool run = argc == 5 && std::strcmp(argv[1], "check") == 0;
    require(run || (argc == 3 && std::strcmp(argv[1], "compile") == 0), "invalid arguments");
    const auto shader = read_words(argv[2]);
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
    std::printf("%s\n", props.deviceName);
    require(run ? props.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU
                : std::strstr(props.deviceName, "Null hardware (RADV ") != nullptr, "wrong device");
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

    VkDescriptorSetLayoutBinding bindings[3]{};
    for (uint32_t i = 0; i < 3; ++i) {
        bindings[i].binding = i;
        bindings[i].descriptorCount = 1;
        bindings[i].descriptorType = i ? VK_DESCRIPTOR_TYPE_STORAGE_BUFFER : VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
        bindings[i].stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
    }
    VkDescriptorSetLayoutCreateInfo descriptors{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    descriptors.bindingCount = 3;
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
    bool ok = !run || check(gpu, dev, family, layout, root, p, read_words(argv[3]), read_words(argv[4]));
    vkDestroyPipeline(dev, p, nullptr);
    vkDestroyShaderModule(dev, code, nullptr);
    vkDestroyPipelineLayout(dev, root, nullptr);
    vkDestroyDescriptorSetLayout(dev, layout, nullptr);
    vkDestroyDevice(dev, nullptr);
    vkDestroyInstance(instance, nullptr);
    return ok ? 0 : 2;
}
