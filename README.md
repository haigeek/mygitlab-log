# mygitlab-log

> GitLab 工作日志生成工具 — 从内网 GitLab 抓取指定时间范围内的提交，生成结构化的 Markdown 工作报告。

## 功能

- **交互式 CLI**: 通过问答式界面引导选择时间范围、项目和分组方式
- **多项目支持**: 同时抓取多个项目或整个 GitLab Group（含子组）的提交
- **灵活分组**: 支持按作者、按项目、按日期、或嵌套分组（作者→项目、项目→作者）
- **过滤**: 可选过滤 Merge 提交，或仅保留当前用户自己的提交（`only_my_commits`）
- **Markdown 报告**: 生成包含统计概览、提交类型分析和详细日志的报告
- **进度展示**: 使用 rich 进度条实时显示抓取进度

## 快速开始

### 安装

```bash
# 创建虚拟环境并安装
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 配置

首次运行会自动进入交互式配置向导：

```bash
mygitlab-log
```

按提示输入：
1. GitLab 实例 URL（如 `https://gitlab.internal.company.com`）
2. Private Token（需 `read_api` 权限）
3. 要监控的项目路径（如 `group/project`）或 Group 路径

配置会被保存到 `config.yaml`，后续运行可直接使用。

### 使用流程

```
1. 选择时间范围（今天/本周/上周/本月/上月/自定义）
2. 选择要包含的项目
3. 选择分组方式
4. 自动抓取并显示进度
5. 生成 Markdown 报告
6. 可选择在浏览器中查看
```

## 项目结构

```
mygitlab-log/
├── pyproject.toml              # 项目元数据和依赖
├── config.yaml                 # 用户配置文件（自动生成）
├── output/                     # 报告输出目录
├── mygitlab_log/
│   ├── __init__.py
│   ├── __main__.py             # python -m mygitlab_log 入口
│   ├── cli.py                  # 交互式 CLI 主流程
│   ├── config.py               # 配置加载/保存/交互式设置
│   ├── models.py               # 数据模型
│   ├── gitlab_client.py        # GitLab API 封装
│   ├── commit_processor.py     # 提交分组/过滤/分析
│   ├── report_generator.py     # Markdown 报告生成
│   └── utils.py                # 工具函数
└── .gitignore
```

## 报告示例

生成的 Markdown 报告包含：

- 概览统计（提交数、作者数、项目数）
- Commit 类型分布（feat / fix / chore / docs 等）
- 按分组方式组织的提交详情（含可点击的提交链接）
- 完整的提交日志表格

## 依赖

- [python-gitlab](https://github.com/python-gitlab/python-gitlab) — GitLab API 客户端
- [questionary](https://github.com/tmbo/questionary) — 交互式 CLI 提示
- [rich](https://github.com/Textualize/rich) — 终端富文本输出
- [PyYAML](https://pyyaml.org/) — YAML 配置文件
- [python-dateutil](https://github.com/dateutil/dateutil/) — 日期处理

## 开发

```bash
# 安装开发模式
pip install -e .

# 运行
mygitlab-log
# 或
python -m mygitlab_log
```
