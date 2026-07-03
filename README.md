# IFC → USD 交互式转换器 v7.1

将 IFC 建筑模型转换为 USD（Universal Scene Description）格式，支持 **NVIDIA Isaac Sim** 物理属性。

---

## 📦 环境要求

| 依赖 | 用途 | 安装 |
|------|------|------|
| Python 3.8+ | 运行环境 | — |
| [ifcopenshell](https://blenderbim.org/docs-python/ifcopenshell-python.html) | 解析 IFC 文件 | `pip install ifcopenshell` |
| [pxr (USD)](https://github.com/PixarAnimationStudios/OpenUSD) | 生成 USD 文件 | `pip install usd-core` 或通过 Isaac Sim 内置环境 |
| [Flask](https://flask.palletsprojects.com/) | Web UI 后端 | `pip install flask` |

> **提示**: 在 Isaac Sim 内置的 Python 环境中，pxr 已预装，只需要 `pip install ifcopenshell flask` 即可。

---

## 🚀 快速开始（Web 交互界面）

### 1. 启动服务

```bash
cd web_app
python app.py
```

终端输出：
```
 * Running on http://0.0.0.0:5000
```

### 2. 浏览器打开

访问 [http://localhost:5000](http://localhost:5000)

### 3. 操作流程

```
上传 IFC  →  查看元素清单  →  逐类型配置属性  →  一键转换  →  下载 USD
```

#### 步骤详解

**① 上传文件**
- 拖拽 `.ifc` 文件到上传区域，或点击选择文件
- 系统自动解析 IFC，按 IFC 继承树动态分组（建筑结构、机电管线、家具设备等类别）
- 列出所有可转换的元素类型及数量

**② 3D 可视化预览**
- 上传完成后自动生成基于 Three.js 的 3D 预览
- 支持鼠标拖拽旋转/平移/缩放，俯视/正视/三维视角切换
- 按类别/类型过滤显示，点击元素可查看详情（ID、名称、楼层、材质、尺寸）
- 预览图例高亮显示各类型分布

**③ 配置物理属性**

每种 IFC 类型可独立配置以下参数：

| 参数 | 说明 | 示例值 |
|------|------|--------|
| **材质类型** | 用于物理材质预设和密度默认值 | concrete, steel, wood, glass… |
| **物理类型** | 刚体行为分类 | static（静态）/ dynamic（动态）/ kinematic（运动学）/ attached（附着）/ none（无） |
| **密度** | 质量计算 = 体积 × 密度 | 2400 kg/m³（混凝土） |
| **静摩擦** | 物理材质静摩擦系数 μₛ | 0.5–2.0 |
| **动摩擦** | 物理材质动摩擦系数 μₖ | 0.3–1.5 |
| **回弹** | 物理材质恢复系数 e | 0.0–0.5 |
| **碰撞近似** | 碰撞网格简化方式 | convexDecomposition / convexHull / boundingSphere… |

> **批量操作**: 页面底部有「应用到所有」按钮，可一次性设置全部类型的碰撞近似、物理类型或材质。

**④ 开始转换**
- 点击「开始转换」，等待处理完成
- 转换完成后显示统计摘要（转换数量、物理类型分布、耗时等）

**⑤ 下载结果**
- 点击「下载 USD 文件」获取 `.usd` 文件
- 可直接导入 NVIDIA Isaac Sim 使用

---

## ⚙️ 命令行模式

如果不需要交互配置，也可以用原命令行方式直接转换：

```bash
python -m ifc_to_usd input.ifc -o output.usd
```

### 命令行参数

| 参数 | 说明 |
|------|------|
| `ifc_file` | 输入 .ifc 文件（必填） |
| `-o, --output` | 输出 .usd / .usda / .usdc 文件路径 |
| `--no-physics` | 不添加物理属性 |
| `--physics-mode` | 物理模式: mixed / all_static / all_dynamic |
| `--collision` | 碰撞近似方式 |
| `--no-ground` | 不生成地面 |
| `--no-materials` | 不生成视觉材质 |
| `--no-semantics` | 不添加语义标签 |
| `--collision-groups` | 按类型生成碰撞组 |
| `--up-axis` | 坐标轴: Y / Z |
| `--config` | JSON 策略文件路径（可包含 converter 配置和/或 user_overrides） |
| `--dump-ifc-profile` | 将 IFC 类型/材质/属性分布写入 JSON 文件 |
| `-q, --quiet` | 静默模式，减少日志输出 |

---

## 🎨 颜色说明

**颜色完全从 IFC 文件提取，没有任何预设颜色。**

提取优先级：
1. **几何体材质颜色** — ifcopenshell 序列化时自带的 diffuse color（最高优先级）
2. **IfcSurfaceStyle** — 直接从 IFC 解析 `IfcSurfaceStyleRendering.SurfaceColour`（IfcColourRgb）
3. **中性灰 (0.7, 0.7, 0.7)** — 仅当 IFC 未定义任何颜色时作为兜底

透明度从 `IfcSurfaceStyleRendering.Transparency` 提取。

---

## 📁 项目结构

```
opengo/
├── ifc_to_usd/               # 核心转换库
│   ├── __init__.py           # 模块入口，导出主要类
│   ├── __main__.py           # CLI 入口
│   ├── config.py             # 配置数据（类型映射、密度表、物理预设、别名表）
│   ├── converter.py          # 转换核心逻辑（2100+ 行）
│   ├── datatypes.py          # 数据结构（ConversionStats, MaterialInfo）
│   └── ifc_index.py          # IFC 索引引擎（类型分组、材质解析、元数据提取）
├── web_app/                  # Web 交互界面
│   ├── app.py                # Flask 后端（支持动态分类、3D 预览、转换调度）
│   ├── templates/
│   │   └── index.html        # 前端页面（Three.js 3D 预览、配置表格）
│   ├── uploads/              # 上传文件临时目录（已 gitignore）
│   └── output/               # 转换结果目录（运行时创建）
└── README.md
```

---

## 🔧 技术要点

- **IFC 索引引擎** (`ifc_index.py`): 扫描全部 `IfcProduct`，按 IFC 继承树动态分组建索引，缓存材质、颜色、楼层、密度等信息，供转换器和 Web UI 共享使用
- **颜色提取**: `_build_ifc_color_map()` 扫描全部 `IfcSurfaceStyle` 实体，按名称匹配颜色
- **物理分类**: 支持用户覆盖，优先级：用户配置 > IFC 类型映射 > 关键字匹配 > 结构关系推断。新增 `freestanding` 关键词（如 chair, table, box）自动映射为 `dynamic_free`
- **材质别名匹配**: 60+ 别名覆盖混凝土、钢材、木材、玻璃、塑料等常见建材，支持 IFC 材料名模糊匹配
- **质量估算**: 三角网格体积 × 密度（可配置），带 min/max 限制；支持从 IFC PropertySet 读取声明密度
- **材质来源追踪**: 每个元素记录材质来源（geometry / ifc_style / ifc_association / fallback 等），便于调试
- **场景结构**: `/World/{IFCType}/{Element}` — 每个元素包含 Visual（Mesh）和 Collision（Mesh + CollisionAPI）子级
- **PhysX 扩展**: 如运行在 Isaac Sim 环境中，自动附加 PhysX 场景参数（GPU 动力学、求解器类型、碰撞栈大小）
- **3D 预览**: 基于 Three.js 的浏览器端 WebGL 预览，支持 Orbit 式操控、按类别/类型过滤、元素级选取与高亮
