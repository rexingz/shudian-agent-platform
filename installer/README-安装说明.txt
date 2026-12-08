数电 Agent 平台 · 全链条安装器
================================

一、这是什么
------------
一个离线/在线混合安装包：自动完成
  Agent 平台本体 → Ollama 运行时 → 千问代码模型 → 环境探测 → 自检
适用于一台全新的 Windows 10/11 机器（需已安装 Python 3.10+）。

二、安装步骤
------------
1. 解压本安装包到任意目录（不要放在中文/空格太多的深层目录）；
2. 双击 安装.bat；
3. 按提示等待（首次约 5-15 分钟，取决于是否要下载 4.7GB 模型）；
4. 结束后双击安装目录下的 start.bat 启动平台。

默认安装目录：D:\数电agent平台（D 盘不存在时装到用户目录）。
首次安装会：
  - 检查/安装 Python 依赖 prompt_toolkit / matplotlib / requests（自动走国内镜像）；
  - 从 ModelScope 下载 Ollama 运行时（若本机没有）；
  - 下载 Qwen2.5-Coder-7B-Instruct Q4_K_M（4.7GB，多线程 + 断点续传 + SHA256）；
  - 导入 Ollama 并做冒烟验证；
  - 探测 Quartus / ModelSim 路径写入配置（没有 EDA 也能安装，只是 EDA 功能不可用）。

三、常用参数（高级）
--------------------
python installer\bootstrap.py --target "D:\数电agent平台"
python installer\bootstrap.py --model coder1.5b      :: 只装 1.1GB 小模型
python installer\bootstrap.py --model coder7b-q5     :: 更高精度（5.4GB）
python installer\bootstrap.py --skip-model           :: 只装 Agent + Ollama
python installer\bootstrap.py --agent-url <zip地址>  :: 从网络包部署 Agent 本体
python installer\bootstrap.py --no-shortcut          :: 不建桌面快捷方式
python installer\bootstrap.py --force                :: 覆盖安装（保留 workspace/sessions）

四、安装后
----------
  - 启动：双击 <安装目录>\start.bat
  - 自检：cd /d <安装目录> && python app.py --check
  - 模型管理：<安装目录>\下载模型.bat --check
  - 文档：<安装目录>\README.md、docs\

五、常见问题
------------
1) 提示 Python 不存在：安装 Python 3.12 并勾选 Add python.exe to PATH；
2) 下载慢：本安装器走 ModelScope（国内），支持断点续传，中断后重跑会继续；
3) 没有 Quartus/ModelSim：平台仍可对话/生成代码，/compile /sim 不可用；
4) 8GB 显存不够：下载器支持 coder1.5b，或用 Q4 模型并降低 num_ctx；
5) 安装日志：安装目录旁的 数电Agent平台_安装日志.txt。
