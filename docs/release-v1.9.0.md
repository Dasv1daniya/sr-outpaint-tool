## 图片工作台

- 顶部切换图片超分和智能扩图，两页各自保留图片列表。点击山景相片或拖入图片即可添加。
- 超分倍率改为直接点选。切换模型或倍率时，界面会标明原生输出、下采样或多轮放大。
- 模型库集中显示风格、许可与安装状态。已安装的模型可直接点击「使用模型」。
- 在底部选择输出文件夹、查看进度，或单独打开处理记录。自定义宽高仅在选择自定义比例时显示。

升级时请一并更新 `main.py` 和新增的 `ui_theme.py`。使用 `python -m pip install -r requirements.txt` 安装所需依赖，原有模型可以继续使用。

![图片超分](https://raw.githubusercontent.com/Dasv1daniya/sr-outpaint-tool/v1.9.0/docs/ui-sr.png)

[智能扩图](https://github.com/Dasv1daniya/sr-outpaint-tool/blob/v1.9.0/docs/ui-outpaint.png) · [模型库](https://github.com/Dasv1daniya/sr-outpaint-tool/blob/v1.9.0/docs/ui-models.png)
