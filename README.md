# 基于散列表的海量物联网设备信息检索系统

Hash-based IoT Device Lookup System

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![pytest](https://img.shields.io/badge/pytest-8.x%20%7C%209.x-yellow?logo=pytest)](https://docs.pytest.org/)
[![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-lightgrey)](#快速开始)
[![GUI](https://img.shields.io/badge/GUI-Tkinter-orange)](#图形界面)

课程设计项目。用散列表存物联网设备信息，支持插入、查找、删除和 CSV 批量导入。冲突处理有拉链法，以及开放寻址里的线性探测、二次探测、双重散列。带终端和 Tk 图形界面，`experiments/` 里有可复现的性能实验。

## 项目简介

设备以编号为主键。除了按编号查找，也可以按名称、区域、类型组合检索。

图形界面把同一份数据同步到两张表：左侧固定拉链法，右侧可选 linear / quadratic / double。两边能看到冲突路径、装填情况和逐步探测地址。

仓库：<https://github.com/Cahido137/hash_based_device_system>

## 能做什么

- 冲突策略：拉链法；开放寻址的线性探测、二次探测、双重散列
- 散列函数：除留余数（remainder）、数字折叠（folding）
- 可选按装填因子 `grow_at` 自动扩容；固定容量时，批量导入装不下会抬高目标容量
- 开放寻址删除用 tombstone，探测链不断
- CSV：编号与字段都相同则警告并跳过该行；编号相同字段不同则整批回滚并给出字段对比
- 已跟踪的 CSV 保存前校验内容摘要，外部改过不会被静默覆盖
- 终端 REPL 与 Tk 双表界面（可视化、逐步演示、冲突指标）
- `experiments/` 下的基准与扩容计时脚本

## 模块

```
device_system/
  model.py            设备模型 Device / Status
  hashing.py          散列函数
  table.py            散列表抽象、访问 Trace、扩容
  chaining.py         拉链法
  probing.py          开放寻址三策略与删除标记
  service.py          业务服务、属性索引、导入冲突校验
  csv_store.py        CSV 解析、内容摘要、进程间锁与原子保存
  config.py           策略注册与 make_table
  gui_controller.py   双表控制器 DualHashController、DemoStep
  gui.py              Tk 图形界面
  cli.py              终端交互
  benchmark.py        性能对比实验
  growth_benchmark.py 扩容插入对比实验
```

调用链：`GUI/CLI` → `DualHashController` / `DeviceService` → `HashTable` → CSV 或内存索引。

## 快速开始

### 环境

- Python 3.10+（本机项目虚拟环境实测 3.15.2，Tk 9.1）
- 运行依赖：标准库 + Tkinter；测试另装 pytest

```bash
cd hash_based_device_system
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

### 图形界面

```bash
python -m device_system.gui
python -m device_system.gui --capacity 16 --hash remainder
python -m device_system --gui --capacity 16
```

可用 `--capacity` 设置初始容量，用 `--hash remainder` 或 `--hash folding` 选择散列函数。加上 `--grow-at 0.75` 可开启自动扩容，阈值范围为 (0, 1]。

### 终端

```bash
python -m device_system --strategy chain --capacity 128
python -m device_system --strategy linear --hash folding --grow-at 0.75
```

终端支持 `help`、`add`、`update`、`find`、`delete`、`import`、`load`、`save`、`search`、`table`、`config` 和 `quit`。在提示符下可运行以下命令。

```text
import experiments/sample-import.csv
table
search
```

`import` 追加设备，`load` 用文件内容替换当前工作区。退出前用 `save` 保存，图形界面可在「设备管理」页导出 CSV。路径含空格时加双引号。

## 测试

```bash
python -m pytest -q
```

### 性能实验

```bash
python -m device_system.benchmark
python -m device_system.growth_benchmark
```

实验会先校验全部参数组合，再向标准输出写入 CSV。默认包含二次探测，容量须为 2 的幂。若要测试容量 10，可运行 `python -m device_system.benchmark --capacities 10 --strategies chain linear double`。归档数据及分析见 [实验说明](experiments/analysis.md)。

## 散列表策略

| 策略键 | 含义 | 说明 |
|---|---|---|
| `chain` | 拉链法 | 同址链表；GUI 左侧固定 |
| `linear` | 线性探测 | 开放寻址默认右侧策略 |
| `quadratic` | 二次探测 | 三角数偏移；表容量必须是 2 的幂（8、16、32…） |
| `double` | 双重散列 | 第二散列决定步长，并与容量互素 |

构建页的「冲突处理策略」下拉只改右侧表。切换二次探测前可先将容量改为 16。配置失败时，容量、散列函数与策略控件会恢复到当前生效的值。

开放寻址删除设备后通常保留删除标记，后续查找可继续探测。删除标记达到容量的四分之一（向上取整，至少 2 个）时，系统按原容量重建表，现存设备的槽位可能变化。删除最后一台设备会清空所有标记。

开启自动扩容后容量按实现倍增，二次探测倍增后仍是 2 的幂。界面上的公式标签（如 `h(k) = k mod 16`）跟实际容量更新。

### 操作动画和滚动

在构建页查找或插入设备后，上方两个散列表会自动播放，并各自滚动到当前访问的地址。较长的链表也会横向跟随正在比较的节点。双表上方可暂停、重播或前后单步；插入触发扩容时会显示容量变化和迁移地址。

把鼠标移到页面或表格上即可滚动。内层内容滚到头或底后，继续同向滚动会带动整页。表格可用 Shift + 滚轮横向查看。

## CSV 导入

表头字段（顺序不限，允许 UTF-8 BOM）：

```text
id,name,region,device_type,status
```

`status`：`online` / `offline` / `unknown` / `error`。

冲突规则：

1. 编号已存在且五字段完全相同：记警告，跳过该行，其余继续，导入仍成功
2. 编号已存在但字段不同：报错（含行号与字段对比），整批不写入
3. 固定容量且设备数超过表长：导入路径先抬高目标容量

### 多个会话使用同一文件

终端和图形界面会记录成功导入、加载或保存的 CSV 内容摘要。再次保存时，程序在进程间锁内校验摘要并替换文件。若文件已被修改或删除，保存会中止，内存中的设备仍然保留。先换一个文件名另存，再核对两份数据。Windows 会在保存目录保留 `.hash-device.lock`，供各会话协调写入。其他编辑器不受此锁约束。

### 示例文件

- `experiments/sample-import.csv`
- [30 台设备演示数据](experiments/测试设备-30台.csv) 含中文、带逗号的名称和同初址编号
- `experiments/sample-import-100.csv`
- `experiments/sample-import-dup-same.csv`
- `experiments/sample-import-dup-diff.csv`

## 图形界面

- 构建页：双栏可视化，查找 / 插入 / 删除，批量导入，应用配置
- 逐步演示：最近一次查找或插入在两侧走过的地址
- 冲突指标：同初址额外冲突与开放寻址首探冲突分列统计
- 设备管理、设备检索、性能分析：多页，整页可滚；表画布支持滚轮和触控板
- 默认容量 10：`python -m device_system.gui --capacity 10`；二次探测建议用 16

自动扩容阈值目前靠启动参数 `--grow-at`，界面里没有单独开关。

现场演示的启动命令、操作顺序和预期结果见 [题目二答辩演示](experiments/defense-demo.md)。

## 测试覆盖范围

| 套件 | 内容 |
|---|---|
| `tests/test_model.py` | 设备字段校验 |
| `tests/test_chaining.py` / `test_probing.py` | 核心表、删除、扩容 |
| `tests/test_csv.py` / `test_integration.py` | 导入、回滚、持久化 |
| `tests/test_cli.py` | 终端会话、错误恢复及多进程保存冲突 |
| `tests/test_gui.py` | 双表控制器、GUI 冒烟、滚动、策略与演示 |
| `tests/test_benchmark.py` | 实验入口 |

完整测试需要可显示 Tk 窗口的桌面环境。以本次运行 `python -m pytest -q` 的实际输出为准。

## 分工

| 姓名 | 职责 |
|---|---|
| 蔡航冬 | 设备模型、管理服务、持久化；Owner 审查与本地集成 |
| 李宁远 | 散列函数、拉链法及其扩容 |
| 叶舒凡 | 开放地址法、删除标记及其扩容 |
| 姚昱丞 | 终端与图形界面 |
| 匡妍淘 | 测试数据、性能实验与分析、回归测试 |

## 目录

```text
.
├── device_system/            # 源码包
├── packaging/                # PyInstaller 入口与 spec
├── tests/                    # pytest
├── experiments/              # 样本数据、基准 CSV、分析说明
├── requirements-dev.txt      # 开发依赖（pytest）
├── requirements-release.txt  # 打包依赖（pyinstaller）
└── pytest.ini
```
