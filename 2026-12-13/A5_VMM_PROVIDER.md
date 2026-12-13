# A5 独立部署的 VMM 共享池代码导读

对照 [源仓 master · c4e25b5aa](https://gitcode.com/Ascend/memfabric_hybrid/commit/c4e25b5aa27ce6da84d439358714effcef575de8) 与 [vmm provider · ec841b8d3](https://gitcode.com/nbbb24/memfabric_hybrid/commit/ec841b8d3b82e51203cac7550248181083564573)。这次提交改动 9 个文件，新增 381 行，删除 28 行。下文的行号固定到这两个提交，代码块从对应版本直接截取。

## 先看一块内存怎么被两个进程使用

独立部署把管理内存池的 **Provider** 和使用内存池的 **Proxy** 放在不同进程。假设 Provider 在主机上申请了一块内存，Proxy 想读其中一页。直接把 Provider 的指针发给 Proxy 行不通，因为两个进程有各自的虚拟地址空间。它们需要共享同一份物理内存，并在各自的进程里建立映射。

master 默认用 memfd（由文件描述符引用的内存文件）建池，失败时可退回文件方式。新分支在 **Ascend 950、独立部署、协议位恰好为 HOST_SHM | DEVICE_URMA** 时改用驱动的虚拟内存管理接口（VMM）。物理内存仍在主机 DDR 上。Provider 导出可共享句柄，同机 Proxy 通过句柄导入同一份内存。连接、角色管理和通信仍由原有的 `HybmConnBasedSegment` 和 URMA 传输层负责，没有新增 segment。

| 阶段 | Provider | 同机 Proxy | 异机 Proxy |
| --- | --- | --- | --- |
| 建池或导入 | 申请 Host DDR，建立 CPU 映射并导出句柄 | 导入句柄，在自己的进程建立 CPU 映射 | 记录远端 Provider 的地址范围，不在本机导入句柄 |
| 设备访问 | 按服务使用的设备为整池授权并注册通信内存 | 导入时不授予 NPU 访问权。首次显式注册池内缓冲区时为当前设备授权整池 | 访问远端池走通信路径 |
| 通信注册 | 注册整池 | 显式注册时按请求的缓冲区范围注册 | 本地收发缓冲区仍按原通信流程处理 |

### 用一个 64 KiB 缓冲区看清三个地址

假设导出的切片从池首开始，池足够大。用 **G** 代表全局虚拟地址（GVA）基址，**H** 代表 Proxy 进程的 CPU 地址（HVA）基址，**DVA** 表示设备可用的虚拟地址。应用选取池内偏移 2 MiB、长度 64 KiB 的缓冲区。

1. **导入池。** 地址管理器记录 `G → H`，所以 `G + 2 MiB` 对应 `H + 2 MiB`。此时登记的 DVA 为 0。即使 `HalMemImport` 接收设备编号，也不能据此认为已经完成设备授权或通信注册。
2. **显式注册这 64 KiB。** 第一次调用时，`HalMemSetAccess` 的参数是池基址和**整池长度**。随后只给这 **64 KiB** 建立 HVA 到 DVA 的记录，两个地址的数值相同。Entity 再把这段范围交给 URMA。后续注册另一段缓冲区时可以复用设备权限。
3. **释放。** 释放缓冲区会移除这段地址记录。其他已注册缓冲区仍能使用池。只要还有池内注册未释放，移除本地 Provider 映射就会返回错误。缓冲区释放与整池解映射是两个步骤。

## 逐文件对照

建议先看 1–4 理解如何建池和交换句柄，再看 5–8 理解 Provider 如何让每张卡访问池。第 9 节用测试断言回看 Proxy 的生命周期。

### 1. hybm_conn_based_segment.h · 谁可以走 VMM

`src/hybm/csrc/mm/hybm_conn_based_segment.h` · [修改前 L57](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_segment.h#L57) · [修改后 L157](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.h#L157)

**之前**，连接型 segment 用固定长度的 `HostExportInfo` 描述切片，成员中保存了共享文件、映射地址等状态。**现在**，原有结构长度保持不变，另加一段可选的池描述和一个统一判断条件。

[修改后 L59–L63](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.h#L59)

```cpp
struct ProviderVmmInfo {
    uint64_t version{1};
    uint64_t size{0};
    MemShareHandle handle{};
};
```

[修改后 L157–L161](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.h#L157)

```cpp
bool UsesProviderVmm() const noexcept
{
    return socType_ == AscendSocType::ASCEND_950 && options_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE &&
           options_.dataOpType == (HYBM_DOP_TYPE_HOST_SHM | HYBM_DOP_TYPE_DEVICE_URMA);
}
```


**为什么单独判断协议位？** 这里用等号比较整个组合。仅有 DEVICE_URMA、额外带其他协议位、A2 的 DEVICE_RDMA、融合部署都不满足条件。统一判断可让建池、导出、导入和设备注册选择同一条路径。版本字段供接收方校验描述格式，`size` 表示整个池，原有 `HostExportInfo::size` 仍表示切片。

[修改后 L276–L280](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.h#L276)

```cpp
ProviderVmmInfo providerVmmInfo_{};
drv_mem_handle_t *providerVmmHandle_{nullptr};
void *providerVmmVa_{nullptr};
bool providerVmmMapped_{false};
bool proxyVmmDeviceAccess_{false};
```


这些字段分别保存可交换的描述、本进程持有的驱动句柄、预留地址、映射是否成功以及 Proxy 是否已授予设备权限。句柄、地址和映射分开记录，便于在中途失败时按实际进度清理。头文件还把 `FreeMemory` 改为返回 `Result`，让调用方可以收到释放错误。

### 2. hybm_conn_based_segment.cpp · 选择建池方式，管理切片

`src/hybm/csrc/mm/hybm_conn_based_segment.cpp` · [修改前 L164](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L164) · [修改后 L171](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L171)

**之前**，Provider 进入 `ReserveMemorySpace` 后统一调用共享文件建池逻辑。

[修改前 L164](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L164)

```cpp
auto ret = MapProviderShm();
```


**现在**，只在目标场景切换建池函数。前面的 [ValidateOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L59) 要求 GVA V4，不满足时返回 `BM_NOT_SUPPORTED`。选中 VMM 后，创建失败会向上传递错误，不会静默改用文件池。

[修改后 L171](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L171)

```cpp
auto ret = UsesProviderVmm() ? CreateProviderVmmPool() : MapProviderShm();
```


**导出和导入要成对修改。** 旧版只序列化固定头。新版仅由目标 Provider 追加描述，[GetExportSliceSize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L918) 同步增加长度。接收方在 [DeserializeHostInfos](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L370) 先解析固定头，在 [Import](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L406) 跳过预开共享文件，再把包含尾部的完整数据传给 `ImportHostProvider`。否则会出现发送方写了句柄而接收方仍在找文件的情况。

[修改后 L328–L330](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L328)

```cpp
if (UsesProviderVmm() && IsHostProvider()) {
    exInfo.append(reinterpret_cast<const char *>(&providerVmmInfo_), sizeof(providerVmmInfo_));
}
```


**显式注册的变化。** 旧版进入 [RegisterMemCommon](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L777)。新版先在锁内检查 Proxy 的请求起点是否落在本地池里。起点在池内但末尾越界时返回 `BM_INVALID_PARAM`，池外地址沿用通用注册逻辑。

[修改后 L822–L835](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L822)

```cpp
if (!proxyVmmDeviceAccess_) {
    drv_mem_access_desc access{
        MEM_ACCESS_TYPE_READWRITE, {static_cast<uint32_t>(logicDeviceId_), MEM_DEV_SIDE}, {}};
    const auto ret = DlHalApi::HalMemSetAccess(localShmBase_, localShmSize_, &access, 1);
    BM_LOG_ERROR_RETURN_IT_IF_NOT_OK(ret, "Grant proxy VMM device access failed, rank=" << options_.rankId
        << " device=" << logicDeviceId_ << " poolSize=" << localShmSize_ << " ret=" << ret);
    proxyVmmDeviceAccess_ = true;
}
const auto ret = HybmVaManager::GetInstance().AddVaInfo({0, va, va, size, HYBM_MEM_TYPE_HOST});
BM_LOG_ERROR_RETURN_IT_IF_NOT_OK(ret, "Register proxy VMM buffer VA failed, rank=" << options_.rankId
    << " addr=" << addr << " size=" << size << " ret=" << ret);
slice = std::make_shared<MemSlice>(sliceCount_++, HYBM_MEM_TYPE_HOST, MEM_PT_TYPE_GVM, 0, va, size);
slices_.emplace(slice->index_, slice);
return BM_OK;
```


注意 `HalMemSetAccess` 使用 `localShmSize_`，而 `AddVaInfo` 和 `MemSlice` 使用请求的 `size`。前者是设备权限，后两者描述应用要注册的范围。切片标为 `MEM_PT_TYPE_GVM`，使 [ReleaseSliceMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L863) 能准确删除这条地址记录，避免按普通 Host 内存执行反注册。注册和释放共用锁，防止检查池状态时同时拆掉映射。

[UnReserveMemorySpace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L193)、[Unmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L525)、[FreeMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L574) 和 [RemoveImported](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L762) 也要识别 VMM 生命周期。Proxy 在仍有注册时拒绝拆池，Provider 在释放时清理自己创建的 VMM 资源。原先 `UnReserveMemorySpace` 调用 `FreeMemory()` 后直接返回成功，现在会传递释放结果。

### 3. hybm_conn_based_provider.cpp · 申请、共享、导入和回收

`src/hybm/csrc/mm/hybm_conn_based_provider.cpp` · [修改前 L822](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L822) · [修改后 L834](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L834)

**之前**，[MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L822) 默认先尝试 memfd。同机 Proxy 在映射文件后调用 [RegisterLocalShmForUrma](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L551)，命中原 A5 URMA 条件时用 `HalHostRegister` 建立设备映射。这个动作与 HCOMM 通信层的 `HcommMemReg` 分属两层。**现在**，保留原有文件路径，为目标组合增加以下四步。

**① Provider 创建物理内存。** `MEM_HOST_SIDE` 和 `MEM_DDR_TYPE` 指明位置，`MEM_HUGE_PAGE_TYPE` 指明页类型。成功拿到本地句柄后，进入双方共用的映射函数。

[修改后 L834–L841](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L834)

```cpp
Result HybmConnBasedSegment::CreateProviderVmmPool() noexcept
{
    drv_mem_prop prop{MEM_HOST_SIDE, 0, 0, MEM_HUGE_PAGE_TYPE, MEM_DDR_TYPE, 0};
    drv_mem_handle_t *handle = nullptr;
    auto ret = DlHalApi::HalMemCreate(&handle, options_.size, &prop, 0);
    BM_LOG_ERROR_RETURN_IT_IF_NOT_OK(ret, "Create provider VMM pool failed, rank=" << options_.rankId
        << " size=" << options_.size << " ret=" << ret);
    ret = MapProviderVmmPool(handle, options_.size);
```


**② 映射并导出。** [MapProviderVmmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L867) 将预留的虚拟地址长度向上取整到 1 GiB 的整数倍，实际映射和授权长度仍是池大小。下面这段的 `MEM_HOST_SIDE` 就是导入后只有 CPU 权限的依据。

[修改后 L870–L882](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L870)

```cpp
const auto reserveSize = ((size + GB - 1) / GB) * GB;
const char *operation = "HalMemAddressReserve";
auto ret = DlHalApi::HalMemAddressReserve(&providerVmmVa_, reserveSize, 0, nullptr, 0);
if (ret == BM_OK) {
    operation = "HalMemMap";
    ret = DlHalApi::HalMemMap(providerVmmVa_, size, 0, handle, 0);
    providerVmmMapped_ = ret == BM_OK;
}
if (ret == BM_OK) {
    operation = "HalMemSetAccess";
    drv_mem_access_desc access{MEM_ACCESS_TYPE_READWRITE, {0, MEM_HOST_SIDE}, {}};
    ret = DlHalApi::HalMemSetAccess(providerVmmVa_, size, &access, 1);
}
```


Provider 将映射地址和实际长度写回既有的 `localShmBase_` 和 `localShmSize_`，这样旧服务接口仍能取得基址和长度。[导出逻辑](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L846) 调用 `HalMemExport`、`HalMemTransShareableHandle`，再设置 `SHR_HANDLE_ATTR_NO_WLIST_IN_SERVER`，启用同一服务器内免白名单的共享句柄属性。属性设置失败也会清理池并返回错误。这个属性控制句柄共享，不代替 NPU 的读写授权。

**③ Proxy 导入。** [ImportProviderVmm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L932) 校验描述长度、rank、版本、池大小、大页对齐和切片边界。判断本地性后，远端只记录元数据。同机已有同一 Provider、相同大小和句柄时复用映射，换池前先拆旧映射。

[修改后 L949–L960](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L949)

```cpp
if (!IsSameNodeShmPath(info.identity)) {
    importedProviders_.emplace(info.rankId, info);
    return BM_OK;
}

BM_VALIDATE_RETURN(!LocalProviderMapped() || localProviderRank_ == info.rankId,
                   "Multiple local providers, rank=" << info.rankId << " mappedRank=" << localProviderRank_,
                   BM_INVALID_PARAM);
if (LocalProviderMapped() && pool.size == localShmSize_ &&
    std::memcmp(&providerVmmInfo_.handle, &pool.handle, sizeof(pool.handle)) == 0) {
    return BM_OK;
}
```


同机 Proxy 用 `HalMemImport` 获得自己的驱动句柄，复用步骤②的映射函数。下方的 `info.gva - gvaBase` 是切片相对池首的偏移，不能直接把池首地址当成每个切片的起点。`AddVaInfo` 的第二个值为 0，表明此时没有登记 DVA。

[修改后 L969–L978](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L969)

```cpp
ret = DlHalApi::HalMemImport(MEM_HANDLE_TYPE_NONE, &shareHandle, logicDeviceId_, &handle);
BM_LOG_ERROR_RETURN_IT_IF_NOT_OK(ret, "Import provider VMM handle failed, rank=" << options_.rankId
    << " providerRank=" << info.rankId << " device=" << logicDeviceId_ << " size=" << pool.size << " ret=" << ret);
ret = MapProviderVmmPool(handle, pool.size);
if (ret != BM_OK) {
    return ret;
}
const auto va = reinterpret_cast<uint64_t>(localShmBase_) + (info.gva - gvaBase);
ret = HybmVaManager::GetInstance().AddVaInfo({info.gva, 0, va, info.size, HYBM_MEM_TYPE_HOST}, false,
                                             AddressOwnership::Imported);
```


**④ 回收。** [HasVmmPoolRegistrations](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L926) 查找仍存活的 GVM 切片。[拆除入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L326) 先检查这些切片，再进入 [ReleaseProviderVmmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L894)。按已取得的资源依次执行 `HalMemUnmap`、清理导入地址记录、`HalMemRelease`、`HalMemAddressFree`。物理句柄和预留地址各有独立的释放接口，单独解映射不足以回收全部资源。

### 4. hybm_entity_default.cpp · 接收完整描述，告诉服务池的类型

`src/hybm/csrc/entity/hybm_entity_default.cpp` · [修改前 L762](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/entity/hybm_entity_default.cpp#L762) · [修改后 L762](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/entity/hybm_entity_default.cpp#L762)

**之前**，`ImportForSegment` 对 DRAM 条目只读取一个固定长度的数据块。**现在**，先检查读头的返回值，只有当前 segment 是连接型、启用了 VMM 且头部标明是 Provider 切片时，才再读一个 `ProviderVmmInfo`。缺少尾部就记录错误并返回。

[修改前 L762–L763](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/entity/hybm_entity_default.cpp#L762)

```cpp
desc[i].Read(reinterpret_cast<void *>(tmp), UNIFIED_EXCHANGE_SEG_INFO_SIZE);
dramInfos.emplace_back(tmp, UNIFIED_EXCHANGE_SEG_INFO_SIZE);
```

[修改后 L762–L776](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/entity/hybm_entity_default.cpp#L762)

```cpp
auto ret = desc[i].Read(tmp, sizeof(tmp));
if (ret != BM_OK) {
    return ret;
}
auto &data = dramInfos.emplace_back(tmp, sizeof(tmp));
const auto *conn = dynamic_cast<const HybmConnBasedSegment *>(dramSegment_.get());
if (conn != nullptr && conn->UsesProviderVmm() && HybmIsHostProviderSlice(tmp, sizeof(tmp))) {
    ProviderVmmInfo pool;
    ret = desc[i].Read(pool);
    if (ret != BM_OK) {
        BM_LOG_ERROR("Missing A5 provider VMM description, index=" << i << " ret=" << ret);
        return ret;
    }
    data.append(reinterpret_cast<const char *>(&pool), sizeof(pool));
}
```


**为什么不能对所有 DRAM 条目多读一次？** 普通切片没有尾部。无条件多读会把后面的数据当成池描述。也不能只改 segment 的反序列化，因为数据到达 segment 之前就已经由 Entity 分段读取。

另一个改动在 `InitProviderService`。之前只传设备列表和传输配置，现在把 segment 判定的池类型也传入。第三个位置的 0 对应下一节的 `listenPort`，沿用原默认值。

[修改后 L2063–L2064](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/entity/hybm_entity_default.cpp#L2063)

```cpp
const auto *conn = dynamic_cast<const HybmConnBasedSegment *>(dramSegment_.get());
if (!providerServer_->Init({providerDevices, transportOptions, 0, conn != nullptr && conn->UsesProviderVmm()})) {
```


### 5. provider_service.h · 在现有选项里携带池类型

`src/hybm/csrc/transport/common/provider_service.h` · [修改前 L14](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/transport/common/provider_service.h#L14) · [修改后 L14](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/common/provider_service.h#L14)

**之前**，服务选项仅包含设备列表、传输配置和监听端口。**现在**，末尾增加一个默认值为 false 的字段。

[修改后 L14–L19](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/common/provider_service.h#L14)

```cpp
struct ProviderServiceOptions {
    std::vector<uint32_t> userDeviceIds;
    TransportOptions transport;
    uint16_t listenPort{0};
    bool vmmPool{false};
};
```


**为什么传布尔值？** 需要做决定的是管理内存的 segment，真正执行设备授权的是服务中的每张卡。传递已经判定的结果，可以避免传输层再次推断芯片、部署方式和协议组合。没有显式传值的调用保持原有行为。

### 6. urma_provider_control_server.cpp · 把同一决定传给每张卡

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp` · [修改前 L89](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L89) · [修改后 L89](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L89)

**之前**，控制服务逐卡传入池基址和长度。**现在**，循环和失败处理保持原样，每次调用都多传一个 `options_.vmmPool`。

[修改前 L90](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L90)

```cpp
if (!device->RegisterMemory(hostAddr, size)) {
```

[修改后 L90](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L90)

```cpp
if (!device->RegisterMemory(hostAddr, size, options_.vmmPool)) {
```


**为什么每张卡都要收到？** [Entity 注册整池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/entity/hybm_entity_default.cpp#L217) 时只调用一次服务，但设备读写权限按逻辑设备设置。只在第一张卡上授权，不能保证其余设备也能访问这块内存。

### 7. urma_provider_device.h · 明确交给通信层的地址

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h` · [修改前 L25](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L25) · [修改后 L25](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L25)

**之前**，`RegisterMemory` 只有两个参数，`GetMappedHostAddress` 总是返回 `mapped_`。**现在**，增加默认值为 false 的第三个参数。取址时优先用旧路径返回的设备映射，否则用已保存的池地址。

[修改后 L25](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L25)

```cpp
bool RegisterMemory(void *hostAddr, uint64_t size, bool vmmPool = false);
```

[修改前 L44–L47](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L44)

```cpp
uint64_t GetMappedHostAddress() const
{
    return reinterpret_cast<uint64_t>(mapped_);
}
```

[修改后 L44–L47](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L44)

```cpp
uint64_t GetMappedHostAddress() const
{
    return reinterpret_cast<uint64_t>(mapped_ != nullptr ? mapped_ : hostAddr_);
}
```


**为什么保留两个地址？** 文件池通过 `HalHostRegister` 获得 `mapped_`。VMM 路径给原地址授予设备访问权，不会生成这个额外映射。如果仍然只取 `mapped_`，就拿不到有效地址。保留空的 `mapped_` 还让 [Close](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L107) 不会对 VMM 池误调 `HalHostUnregisterEx`。

### 8. urma_provider_device.cpp · 设备授权之后仍要注册整池

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp` · [修改前 L68](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L68) · [修改后 L68](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L68)

**之前**，所有池都经过 `HalHostRegister`。**现在**，VMM 路径对这张卡的 `logicId_` 授予读写权限，普通池仍执行原调用。两条路径最后都执行 `RegisterMappedHostMemory`，将可用地址交给通信层。

[修改后 L67–L86](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L67)

```cpp
hostAddr_ = hostAddr;
if (vmmPool) {
    drv_mem_access_desc access{MEM_ACCESS_TYPE_READWRITE, {logicId_, MEM_DEV_SIDE}, {}};
    const auto ret = DlHalApi::HalMemSetAccess(hostAddr, size, &access, 1);
    if (ret != BM_OK) {
        BM_LOG_ERROR("Grant URMA provider VMM access failed, device=" << logicId_ << " va=" << hostAddr
                                                                    << " size=" << size << " ret=" << ret);
        return false;
    }
} else if (DlHalApi::HalHostRegister(hostAddr, size, HOST_MEM_MAP_DEV, logicId_, &mapped_) != BM_OK) {
    BM_LOG_ERROR("URMA provider device mapping failed, phyId=" << phyId_);
    return false;
}
TransportMemoryRegion mr{};
mr.addr = reinterpret_cast<uint64_t>(hostAddr);
mr.size = size;
mr.flags = REG_MR_FLAG_DRAM;
if (manager_->RegisterMappedHostMemory(mr, GetMappedHostAddress()) != BM_OK) {
    return false;
}
```


**为什么设备授权后还要注册？** 驱动权限决定 NPU 能否访问地址。通信内存区域（MR）注册则把地址、长度等信息交给通信端点。只完成前者，通信层还没有这段内存的注册记录。

#### 对照追踪 Proxy 的显式注册

下面是本次复用的调用链。即使第 2 节的 segment 返回了 `BM_OK`，上层仍有工作要做。

1. [Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/entity/hybm_entity_default.cpp#L374) 先调用 `segment->RegisterMemory`。存在传输管理器且切片尚未注册时，按切片的地址和长度组装 MR，调用 `RegisterMemoryRegion`。失败会回滚切片。
2. [UrmaProxyTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L124) 在设备上下文中转交给设备侧传输管理器。
3. [DeviceUrmaTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1637) 对 DRAM 查询 HVA 对应的 DVA。Provider 的入口可以直接传入设备地址，Proxy 则可以使用第 2 节写入的地址记录。新注册会逐端点调用 `hcommApi_.RegisterMemory`，相同的已有注册可复用引用计数。
4. [HcommApiWrapper](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/src/hybm/csrc/transport/wrapper/hcomm/hcomm_api_wrapper.cpp#L151) 最终调用 `DlHcommApi::HcommMemReg`。这是显式注册缓冲区的路径。单纯导入 Provider 描述不会沿这条路径把整池注册给 Proxy。

### 9. hybm_conn_based_segment_test.cpp · 用断言读懂行为边界

`test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp` · [修改前 L1003](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1003) · [修改后 L684](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L684)

**之前**，`LocalProviderRegistrationIsLimitedToA5Urma` 用 A5 的 SHM 与 URMA 组合验证文件池导入时执行 Host 注册。**现在**，这个组合已经切换到 VMM，所以 [旧用例的正例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1071) 改为仅设置 DEVICE_URMA 位，直接验证原文件映射辅助逻辑。它不代表新增了一种面向用户的部署方式。

新增的 `A5VmmProxyGrantsDeviceAccessOnExplicitRegistration` 模拟驱动返回值，先导入两次，再注册一个池内页，最后尝试移除池。

[修改后 L731–L747](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L731)

```cpp
ASSERT_EQ(segment.Import({description}, nullptr, HYBM_IMPORT_RANK_INVALID, kinds), BM_OK);
EXPECT_EQ(kinds[0], ImportEntryKind::ProviderPool);
EXPECT_FALSE(segment.proxyVmmDeviceAccess_);
EXPECT_EQ(HybmVaManager::GetInstance().TransformVa(info.gva, HVM_GVA, HVM_HVA), poolVa);
EXPECT_EQ(HybmVaManager::GetInstance().TransformVa(info.gva, HVM_GVA, HVM_DVA), 0U);
EXPECT_EQ(segment.Import({description}, nullptr, HYBM_IMPORT_RANK_INVALID, kinds), BM_OK);

MemSlicePtr slice;
const auto bufferVa = poolVa + SMALL_PAGE_SIZE;
const auto *buffer = reinterpret_cast<const void *>(bufferVa);
ASSERT_EQ(segment.RegisterMemory(buffer, SMALL_PAGE_SIZE, slice), BM_OK);
EXPECT_TRUE(segment.proxyVmmDeviceAccess_);
EXPECT_EQ(HybmVaManager::GetInstance().TransformVa(bufferVa, HVM_HVA, HVM_DVA), bufferVa);
EXPECT_EQ(segment.RemoveImported({info.rankId}), BM_ERROR);
ASSERT_EQ(segment.ReleaseSliceMemory(slice), BM_OK);
EXPECT_EQ(segment.RemoveImported({info.rankId}), BM_OK);
EXPECT_FALSE(HybmVaManager::GetInstance().FindAllocByVa(info.gva, HVM_GVA).second);
```


| 观察点 | 断言说明 |
| --- | --- |
| 导入完成 | GVA 可转 HVA，转 DVA 得到 0，设备授权标志仍为假 |
| 重复导入 | 同一句柄只执行一次导入、地址预留和映射 |
| 显式注册 | 设备授权标志变为真，缓冲区的 HVA 与 DVA 数值相同 |
| 尝试提前拆池 | 有注册时移除失败，释放切片后移除成功，原地址记录被清理 |
| 驱动调用次数 | [模拟调用约束](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ec841b8d3b82e51203cac7550248181083564573/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L713) 要求两次 SetAccess，分别对应 Host 和设备授权。旧的 Host 注册与反注册均不应调用 |

**验证范围。** 这个用例直接调用 segment，覆盖地址管理与释放顺序，没有执行上层真实的 Hcomm 端点注册。本文按提交逐行核对，未重新构建或运行该提交。此前 A2 的 Device RDMA 测试不满足第 1 节的入口条件，不能用来证明 A5 VMM 和 URMA 数据传输正确。

---

Copyright (c) Huawei Technologies Co., Ltd. 2025–2026. All rights reserved. 源码节选来自 Ascend/memfabric_hybrid 及其对应 fork，沿用原文件的版权声明和 [Mulan PSL v2 许可证](https://license.coscl.org.cn/MulanPSL2)。
