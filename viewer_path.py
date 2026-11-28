# -*- coding: utf-8 -*-
"""ビューアの場所から、起動する実行ファイルと、動いているかを決める（bpy を使わない）。

Windows は .exe をそのまま使う。Mac のビューアは MMDSetupStudioViewer.app（中身の入ったフォルダ）なので、
.app か、その中のどこかを指されたら、Contents/MacOS の実行ファイル（Info.plist の CFBundleExecutable）を起動する。

resolve(path)      起動する実行ファイル。見つからなければ空文字
pick(setting, addon_dir)  設定の場所。空なら、配布 zip に同梱した viewer/ のビューア（無ければ空文字）
running(exe_path)  その実行ファイルのプロセスが動いているか（Mac・Linux。Windows はアドオンの側で調べる）
"""

import os
import plistlib
import subprocess

# 配布用の zip では、アドオンの中の viewer/ にビューアを入れる。
# Windows 版は MMDSetupStudioViewer.exe、Mac 版は MMDSetupStudioViewer.app（zip は OS ごとに別）
BUNDLED_EXE = "MMDSetupStudioViewer.exe"
BUNDLED_APP = "MMDSetupStudioViewer.app"
# 前の名前（MikuDanceViewer）のころのビューアも探す
OLD_BUNDLED = ("MikuDanceViewer-SDL.exe", "MikuDanceViewer.app")


def pick(setting, addon_dir):
    """起動に使う場所。設定があればそれ（無い場所でもそのまま返し、呼ぶ側が「見つからない」と出す）。"""
    if setting:
        return os.path.normpath(setting)
    for name in (BUNDLED_EXE, BUNDLED_APP) + OLD_BUNDLED:
        bundled = os.path.join(addon_dir, "viewer", name)
        if os.path.exists(bundled):
            return bundled
    return ""


def _ensure_executable(path):
    """Blender は拡張機能の zip を Python の zipfile で展開するので、実行の許可（x）が消える。
    Mac・Linux では、起動する前に付け直す（中身は変えないので、署名はそのまま）。"""
    if os.name == "nt":
        return
    try:
        mode = os.stat(path).st_mode
        if mode & 0o111 != 0o111:
            os.chmod(path, mode | 0o755)
    except OSError:
        pass


def _bundle_of(path):
    """path を含む .app のフォルダ。.app の中でなければ空文字。"""
    p = os.path.normpath(path)
    while True:
        if p.lower().endswith(".app") and os.path.isdir(p):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return ""
        p = parent


def resolve(path):
    if not path:
        return ""
    path = os.path.normpath(path)
    if os.path.isfile(path):
        _ensure_executable(path)
        return path
    bundle = _bundle_of(path)
    if not bundle:
        return ""
    macos = os.path.join(bundle, "Contents", "MacOS")
    exe = ""
    try:
        with open(os.path.join(bundle, "Contents", "Info.plist"), "rb") as f:
            name = plistlib.load(f).get("CFBundleExecutable", "")
        if name and os.path.isfile(os.path.join(macos, name)):
            exe = os.path.join(macos, name)
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    if not exe:
        try:
            names = sorted(n for n in os.listdir(macos) if os.path.isfile(os.path.join(macos, n)))
        except OSError:
            names = []
        exe = os.path.join(macos, names[0]) if len(names) == 1 else ""
    if exe:
        _ensure_executable(exe)
    return exe


def running(exe_path):
    """ps で、その実行ファイルのプロセスがあるかを見る（Mac の ps -o comm は、場所を含めた名前）。"""
    if os.name == "nt" or not exe_path:
        return False
    try:
        out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    want = os.path.normpath(exe_path)
    return any(os.path.normpath(line.strip()) == want for line in out.splitlines())
