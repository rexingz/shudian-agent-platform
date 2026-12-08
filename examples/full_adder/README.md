# 示例：全加器（由平台一句话生成）

来源：在平台里输入

```
在桌面创建一个全加器项目
```

平台自动完成：生成 `full_adder.v` / `full_adder_test.v` / `full_adder.qsf` →
Quartus 编译通过 → ModelSim 仿真通过 → 生成波形图。

文件说明：

| 文件 | 说明 |
|---|---|
| `full_adder.v` | 1 位全加器（组合逻辑，`assign` 实现） |
| `full_adder_test.v` | 自动生成的 testbench |
| `full_adder.qsf` | Quartus 引脚约束（EP4CE6E22C8） |
| `full_adder.qpf` | Quartus 工程文件 |

在平台内复现：

```
/agent 1 位全加器，输入 a,b,cin，输出 sum,cout，纯组合逻辑，模块名 full_adder
```

或用命令行直接生成到本目录（需要 Ollama）：

```bat
python app.py
> 在 examples\full_adder 下创建一个 1 位全加器项目
```
