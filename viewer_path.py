# -*- coding: utf-8 -*-
"""ビューアの場所から、起動する実行ファイルと、動いているかを決める（bpy を使わない）。

Windows は .exe をそのまま使う。Mac のビューアは MMDSetupStudioViewer.app（中身の入ったフォルダ）なので、
.app か、その中のどこかを指されたら、Contents/MacOS の実行ファイル（Info.plist の CFBundleExecutable）を起動する。

resolve(path)      起動する実行ファイル。見つからなければ空文字
pick(setting, addon_dir)  設定の場所。空なら、配布 zip に同梱した viewer/ のビューア（無ければ空文字）
running(exe_path)  その実行ファイルのプロセスが動いているか（Mac・Linux。Windows はアドオンの側で調べる）
run_copy(exe, addon_dir, cache_root)  同梱のビューアなら、アドオンの外へ写した方の実行ファイル
"""

import hashlib
import os
import plistlib
import shutil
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


# 同梱のビューアは、アドオンのフォルダの外へ写してから起動する。
# Windows は動いている exe を消せないので、アドオンの中から起動したままアドオンを更新すると、
# Blender が .py だけ消して exe を消せず、viewer/ だけが残った読み込めないアドオンになる（WinError 5）。
RUN_PREFIX = "viewer-"


def default_cache_root():
    """写したビューアを置く場所（OS ごとのキャッシュの場所）。"""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        return os.path.join(base, "MMDSetupStudio")
    if os.uname().sysname == "Darwin":
        return os.path.expanduser("~/Library/Caches/MMDSetupStudio")
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "MMDSetupStudio")


def _inside(path, folder):
    try:
        return os.path.commonpath([os.path.normcase(os.path.abspath(path)),
                                   os.path.normcase(os.path.abspath(folder))]) == os.path.normcase(os.path.abspath(folder))
    except ValueError:
        return False  # ドライブが違う


def _stamp(folder):
    """フォルダの中身の印（ファイルの場所・大きさ・時刻）。版が変われば変わる。"""
    h = hashlib.sha1()
    for top, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            p = os.path.join(top, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            h.update(("%s|%d|%d\n" % (os.path.relpath(p, folder), st.st_size, int(st.st_mtime))).encode("utf-8"))
    return h.hexdigest()[:12]


def run_copy(exe, addon_dir, cache_root, make=True):
    """exe が同梱のビューア（addon_dir/viewer の中）なら、cache_root/viewer-<印>/ に写した方の場所を返す。
    make=False なら写さずに場所だけ返す（動いているかを調べるとき）。写せなければ元の exe。"""
    viewer_dir = os.path.join(addon_dir, "viewer")
    if not exe or not cache_root or not _inside(exe, viewer_dir):
        return exe
    dest = os.path.join(cache_root, RUN_PREFIX + _stamp(viewer_dir))
    target = os.path.join(dest, os.path.relpath(exe, viewer_dir))
    if not make:
        return target
    if not os.path.isfile(target):
        tmp = "%s.tmp%d" % (dest, os.getpid())
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(cache_root, exist_ok=True)
            shutil.copytree(viewer_dir, tmp, symlinks=True)
            if os.path.isdir(dest):
                shutil.rmtree(dest, ignore_errors=True)  # 途中で止まった写しの残り
            os.replace(tmp, dest)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
    if not os.path.isfile(target):
        return exe
    _ensure_executable(target)
    _remove_old_copies(cache_root, keep=dest)
    return target


def _remove_old_copies(cache_root, keep):
    """前の版の写しを消す。まだ動いている写しは残し（中のトゥーンなどを消さないため）、次の機会に消す。"""
    try:
        names = os.listdir(cache_root)
    except OSError:
        return
    ps_out = None
    for name in names:
        p = os.path.join(cache_root, name)
        if not name.startswith(RUN_PREFIX) or os.path.normcase(p) == os.path.normcase(keep) or not os.path.isdir(p):
            continue
        if os.name == "nt":
            # 動いている exe の入ったフォルダは、名前を変えられない
            gone = p + ".old%d" % os.getpid()
            try:
                os.rename(p, gone)
            except OSError:
                continue
            shutil.rmtree(gone, ignore_errors=True)
        else:
            if ps_out is None:
                try:
                    ps_out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True, timeout=2).stdout
                except (OSError, subprocess.SubprocessError):
                    return
            if any(line.strip().startswith(p + os.sep) for line in ps_out.splitlines()):
                continue
            shutil.rmtree(p, ignore_errors=True)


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
