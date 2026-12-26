# 超分扩图工具

壁纸超分与扩图的小工具：用多个 ONNX 模型在本地增强图片，用 LaMa 给画面补边/扩图，全部在本地 CPU 上跑，不上传图片。

## 功能

- **超分**：内置多种 ONNX 模型；模型库可一键下载写实、自然纹理和锐化模型；支持模型原生倍率、1x / 1.5x / 2x / 2.5x / 3x，以及级联 4x / 8x / 16x 输出
- **扩图**：LaMa 图像修复模型，按比例向四周扩展画布并补全内容
- **纯 CPU**：基于 onnxruntime，无需显卡；图片推理留在本机，只有点击下载模型时才访问模型源
- **图形界面**：可点选或直接把图片拖入待处理框；模型库提供下载进度、取消和 SHA-256 校验，窗口按内容与屏幕自动定尺寸
- **大图预检**：处理前估算输入、输出尺寸和内存占用；输入超过 50 MP、输出超过 40 MP 或预计工作内存超过 1.5 GiB 时，可确认继续或取消。未登记的超分模型按最高支持倍率 16x 保守估算内存

## 使用界面

顶部的「图片超分」和「智能扩图」各自保留待处理列表。拖入或点选图片后，在右侧选择倍率或画布比例。倍率下方会提示当前模型如何放大图片。

图片默认保存在原图目录。点「选择文件夹」可更换目录，也可以点击默认路径说明后直接输入。点「恢复默认」即可改回。处理时可在底部查看进度，点击「处理记录」打开日志窗口。

![超分页](docs/ui-sr.png)
![扩图页](docs/ui-outpaint.png)
![模型库](docs/ui-models.png)

## 运行环境

- Python 3.10+，需带 tkinter
- Python 依赖：见 `requirements.txt`（包括拖放支持）
- 内置模型通过 Git LFS 托管；可选模型按需下载到本机，不随仓库打包

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 拉取内置模型（首次克隆需安装 Git LFS）；其他模型可在界面点“模型库”
git lfs install
git lfs pull

# 3. 启动
python main.py
```

## 启动方式

| 方式 | 说明 |
|---|---|
| `启动工具.vbs` | **推荐**。双击即启动，无控制台窗口，不会触发 SmartScreen |
| `启动工具.bat` | 备用。双击启动，会闪一下命令行窗口 |
| `启动工具.exe` | 单文件启动器，但**没买正式代码签名证书，会被 SmartScreen 拦**，见下 |
| `python main.py` | 已有 Python 环境时最直接 |

所有启动器都会读取 `python_path.txt`（本机配置，不进仓库），再调用里面的 `pythonw.exe` 运行 `main.py`。

### 放到桌面

双击 **`创建桌面快捷方式.bat`**，它会在桌面生成「超分扩图工具」快捷方式（图标用仓库里的 `启动工具.ico`，一个大头表情）。

快捷方式指向 `wscript.exe` + `启动工具.vbs`，所以同样不触发 SmartScreen。想手工做也可以：右键 `启动工具.vbs` → 发送到 → 桌面快捷方式，再改图标为 `启动工具.ico`。

> 快捷方式里存的是本机绝对路径，移动了文件夹或换电脑后，重新跑一次 `创建桌面快捷方式.bat` 即可。

第一次使用前：把 `python_path.txt.example` 复制成 `python_path.txt`，把示例路径改成你自己的 `pythonw.exe` 完整路径。

### 关于"Windows 已保护你的电脑"

`启动工具.exe` 只有 5.6 KB，作用仅仅是读 `python_path.txt` 再启动 `pythonw.exe main.py`。它没有公开 CA 签发的代码签名证书，Windows SmartScreen 会按"无法识别的应用"拦截，每次都要点「更多信息 → 仍要运行」。

仓库里的 exe 已经用**自签名证书**签过名（签名者 `Dasv1daniya SR Outpaint Tool`），但自签名证书没有云端信誉，SmartScreen 依然会拦。想彻底不弹窗有两条路：

1. **用 `启动工具.vbs` 启动**（推荐，零配置、不降低系统防护）
2. 关掉 `Windows 安全中心 → 应用和浏览器控制 → 基于信誉的保护 → 检查应用和文件`（需要管理员，会整体降低防护）

要让陌生人的机器也认，只能购买公开 CA 的代码签名证书（OV 约 200 美元/年，EV 更贵）后重新签名。

## 目录结构

```
main.py                 # 入口与图形界面
ui_theme.py             # 工作台样式、缩放与山景插画
core/
  sr.py                 # 超分（Real-ESRGAN）推理
  outpaint.py           # 扩图（LaMa）推理
