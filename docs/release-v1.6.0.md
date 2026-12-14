# 超分扩图工具 v1.6.0

## 本次更新

### 写实与细节风格
- 现有 Real-ESRGAN x4plus 在界面里标为「写实照片」；新增可选 NomosWebPhoto RealPLKSR，适合照片和视频画面。
- 新增 NMKD Siax 自然细节模型，以及 UltraSharp 高锐度模型。UltraSharp 采用 CC BY-NC-SA 4.0，仅限非商业用途。
- 新模型通过 `tools/fetch_models.py --only <名称>` 单独下载，下载后重启工具即可选择；默认不会把额外权重打进仓库。

### 更多输出倍率
- 4x 原生模型新增 2.5x、1.5x 和 1x 输出档位，并保留 4x、3x、2x。
- 2x 原生模型新增 1.5x 和 1x 输出档位。
- 低于模型原生倍率的输出使用 Lanczos 下采样。
