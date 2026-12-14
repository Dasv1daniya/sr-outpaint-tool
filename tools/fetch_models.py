"""把更多超分模型下载进 models/，供工具里的「模型」下拉框选择。

用法：
    python tools/fetch_models.py            # 下载清单里全部（已存在的跳过）
    python tools/fetch_models.py --list     # 只看清单，不下载
    python tools/fetch_models.py --only x4plus
    python tools/fetch_models.py --url 我的模型.onnx=URL --sha256 我的模型.onnx=SHA256

说明：
- 每个模型给了多个候选地址，脚本会逐个尝试，第一个成功的就落盘。
- 内置模型会校验 SHA-256；自定义 URL 必须同时提供预期 SHA-256。
- 在界面下载时完成后会自动刷新模型下拉框；命令行下载则重启工具后可见。
- 只要 ONNX 满足 1x3xHxW -> 1x3xNHxNW、RGB、0~1 归一化就能用；原生倍率由程序自动探测。
"""
import argparse
import hashlib
import os
import re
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
        "license": "BSD-3-Clause",
        "sha256": "249541812cd304f157c230e5019e2710c3ae91204e7f5bb292cd792b4a44cd0d",
        "urls": [
            "https://hf-mirror.com/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/RealESRGAN_x4plus.onnx",
            "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/RealESRGAN_x4plus.onnx",
        ],
    },
    "realesr-general-x4v3.onnx": {
        "desc": "Real-ESRGAN general v3（2.4MB 轻量版，比 x4plus 快一个数量级）",
        "license": "BSD-3-Clause",
        "sha256": "2320f29a244ab02758a81283d627d9d86f4f7621da18f3ff51f48ceff4856a8a",
        "urls": [
            "https://hf-mirror.com/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/realesr-general-x4v3.onnx",
            "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/realesr-general-x4v3.onnx",
        ],
    },
    "realcugan-up2x-denoise3x.onnx": {
        "desc": "Real-CUGAN 2x denoise3x（番剧向，原生 2x，降噪强）",
        "sha256": "f21b389477dc0b5d6a65aa8870f32c73482b2d655d7d46675260c49a505bcb5c",
        "urls": [
            "https://hf-mirror.com/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up2x-latest-denoise3x.onnx",
            "https://huggingface.co/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up2x-latest-denoise3x.onnx",
        ],
    },
    "realcugan-up4x-denoise3x.onnx": {
        "desc": "Real-CUGAN 4x denoise3x（番剧向，线条干净、噪点少）",
        "sha256": "2a0d4d6908eb7593a83bb5c21000805dc11b39869068a194da1d30210df301cd",
        "urls": [
            "https://hf-mirror.com/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up4x-latest-denoise3x.onnx",
            "https://huggingface.co/Hoshino-Yumetsuki/Real-CUGAN-ONNX/resolve/main/weights_v3/up4x-latest-denoise3x.onnx",
        ],
    },
    "4xNomosWebPhoto_RealPLKSR.onnx": {
        "desc": "NomosWebPhoto RealPLKSR（写实照片/视频，细节自然）",
        "license": "CC-BY-4.0（署名 Phhofm；ONNX 转换 kortique）",
        "sha256": "71db0d4de2eddc33c6cfe7467e27a20292bfcf1fbfbc7184679e50564efaf5ee",
        "urls": [
            "https://hf-mirror.com/kortique/photoview-ai-models/resolve/main/permissive/4xNomosWebPhoto_RealPLKSR.onnx",
            "https://huggingface.co/kortique/photoview-ai-models/resolve/main/permissive/4xNomosWebPhoto_RealPLKSR.onnx",
        ],
    },
    "4x-NMKD-Siax_200k.onnx": {
        "desc": "NMKD Siax（自然细节与轻度压缩修复）",
        "license": "WTFPL",
        "sha256": "7a046961396be2b1caed19cc988fb3fbcc79327d223a58d513f4c1bbd71bffa3",
        "urls": [
            "https://hf-mirror.com/kortique/photoview-ai-models/resolve/main/permissive/4x-NMKD-Siax_200k.onnx",
            "https://huggingface.co/kortique/photoview-ai-models/resolve/main/permissive/4x-NMKD-Siax_200k.onnx",
        ],
    },
    "4x-UltraSharp.onnx": {
        "desc": "UltraSharp（高锐度细节；仅限非商业用途）",
        "license": "CC-BY-NC-SA-4.0（署名、相同方式共享、禁止商业用途）",
        "sha256": "35c64b20fa701d4cab1814c9d164529ffe82d012d9e5cf7006115fc96141d7a8",
        "urls": [
            "https://hf-mirror.com/kortique/photoview-ai-models/resolve/main/noncommercial/4x-UltraSharp.onnx",
            "https://huggingface.co/kortique/photoview-ai-models/resolve/main/noncommercial/4x-UltraSharp.onnx",
        ],
    },
}


def human(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.0f} KB"


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DownloadCancelled(Exception):
    """Raised when a caller asks an in-progress model download to stop."""


