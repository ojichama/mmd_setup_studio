# -*- coding: utf-8 -*-
"""配布用の zip（ビューア同梱）と、Blender が更新を見る index.json を作る。

    python tools/release.py --viewer <Windows のビューアの配布フォルダ> [--mac-viewer <Mac のビューア>]
                            --blender <blender.exe> --dist <dist ブランチの作業フォルダ>

- アドオンは git に記録したファイルだけを使う（tools/・.gitignore・使い方のサイト（docs/・mkdocs.yml・.github/）は入れない）。
- zip は OS ごとに作る。中の viewer/ に、その OS のビューアを入れる。
    Windows: <id>-<版>-windows-x64.zip（platforms = windows-x64）。--viewer の配布フォルダ（MMDSetupStudioViewer.exe がある所）
    Mac:     <id>-<版>-macos-arm64.zip（platforms = macos-arm64）。--mac-viewer に MMDSetupStudioViewer.app か、
             mac_build.sh の zip（MMDSetupStudioViewer-<版>-mac.zip）。GitHub Actions の mac-build の成果物がそれ
  index.json には両方が載り、Blender は自分の OS の zip だけを入れる。
- Blender は zip を展開するときに実行の許可を落とすので、Mac ではアドオン（viewer_path.py）が起動の前に付け直す。
- --dist の中の古い zip は消し、新しい zip と index.json だけにする（前の版は dist ブランチの履歴に残る）。
作ったあとは --dist の中で commit と push をする。
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = ("tools/", ".gitignore", "docs/", "mkdocs.yml", ".github/", "overrides/")
MAC_APP = "MMDSetupStudioViewer.app"
MAC_EXE = "MMDSetupStudioViewer"
WIN_EXE = "MMDSetupStudioViewer.exe"


def tracked_files():
    out = subprocess.run(["git", "-C", HERE, "ls-files", "-z"], check=True, capture_output=True).stdout
    names = [n for n in out.decode("utf-8").split("\0") if n]
    return [n for n in names if not n.startswith(SKIP)]


def with_platform(manifest_text, platform):
    """manifest の platforms を、その 1 つにする。"""
    line = 'platforms = ["%s"]' % platform
    if re.search(r"^platforms\s*=", manifest_text, re.M):
        return re.sub(r"^platforms\s*=.*$", line, manifest_text, count=1, flags=re.M)
    return re.sub(r"^(blender_version_min\s*=.*)$", r"\1\n" + line, manifest_text, count=1, flags=re.M)


def zip_name(info):
    """zip の中の名前。UTF-8 の印が無ければ cp437 として読まれているので、UTF-8 として読み直す（Mac の ditto の zip）。"""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def mac_viewer_into(src, dst_app):
    """Mac のビューア（.app のフォルダか、それを入れた zip）を dst_app に置く。"""
    if os.path.isdir(src):
        if not src.rstrip("/\\").endswith(".app"):
            sys.exit("Mac のビューアは %s のフォルダか zip を指定してください: %s" % (MAC_APP, src))
        shutil.copytree(src, dst_app)
        return
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            name = zip_name(info)
            if info.is_dir() or name.startswith("__MACOSX/") or not name.startswith(MAC_APP + "/"):
                continue
            out = os.path.join(os.path.dirname(dst_app), *name.split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as f, open(out, "wb") as g:
                shutil.copyfileobj(f, g)
    if not os.path.isfile(os.path.join(dst_app, "Contents", "MacOS", MAC_EXE)):
        sys.exit("Mac のビューアの実行ファイルがありません（%s/Contents/MacOS/%s）: %s" % (MAC_APP, MAC_EXE, src))


def build_one(blender, files, place_viewer, platform, out_dir):
    """1 つの OS 向けの zip を作り、<id>-<版>-<platform>.zip の名前で out_dir に置く。"""
    with tempfile.TemporaryDirectory(prefix="mmd_pbe_release_") as tmp:
        stage = os.path.join(tmp, "mmd_setup_studio")
        for name in files:
            dst = os.path.join(stage, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(HERE, name), dst)
        place_viewer(os.path.join(stage, "viewer"))
        mf = os.path.join(stage, "blender_manifest.toml")
        with open(mf, encoding="utf-8") as f:
            text = with_platform(f.read(), platform)
        with open(mf, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        built = os.path.join(tmp, "built")
        os.makedirs(built)
        subprocess.run(blender + ["build", "--source-dir", stage, "--output-dir", built], check=True)
        zips = [n for n in os.listdir(built) if n.endswith(".zip")]
        if len(zips) != 1:
            sys.exit("zip がひとつにならなかった: %s" % zips)
        name = zips[0][:-4] + "-" + platform + ".zip"
        shutil.move(os.path.join(built, zips[0]), os.path.join(out_dir, name))
        return name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--viewer", required=True, help="Windows: MMDSetupStudioViewer.exe がある配布フォルダ")
    ap.add_argument("--mac-viewer", help="Mac: MMDSetupStudioViewer.app か、それを入れた zip（無ければ Mac 用の zip は作らない）")
    ap.add_argument("--blender", required=True, help="blender.exe（4.2 以上）")
    ap.add_argument("--dist", required=True, help="dist ブランチの作業フォルダ")
    args = ap.parse_args()

    if not os.path.isfile(os.path.join(args.viewer, WIN_EXE)):
        sys.exit("ビューアの exe がありません: " + args.viewer)
    if args.mac_viewer and not os.path.exists(args.mac_viewer):
        sys.exit("Mac のビューアがありません: " + args.mac_viewer)
    dirty = subprocess.run(["git", "-C", HERE, "status", "--porcelain"], capture_output=True, text=True).stdout
    if dirty.strip():
        sys.exit("アドオンに記録していない変更があります。先に commit してください:\n" + dirty)

    files = tracked_files()
    blender = [args.blender, "--factory-startup", "-b", "--command", "extension"]
    for old in os.listdir(args.dist):
        if old.endswith(".zip"):
            os.remove(os.path.join(args.dist, old))
    made = [build_one(blender, files, lambda dst: shutil.copytree(args.viewer, dst), "windows-x64", args.dist)]
    if args.mac_viewer:
        made.append(build_one(blender, files, lambda dst: mac_viewer_into(args.mac_viewer, os.path.join(dst, MAC_APP)),
                              "macos-arm64", args.dist))
    subprocess.run(blender + ["server-generate", "--repo-dir", args.dist], check=True)
    print("できたもの:", made + ["index.json"])


if __name__ == "__main__":
    main()
