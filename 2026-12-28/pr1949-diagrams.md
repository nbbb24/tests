# PR #1949  流程图集

[20 张横版图 PDF](./pr1949-diagrams.pdf)　·　[图解、案例与源码讲义](./pr1949-lecture.md)　·　[完整 PDF](./pr1949-lecture.pdf)

以 X2 向远端 P1 写 4 KiB 为主线。P0、P1 提供内存池，X2、X3 使用内存池。P0 与 X2 在节点 A，P1 与 X3 在节点 B。字母后的数字是 rank。

横向管道从左向右读，泳道图按编号从上向下读，折返箭头表示本地动作。示例编号、地址和时刻用于推演。


<a id="figures"></a>

## 图集目录

- **从创建到入组**
  - [图 01　同一笔远端写，改动落在哪四步？](#f01)
  - [图 02　两套 Compose 分别在哪条路径上？](#f02)
  - [图 03　建池前先定角色，建池后再导出](#f03)
  - [图 04　旧版的四帧私有握手发生在哪一步？](#f04)
  - [图 05　PR 版入组，为什么 JOIN 成功还不能写？](#f05)

- **选卡与资源准备**
  - [图 06　把两条有向链路画成两行状态机](#f06)
  - [图 07　ADD 为何分两次导入？](#f07)
  - [图 08　同号、取模和首卡，分别何时生效？](#f08)
  - [图 09　同一块共享池，为什么要注册两次？](#f09)
  - [图 10　准备资源与确认就绪之间还有哪些步骤？](#f10)

- **拷贝与完成**
  - [图 11　X2 写 P1 的 4 KiB，数据究竟经过谁？](#f11)
  - [图 12　一次批量调用，怎样拆成不同的传输？](#f12)
  - [图 13　同机已经连上 URMA，这次一定走它吗？](#f13)
  - [图 14　P0 主动写 P1，旧客户端去了哪里？](#f14)
  - [图 15　同步 API 返回错误，设备上还可能有任务吗？](#f15)

- **退组与销毁**
  - [图 16　退组时，谁来证明远端已经停手？](#f16)
  - [图 17　P1 退组，一条 REMOVE 怎样往返？](#f17)
  - [图 18　REMOVE 与业务写并发，谁先拿到锁？](#f18)
  - [图 19　超时之后，迟到的 ACK 还有用吗？](#f19)
  - [图 20　LEAVE 成功后，哪一步才允许释放共享池？](#f20)

---

<a id="f01"></a>

## 图 01　同一笔远端写，改动落在哪四步？

![图 01　同一笔远端写，改动落在哪四步？](./pr1949-diagrams/01-overview.svg)

[打开矢量图](./pr1949-diagrams/01-overview.svg)　·　[查看逐步推演](./pr1949-lecture.md#n01)　·　[回到图集目录](#figures)

---

<a id="f02"></a>

## 图 02　两套 Compose 分别在哪条路径上？

![图 02　两套 Compose 分别在哪条路径上？](./pr1949-diagrams/02-layers.svg)

[打开矢量图](./pr1949-diagrams/02-layers.svg)　·　[查看逐步推演](./pr1949-lecture.md#n02)　·　[回到图集目录](#figures)

---

<a id="f03"></a>

## 图 03　建池前先定角色，建池后再导出

![图 03　建池前先定角色，建池后再导出](./pr1949-diagrams/03-create.svg)

[打开矢量图](./pr1949-diagrams/03-create.svg)　·　[查看逐步推演](./pr1949-lecture.md#n03)　·　[回到图集目录](#figures)

---

<a id="f04"></a>

## 图 04　旧版的四帧私有握手发生在哪一步？

![图 04　旧版的四帧私有握手发生在哪一步？](./pr1949-diagrams/04-old-handshake.svg)

[打开矢量图](./pr1949-diagrams/04-old-handshake.svg)　·　[查看逐步推演](./pr1949-lecture.md#n04)　·　[回到图集目录](#figures)

---

<a id="f05"></a>

## 图 05　PR 版入组，为什么 JOIN 成功还不能写？

![图 05　PR 版入组，为什么 JOIN 成功还不能写？](./pr1949-diagrams/05-join.svg)

[打开矢量图](./pr1949-diagrams/05-join.svg)　·　[查看逐步推演](./pr1949-lecture.md#n05)　·　[回到图集目录](#figures)

---

<a id="f06"></a>

## 图 06　把两条有向链路画成两行状态机

![图 06　把两条有向链路画成两行状态机](./pr1949-diagrams/06-link-state.svg)

[打开矢量图](./pr1949-diagrams/06-link-state.svg)　·　[查看逐步推演](./pr1949-lecture.md#n06)　·　[回到图集目录](#figures)

---

<a id="f07"></a>

## 图 07　ADD 为何分两次导入？

![图 07　ADD 为何分两次导入？](./pr1949-diagrams/07-add.svg)

[打开矢量图](./pr1949-diagrams/07-add.svg)　·　[查看逐步推演](./pr1949-lecture.md#n07)　·　[回到图集目录](#figures)

---

<a id="f08"></a>

## 图 08　同号、取模和首卡，分别何时生效？

![图 08　同号、取模和首卡，分别何时生效？](./pr1949-diagrams/08-card-choice.svg)

[打开矢量图](./pr1949-diagrams/08-card-choice.svg)　·　[查看逐步推演](./pr1949-lecture.md#n08)　·　[回到图集目录](#figures)

---

<a id="f09"></a>

## 图 09　同一块共享池，为什么要注册两次？

![图 09　同一块共享池，为什么要注册两次？](./pr1949-diagrams/09-mr.svg)

[打开矢量图](./pr1949-diagrams/09-mr.svg)　·　[查看逐步推演](./pr1949-lecture.md#n09)　·　[回到图集目录](#figures)

---

<a id="f10"></a>

## 图 10　准备资源与确认就绪之间还有哪些步骤？

![图 10　准备资源与确认就绪之间还有哪些步骤？](./pr1949-diagrams/10-prepare.svg)

[打开矢量图](./pr1949-diagrams/10-prepare.svg)　·　[查看逐步推演](./pr1949-lecture.md#n10)　·　[回到图集目录](#figures)

---

<a id="f11"></a>

## 图 11　X2 写 P1 的 4 KiB，数据究竟经过谁？

![图 11　X2 写 P1 的 4 KiB，数据究竟经过谁？](./pr1949-diagrams/11-write.svg)

[打开矢量图](./pr1949-diagrams/11-write.svg)　·　[查看逐步推演](./pr1949-lecture.md#n11)　·　[回到图集目录](#figures)

---

<a id="f12"></a>

## 图 12　一次批量调用，怎样拆成不同的传输？

![图 12　一次批量调用，怎样拆成不同的传输？](./pr1949-diagrams/12-batch.svg)

[打开矢量图](./pr1949-diagrams/12-batch.svg)　·　[查看逐步推演](./pr1949-lecture.md#n12)　·　[回到图集目录](#figures)

---

<a id="f13"></a>

## 图 13　同机已经连上 URMA，这次一定走它吗？

![图 13　同机已经连上 URMA，这次一定走它吗？](./pr1949-diagrams/13-local.svg)

[打开矢量图](./pr1949-diagrams/13-local.svg)　·　[查看逐步推演](./pr1949-lecture.md#n13)　·　[回到图集目录](#figures)

---

<a id="f14"></a>

## 图 14　P0 主动写 P1，旧客户端去了哪里？

![图 14　P0 主动写 P1，旧客户端去了哪里？](./pr1949-diagrams/14-g2g.svg)

[打开矢量图](./pr1949-diagrams/14-g2g.svg)　·　[查看逐步推演](./pr1949-lecture.md#n14)　·　[回到图集目录](#figures)

---

<a id="f15"></a>

## 图 15　同步 API 返回错误，设备上还可能有任务吗？

![图 15　同步 API 返回错误，设备上还可能有任务吗？](./pr1949-diagrams/15-pending.svg)

[打开矢量图](./pr1949-diagrams/15-pending.svg)　·　[查看逐步推演](./pr1949-lecture.md#n15)　·　[回到图集目录](#figures)

---

<a id="f16"></a>

## 图 16　退组时，谁来证明远端已经停手？

![图 16　退组时，谁来证明远端已经停手？](./pr1949-diagrams/16-leave-compare.svg)

[打开矢量图](./pr1949-diagrams/16-leave-compare.svg)　·　[查看逐步推演](./pr1949-lecture.md#n16)　·　[回到图集目录](#figures)

---

<a id="f17"></a>

## 图 17　P1 退组，一条 REMOVE 怎样往返？

![图 17　P1 退组，一条 REMOVE 怎样往返？](./pr1949-diagrams/17-remove.svg)

[打开矢量图](./pr1949-diagrams/17-remove.svg)　·　[查看逐步推演](./pr1949-lecture.md#n17)　·　[回到图集目录](#figures)

---

<a id="f18"></a>

## 图 18　REMOVE 与业务写并发，谁先拿到锁？

![图 18　REMOVE 与业务写并发，谁先拿到锁？](./pr1949-diagrams/18-drain-race.svg)

[打开矢量图](./pr1949-diagrams/18-drain-race.svg)　·　[查看逐步推演](./pr1949-lecture.md#n18)　·　[回到图集目录](#figures)

---

<a id="f19"></a>

## 图 19　超时之后，迟到的 ACK 还有用吗？

![图 19　超时之后，迟到的 ACK 还有用吗？](./pr1949-diagrams/19-late-ack.svg)

[打开矢量图](./pr1949-diagrams/19-late-ack.svg)　·　[查看逐步推演](./pr1949-lecture.md#n19)　·　[回到图集目录](#figures)

---

<a id="f20"></a>

## 图 20　LEAVE 成功后，哪一步才允许释放共享池？

![图 20　LEAVE 成功后，哪一步才允许释放共享池？](./pr1949-diagrams/20-teardown.svg)

[打开矢量图](./pr1949-diagrams/20-teardown.svg)　·　[查看逐步推演](./pr1949-lecture.md#n20)　·　[回到图集目录](#figures)
