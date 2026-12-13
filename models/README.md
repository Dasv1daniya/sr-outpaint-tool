# 模型目录

工具会自动扫描本目录下的 `*.onnx`，把它们列进界面里的「模型」下拉框（`lama-*.onnx` 是扩图模型，会被跳过）。

## 能不能直接放别的模型？

能。只要满足下面四条，丢进本目录就能用，不用改代码：

| 条件 | 说明 |
|---|---|
| 输入 | `1 × 3 × H × W`，float32，RGB，取值范围 0~1 |
| 输出 | `1 × 3 × NH × NW`，同一个 N（2x/3x/4x/8x 都行） |
| 通道顺序 | RGB（不是 BGR） |
| 无动态 batch | 固定 batch=1 即可 |

倍率不用告诉我，程序启动时会用一张 8×8 的探针图跑一次，从输出尺寸反推原生倍率。

## 现成的候选

```bash
python tools/fetch_models.py --list    # 看清单
python tools/fetch_models.py           # 全部下载
python tools/fetch_models.py --only UltraSharp
```

| 文件名 | 风格 | 适合 |
|---|---|---|
| `RealESRGAN_x4plus_anime_6B.onnx` | 二次元、线条重、磨皮 | 动漫壁纸（现用） |
| `RealESRGAN_x4plus.onnx` | 通用，保留照片纹理 | 真人照片、风景 |
| `4x-UltraSharp.onnx` | 更锐、更数码 | 建筑、游戏截图 |
| `realesr-general-x4v3.onnx` | 轻量、快 | 日常批量 |

下载不到时可以手动去 HuggingFace 搜索同名仓库，把 `.onnx` 放进本目录即可。

## 想用自己训练 / 官方 .pth 模型

官方权重是 PyTorch 的 `.pth`，需要先导出 ONNX：

```python
import torch
from basicsr.archs.rrdbnet_arch import RRDBNet   # 或用官方 repo 里的模型定义

net = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=6,
              num_grow_ch=32, scale=4)
net.load_state_dict(torch.load("RealESRGAN_x4plus_anime_6B.pth")["params_ema"], strict=True)
net.eval()

dummy = torch.randn(1, 3, 64, 64)
torch.onnx.export(
    net, dummy, "models/我的模型.onnx",
    input_names=["input"], output_names=["output"],
    opset_version=17,
)
```

导出后重启工具，下拉框里就会出现「我的模型」。

## 关于 2x / 3x

倍率下拉里的 2x、3x 是用原生倍率的结果 **Lanczos 下采样**得到的，不是模型原生输出。想要真正原生的 2x，就放一个 2x 的 ONNX，下拉框会自动变成「2x（原生）」。
