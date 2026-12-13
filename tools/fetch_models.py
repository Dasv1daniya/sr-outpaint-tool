"""把更多超分模型下载进 models/，供工具里的「模型」下拉框选择。

用法：
    python tools/fetch_models.py            # 下载清单里全部（已存在的跳过）
    python tools/fetch_models.py --list     # 只看清单，不下载
    python tools/fetch_models.py --only x4plus
    python tools/fetch_models.py --url 我的模型.onnx=https://example.com/a.onnx

说明：
- 每个模型给了多个候选地址，脚本会逐个尝试，第一个成功的就落盘。
- 下载完直接重启工具即可在下拉框里看到（文件名决定显示名，见 main.py 的 MODEL_HINTS）。
- 只要 ONNX 满足 1x3xHxW -> 1x3xNHxNW、RGB、0~1 归一化就能用；原生倍率由程序自动探测。
"""
import argparse
import os
import sys
import urllib.request

if os.name == "nt":
    try:  # 让 cmd 里的中文进度条不乱码
        import ctypes

        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    except Exception:
        pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.join(BASE, "models")

# name(落地文件名) -> 说明 + 候选 URL
MANIFEST = {
    "RealESRGAN_x4plus.onnx": {
        "desc": "Real-ESRGAN x4plus 通用版（照片向，皮肤/纹理保留比 anime 版好）",
        "urls": [
            "https://hf-mirror.com/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/RealESRGAN_x4plus.onnx",
            "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/RealESRGAN_x4plus.onnx",
        ],
    },
    "realesr-general-x4v3.onnx": {
        "desc": "Real-ESRGAN general v3（2.4MB 轻量版，比 x4plus 快一个数量级）",
        "urls": [
            "https://hf-mirror.com/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/realesr-general-x4v3.onnx",
            "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/realesr-general-x4v3.onnx",
        ],
    },
    "realcugan-up2x-denoise3x.onnx": {
        "desc": "Real-CUGAN 2x denoise3x（番剧向，原生 2x，降噪强）",
        "urls": [
            "https://hf-mirror.com/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up2x-latest-denoise3x.onnx",
            "https://huggingface.co/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up2x-latest-denoise3x.onnx",
        ],
    },
    "realcugan-up4x-denoise3x.onnx": {
        "desc": "Real-CUGAN 4x denoise3x（番剧向，线条干净、噪点少）",
        "urls": [
            "https://hf-mirror.com/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up4x-latest-denoise3x.onnx",
            "https://huggingface.co/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up4x-latest-denoise3x.onnx",
        ],
    },
}


def human(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.0f} KB"


def download(url, dst, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "sr-outpaint-tool/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dst, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total:
                sys.stdout.write(f"\r    下载中 {got / total * 100:5.1f}%  {human(got)}/{human(total)}")
                sys.stdout.flush()
        sys.stdout.write("\n")
    return os.path.getsize(dst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="只打印清单")
    ap.add_argument("--only", help="只处理名字里含该关键字的条目")
    ap.add_argument("--url", action="append", default=[], help="自定义：文件名=URL")
    args = ap.parse_args()

    os.makedirs(MODEL_DIR, exist_ok=True)
    plan = dict(MANIFEST)
    for item in args.url:
        if "=" not in item:
            print(f"跳过无法解析的自定义项：{item}")
            continue
        name, url = item.split("=", 1)
        plan[name.strip()] = {"desc": "自定义", "urls": [url.strip()]}

    if args.list:
        for name, meta in plan.items():
            state = "已存在" if os.path.exists(os.path.join(MODEL_DIR, name)) else "未下载"
            print(f"{name:32} {state:6}  {meta['desc']}")
            for u in meta["urls"]:
                print(f"    {u}")
        return 0

    ok, fail = 0, 0
    for name, meta in plan.items():
        if args.only and args.only.lower() not in name.lower():
            continue
        dst = os.path.join(MODEL_DIR, name)
        if os.path.exists(dst) and os.path.getsize(dst) > 1 << 20:
            print(f"[跳过] {name} 已存在（{human(os.path.getsize(dst))}）")
            ok += 1
            continue
        print(f"[下载] {name} — {meta['desc']}")
        done = False
        for url in meta["urls"]:
            try:
                size = download(url, dst)
                if size < 1 << 20:
                    print(f"    文件太小（{size} 字节），可能下到的是网页，换下一个地址")
                    os.remove(dst)
                    continue
                print(f"    完成 -> models/{name}  {human(size)}")
                done = True
                ok += 1
                break
            except Exception as e:
                print(f"    失败：{type(e).__name__}: {e}")
                if os.path.exists(dst):
                    try:
                        os.remove(dst)
                    except OSError:
                        pass
        if not done:
            fail += 1
            print("    所有候选地址都失败，可以手动去上面的链接下载，放进 models/ 即可。")

    print(f"\n完成：成功 {ok}，失败 {fail}")
    print("重启工具后，参数卡片里的「模型」下拉框会列出 models/ 下的所有 .onnx。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