def download(url, dst, expected_sha256, timeout=30, progress=None, should_stop=None):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256 or ""):
        raise ValueError("缺少有效的 64 位 SHA-256")

    req = urllib.request.Request(url, headers={"User-Agent": "sr-outpaint-tool/1.0"})
    part = dst + ".part"
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                if should_stop and should_stop():
                    raise DownloadCancelled("用户取消了下载")
                chunk = r.read(1 << 18)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
                elif total:
                    sys.stdout.write(f"\r    下载中 {got / total * 100:5.1f}%  {human(got)}/{human(total)}")
                    sys.stdout.flush()
        if total and not progress:
            sys.stdout.write("\n")

        if should_stop and should_stop():
            raise DownloadCancelled("用户取消了下载")

        if got < 1 << 20:
            raise ValueError(f"文件太小（{got} 字节），可能下载到的是网页")
        actual_sha256 = digest.hexdigest()
        expected_sha256 = expected_sha256.lower()
        if actual_sha256 != expected_sha256:
            raise ValueError(
                f"SHA-256 不匹配：期望 {expected_sha256}，实际 {actual_sha256}"
            )

        os.replace(part, dst)
        return got
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass


def download_model(name, model_dir=MODEL_DIR, progress=None, should_stop=None):
    """Download and verify one built-in model; return its path and byte size."""
    meta = MANIFEST.get(name)
    if meta is None:
        raise ValueError(f"模型不在内置清单中：{name}")
    expected = meta.get("sha256")
    if not expected:
        raise ValueError(f"模型缺少 SHA-256：{name}")

    os.makedirs(model_dir, exist_ok=True)
    dst = os.path.join(model_dir, name)
    if os.path.isfile(dst) and sha256_file(dst) == expected:
        if progress:
            size = os.path.getsize(dst)
            progress(size, size)
        return dst, os.path.getsize(dst)

    errors = []
    for url in meta["urls"]:
        if should_stop and should_stop():
            raise DownloadCancelled("用户取消了下载")
        try:
            size = download(
                url, dst, expected, progress=progress, should_stop=should_stop
            )
            return dst, size
        except DownloadCancelled:
            raise
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
    raise RuntimeError("所有模型下载地址均失败：\n" + "\n".join(errors))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="只打印清单")
    ap.add_argument("--only", help="只处理名字里含该关键字的条目")
    ap.add_argument("--url", action="append", default=[], help="自定义：文件名=URL")
    ap.add_argument("--sha256", action="append", default=[], help="自定义文件校验：文件名=64位SHA-256")
    args = ap.parse_args()

    os.makedirs(MODEL_DIR, exist_ok=True)
    plan = dict(MANIFEST)
    custom_hashes = {}
    for item in args.sha256:
        if "=" not in item:
            print(f"跳过无法解析的 SHA-256 项：{item}")
            continue
        name, value = item.split("=", 1)
        name, value = name.strip(), value.strip()
        if not name or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            print(f"跳过无效的 SHA-256 项：{item}")
            continue
        custom_hashes[name] = value.lower()

    for item in args.url:
        if "=" not in item:
            print(f"跳过无法解析的自定义项：{item}")
            continue
        name, url = item.split("=", 1)
        name, url = name.strip(), url.strip()
        if (
            not name.lower().endswith(".onnx")
            or "/" in name
            or "\\" in name
            or not url
        ):
            print(f"跳过无效的自定义项：{item}")
            continue
        plan[name] = {
            "desc": "自定义",
            "urls": [url],
            "sha256": custom_hashes.get(name),
        }

    if args.list:
        for name, meta in plan.items():
            path = os.path.join(MODEL_DIR, name)
            expected_sha256 = meta.get("sha256")
            if os.path.isfile(path) and expected_sha256:
                state = "已存在（校验通过）" if sha256_file(path) == expected_sha256 else "已存在（校验失败）"
            elif os.path.exists(path):
                state = "已存在（无校验值）"
            else:
                state = "未下载"
            print(f"{name:32} {state:16}  {meta['desc']}")
            for u in meta["urls"]:
                print(f"    {u}")
            if expected_sha256:
                print(f"    SHA-256: {expected_sha256}")
            elif meta["desc"] == "自定义":
                print(f"    下载前请提供：--sha256 {name}=<64位SHA-256>")
            if meta.get("license"):
                print(f"    License: {meta['license']}")
        return 0

    ok, fail = 0, 0
    for name, meta in plan.items():
        if args.only and args.only.lower() not in name.lower():
            continue
        dst = os.path.join(MODEL_DIR, name)
        expected_sha256 = meta.get("sha256")
        if not expected_sha256:
            print(f"[失败] {name} 是自定义下载，必须提供 --sha256 {name}=<64位SHA-256>")
            fail += 1
            continue
        if os.path.isfile(dst):
            existing_sha256 = sha256_file(dst)
            if existing_sha256 == expected_sha256:
                print(f"[跳过] {name} 已存在且校验通过（{human(os.path.getsize(dst))}）")
                ok += 1
                continue
            print(f"[校验失败] {name} 现有文件的 SHA-256 不匹配，将重新下载")
        print(f"[下载] {name} — {meta['desc']}")
        done = False
        for url in meta["urls"]:
            try:
                size = download(url, dst, expected_sha256)
                print(f"    完成 -> models/{name}  {human(size)}")
                print(f"    SHA-256 校验通过：{expected_sha256}")
                done = True
                ok += 1
                break
            except Exception as e:
                print(f"    失败：{type(e).__name__}: {e}")
        if not done:
            fail += 1
            print("    所有候选地址都失败，可以手动去上面的链接下载，放进 models/ 即可。")

    print(f"\n完成：成功 {ok}，失败 {fail}")
    print("重启工具后，参数卡片里的「模型」下拉框会列出 models/ 下的所有 .onnx。")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
