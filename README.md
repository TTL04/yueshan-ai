# 悦膳 · AI 后厨品控与经营管理平台 — 黑客松作品集

> 本作品集为 NVIDIA DGX Spark 黑客松参赛项目的整理归档，供招聘方（HR / 技术面试官）快速了解项目全貌。

---

## 一、快速入口（三样核心交付物）

| 交付物 | 说明 | 位置 |
|--------|------|------|
| 🖥️ **在线演示（成品网页还原）** | 悦膳系统界面还原，双击即可模拟操作质检流程，**无需安装任何环境** | `demo/app/index.html` |
| 💻 **源代码（GitHub 就绪仓库）** | Streamlit 完整源码，已配好 README / LICENSE / .gitignore / requirements.txt，**可直接 push 到 GitHub** | `02-源代码/linene-github/` |
| 📄 **作品展示首页** | 项目介绍页（项目简介、亮点、架构、技术栈） | 根目录 `index.html` |

> 💡 **源码包说明**：`02-源代码/linene-github/` 是一个独立、干净的 Git 仓库形态——内含完整的 README、MIT LICENSE、`.gitignore`（已排除 .env 密钥、缓存、本地数据库）和 `requirements.txt`。交给任何人，`git init && git add . && git push` 即可直接上线 GitHub，无需再做清理。

其他补充材料：

| 想了解什么 | 看这里 |
|-----------|--------|
| 📄 项目详细介绍 | `04-项目文档/项目交付文档/项目说明文档.md` |
| ✍️ 开发历程 | `05-开发过程/悦膳-十日谈征文.md` |

---

## 二、项目简介

**悦膳** 是 FoodGenesis 多智能体餐饮平台的旗舰应用，面向餐饮后厨的 **AI 多模态菜品质检与经营分析系统**。

商家上传菜品照片，系统自动识别菜名、对照已建档标准完成 **六维质量评分**，并按缺陷严重程度执行「**正常放行 / 调整后放行 / 拦截退回**」**三级智能分流**。质检记录写入本地数据库，进一步聚合生成经营日报与后厨整改卡。

**核心差异化**：不是「一个大模型硬打分」，而是多智能体协同 + 「模型观察、程序判断」的事实核验机制，配合本地算力（NVIDIA DGX Spark）实现数据不出网。

---

## 三、技术要点

- **赛事平台**：NVIDIA DGX Spark（Grace Blackwell 架构，128GB 统一内存）
- **多智能体架构**：编排层（Orchestrator）调度视觉质检 Agent、经营日报 Agent、整改卡 Agent
- **大模型**：
  - NVIDIA Omni / Nemotron Nano Omni（多模态质检）
  - NVIDIA Nemotron（文本 · 经营日报）
  - 阶跃星辰 StepFun step-image-edit-2（整改卡背景图）
- **推理优化**：NVIDIA NIM 服务、TensorRT / TensorRT-LLM 加速、NVFP4 / 4bit 量化
- **应用栈**：Python 3.12 · Streamlit 1.59 · OpenAI SDK · SQLite · OpenCV / Pillow

---

## 四、目录结构

```
悦膳-FoodGenesis黑客松作品集/
├── index.html                 # ★ 作品展示首页（双击浏览器打开）
├── README.md                  # 本说明文档
├── demo/
│   ├── index.html             #   演示入口（短链，自动进入）
│   └── app/                   # ★ 在线演示（悦膳系统交互界面还原）
│       ├── index.html         #   还原登录/质检/建档/看板四大界面
│       └── img/               #   菜品质检示例图（网页用）
├── 02-源代码/
│   └── linene-github/         # 干净发布副本（主应用 + 质检/编排/报告模块）
├── 03-演示材料/
│   ├── 封面插图.jpg
│   └── 菜品质检示例/          # 五道菜 good/bad 对比图（web/ 为网页压缩版）
├── 04-项目文档/
│   ├── 项目交付文档/          # 项目说明、技术栈说明、部署说明
│   ├── FoodGenesis_方案V2.md
│   ├── FoodGenesis 餐饮品牌创世 Agent _V3.md
│   └── FoodGenesis Pro —— 商务饭店多模态品控与经....pdf
└── 05-开发过程/
    ├── 悦膳-十日谈征文.md      # 十天开发全记录
    └── restaurant-inspector/   # 早期原型版本（含今日任务记录）
```

---

## 五、如何运行（可选）

完整环境部署见 `04-项目文档/项目交付文档/部署说明.md`。简要流程：

```bash
cd 02-源代码/linene-github
pip install -r requirements.txt
# 配置 .env（参考 .env.example）
streamlit run app.py --server.port 30710
```

> 注意：项目依赖本地部署的 NVIDIA NIM 模型服务（Omni :30700 / Nemotron :30701），完整运行需具备 DGX Spark 或兼容的本地算力环境。演示账号为硬编码测试账号（admin / 123456），仅用于 Demo。

---

## 六、关于本项目

- **项目周期**：10 天（黑客松）
- **成果状态**：完整可演示的原型系统，通过 good / minor / bad 三组 15 张图回归测试
- **设计亮点**：事实核验替代自由评分、三态分流、新菜动态建档、本地隐私闭环
