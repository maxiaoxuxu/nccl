# 算法与协议的数据切分

本页原内容已移入[新章节](13-host-device-data-split.md#algorithm-protocol-matrix)。可按原小节跳转。

<a id="1-先分清三个层次"></a>

[1. 先分清三个层次](13-host-device-data-split.md#terms)

<a id="变量名随算法变化不能用一套自造名称替代"></a>

[变量名随算法变化：不能用一套自造名称替代](13-host-device-data-split.md#device-variables)

<a id="2-完整常规算法与协议组合表"></a>

[2. 完整常规算法与协议组合表](13-host-device-data-split.md#algorithm-protocol-matrix)

<a id="3-三种协议怎样影响数据块和数据片"></a>

[3. 三种协议怎样影响数据块和数据片](13-host-device-data-split.md#protocol-capacity)

<a id="31-每种操作的连接进度步数"></a>

[3.1 每种操作的连接进度步数](13-host-device-data-split.md#connection-steps)

<a id="4-环形算法ring15-种组合的地址区别"></a>

[4. 环形算法（Ring）：15 种组合的地址区别](13-host-device-data-split.md#ring-data-layout)

<a id="41-同一份全归约输入使用三种协议"></a>

[4.1 同一份全归约输入使用三种协议](13-host-device-data-split.md#ring-same-input)

<a id="42-四种其他环形操作的地址实例"></a>

[4.2 四种其他环形操作的地址实例](02-ring.md#rank-addresses)

<a id="5-树形算法tree全归约的三种协议"></a>

[5. 树形算法（Tree）：全归约的三种协议](13-host-device-data-split.md#tree-data-layout)

<a id="6-集合网络直连算法collnetdirect三种操作仅普通协议"></a>

[6. 集合网络直连算法（CollNetDirect）：三种操作，仅普通协议](13-host-device-data-split.md#collnet-direct-data-layout)

<a id="7-集合网络链式算法collnetchain全归约仅普通协议"></a>

[7. 集合网络链式算法（CollNetChain）：全归约，仅普通协议](13-host-device-data-split.md#collnet-chain-data-layout)

<a id="8-nvlink-交换机集合通信算法nvls三种操作仅普通协议"></a>

[8. NVLink 交换机集合通信算法（NVLS）：三种操作，仅普通协议](13-host-device-data-split.md#nvls-data-layout)

<a id="9-nvlink-交换机与树形结合算法nvlstree全归约仅普通协议"></a>

[9. NVLink 交换机与树形结合算法（NVLSTree）：全归约，仅普通协议](13-host-device-data-split.md#nvls-tree-data-layout)

<a id="10-并行聚合树算法patparallel-aggregated-trees两种操作仅普通协议"></a>

[10. 并行聚合树算法（PAT，Parallel Aggregated Trees）：两种操作，仅普通协议](13-host-device-data-split.md#pat-data-layout)

<a id="11-另外必须单独列出的特殊路径"></a>

[11. 另外必须单独列出的特殊路径](13-host-device-data-split.md#other-paths)

<a id="12-核对范围"></a>

[12. 核对范围](13-host-device-data-split.md#verification-scope)