models/
  RealESRGAN_x4plus_anime_6B.onnx
  lama-manga-dynamic.onnx
启动工具.vbs            # Windows 启动器（推荐，无窗口、不触发 SmartScreen）
启动工具.ico            # 应用图标（大头表情）
创建桌面快捷方式.bat    # 一键生成桌面快捷方式
create_shortcut.ps1     # 上面那个 bat 调用的 PowerShell 脚本
启动工具.bat            # Windows 启动器（备用）
启动工具.exe            # 单文件启动器（自签名，SmartScreen 会提示）
python_path.txt.example # 启动器使用的 Python 路径模板（复制成 python_path.txt 后填写）
docs/                   # 界面截图
tools/
  fetch_models.py       # 一键下载更多超分模型到 models/
```

## 模型说明

`models/` 下的两个 `.onnx` 文件通过 Git LFS 存储（`.gitattributes` 已配置）。如果克隆后模型只有几百字节的指针文件，执行 `git lfs pull` 即可拉取真实权重。

模型来源与许可：

- `RealESRGAN_x4plus_anime_6B.onnx` —— Real-ESRGAN（Xintao Wang 等），BSD-3-Clause，<https://github.com/xinntao/Real-ESRGAN>
- `lama-manga-dynamic.onnx` —— LaMa（Samsung AI Center），Apache-2.0，<https://github.com/advimman/lama>

本仓库的 MIT 许可只覆盖自己写的代码，不改变上述第三方模型权重各自的许可条款；转发或再分发时请保留对应许可证与出处。

### 换一个超分模型

界面「图片超分 → 超分模型」下拉框会列出 `models/` 下所有 `.onnx`（扩图模型除外）。想让某种图片效果更好，直接换模型即可，不用改代码：

```bash
python tools/fetch_models.py --list       # 看内置清单
python tools/fetch_models.py              # 全部下载
python tools/fetch_models.py --only x4plus
python tools/fetch_models.py --only NomosWebPhoto
python tools/fetch_models.py --only Siax
python tools/fetch_models.py --only UltraSharp
```

自定义 URL 下载也必须提供文件名对应的 SHA-256，校验通过后才会替换模型文件：

命令格式：`python tools/fetch_models.py --url <文件名>=<URL> --sha256 <文件名>=<64位SHA-256>`（尖括号内替换为实际值）。

| 模型 | 原生倍率 | 体积 | 风格 |
|---|---|---|---|
| Real-ESRGAN anime 6B | 4x | 18 MB | 线条重、磨皮，动漫壁纸（默认） |
| Real-ESRGAN x4plus | 4x | 33 MB | 写实照片向，保留皮肤与织物纹理 |
| NomosWebPhoto RealPLKSR | 4x | 29.9 MB | 写实照片/视频，细节自然（可选下载） |
| NMKD Siax | 4x | 67.1 MB | 自然纹理和轻度压缩修复（可选下载） |
| UltraSharp | 4x | 67.1 MB | 锐化细节；仅限非商业用途（可选下载） |
| Real-ESRGAN general x4v3 | 4x | 2.4 MB | 轻量，速度快约 10 倍 |
| Real-CUGAN 2x denoise3x | 2x | 5.0 MB | 番剧向、强降噪 |
| Real-CUGAN 4x denoise3x | 4x | 5.4 MB | 番剧向、线条干净 |

仓库里已经预置基础 5 个模型（`models/*.onnx`，走 Git LFS）；NomosWebPhoto、Siax 和 UltraSharp 是可选下载。基础五个模型的同图对比（上排文字、下排人脸，均为 4x 输出后等比缩放到同尺寸）：

![五个模型横向对比](docs/models-compare.png)

放任何满足 `1×3×H×W → 1×3×NH×NW`（RGB，0~1）的 ONNX 都能用，倍率由程序探测，详见 [models/README.md](models/README.md)。

可选模型不会随仓库打包。打开“图片超分”页，点击“超分设置”旁的“模型库”，即可查看许可、进度并下载；SHA-256 校验通过后会自动出现在模型下拉框中。也可用命令行下载。NomosWebPhoto RealPLKSR 使用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)（需署名 Phhofm；ONNX 转换由 kortique 完成），NMKD Siax 使用 [WTFPL](http://www.wtfpl.net/)。UltraSharp 使用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)，只能非商业使用，且衍生作品须按相同许可共享。

## 许可

代码 MIT，见 [LICENSE](LICENSE)；模型权重遵循上述各自许可。
