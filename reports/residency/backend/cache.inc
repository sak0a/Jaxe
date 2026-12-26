// Inside #18's Vulkan probe. No external pipeline binaries enter this test.
    VkPipelineCacheCreateInfo ci{VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
    VkPipelineCache cache;
    VK(vkCreatePipelineCache(dev, &ci, nullptr, &cache));
    VK(vkCreateComputePipelines(dev, cache, 1, &pipeline, nullptr, &p));
    if (run) {
        size_t bytes = 0;
        VK(vkGetPipelineCacheData(dev, cache, &bytes, nullptr));
        using Header = VkPipelineCacheHeaderVersionOne;
        require(bytes >= sizeof(Header), "cache header missing");
        std::vector<uint8_t> blob(bytes);
        VK(vkGetPipelineCacheData(dev, cache, &bytes, blob.data()));
        auto matches = [&](const Header& h) {
            return h.headerSize == sizeof(Header) && h.headerSize <= bytes &&
                   h.headerVersion == VK_PIPELINE_CACHE_HEADER_VERSION_ONE &&
                   h.vendorID == props.vendorID && h.deviceID == props.deviceID &&
                   std::memcmp(h.pipelineCacheUUID, props.pipelineCacheUUID, VK_UUID_SIZE) == 0;
        };
        Header h;
        require(bytes >= sizeof(h), "short cache");
        std::memcpy(&h, blob.data(), sizeof(h));
        require(matches(h), "cache header incompatible");
        // Reject four synthetic mismatches locally. Only the original bytes
        // just returned by this very device can reach the Vulkan API.
        auto bad = h;
        bad.vendorID ^= 1;
        require(!matches(bad), "vendor guard");
        bad = h;
        bad.deviceID ^= 1;
        require(!matches(bad), "device guard");
        bad = h;
        bad.headerSize = 0;
        require(!matches(bad), "size guard");
        bad = h;
        bad.pipelineCacheUUID[0] ^= 1;
        require(!matches(bad), "UUID guard");
        vkDestroyPipeline(dev, p, nullptr);
        vkDestroyPipelineCache(dev, cache, nullptr);
        ci.initialDataSize = bytes;
        ci.pInitialData = blob.data();
        VK(vkCreatePipelineCache(dev, &ci, nullptr, &cache));
        VK(vkCreateComputePipelines(dev, cache, 1, &pipeline, nullptr, &p));
        std::printf("reloaded cache bytes=%zu\n", bytes);
    }
    vkDestroyPipelineCache(dev, cache, nullptr);
