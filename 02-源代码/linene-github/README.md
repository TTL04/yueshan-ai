# 悦膳 - AI 后厨品控与经营管理平台

悦膳是一套面向餐饮后厨的 AI 菜品质检与经营分析原型系统。系统支持上传菜品照片，自动识别菜品、对照建档标准完成多维评分，并根据缺陷严重程度执行正常放行、调整后放行或拦截退回。质检记录会写入 SQLite 数据库，可进一步生成经营日报和后厨整改卡。

## 核心功能

- **批量菜品质检**：一次上传多张菜品图片，自动识别菜名并依次检测。
- **六维质量评分**：检查主体、配菜/围边、小料、汤汁/酱汁、摆盘和清洁度。
- **三级智能分流**：
  - 正常放行：出品符合标准，直接上桌并计入销售。
  - 调整后放行：主体合格，仅有可现场修复的轻微问题；提示服务员整改，不计损耗。
  - 拦截退回：主体破损、明显污染、严重焦糊等问题；计入损耗并触发警报。
- **新菜智能建档**：上传合格标准图，AI 生成可编辑的菜品组成、出品要求和硬性拦截规则。
- **经营管理看板**：聚合质检、销售和损耗数据，生成经营日报及后厨整改建议。
- **可见事实复核**：AI 负责识别图片中的实际食材和缺陷，程序依据业务规则计算分数和执行分流，减少自由评分波动。

## 系统流程

```text
合格标准图 + 人工补充说明
            |
            v
      新菜标准建档
            |
            v
上传待检图片 -> AI 菜品识别 -> 可见事实检查 -> 六维评分
                                                |
                   +----------------------------+---------------------------+
                   |                            |                           |
                   v                            v                           v
               正常放行                    调整后放行                   拦截退回
               计入销售               提示服务员现场整改          计入损耗并触发警报
```

## 技术栈

- Python 3.10+（当前开发环境为 Python 3.12.3）
- Streamlit 1.59.2
- OpenAI Python SDK 2.45.0
- OpenCV
- Pillow 10.2.0
- python-dotenv 1.2.2
- SQLite 3
- OpenAI-compatible Omni 多模态模型服务
- OpenAI-compatible Nemotron 文本模型服务
- 阶跃星辰图片生成服务（用于整改卡背景，可选）

## 项目结构

```text
linene/
├── app.py                       # Streamlit 主应用与页面交互
├── dish_inspector.py            # 菜品识别、视觉质检和评分规则
├── orchestrator.py              # 质检分流、损耗计算和记录入库
├── dish_inspection_db.py        # SQLite 数据库初始化脚本
├── report_aggregator.py         # 经营数据聚合
├── report_writer.py             # Nemotron 经营日报生成
├── report_visualizer.py         # 后厨整改卡生成
├── restaurant.db                # 首次初始化后生成，不随发布副本提交
├── improvement_card_bg.png      # 整改卡背景素材
├── 菜品质检照片/菜品JPG/       # 标准图和回归测试图片
├── uploads/                     # 首次运行后自动产生的上传文件目录
└── .env                         # 本地环境变量，不包含在项目包中
```

## 环境准备

### 1. 创建虚拟环境

Linux/macOS：

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 2. 安装 Python 依赖

```bash
pip install streamlit==1.59.2 openai==2.45.0 pillow==10.2.0 python-dotenv==1.2.2 opencv-python
```

也可以直接使用项目提供的依赖清单：

```bash
pip install -r requirements.txt
```

### 3. 配置模型服务

在项目根目录创建 `.env`：

```dotenv
MOCK=0

# OpenAI-compatible 多模态模型
OMNI_URL=http://localhost:30700/v1
OMNI_MODEL=omni

# OpenAI-compatible 文本模型
NEMOTRON_URL=http://localhost:30701/v1
NEMOTRON_MODEL=nemotron

# 整改卡图片生成服务（可选）
STEP_PLAN_BASE_URL=https://api.stepfun.com/step_plan/v1
STEP_IMAGE_MODEL=step-image-edit-2
STEPFUN_API_KEY=your_api_key_here
```

> `.env` 可能包含真实 API 密钥，请勿公开或共享。项目提供的 `.env.example` 不包含真实密钥。

### 4. 初始化示例数据库

项目包不包含本地运行数据库。首次启动前必须执行：

```bash
python dish_inspection_db.py
```

该命令会创建 `restaurant.db`，并写入内置示例菜品和空的质检记录表。

