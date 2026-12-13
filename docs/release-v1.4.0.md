## 本次更新

### 预置了 5 个超分模型

| 模型 | 原生倍率 | 体积 | 特点 |
|---|---|---|---|
| anime 6B · 二次元（默认） | 4x | 18 MB | 线条描重、磨皮，动漫壁纸 |
| x4plus · 通用（新增） | 4x | 33 MB | 保留皮肤毛孔与织物纹理，照片首选 |
| general x4v3 · 轻量（新增） | 4x | 2.4 MB | 速度快约 10 倍，适合批量预览 |
| CUGAN 4x · 番剧（新增） | 4x | 5.4 MB | 线条干净、噪点少 |
| CUGAN 2x · 番剧（新增） | 2x | 5.0 MB | 第一个原生 2x 模型，强降噪 |

实测速度（480×320 → 4x，20 线程 CPU）：general x4v3 **1.7s** / CUGAN 4x 2.4s / anime 6B 7.2s / x4plus 23.6s。

同一张图、同参数下的横向对比（上排文字、下排人脸）：

![模型对比](https://raw.githubusercontent.com/Dasv1daniya/sr-outpaint-tool/main/docs/models-compare.png)

### 内核：兼容更多 ONNX 导出
- **多输入**：自动补 `alpha=1.0`（Real-CUGAN 的导出除图像外还要一个标量）
- **uint8 输出**：自动按 0–255 归一化，不用改代码
- **倍率探测**：依次试 64 / 32 / 8 的探针图，CUGAN 2x 能正确识别为原生 2x

### 界面
- 「模型」下拉框按预置顺序排列，anime 6B 仍是默认，不会因为字母序被换掉
- 显示名缩短（`CUGAN 2x · 番剧`），不再被下拉框截断
- 切到 2x 模型时，「放大倍数」只剩「2x（原生）」一项

### 下载工具
- `tools/fetch_models.py` 清单换成实测可用地址，**优先走 hf-mirror.com 镜像**（huggingface.co 在国内直连不通）
- 支持 `--url 名字.onnx=URL` 自定义下载

### 兼容性
- 模型权重走 Git LFS，本次新增 47 MB
- 老配置、扩图流程、界面布局都不受影响

### 完整变更
- `23c647b` feat(models): 预置 5 个超分模型，支持 alpha 输入与 uint8 输出
- `d157f6f` docs: 补五个超分模型的横向对比图
