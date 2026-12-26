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

倍率不用告诉我，程序启动时会依次试 64/32/8 的探针图，从输出尺寸反推原生倍率。

带额外输入（比如 Real-CUGAN 的 `alpha` 标量）或输出 `uint8` 的导出也能用：程序会自动补 `alpha=1.0`，并把 `uint8` 输出按 0~255 归一化。

## 现成的候选

```bash
python tools/fetch_models.py --list    # 看清单
python tools/fetch_models.py           # 全部下载
python tools/fetch_models.py --only NomosWebPhoto
python tools/fetch_models.py --only Siax
python tools/fetch_models.py --only UltraSharp
```

| 文件名 | 原生倍率 | 风格 | 适合 |
|---|---|---|---|
| `RealESRGAN_x4plus_anime_6B.onnx` | 4x | 线条描重、磨皮、块面矢量化 | 动漫壁纸（默认） |
| `RealESRGAN_x4plus.onnx` | 4x | 写实照片向，保留皮肤毛孔与织物纹理 | 真人照片、风景 |
| `4xNomosWebPhoto_RealPLKSR.onnx` | 4x | 写实照片/视频，细节自然；CC BY 4.0 | 照片、人像、视频画面 |
| `4x-NMKD-Siax_200k.onnx` | 4x | 自然纹理与轻度压缩修复；WTFPL | 清晰或轻度压缩的照片 |
| `4x-UltraSharp.onnx` | 4x | 高锐度、强调边缘细节；CC BY-NC-SA 4.0 | 仅非商业使用；喜欢锐化效果时 |
| `realesr-general-x4v3.onnx` | 4x | 轻量（2.4MB），速度约快 10 倍 | 日常批量、预览 |
| `realcugan-up2x-denoise3x.onnx` | 2x | 番剧向，强降噪，线条干净 | 低清动漫截图 |
| `realcugan-up4x-denoise3x.onnx` | 4x | 番剧向，噪点少、边缘硬 | 动漫壁纸（替代 anime 6B） |

实测参考（480×320 输入、20 线程 CPU、4 倍输出）：`realesr-general-x4v3` 1.7 s / `Real-CUGAN 4x` 2.4 s / `anime 6B` 7.2 s / `RealESRGAN_x4plus` 23.6 s。

可选模型默认不随仓库打包。在工具“图片超分”页点击“模型库”即可查看说明、进度和许可；下载完成并通过 SHA-256 校验后会自动出现在模型下拉框中。也可分别运行 `--only NomosWebPhoto`、`--only Siax` 或 `--only UltraSharp` 下载。国内网络可用 `https://hf-mirror.com` 镜像（脚本里已经优先使用）。

许可与来源：NomosWebPhoto RealPLKSR 由 Phhofm 发布、kortique 转为 ONNX，使用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)；NMKD Siax 原模型由 Nmkd 发布，使用 [WTFPL](http://www.wtfpl.net/)；UltraSharp 由 Kim2091 发布，使用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)，仅限非商业使用，署名并以相同方式共享衍生作品。模型文件从 [kortique/photoview-ai-models](https://huggingface.co/kortique/photoview-ai-models) 下载。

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

## 输出倍率

倍率低于模型原生倍率时，由原生结果 **Lanczos 下采样**得到；高于原生倍率时会重复运行模型做级联放大。处理前的尺寸预检会估算输出像素和内存。例如 4x 模型可选择 4x 原生、8x 或 16x 级联，以及更低的下采样倍率。