## 评审快速启动

完成模型服务部署后，可按以下顺序运行：

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 创建本地配置，并根据实际服务地址修改 .env
cp .env.example .env

# 3. 首次运行时初始化数据库
python dish_inspection_db.py

# 4. 启动应用
streamlit run app.py \
  --server.port 30710 \
  --server.enableXsrfProtection=false \
  --server.enableCORS=false \
  --server.headless=true
```

启动前请确认：

- `.env` 中的 `OMNI_URL` 可以访问多模态模型服务；
- `.env` 中的 `NEMOTRON_URL` 可以访问文本模型服务；
- `MOCK=0`；
- 端口 `30710` 未被其他程序占用。

## 启动应用

进入项目目录后运行：

```bash
streamlit run app.py \
  --server.port 30710 \
  --server.enableXsrfProtection=false \
  --server.enableCORS=false \
  --server.headless=true
```

浏览器访问：

```text
http://localhost:30710
```

演示环境测试账号：

```text
账号：admin
密码：123456
```

如果通过 SSH 访问远程服务器，可在本地建立端口转发：

```bash
ssh -p <SSH端口> -L 30710:localhost:30710 <用户名>@<服务器地址>
```

然后访问本机 `http://localhost:30710`。

## 使用说明

### 后厨实时质检

1. 登录并进入“后厨实时质检”。
2. 填写本批次出菜日期。
3. 上传一张或多张菜品照片。
4. 点击“开始批量质检”。
5. 查看菜名、总分、六维评分、质检原因和分流结果。

### 新菜建档

1. 进入“新菜建档”。
2. 填写菜名和单份成本。
3. 上传合格标准图。
4. 填写人工补充说明，重点描述食材组成、允许的自然差异和硬性拦截条件。
5. 点击“生成质检标准草案”。
6. 人工检查并修改标准，确认无冲突后保存。
7. 返回质检模块上传该菜图片，系统会动态读取数据库中的新菜标准完成识别。

建档标准建议明确区分：

- 合格呈现与严重缺陷；
- 少量自然汁液与大面积外溢；
- 可由服务员现场修复的问题与必须退回重做的问题；
- 主体食材、配菜、小料、酱汁、摆盘和清洁要求。

### 经营管理看板

1. 进入“经营管理看板”。
2. 选择有质检记录的日期。
3. 点击“生成经营报告”。
4. 查看质检数量、放行率、损耗、问题菜品、经营日报和整改卡。

## 评分与分流规则

默认六维权重：

| 维度 | 权重 |
| --- | ---: |
| 主体 | 30% |
| 配菜/围边 | 20% |
| 小料 | 10% |
| 汤汁/酱汁 | 15% |
| 摆盘 | 15% |
| 清洁 | 10% |

说明：

- 主体、摆盘和清洁为所有菜品全局必检项。
- 菜品确实没有配菜或小料时，该维度显示“不适用”，不参与加权。
- 严重主体缺陷和硬性拦截问题不能被其他维度高分抵消。
- 可现场修复的轻微偏差进入 8.0-8.5 分业务区间，显示“调整后放行”。
- 普通放行线为 8.0 分；硬性问题即使加权分达到 8.0 也必须拦截。

## 数据说明

系统使用 `restaurant.db` 保存：

- 菜品名称、质检标准和成本；
- 质检时间、菜名、分数、放行状态和原因；
- 上传图片路径与损耗金额。

`uploads/` 保存运行期间上传的图片。清理该目录会导致历史记录中的图片无法预览，因此演示机器上应谨慎删除。

## 验证

检查源码语法：

```bash
python -m py_compile app.py dish_inspector.py orchestrator.py
```

验证数据库初始化：

```bash
python dish_inspection_db.py
```

## 当前原型限制

- 登录账号目前为演示用途的硬编码测试账号，不适用于生产环境。
- 模型服务需要单独部署或提供可访问的 OpenAI-compatible API。
- SQLite 适合单机 Demo，生产环境应迁移到支持并发和权限管理的数据库。
- AI 视觉判断可能受拍摄角度、光照和遮挡影响，关键出品标准应由厨师长人工确认。
- 生产部署应补充身份认证、权限控制、审计日志、密钥管理和自动化测试。

## 安全提示

本项目是比赛与演示原型。部署到真实餐饮环境前，请勿仅依赖 AI 自动结果执行食品安全决策，应保留人工复核流程，并使用安全的身份认证和密钥管理方案。
