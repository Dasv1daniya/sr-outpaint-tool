# 超分扩图工具

壁纸超分与扩图的小工具：用 Real-ESRGAN（anime 6B）把壁纸放大 4x/3x/2x，用 LaMa 给画面补边/扩图，全部在本地 CPU 上跑，不联网、不上传。

## 功能

- **超分**：Real-ESRGAN x4plus anime 6B，支持 2x / 3x / 4x 输出
- **扩图**：LaMa 图像修复模型，按比例向四周扩展画布并补全内容
- **纯 CPU**：基于 onnxruntime，无需显卡
- **图形界面**：tkinter 单窗口，选图 → 设置参数 → 一键处理；浅蓝到粉的渐变主题，窗口按内容与屏幕自动定尺寸

![超分页](docs/ui-sr.png)
![扩图页](docs/ui-outpaint.png)

## 运行环境

- Python 3.10+，需带 tkinter
- Python 依赖：`numpy`、`onnxruntime`、`Pillow`
- 模型文件（见下）随仓库通过 Git LFS 托管

## 快速开始

```bash
# 1. 安装依赖
pip install numpy onnxruntime pillow

# 2. 拉取模型（首次克隆需安装 Git LFS）
git lfs install
git lfs pull

# 3. 启动
python main.py
```

Windows 下也可以直接双击 `启动工具.exe`，它按 `python_path.txt` 中记录的 Python 解释器路径启动程序。

## 目录结构

```
main.py                 # 入口与图形界面
core/
  sr.py                 # 超分（Real-ESRGAN）推理
  outpaint.py           # 扩图（LaMa）推理
models/
  RealESRGAN_x4plus_anime_6B.onnx
  lama-manga-dynamic.onnx
启动工具.exe            # Windows 启动器
python_path.txt         # 启动器使用的 Python 路径
```

## 模型说明

`models/` 下的两个 `.onnx` 文件通过 Git LFS 存储（`.gitattributes` 已配置）。如果克隆后模型只有几百字节的指针文件，执行 `git lfs pull` 即可拉取真实权重。

## 许可

MIT，见 [LICENSE](LICENSE)。
