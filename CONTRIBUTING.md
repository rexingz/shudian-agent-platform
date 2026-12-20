# 贡献指南

感谢关注「数电 Agent 平台」！欢迎提交 Issue / PR。

## 开发环境

```bat
git clone <repo-url>
cd <repo>
pip install -r requirements.txt
python app.py --check      :: 需要本机 Ollama/模型；没有 EDA 也能跑部分检查
```

## 目录约定

- `deai/`：平台核心（TUI、Ollama、Agent 编排、技能、PDF、脚手架）
- `skills/`：技能包，每个技能一个目录 + `SKILL.md`
- `tools/eda/`：Quartus / ModelSim / VCD→PNG 自动化
- `tests/`：单元测试 + 参考 testbench / golden 设计 + 能力评测
- `docs/`：架构、模型、EDA、技能、评测文档

## 提交前自检

```bat
python -m compileall -q deai tools app.py installer
python tests\test_units.py
python tests\validate_ref_tb.py     :: 需要 ModelSim；验证参考 testbench 正确（7 任务）
python app.py --check               :: 需要 Ollama + 模型
```

## 发布到 GitHub

```bat
git add -A && git commit -m "..." && python tools\gh_publish.py
```

- `tools/gh_publish.py` 通过 GitHub REST API 上传当前提交（适用于 `github.com` 直连受限的网络），
  会自动用 git 凭据管理器里的 token、创建 blobs/tree/commit 并更新 `main`，随后把本地 commit 与远端同步；
- 网络正常时也可直接 `git push origin main`。

## PR 规范

1. 一个 PR 只做一件事，说明动机与验证方式；
2. 新增/修改技能时，确保 `SKILL.md` frontmatter 含 `name` + `description`；
3. 新增确定性修复逻辑时，优先加单元测试（不依赖 Quartus/ModelSim）；
4. 不要提交 `vendor/`、`dist/`、`workspace/`、模型、构建产物；
5. 中文注释/文档与代码风格保持一致。

## 免责声明

本项目输出由本地小模型生成，**不保证功能语义 100% 正确**；用于课程实验/学习时请人工复核。
