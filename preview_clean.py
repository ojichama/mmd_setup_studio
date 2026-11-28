# -*- coding: utf-8 -*-
"""プレビュー用フォルダの写しを消す（bpy を使わない。試験はそのまま Python で回せる）。

消すのは、プレビューのたびに作り直されるものだけ:
  PMX（.ref.pmx も）、ビューアの選択（.sel.json）、書き出しのログ（.log）、写した画像。
残すもの:
  見た目の設定（.look.txt・.ray.txt・.alt.txt）と、その中に名前が出てくる画像、
  hint フォルダの画像（ビューアで作ったヒント画像）、ほかの知らないファイル。

plan(out_dir)          消すファイルの一覧（絶対の場所）
remove(files, out_dir) 一覧を消し、空になったフォルダも消す。(消した数, バイト数) を返す
"""

import os

# プレビューの書き出しが作り、次の書き出しでまた作られるファイル。
_REMADE = (".pmx", ".sel.json", ".log")
_IMAGES = (".png", ".tga", ".bmp", ".jpg", ".jpeg", ".dds", ".sph", ".spa", ".gif", ".tif", ".tiff")
_SETTINGS = (".look.txt", ".ray.txt", ".alt.txt")
_KEEP_FOLDER = "hint"


def _used_names(model_dir):
    """見た目の設定の中に出てくるファイル名（小文字）。設定が指している画像は消さないため。"""
    names = set()
    for name in os.listdir(model_dir):
        if not name.lower().endswith(_SETTINGS):
            continue
        try:
            with open(os.path.join(model_dir, name), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for line in text.splitlines():
            value = line.partition("=")[2].strip()
            if value:
                names.add(value.replace("\\", "/").rpartition("/")[2].lower())
    return names


def plan(out_dir):
    """消すファイルの一覧。out_dir の直下はモデルごとのフォルダで、その中だけを見る。"""
    if not out_dir or not os.path.isdir(out_dir):
        return []
    found = []
    for model in sorted(os.listdir(out_dir)):
        model_dir = os.path.join(out_dir, model)
        if not os.path.isdir(model_dir):
            continue
        used = _used_names(model_dir)
        for folder, dirs, files in os.walk(model_dir):
            dirs[:] = [d for d in dirs if d.lower() != _KEEP_FOLDER]
            for name in files:
                low = name.lower()
                if low.endswith(_REMADE) or (low.endswith(_IMAGES) and low not in used):
                    found.append(os.path.join(folder, name))
    return found


def remove(files, out_dir):
    """files を消す。out_dir の外のものが混じっていたら、何も消さずに ValueError。"""
    base = os.path.normcase(os.path.abspath(out_dir)) + os.sep
    for path in files:
        if not os.path.normcase(os.path.abspath(path)).startswith(base):
            raise ValueError("プレビュー用フォルダの外のファイルです: %s" % path)
    count = size = 0
    folders = set()
    for path in files:
        try:
            size += os.path.getsize(path)
            os.remove(path)
            count += 1
            folders.add(os.path.dirname(path))
        except OSError:
            pass
    # 空になったフォルダを、深いほうから消す（out_dir そのものは残す）。
    top = os.path.normcase(os.path.abspath(out_dir))
    for folder in sorted(folders, key=len, reverse=True):
        while os.path.normcase(os.path.abspath(folder)) != top:
            try:
                os.rmdir(folder)
            except OSError:
                break
            folder = os.path.dirname(folder)
    return count, size
