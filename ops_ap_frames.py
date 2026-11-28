# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_ap_frames module
#
# 表示枠（ボーンのグループ）を使った自動物理。
#   ・表示枠の名前からプリセットを決め、その枠のボーンにまとめて物理を作る
#       1) 枠と同じ名前の自作プリセットがあればそれ
#       2) 無ければ枠名のキーワード（髪／スカート／裾／リボン／尻尾／胸 …）で組み込みを選ぶ
#   ・物理ボーンが表示枠で分かれていないとき、ボーン名から自動で枠に分ける
#       髪・尻尾・胸・紐やアクセサリは種類ごとに1枠、
#       スカートや上着などの布は「上着」「ベスト裾」のように部位（名前の幹）ごとに1枠
#       （布は部位ごとに輪を作るので、別の部位と同じ枠に混ぜると横ジョイントが渡ってしまう）
# 標準・準標準ボーン（「標準・準標準ボーンの整理」と同じテンプレート）と IK・ダミーは対象外。
# ボーン名の判定は bone_group_manager の自動分類（キーワード一致）と同じ考え方。

import bpy
import re
import unicodedata
from bpy.props import BoolProperty, BoolVectorProperty, StringProperty
from bpy.types import Operator

from .utils import (_pmxe_model_root, _model_armature, _mmd_type, _iter_descendants,
                    _BONE_FRAME_TEMPLATE, _post_apply_refresh, _purge_dead_physics,
                    _frame_bones_to_group)
from .autophys import (_ap_tag_of, _ap_group_label, _ap_tagged,
                       _AP_UNIT_KEY, _AP_UNIT_GRAD_RE, _ap_unit_of, _ap_units, _ap_unit_objs,
                       _ap_unit_cfg_parse, _ap_unit_store, _ap_is_saki_bone,
                       _ap_joint_child, _ap_joint_kind, _ap_is_reverse,
                       _ap_heal_joints, _AP_HEAL_HOLD, _AP_BAL_KEY, _ap_is_balancer,
                       _ap_name_stem, _ap_part_base, _ap_part_groups, _ap_chains_from_bones)
from .ops_semistd import _name_variants
from .ops_ap_presets import (_ap_up_base_of_key,
                             _AP_UP_PREFIX, _ap_up_list, _ap_up_collect, _ap_up_apply,
                             _ap_current_key, _AP_PRESET_BUILTIN_ITEMS,
                             _ap_kind_adjust, _ap_load_preset_into, _ap_up_redraw)
from .autophys import _ap_units_order, _ap_unit_stamp, _ap_unit_mass_scale
from .autophys import (_AP_ADOPT_KEY, _AP_GROUP_KEY, _AP_LEVEL_KEY, _AP_CHAIN_KEY, _AP_JKIND_KEY,
                       _AP_SIDE_KEY, _AP_COLS_KEY, _AP_UNIT_CFG_KEY, _AP_UNIT_ORDER_KEY, _AP_UNIT_MASS_KEY, _ap_tag)
from . import ops_autophys

_AP_FR_MAX = 32          # ダイアログに並べる枠の上限（チェックボックスの数）

# 物理の種類。判定はこの順（先に一致したものを採用）。
#   key    … 組み込みプリセットのキー
#   frame  … 自動で分けるときの枠名。None の種類（布）はボーン名の幹を枠名にする
#   jp     … 日本語の部分一致
#   words  … 英数字の単語一致（camelCase・区切り文字・数字で分けて比べる）
_AP_FR_KINDS = (
    ("HAIR", "髪",
     ("髪", "アホ毛", "あほ毛", "アホゲ", "あほげ", "もみあげ", "ツインテ", "ポニテ",
      "ポニーテール", "サイドテール", "おさげ", "三つ編", "みつあみ", "触角",
      "後頭", "ロール", "毛"),
     ("hair", "bang", "bangs", "fringe", "ponytail", "pigtail", "twintail", "twintails",
      "sidetail", "braid", "ahoge", "kami", "sidehair", "backhair", "fronthair")),
    ("TAIL", "尻尾",
     ("尻尾", "しっぽ", "シッポ", "テール"),
     ("tail",)),
    ("BREAST", "胸",
     ("胸", "乳", "おっぱい", "バスト"),
     ("breast", "bust", "boob", "oppai")),
    ("CHAIN", "チェーン",
     ("チェーン", "鎖"),
     ("chain", "chains")),
    ("RIBBON", "紐・アクセサリ",
     ("紐", "ひも", "リボン", "ネクタイ", "ベルト", "マフラー", "スカーフ",
      "ストール", "飾り", "アクセ", "タッセル", "ピアス", "イヤリング", "ネックレス",
      "耳", "羽", "翼", "触手",
      "肩章", "飾緒", "装飾", "金具", "チャーム", "ストラップ", "包帯",
      "時計", "タグ", "ランタン", "カンテラ", "ミサンガ", "首輪", "肩掛", "ブローチ", "帯"),
     ("ribbon", "tie", "necktie", "belt", "scarf", "muffler", "strap", "tassel",
      "acc", "accessory", "earring", "necklace", "ear", "ears", "wing", "wings",
      # 鞄（sb・バッグ・ポーチなど）は入れない。肩掛けの紐は体を回る輪で、紐として作ると輪がほどけて垂れ、
      # 下げた物（モデル B のぬいぐるみ）ごと暴れた（4.236.0 と 4.242.0 の試し）
      "charm", "tag")),
    ("SKIRT", None,
     ("スカート", "ドレス", "袴", "腰布", "腰みの"),
     # sk は、スカートのボーンによく使われる略し方（SK1-1 … や、表示枠「SK」）
     ("skirt", "skirts", "dress", "sk")),
    ("SLEEVE", None,
     ("袖", "そで", "裾", "すそ", "上着", "コート", "ジャケット", "シャツ", "ベスト", "服",
      "マント", "ケープ", "ローブ", "エプロン", "フリル", "襟", "えり", "パーカー", "フード",
      "布", "衣", "着物", "羽織", "ジャケ", "ぬの", "燕尾", "ファー"),
     ("sleeve", "sleeves", "coat", "jacket", "shirt", "vest", "cloth", "clothes", "cape",
      "mantle", "robe", "apron", "frill", "collar", "hood", "hem",
      # j・jk … ジャケット（モデル B の J1-0、JK0_0）、ct … コート（CT1-00）
      "j", "jk", "ct", "fur")),
)
# 自動では作らない物の名前（鞄など）。肩掛けの紐は体を回る輪で、紐や布として作ると輪がほどけて垂れ、
# 下げた物ごと暴れた（モデル B の SB前・SB後とぬいぐるみ。4.236.0 と 4.242.0 の試し）。
# この言葉が入った名前は種類を決めず、入った枠は「混ぜた枠」として枠名では決めない
_AP_FR_SKIP_JP = ("鞄", "カバン", "かばん", "バッグ", "ポーチ", "ぬいぐるみ", "人形")
_AP_FR_SKIP_WORDS = ("sb", "bag", "pouch")


def _ap_fr_is_skip(name):
    words, jp = _ap_fr_split_name(name or "")
    return any(k in jp for k in _AP_FR_SKIP_JP) or any(w in words for w in _AP_FR_SKIP_WORDS)


_AP_FR_KIND_LABEL = {"SKIRT": "スカート", "SLEEVE": "袖・裾"}
_AP_FR_KIND_FRAME = {k: fr for k, fr, _jp, _w in _AP_FR_KINDS}

# 髪の部位。判定はこの順（先に一致したものを採用）。当てはまらない髪（アホ毛など）は「髪」のまま。
#   枠名, 日本語の部分一致, 英数字の単語一致
# 部位ごとに枠を分けておくと、枠ごとに別のグループになり、数値を別々に変えられる
# （前髪は小さく揺らす、ポニーテールは大きく揺らす、など）。
_AP_FR_HAIR_PARTS = (
    ("ポニーテール", ("ポニテ", "ポニー", "サイドテール"), ("ponytail", "pony", "sidetail")),
    ("ツインテール", ("ツインテ", "ツイン", "おさげ"), ("twintail", "twintails", "twin", "pigtail", "pigtails")),
    ("前髪", ("前髪", "まえがみ", "前がみ", "前ガミ"), ("bang", "bangs", "fringe", "fronthair", "front", "fh")),
    ("横髪", ("横髪", "よこがみ", "横がみ", "もみあげ", "モミアゲ", "サイド", "触角", "鬢"),
     ("sidehair", "side", "sideburn", "sideburns", "sh")),
    ("後ろ髪", ("後髪", "後ろ髪", "うしろ髪", "後がみ", "後ろがみ", "長髪", "ロング", "襟足", "えりあし", "バック", "後頭"),
     ("backhair", "back", "long", "rear", "bh")),
)
_AP_FR_HAIR_FRAMES = {p[0] for p in _AP_FR_HAIR_PARTS}


def _ap_fr_hair_part(name):
    """髪のボーン名や枠名 → 部位の枠名（前髪／横髪／後ろ髪／ポニーテール／ツインテール）。分からなければ None。
    髪かどうかは見ない（呼ぶ側が、髪のボーンにだけ使う）。"""
    words, jp = _ap_fr_split_name(name or "")
    for frame, kjp, kwords in _AP_FR_HAIR_PARTS:
        if any(k in jp for k in kjp) or any(w in words for w in kwords):
            return frame
    return None


def _ap_fr_split_name(name):
    """名前を (英数字の単語リスト, 日本語部分) に分ける。全角英数字は半角に、半角カナは全角に寄せる。"""
    half = unicodedata.normalize("NFKC", name)
    half = "".join(chr(ord(ch) - 0xFEE0) if "！" <= ch <= "～" else ch for ch in half)
    jp = "".join(ch for ch in half if ord(ch) > 0x7F)
    asc = "".join(ch if ord(ch) < 0x80 else " " for ch in half)
    asc = re.sub(r"[^A-Za-z0-9]+", " ", asc)
    asc = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", asc)
    asc = re.sub(r"(?<=[A-Za-z])(?=[0-9])", " ", asc)
    return [w.lower() for w in asc.split()], jp


# 頭の下の物理ボーンで、名前が英字 1〜3 文字の略称（と左右前後などの印）だけなら髪とみなす。
# 手元のモデルでは、頭の下の略称はみな髪だった（fh・bh・sh・xh・P・HU・DR・PR）。
# 頭の下でなければ略称だけでは決めない（NR・AR・C など、何か分からないものがある）
_AP_FR_HEAD_MARKS = set("左右前後中上下横内外")


def _ap_fr_kind(name, head=False):
    """ボーン名や枠名 → 物理の種類のキー（HAIR など）。物理らしくなければ None。
    head=True は、そのボーンが頭の下にぶら下がっているとき（略称だけの名前を髪とみなす）。"""
    if _ap_fr_is_skip(name):
        return None                  # 鞄など、自動では作らない物
    words, jp = _ap_fr_split_name(name or "")
    for key, _frame, kjp, kwords in _AP_FR_KINDS:
        if key == "HAIR" and any(x in jp for x in ("眉", "まつ", "睫")):
            continue                 # 眉毛・まつ毛は顔のボーン
        if any(k in jp for k in kjp) or any(w in words for w in kwords):
            return key
    if head and words and words[0].isalpha() and len(words[0]) <= 3 and set(jp) <= _AP_FR_HEAD_MARKS:
        return "HAIR"
    return None


def _ap_fr_part_kind(part):
    """区切りの無い 1 語（複合語）の種類。日本語は、ほかの言葉の中に入っていない言葉のうち、
    いちばん後ろにあるもの（複合語は最後の語が中心: ジャケスカート → スカート、羽織裾 → 裾。羽織の中の羽は数えない）。
    日本語の言葉が無ければ、英字の単語で、いつもの順に決める。"""
    words, jp = _ap_fr_split_name(part or "")
    hits = []
    for key, _frame, kjp, _kw in _AP_FR_KINDS:
        if key == "HAIR" and any(x in jp for x in ("眉", "まつ", "睫")):
            continue
        for k in kjp:
            i = jp.find(k)
            while i >= 0:
                hits.append((i, i + len(k), key))
                i = jp.find(k, i + 1)
    hits = [h for h in hits if not any(o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0]) for o in hits)]
    if hits:
        return max(hits, key=lambda h: (h[1], h[1] - h[0]))[2]
    for key, _frame, _kjp, kwords in _AP_FR_KINDS:
        if any(w in words for w in kwords):
            return key
    return None


def _ap_fr_kinds(name):
    """名前に入っている、物理の種類のキーの集合。区切り（＋・／、など）で分けた語ごとに 1 つ。
    「物理（フード+鞄）」なら {SLEEVE, RIBBON}、「ジャケスカート」なら {SKIRT}。"""
    out = set()
    for part in re.split(r"[+＋・･/／、,，&＆()（）\[\]［］【】\s]+", unicodedata.normalize("NFKC", name or "")):
        k = "SKIP" if _ap_fr_is_skip(part) else _ap_fr_part_kind(part)
        if k:
            out.add(k)
    return out


def _ap_fr_under_head(arm, name):
    """ボーンが「頭」の下（子孫）にあるか。"""
    b = arm.data.bones.get(name) if arm is not None else None
    while b is not None:
        b = b.parent
        if b is None:
            break
        nj = ""
        try:
            nj = arm.pose.bones[b.name].mmd_bone.name_j
        except Exception:
            pass
        if b.name == "頭" or nj == "頭":
            return True
    return False


def _ap_fr_stem(name):
    """ボーン名の幹。末尾の番号・左右・「先」を落とす（上着_0_12 → 上着、ジャケット1-1.L → ジャケット）。"""
    return _ap_name_stem(name)


def _ap_fr_clean(fname):
    """枠名の前後の飾り（[物理] の括弧など）を落とす。"""
    return (fname or "").strip().strip("[]［］【】()（）<>＜＞「」").strip()


def _ap_fr_preset_key(fname):
    """表示枠の名前 → プリセットのキー。決められなければ空文字。

    枠と同じ名前の自作プリセットが最優先。無ければ枠名のキーワードで組み込みを選ぶ。"""
    clean = _ap_fr_clean(fname)
    users = _ap_up_list()
    for cand in (fname, clean):
        if cand and cand in users:
            return _AP_UP_PREFIX + cand
    # 枠名が組み込みプリセットの名前そのもの（「形状キープ」など）ならそれ
    for it in _AP_PRESET_BUILTIN_ITEMS:
        if clean == it[1]:
            return it[0]
    # 2 つ以上のジャンルの言葉が入った枠（「物理（フード+鞄）」など）は、枠名では決めない。
    # 中のボーンは、表示枠を分けるときに、それぞれの名前でジャンルへ振り分ける
    if len(_ap_fr_kinds(clean)) > 1:
        return ""
    return _ap_fr_kind(clean) or ""


def _ap_fr_standard(arm):
    """標準・準標準ボーン（表示枠テンプレートに載っているもの）の Blender 名の集合。"""
    tmpl = {nm for _f, names in _BONE_FRAME_TEMPLATE for nm in names}
    out = set()
    for pb in arm.pose.bones:
        nj = getattr(pb.mmd_bone, "name_j", "") or pb.name
        if nj in tmpl or pb.name in tmpl or (_name_variants(pb.name) & tmpl):
            out.add(pb.name)
    return out


def _ap_fr_usable(arm, name, std):
    """物理を付ける候補にできるボーンか
    （標準・準標準、IK、捩り・補助・キャンセル、ダミー、影ボーンは除く）。"""
    pb = arm.pose.bones.get(name)
    if pb is None or name in std:
        return False
    if getattr(pb, "is_mmd_shadow_bone", False) or name.startswith(("_dummy_", "_shadow_")):
        return False
    if re.search(r"IK|ＩＫ|ik親|捩|補助|キャンセル", name):
        return False
    return True


def _ap_fr_by_name_j(arm):
    """日本語名（mmd_bone.name_j）→ ボーン名。同じ日本語名が複数あるものは載せない。

    ボーンを改名しても表示枠の項目は元の名前のまま残る。その元の名前は name_j に
    残っているので、ここから今のボーンを引き当てる（スカート_0_1 → スカート_07 など）。"""
    out, dup = {}, set()
    for pb in arm.pose.bones:
        nj = getattr(pb.mmd_bone, "name_j", "") or ""
        if not nj:
            continue
        if nj in out:
            dup.add(nj)
        out[nj] = pb.name
    for nj in dup:
        out.pop(nj, None)
    return out


def _ap_fr_bone_of(arm, item_name, by_j=None):
    """表示枠の項目名 → 実在するボーン名。無ければ None。

    そのままの名前 → 腕.L と 腕_L の揺れ → 日本語名（改名前の名前）の順で探す。"""
    bones = arm.pose.bones
    if item_name in bones:
        return item_name
    variants = _name_variants(item_name)
    for v in variants:
        if v in bones:
            return v
    if by_j is None:
        by_j = _ap_fr_by_name_j(arm)
    for v in [item_name] + sorted(variants):
        if v in by_j:
            return by_j[v]
    return None


def _ap_fr_repair(frames, arm):
    """表示枠の項目名が今のボーン名と違うものを、引き当てたボーン名に直す。直した数を返す。"""
    bones = arm.pose.bones
    by_j = _ap_fr_by_name_j(arm)
    n = 0
    for f in frames:
        for d in f.data:
            if d.type != "BONE" or d.name in bones:
                continue
            bn = _ap_fr_bone_of(arm, d.name, by_j)
            if bn:
                d.name = bn
                n += 1
    return n


def _ap_fr_foreign(root, bones):
    """そのボーンに付いている、このアドオンで作っていない剛体の数。"""
    bs = set(bones)
    return sum(1 for o in _iter_descendants(root)
               if _mmd_type(o) == "RIGID_BODY" and not _ap_tag_of(o)
               and o.mmd_rigid.bone in bs)


# 名前で見分けられない枠には、おまかせでも物理を作らない。
# 4.236.0 で「紐として作る」を試したが、モデル B の肩掛けのぬいぐるみ（輪になった紐）がほどけて足もとまで垂れ、
# 立っているだけで暴れた（ビューアの静止の震え 1665 → 24470）。何も付けないほうがよい。作らなかった枠は、終わりの知らせに出す。
_AP_FR_EASY = [0]           # おまかせの実行中は 1 以上
# 標準の表示枠の名前。ここに入っているボーン（舌・目の補助など）は体の一部なので、おまかせでも物理を作らない
_AP_FR_STD_FRAMES = {"センター", "ＩＫ", "IK", "体(上)", "体（上）", "体(下)", "体（下）", "腕", "指", "右指", "左指", "足", "顔", "目", "表情"}


def _ap_fr_is_anchor(arm, name, names):
    """物理の房をまとめてぶら下げるための「親」ボーンか（HR親・◇親・AR親_L など）。

    名前（左右の印を除く）が「親」で終わり、同じ枠の中に子のボーンがあるもの。
    こういうボーンは体と一緒に動かす支点で、物理で動かすと房ごと垂れ下がる
    （モデル B で、もとはボーン追従だった親 5 本を物理にしてしまった。ユーザー指摘 2026-11-27）。"""
    def is_oya(nm):
        return bool(nm) and re.sub(r"[._＿]?[LRＬＲ左右]$", "", nm).endswith("親")
    b = arm.data.bones.get(name)
    if b is None:
        return False
    nj = ""
    try:
        nj = arm.pose.bones[name].mmd_bone.name_j
    except Exception:
        pass
    if not (is_oya(name) or is_oya(nj)):
        return False
    return any(ch.name in names for ch in b.children)


def _ap_fr_rows(root, arm):
    """特殊枠（Root・表情）以外の表示枠を調べる。

    戻り値 [(枠名, プリセットのキー（無ければ空）, 物理を付けられるボーン名のリスト)]。
    房をぶら下げる「親」ボーンは、リストから外す（物理で動かさない）。"""
    std = _ap_fr_standard(arm)
    by_j = _ap_fr_by_name_j(arm)
    rows = []
    for f in root.mmd_root.display_item_frames:
        if f.is_special:
            continue
        bones = []
        for d in f.data:
            if d.type != "BONE":
                continue
            bn = _ap_fr_bone_of(arm, d.name, by_j)
            if bn and bn not in bones and _ap_fr_usable(arm, bn, std):
                bones.append(bn)
        bset = set(bones)
        bones = [bn for bn in bones if not _ap_fr_is_anchor(arm, bn, bset)]
        key = _ap_fr_preset_key(f.name)
        rows.append((f.name, key, bones))
    return rows


def _ap_fr_buildable(rows):
    return [r for r in rows if r[1] and r[2]][:_AP_FR_MAX]


def _ap_fr_delete_on_bones(root, bones):
    """そのボーンに付いた、このアドオンで作った物理（剛体と、それに繋がるジョイント）を消す。
    体の基礎剛体とガードは残す。消した数を返す。"""
    return ops_autophys._ap_delete_on_bones(root, bones)


def _ap_fr_made(root, bones):
    """そのボーンに付いている、このアドオンで作った物理（グループ）の剛体の数。"""
    bs = set(bones)
    return sum(1 for o in _iter_descendants(root)
               if _mmd_type(o) == "RIGID_BODY" and _ap_unit_of(o) and o.mmd_rigid.bone in bs)


def _ap_fr_built(root, fname, bones):
    """その枠の物理が、枠と同じ名前のグループとして、もう出来上がっているか。

    出来上がっていない例:
      ・枠のボーンに、別の名前のグループの剛体が付いている（枠を分け直したあと）
      ・同じ名前のグループの剛体が、枠の外のボーンにも付いている（枠から抜いた部位が残っている）"""
    bs = set(bones)
    n_in = 0
    for o in _iter_descendants(root):
        if _mmd_type(o) != "RIGID_BODY":
            continue
        u = _ap_unit_of(o)
        if not u:
            continue
        inside = o.mmd_rigid.bone in bs
        if inside and u != fname:
            return False
        if not inside and u == fname:
            return False
        if inside:
            n_in += 1
    return n_in > 0


def _ap_fr_frame_of_bones(root, arm, names):
    """names のボーンが全部ひとつの表示枠（プリセットの決まる物理用の枠）に入っていれば、その枠名。
    そうでなければ空文字。グループ名を自動で付けるのに使う。"""
    want = set(names)
    if not want:
        return ""
    for fname, key, bones in _ap_fr_rows(root, arm):
        if key and bones and want <= set(bones):
            return fname
    return ""


def _ap_fr_activate(context, arm):
    """対象モデルのアーマチュアをアクティブにする。

    作成系のオペレータは「アクティブなオブジェクトの属するモデル」を対象にする。
    作り直しでアクティブだった剛体を消すとアクティブが空になり、シーンの別のモデルが
    対象に選ばれてしまうので、枠ごとに必ず戻す。"""
    try:
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    try:
        context.view_layer.objects.active = arm
    except Exception:
        pass


def _ap_fr_context(context, op):
    root = _pmxe_model_root(context)
    if root is None:
        op.report({"ERROR"}, "MMDモデルが見つかりません")
        return None, None
    arm = _model_armature(root)
    if arm is None:
        op.report({"ERROR"}, "アーマチュアが見つかりません")
        return None, None
    return root, arm


# ---------------------------------------------------------------------
# おまかせ（簡易設定のいちばん上のボタン）
#   物理をよく知らない人が、何も決めずに押せるように、いつもの手順を続けて実行する。
#     ⓪ 表示枠の整理（物理ボーンが枠で分かれていないとき、ボーン名から枠へ分ける）
#     ① 体の基礎剛体（まだ無いときだけ）
#     ② 表示枠ごとに物理（枠の名前からプリセットを決める。もとから剛体のある枠と、作ってある枠は飛ばす）
#     ③ グループの自動設定
#     ④ 貫通を直す
#   作り方は、簡易設定で選んだ方式（柔軟剤／曲面自動）。
# ---------------------------------------------------------------------
# 簡易設定に並べるジャンル（表示枠の名前から決まる組み込みプリセット）。並びは画面の並び
_AP_EASY_GENRES = (("HAIR", "髪"), ("SKIRT", "スカート"), ("SLEEVE", "袖・裾・上着"), ("RIBBON", "リボン・紐"),
                   ("BREAST", "胸"), ("TAIL", "尻尾"), ("CHAIN", "チェーン"))


_AP_EASY_CACHE = {}         # 画面を描くたびに数え直さないように（モデルの形が変わったら数え直す）


def _ap_easy_genres(root, arm):
    """ジャンルごとの [(キー, 名前, ボーンの数, 作ってあるか)]。
    ボーンの数は、ボタンを押したときと同じく「表示枠を整理したあと」の数（整理の予定を先に計算して足す）。
    作ってある = そのジャンルの枠が 1 つ以上あり、全部が枠と同じ名前のグループとして出来上がっている。"""
    if root is None or arm is None:
        return [(k, lbl, 0, False) for k, lbl in _AP_EASY_GENRES]
    try:
        n_items = sum(len(f.data) for f in root.mmd_root.display_item_frames)
        n_phys = sum(1 for o in _iter_descendants(root) if _mmd_type(o) in ("RIGID_BODY", "JOINT"))
        sig = (root.name, len(arm.data.bones), len(root.mmd_root.display_item_frames), n_items, n_phys)
    except Exception:
        sig = None
    hit = _AP_EASY_CACHE.get(root.name)
    if sig is not None and hit is not None and hit[0] == sig:
        return hit[1]
    rows = _ap_fr_buildable(_ap_fr_rows(root, arm))
    genre_of = {}
    for _f, k, bones in rows:
        for bn in bones:
            genre_of[bn] = _ap_up_base_of_key(k)
    try:
        plan = _ap_fr_split_plan(root, arm, True)
    except Exception:
        plan = []
    for fname, bones, _new in plan:
        k = _ap_up_base_of_key(_ap_fr_preset_key(fname))
        bset = set(bones)
        for bn in bones:
            if k and not _ap_fr_is_anchor(arm, bn, bset) and _ap_fr_usable(arm, bn, _ap_fr_standard(arm)):
                genre_of[bn] = k
            else:
                genre_of.pop(bn, None)
    out = []
    for key, label in _AP_EASY_GENRES:
        mine = [r for r in rows if _ap_up_base_of_key(r[1]) == key]
        n = sum(1 for g in genre_of.values() if g == key)
        built = bool(mine) and all(_ap_fr_built(root, f, b) for f, _k, b in mine) and n == sum(len(r[2]) for r in mine)
        out.append((key, label, n, built))
    if sig is not None:
        _AP_EASY_CACHE[root.name] = (sig, out)
    return out


def _ap_easy_plan(root, arm):
    """(体の基礎剛体の数, 物理を作れる枠の行, 作る枠の印) を返す。印の決め方は「表示枠から作る」の初めの状態と同じ。"""
    nb = len(_ap_tagged(root, "BODY", "RIGID_BODY"))
    rows = _ap_fr_buildable(_ap_fr_rows(root, arm))
    use = [(i < len(rows) and _ap_fr_foreign(root, rows[i][2]) == 0
            and not _ap_fr_built(root, rows[i][0], rows[i][2])) for i in range(_AP_FR_MAX)]
    return nb, rows, use


class MMDPBE_OT_ap_easy(Operator):
    bl_idname = "mmd_pbe.ap_easy"
    bl_label = "おまかせで作る"
    bl_description = ("表示枠の整理 → 体の基礎剛体 → 表示枠ごとの物理 → グループの自動設定 → 貫通の直し を、続けて実行する。"
                      "表示枠の名前（髪・スカート・裾・リボンなど）から、何の物理かを決める。"
                      "もとから剛体のあるボーンと、すでに作ってある枠は飛ばすので、何度押しても重ならない。"
                      "作り方は、上で選んだ方式（柔軟剤／曲面自動）。"
                      "ジャンル（髪・スカートなど）を指定すると、そのジャンルの枠だけを作る。"
                      "そのジャンルが全部作ってあれば、作り直す")
    bl_options = {"REGISTER", "UNDO"}

    genre: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        g = getattr(props, "genre", "")
        lbl = dict(_AP_EASY_GENRES).get(g)
        if lbl:
            return ("表示枠の名前が「%s」の物理を作る（体の当たりがまだ無ければ先に作り、最後にグループと貫通を直す）。"
                    "全部作ってあれば作り直す。ほかのジャンルの物理は変えない" % lbl)
        return cls.bl_description

    def execute(self, context):
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        notes = []
        _AP_FR_EASY[0] += 1
        try:
            return self._run(context, root, arm, notes)
        finally:
            _AP_FR_EASY[0] -= 1

    def _run(self, context, root, arm, notes):
        try:
            # 物理ボーンが表示枠で分かれていなければ、先にボーン名から枠へ分ける（分かれている枠はそのまま）
            try:
                if "FINISHED" in bpy.ops.mmd_pbe.ap_frames_split():
                    notes.append("表示枠の整理")
            except Exception:
                pass
            _ap_fr_activate(context, arm)
            nb, rows, use = _ap_easy_plan(root, arm)
            label = dict(_AP_EASY_GENRES).get(self.genre, "")
            if self.genre:
                # ジャンルを指定: そのジャンルの枠だけ。まだの枠があればそれを、全部作ってあれば全部を作り直す
                mine = [i for i, r in enumerate(rows) if _ap_up_base_of_key(r[1]) == self.genre
                        and _ap_fr_foreign(root, r[2]) == 0]
                if not mine:
                    self.report({"WARNING"}, "「%s」の表示枠が見つかりません（表示枠の名前に「%s」などの言葉が要ります）"
                                % (label or self.genre, label or self.genre))
                    return {"CANCELLED"}
                todo = [i for i in mine if use[i]] or mine
                use = [i in todo for i in range(_AP_FR_MAX)]
            if nb == 0:
                if "FINISHED" in bpy.ops.mmd_pbe.ap_body_rigids():
                    notes.append("体の基礎剛体")
                _ap_fr_activate(context, arm)
            label = dict(_AP_EASY_GENRES).get(self.genre, "")
            n_use = sum(1 for u in use if u)
            if n_use:
                if "FINISHED" in bpy.ops.mmd_pbe.ap_frames_build(use=use, overwrite=True):
                    notes.append("物理 %d 枠" % n_use)
                _ap_fr_activate(context, arm)
            if not _ap_tagged(root, "BODY", "RIGID_BODY") and not n_use:
                self.report({"WARNING"}, "作れる物がありませんでした")
                return {"CANCELLED"}
            if "FINISHED" in bpy.ops.mmd_pbe.ap_assign_groups():
                notes.append("グループ")
            _ap_fr_activate(context, arm)
            if "FINISHED" in bpy.ops.mmd_pbe.ap_resolve_penetration(scope="TAGGED"):
                notes.append("貫通の直し")
        except Exception as e:
            self.report({"ERROR"}, "途中で止まりました: %s" % str(e).strip().splitlines()[-1])
            return {"CANCELLED"}
        msg = "%sが終わりました（%s）" % (("「%s」" % label) if label else "おまかせ", "・".join(notes))
        if label:
            self.report({"INFO"}, msg)
            return {"FINISHED"}
        skipped = [f for f, k, b in _ap_fr_rows(root, arm) if not k and b and f.strip() not in _AP_FR_STD_FRAMES]
        if skipped:
            msg += "。何の物理か見分けられない枠には作っていません: " + "、".join(skipped[:6])
        if not rows:
            msg += "。物理を作れる表示枠がありません（詳細設定の「表示枠を分ける」を試してください）"
        elif not n_use:
            msg += "。新しく作る枠はありませんでした"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 表示枠の名前で物理を作る
# ---------------------------------------------------------------------
# 長い後ろ髪は、房どうしを横ジョイントでつなぐ（髪の幕）。
#   手元の 70 体の後ろ髪で、4 段以上の長い髪（3 本以上）は、ほとんど（32 体中 29 体）が横ジョイントでつないでいた。
#   横ジョイントの無い後ろ髪は、ほぼ 1 段の短い髪だった。
#   配布されているモデル H: 横 65 本（回転 ±30〜45°、移動 0、バネなし）。外すと、肩幅に広がった房が
#   内側へ倒れて（先の横の動き 0.91 → 2.10）、肩のフリルを突き抜けた。1 本ずつ作ったときも 2.07 で同じだった。
#   房の間の距離を保つだけなので、回転はゆるく、移動は 0、バネなし。輪（ぐるり一周）と斜めは作らない。
_AP_FR_CURTAIN_STRANDS = 3
_AP_FR_CURTAIN_ROWS = 4
_AP_FR_CURTAIN_SIDE_DEG = 30.0


def _ap_fr_hair_curtain(arm, fname, bones):
    """表示枠（fname, bones）が、横ジョイントでつなぐ長い後ろ髪か。"""
    if _ap_fr_hair_part(fname) != "後ろ髪":
        return False
    try:
        chains = _ap_chains_from_bones(arm, list(bones))
    except Exception:
        return False
    if len(chains) < _AP_FR_CURTAIN_STRANDS:
        return False
    return sum(len(c) for c in chains) / float(len(chains)) >= _AP_FR_CURTAIN_ROWS


def _ap_fr_curtain_apply(s):
    """いまの設定（髪のプリセットを読んだあと）に、後ろ髪の幕の横ジョイントを足す。"""
    import math
    a = math.radians(_AP_FR_CURTAIN_SIDE_DEG)
    s.ap_side_joints = True
    s.ap_side_loop = False
    s.ap_diag_joints = False
    for suf in ("top", "bottom"):
        setattr(s, "ap_s_ang_lower_%s" % suf, (-a, -a, -a))
        setattr(s, "ap_s_ang_upper_%s" % suf, (a, a, a))
        setattr(s, "ap_s_lin_lower_%s" % suf, (0.0, 0.0, 0.0))
        setattr(s, "ap_s_lin_upper_%s" % suf, (0.0, 0.0, 0.0))
        setattr(s, "ap_s_spring_lin_%s" % suf, (0.0, 0.0, 0.0))
        setattr(s, "ap_s_spring_ang_%s" % suf, (0.0, 0.0, 0.0))


class MMDPBE_OT_ap_frames_build(Operator):
    bl_idname = "mmd_pbe.ap_frames_build"
    bl_label = "表示枠の名前で物理を作る"
    bl_description = ("表示枠ごとに、枠の名前からプリセットを決めて、その枠のボーンへ物理を作る。"
                      "枠と同じ名前の自作プリセットがあればそれを使い、無ければ"
                      "「髪」「スカート」「裾」「リボン」などの言葉から組み込みを選ぶ。"
                      "標準・準標準ボーンと IK は飛ばす")
    bl_options = {"REGISTER", "UNDO"}

    use: BoolVectorProperty(name="作る", size=_AP_FR_MAX, default=[True] * _AP_FR_MAX)
    overwrite: BoolProperty(
        name="既存を作り直す", default=True,
        description="そのボーンにこのアドオンで作った物理がすでにあれば、消してから作り直す"
                    "（体の基礎剛体とガードは残す）。オフだと重ねて作る")

    def invoke(self, context, event):
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        rows = _ap_fr_buildable(_ap_fr_rows(root, arm))
        if not rows:
            self.report({"WARNING"}, "プリセットを決められる表示枠がありません"
                        "（「表示枠を自動で分ける」を先に試してください）")
            return {"CANCELLED"}
        # 元から物理の入っているボーン（このアドオン以外で作った剛体）の枠は、初めは外しておく
        # すでにこのアドオンで物理を作ってある枠も外しておく（調整した設定を、うっかり作り直して消さないように）
        # 枠を分け直したあとなど、枠とグループの中身が合っていないものはチェックを入れておく。
        self.use = [(i >= len(rows) or (_ap_fr_foreign(root, rows[i][2]) == 0
                                        and not _ap_fr_built(root, rows[i][0], rows[i][2])))
                    for i in range(_AP_FR_MAX)]
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context):
        layout = self.layout
        root = _pmxe_model_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            layout.label(text="MMDモデルが見つかりません", icon="ERROR")
            return
        rows = _ap_fr_rows(root, arm)
        build = _ap_fr_buildable(rows)
        col = layout.column(align=True)
        col.label(text="%s の表示枠 → 使うプリセット" % root.name)
        skip_saki = context.scene.mmd_pbe.ap_skip_saki
        n_saki_all = 0
        for i, (fname, key, bones) in enumerate(build):
            foreign = _ap_fr_foreign(root, bones)
            n_saki = sum(1 for b in bones if _ap_is_saki_bone(arm, b)) if skip_saki else 0
            n_saki_all += n_saki
            txt = "%s → %s（ボーン %d本）" % (fname, _ap_group_label(key), len(bones) - n_saki)
            if key.startswith(_AP_UP_PREFIX):
                txt += " ※自作プリセット"
            r = col.row(align=True)
            r.prop(self, "use", index=i, text=txt)
            if foreign:
                r.label(text="元の剛体 %d個あり" % foreign, icon="ERROR")
            made = _ap_fr_made(root, bones)
            if made and _ap_fr_built(root, fname, bones):
                r.label(text="作成済み 剛体 %d個" % made, icon="CHECKMARK")
            elif made:
                r.label(text="枠が変わったので作り直し", icon="FILE_REFRESH")
        rest = [r for r in rows if not r[1] and r[2]]
        if rest:
            sub = layout.column(align=True)
            sub.active = False
            sub.label(text="プリセットを決められない枠（作りません）:")
            for fname, _k, bones in rest[:6]:
                sub.label(text="    %s（ボーン %d本）" % (fname, len(bones)))
            if len(rest) > 6:
                sub.label(text="    ほか %d 枠" % (len(rest) - 6))
        layout.prop(self, "overwrite")
        if n_saki_all:
            layout.label(text="先ボーン %d 本は対象外です（本数には入れていません）" % n_saki_all, icon="INFO")
        layout.label(text="枠と同じ名前の自作プリセットがあれば、それが優先されます", icon="INFO")
        layout.label(text="作った物理は、枠の名前のグループとして一覧に並びます", icon="INFO")
        layout.label(text="作成済みの枠にチェックを入れると、プリセットの値で作り直します", icon="INFO")

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        rows = _ap_fr_buildable(_ap_fr_rows(root, arm))
        if not rows:
            self.report({"WARNING"}, "プリセットを決められる表示枠がありません")
            return {"CANCELLED"}
        # いまの設定は作業用に書き換わるので、終わったら元へ戻す
        snap = _ap_up_collect(s, {"MAIN", "PEN", "GROUP", "BODY"})
        from .autophys import _AP_AUTO_FP_KEY
        fp0 = context.scene.get(_AP_AUTO_FP_KEY)      # 作業で書き換わる「自動の値」の覚えも、終わったら戻す
        key0 = s.ap_preset_key
        unit0 = s.ap_unit_active
        act0 = context.view_layer.objects.active
        act0_name = act0.name if act0 is not None else ""
        prev = ops_autophys._ap_leave_edit(context)
        done, failed, removed = [], [], 0
        _AP_HEAL_HOLD[0] += 1          # 途中ではつなぎ直さない（親になる枠がまだ出来ていないことがある）
        try:
            for i, (fname, key, bones) in enumerate(rows):
                if not self.use[i]:
                    continue
                if self.overwrite:
                    removed += _ap_fr_delete_on_bones(root, bones)
                # 消したあとでも必ずこのモデルが対象になるようにする
                _ap_fr_activate(context, arm)
                if _pmxe_model_root(context) is not root:
                    failed.append("%s（対象モデルを特定できません）" % fname)
                    continue
                try:
                    r = bpy.ops.mmd_pbe.ap_preset(preset=key)       # プリセットの数値を読み込む
                    if "FINISHED" not in r:
                        raise RuntimeError("プリセットを読み込めません")
                    # 組み込みの髪で、長い後ろ髪なら、房どうしを横ジョイントでつなぐ（自作プリセットはそのまま）
                    if (key == "HAIR" and not s.ap_side_joints
                            and _ap_fr_hair_curtain(arm, fname, bones)):
                        _ap_fr_curtain_apply(s)
                    ops_autophys._AP_BONE_OVERRIDE[0] = list(bones)
                    ops_autophys._AP_UNIT_OVERRIDE[0] = fname        # グループ名は枠の名前
                    # 既存の削除は上で済ませてある（「既存を作り直す」がオフなら重ねて作る）
                    r = bpy.ops.mmd_pbe.ap_chain_build(overwrite=False)
                    if "FINISHED" not in r:
                        raise RuntimeError("物理を作れませんでした")
                except Exception as e:
                    failed.append("%s（%s）" % (fname, str(e).strip().splitlines()[-1]))
                    continue
                finally:
                    ops_autophys._AP_BONE_OVERRIDE[0] = None
                    ops_autophys._AP_UNIT_OVERRIDE[0] = None
                bs = set(bones)
                nr = sum(1 for o in _ap_tagged(root, _ap_current_key(s), "RIGID_BODY")
                         if o.mmd_rigid.bone in bs)
                done.append("%s→%s 剛体%d" % (fname, _ap_group_label(key), nr))
        finally:
            ops_autophys._AP_BONE_OVERRIDE[0] = None
            ops_autophys._AP_UNIT_OVERRIDE[0] = None
            _ap_up_apply(s, snap)
            if fp0 is not None:
                context.scene[_AP_AUTO_FP_KEY] = fp0
            s.ap_preset_key = key0
            # 編集中のグループは元のまま（作り直されて無くなっていたら選択を外す）
            s.ap_unit_active = unit0 if (unit0 and _ap_unit_objs(root, unit0)) else ""
            # アクティブは元のオブジェクトへ（消えていたらこのモデルのアーマチュア）
            _ap_fr_activate(context, bpy.data.objects.get(act0_name) or arm)
            ops_autophys._ap_restore_mode(context, prev)
            _AP_HEAL_HOLD[0] = max(0, _AP_HEAL_HOLD[0] - 1)
        _ap_heal_joints(root, arm)
        _post_apply_refresh(context)
        if not done and not failed:
            self.report({"WARNING"}, "作る枠が選ばれていません")
            return {"CANCELLED"}
        msg = "表示枠 %d 個から物理を作りました（%s）" % (len(done), " / ".join(done))
        if removed:
            msg += "（既存 %d 個を作り直し）" % removed
        if failed:
            msg += " ／ 失敗: " + "、".join(failed)
        self.report({"WARNING"} if failed else {"INFO"}, msg)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 物理ボーンを表示枠に自動で分ける
# ---------------------------------------------------------------------
def _ap_fr_split_plan(root, arm, hair_detail=True):
    """物理ボーンのうち、まだ「プリセットの決まる枠」に入っていないものの振り分け先を決める。

    戻り値 [(振り分け先の枠名, [ボーン名], 新しく作る枠か)]（ボーン順）。

    対象になるボーン:
      ・名前から物理の種類（髪・尻尾・胸・紐やアクセサリ・スカート・服）が分かる
      ・標準・準標準、IK、ダミーではない
      ・どの枠にも入っていない、または「[物理]」「その他」「体(下)」のように
        名前からプリセットを決められない枠に入っている
      ・布（スカート・袖や裾）の枠に入っているが、その枠の主な部位とは別の部位
        （「服」の枠に入った襟や袖ベルト）。枠ごと横ジョイントで繋ぐと、関係のない部位まで
        繋がってしまうので、部位ごとの枠へ出す
    振り分け先:
      ・親ボーンと同じ部位（名前の幹が同じ、または自分の名前からは種類が分からない）なら
        親と同じ枠。先端ボーンだけが別の枠に離れるのを防ぐ
      ・髪・尻尾・胸・紐やアクセサリ … 種類ごとに1枠
      ・スカートや服（布）… ボーン名の幹ごとに1枠（上着／ベスト裾 など）
    hair_detail=True のとき、髪は部位ごと（前髪／横髪／後ろ髪／ポニーテール／ツインテール）の枠へ分ける。
      ・名前から部位が分からない髪（アホ毛など）は「髪」のまま
      ・「髪」のように部位の分からない髪の枠にすでに入っているボーンも、部位が分かるものは取り出す
      ・名前から部位の分からない子ボーンは、親と同じ枠"""
    frames = root.mmd_root.display_item_frames
    std = _ap_fr_standard(arm)
    by_j = _ap_fr_by_name_j(arm)
    where = {}                       # ボーン名 → 最初に入っている枠の番号
    for fi, f in enumerate(frames):
        for d in f.data:
            if d.type != "BONE":
                continue
            bn = _ap_fr_bone_of(arm, d.name, by_j)
            if bn:
                where.setdefault(bn, fi)
    fkey = [("" if f.is_special else _ap_fr_preset_key(f.name)) for f in frames]
    existing = {f.name for f in frames}
    placed = {}                      # ボーン名 → 入っている（入れる）枠名。物理の枠だけ
    plan, order = {}, []
    # 布の枠に別々の部位が混ざっていたら、いちばん大きい部位だけ残して、ほかは部位名の枠へ出す
    moved_out = {}                   # ボーン名 → 出す先の枠名
    for fi, f in enumerate(frames):
        if f.is_special or _ap_up_base_of_key(fkey[fi]) not in ("SKIRT", "SLEEVE"):
            continue
        members = [b.name for b in arm.data.bones
                   if where.get(b.name) == fi and _ap_fr_usable(arm, b.name, std)]
        chains = _ap_chains_from_bones(arm, members) if members else []
        if len(chains) < 2:
            continue
        by_base = {}
        for g in _ap_part_groups(arm, chains):
            base = _ap_part_base(chains[g[0]][0].name)
            by_base.setdefault(base, []).extend(pb.name for ci in g for pb in chains[ci])
        if len(by_base) < 2:
            continue
        main = max(by_base, key=lambda k: len(by_base[k]))
        for base, bones in by_base.items():
            if base == main or base == f.name or not _ap_fr_preset_key(base):
                continue             # 残す部位／プリセットを決められない名前はそのまま
            for bn in bones:
                moved_out[bn] = base
    def add(name, target):
        placed[name] = target
        if target not in plan:
            plan[target] = []
            order.append(target)
        plan[target].append(name)

    def hair_target(b, default):
        """髪のボーンの振り分け先。名前から部位が分かればその枠。分からなければ、親が髪の部位の枠に
        入っているならそこ。どちらでもなければ default。"""
        part = _ap_fr_hair_part(b.name)
        if part:
            return part
        par = b.parent
        pt = placed.get(par.name) if par is not None else None
        if pt in _AP_FR_HAIR_FRAMES:
            return pt
        return default

    # 親が先に決まるよう、根元に近い順に見る
    depth = lambda b: len(b.parent_recursive)
    for b in sorted(arm.data.bones, key=depth):
        name = b.name
        if not _ap_fr_usable(arm, name, std):
            continue
        fi = where.get(name)
        if fi is not None and frames[fi].is_special:
            continue                 # Root枠のものは触らない
        if name in moved_out:
            target = moved_out[name]            # 別の部位なので、部位名の枠へ出す
            placed[name] = target
            if target not in plan:
                plan[target] = []
                order.append(target)
            plan[target].append(name)
            continue
        if fi is not None and fkey[fi]:
            cur = frames[fi].name
            # 髪を細かく分ける: 「髪」のように部位の分からない髪の枠に入っているものは、部位の枠へ出す
            if (hair_detail and _ap_up_base_of_key(fkey[fi]) == "HAIR"
                    and _ap_fr_hair_part(cur) is None
                    and _ap_fr_kind(name, head=_ap_fr_under_head(arm, name)) in (None, "HAIR")):
                target = hair_target(b, cur)
                if target != cur:
                    add(name, target)
                    continue
            placed[name] = cur                  # すでに分かれている
            continue
        kind = _ap_fr_kind(name, head=_ap_fr_under_head(arm, name))
        target = None
        par = b.parent
        ptarget = placed.get(par.name) if par is not None else None
        if ptarget and (kind is None or _ap_fr_stem(name) == _ap_fr_stem(par.name)):
            target = ptarget         # 親と同じ部位
        elif kind is not None:
            target = _AP_FR_KIND_FRAME.get(kind)
            if kind == "HAIR" and hair_detail:
                target = hair_target(b, target)     # 髪は部位ごと
            if target is None:       # 布は部位ごと
                target = _ap_fr_stem(name)
                if not _ap_fr_preset_key(target):
                    target = _AP_FR_KIND_LABEL[kind]
        if target is None:
            continue
        placed[name] = target
        if target not in plan:
            plan[target] = []
            order.append(target)
        plan[target].append(name)
    # 枠の中はボーンの並び順にそろえる
    idx = {b.name: i for i, b in enumerate(arm.data.bones)}
    for t in order:
        plan[t].sort(key=lambda n: idx[n])
    return [(t, plan[t], t not in existing) for t in order]


class MMDPBE_OT_ap_frames_split(Operator):
    bl_idname = "mmd_pbe.ap_frames_split"
    bl_label = "表示枠を自動で分ける"
    bl_description = ("物理ボーンが表示枠で分かれていないとき、ボーン名から自動で枠に分ける。"
                      "髪・尻尾・胸・紐やアクセサリは種類ごとに1枠、スカートや上着などの布は"
                      "部位ごとに1枠。「[物理]」「その他」のような枠に混ざっているものも取り出す。"
                      "「服」のような布の枠に、襟や袖ベルトなど別の部位が混ざっていたら、部位ごとの枠へ出す。"
                      "髪は、前髪・横髪・後ろ髪・ポニーテール・ツインテールの枠へ分けられる。"
                      "標準・準標準ボーンと、すでに分かれている枠はそのまま。"
                      "分けたボーンは、枠と同じ名前のボーングループにも入れる")
    bl_options = {"REGISTER", "UNDO"}

    hair_detail: BoolProperty(
        name="髪を部位ごとに分ける", default=True,
        description="髪を、前髪・横髪・後ろ髪・ポニーテール・ツインテールの枠へ分ける。"
                    "枠ごとに別のグループになるので、数値を別々に変えられる。"
                    "すでに「髪」の枠に入っているボーンも、名前から部位が分かるものは取り出す。"
                    "名前から部位の分からない髪（アホ毛など）は「髪」のまま。"
                    "オフなら髪は1つの枠にまとめる")

    def invoke(self, context, event):
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        if not _ap_fr_split_plan(root, arm, self.hair_detail) and not _ap_fr_split_plan(root, arm, True):
            self.report({"INFO"}, "分ける物理ボーンはありません（すでに表示枠で分かれています）")
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        root = _pmxe_model_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            layout.label(text="MMDモデルが見つかりません", icon="ERROR")
            return
        layout.prop(self, "hair_detail")
        plan = _ap_fr_split_plan(root, arm, self.hair_detail)
        col = layout.column(align=True)
        if not plan:
            col.label(text="分ける物理ボーンはありません", icon="INFO")
        else:
            col.label(text="%s のボーンを次の表示枠へ分けます" % root.name)
        for target, bones, is_new in plan[:20]:
            key = _ap_fr_preset_key(target)
            col.label(text="    %s%s … %d本 → %s" % (
                target, "（新規）" if is_new else "", len(bones),
                _ap_group_label(key) if key else "プリセットなし"))
        if len(plan) > 20:
            col.label(text="    ほか %d 枠" % (len(plan) - 20))
        layout.label(text="名前から種類の分からないボーンは動かしません", icon="INFO")

    def execute(self, context):
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        frames = root.mmd_root.display_item_frames
        # 改名で枠の項目名が古いままのもの（腕.L と 腕_L、スカート_0_1 と スカート_07）は先に直す
        fixed = _ap_fr_repair(frames, arm)
        plan = _ap_fr_split_plan(root, arm, self.hair_detail)
        if not plan:
            self.report({"INFO"}, "分ける物理ボーンはありません（すでに表示枠で分かれています）")
            return {"CANCELLED"}
        moved = created = grouped = 0
        left_all = set()             # ボーンを取り出した枠の名前（全部の振り分けを通して）
        for target, bones, _is_new in plan:
            bs = set(bones)
            left = set()             # ボーンを取り出した元の枠の名前
            # 元の枠から外す（特殊枠は触らない）
            for f in frames:
                if f.is_special or f.name == target:
                    continue
                for di in range(len(f.data) - 1, -1, -1):
                    d = f.data[di]
                    if d.type == "BONE" and d.name in bs:
                        f.data.remove(di)
                        left.add(f.name)
            fr = next((x for x in frames if x.name == target and not x.is_special), None)
            if fr is None:
                fr = frames.add()
                fr.name = target
                created += 1
            have = {d.name for d in fr.data if d.type == "BONE"}
            for bn in bones:
                if bn in have:
                    continue
                d = fr.data.add()
                d.type = "BONE"
                d.name = bn
                have.add(bn)
                moved += 1
            # 同じ名前のボーングループにも入れる（取り出した元の枠のグループからは外す）
            grouped += _frame_bones_to_group(arm, target, bones, leave=left)
            left_all |= left
        # ボーンを全部取り出して空になった枠は消す（「髪」を部位ごとに分けきったあとなど）
        emptied = []
        targets = {t for t, _b, _n in plan}
        for fi in range(len(frames) - 1, -1, -1):
            f = frames[fi]
            if (not f.is_special and f.name in left_all and f.name not in targets
                    and len(f.data) == 0):
                emptied.append(f.name)
                frames.remove(fi)
        if emptied:
            try:
                mr = root.mmd_root
                mr.active_display_item_frame = max(0, min(mr.active_display_item_frame, len(frames) - 1))
            except Exception:
                pass
        msg = "物理ボーン %d 本を表示枠 %d 個へ分けました（新しい枠 %d 個: %s）" % (
            moved, len(plan), created, "、".join(t for t, _b, _n in plan[:8]))
        if emptied:
            msg += "（空になった枠を消しました: %s）" % "、".join(reversed(emptied))
        if grouped:
            msg += "（同じ名前のボーングループにも %d 本入れました）" % grouped
        if fixed:
            msg += "（枠の古いボーン名 %d 件を直しました）" % fixed
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_ap_group_rebuild(Operator):
    bl_idname = "mmd_pbe.ap_group_rebuild"
    bl_label = "作り直す"
    bl_description = ("そのプリセットの物理を、同じボーンに、いまの設定で作り直す。"
                      "数値を変えてこのボタンを押せば、ボーンを選び直さずに試せる。"
                      "別のプリセットを選んでいるときは、先にこのプリセットへ切り替える。"
                      "体の基礎剛体の行では、体の基礎剛体を作り直す")
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        key = self.group or _ap_current_key(s)
        if key == "BODY":
            _ap_fr_activate(context, arm)
            return bpy.ops.mmd_pbe.ap_body_rigids()
        olds = [o for o in _ap_tagged(root, key) if _mmd_type(o) in ("RIGID_BODY", "JOINT")]
        have = {o.mmd_rigid.bone for o in olds if _mmd_type(o) == "RIGID_BODY"}
        bones = [b.name for b in arm.data.bones if b.name in have]      # ボーンの並び順で
        if not bones:
            self.report({"WARNING"}, "「%s」の物理がありません" % _ap_group_label(key))
            return {"CANCELLED"}
        if key != _ap_current_key(s):
            # 別のプリセットを選んでいたら切り替える（選ぶと読み込む設定なら数値も読み込まれる）
            try:
                s.ap_preset = key
            except Exception:
                self.report({"ERROR"}, "プリセット「%s」が見つからないので作り直せません" % _ap_group_label(key))
                return {"CANCELLED"}
        prev = ops_autophys._ap_leave_edit(context)
        n_old = 0
        for o in sorted(olds, key=lambda x: 0 if _mmd_type(x) == "JOINT" else 1):   # 先にジョイント
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                n_old += 1
            except Exception:
                pass
        _purge_dead_physics(root)
        _ap_fr_activate(context, arm)
        result = {"CANCELLED"}
        try:
            ops_autophys._AP_BONE_OVERRIDE[0] = list(bones)
            result = bpy.ops.mmd_pbe.ap_chain_build()
        except RuntimeError as e:
            self.report({"ERROR"}, "作り直しに失敗しました: %s" % str(e).strip().splitlines()[-1])
        finally:
            ops_autophys._AP_BONE_OVERRIDE[0] = None
            ops_autophys._ap_restore_mode(context, prev)
        if "FINISHED" not in result:
            _ap_heal_joints(root, arm)      # 作れなかったときも、消したぶんのつなぎ直しはしておく
            return {"CANCELLED"}
        nr = len(_ap_tagged(root, key, "RIGID_BODY"))
        nj = len(_ap_tagged(root, key, "JOINT"))
        self.report({"INFO"}, "「%s」を作り直しました（ボーン %d 本 → 剛体 %d / ジョイント %d。古い %d 個を削除）"
                    % (_ap_group_label(key), len(bones), nr, nj, n_old))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# グループ（一覧で選んで、作り直したり数値を変えたりする単位）
# ---------------------------------------------------------------------
def _ap_unit_load(s, root, name):
    """グループ name を編集対象にして、そのグループを作ったときの設定を読み込む。

    戻り値: "CFG"（記録から読んだ）/ "PRESET"（記録の無い古い物理なのでプリセットの値）/
            ""（そのグループが無い）。"""
    e = _ap_units(root).get(name)
    if e is None:
        return ""
    cfg = _ap_unit_cfg_parse(e["cfg"])
    key = (cfg or {}).get("preset") or e["preset"]
    if key:
        s.ap_preset_key = key
    if cfg and cfg.get("values"):
        _ap_up_apply(s, cfg["values"])
        how = "CFG"
    else:
        _ap_kind_adjust(s)
        _ap_load_preset_into(s, key)
        how = "PRESET"
    s.ap_unit_active = name
    # 大きさ（幅・高さ・奥行など）の記録が無いグループは、いまの剛体から入れる（列ごと・段ごとに並べて、根元と先の段の値）
    vals = (cfg or {}).get("values") or {}
    if not any(k.startswith("ap_dim_") and any(float(x) > 0 for x in (vals.get(k) or ())) for k in vals):
        from .autophys import _ap_dims_fill, _ap_auto_stamp, _AP_CHAIN_KEY, _AP_LEVEL_KEY
        cols = {}
        for o in _ap_unit_objs(root, name, "RIGID_BODY"):
            if o.mmd_rigid.type == "0" or _ap_is_balancer(o):
                continue
            cols.setdefault(str(o.get(_AP_CHAIN_KEY)), {})[int(o.get(_AP_LEVEL_KEY) or 0)] = o
        grid = [[col.get(i) for i in range(max(col) + 1)] for col in cols.values() if col]
        from .autophys import _AP_DIM_QUIET
        _AP_DIM_QUIET[0] += 1
        try:
            for k in ("ap_dim_w", "ap_dim_h", "ap_dim_d", "ap_dim_r", "ap_dim_c", "ap_dim_top_r", "ap_dim_tip_r"):
                setattr(s, k, (0.0, 0.0))
        finally:
            _AP_DIM_QUIET[0] -= 1
        _ap_auto_stamp(s)
        _ap_dims_fill(s, grid)
    from .autophys import _ap_auto_stamp
    # 読み込んだ値が、手で変える前の値。作ったときに手で変えていた欄は、その印も戻す
    _ap_auto_stamp(s, user=(cfg or {}).get("edited", ()) if how == "CFG" else ())
    return how


# ---------------------------------------------------------------------
# 剛体・ジョイントの並び順（PMX での番号順）
#   表示枠の順 → 枠の中はボーンの順。PMXE で開いたとき、表示枠と同じ並びで探せる。
#   mmd_tools は、オブジェクト名の先頭の「NNN_」を並び順として使う（書き出しも名前順）。
# ---------------------------------------------------------------------
_AP_ORDER_PREFIX_RE = re.compile(r"^[0-9A-Z]{3}_")      # mmd_tools の MoveObject と同じ決まり
_AP_ORDER_BIG = 10 ** 6


def _ap_bone_rank(arm):
    """ボーン名 → 剛体・ジョイントを並べるときのボーンの順。

    親子をたどった順（親 → その子孫を全部 → 次のきょうだい）。きょうだいどうしは PMX のボーン番号の順、
    番号の無いボーンはそのあとに名前の順（HA2 は HA10 より前）。
    ボーン番号の順そのままだと、番号が段ごと（横一列ずつ）に振られたモデルで、スカートの剛体が
    1 段目を全部 → 2 段目を全部 と並び、列ごとの連番の名前（スカート, _01, _02 …）がばらばらに見えた。
    列（根元 → 先）をひとまとまりにする。"""
    from .utils import _natural_key

    def sib_key(pb):
        try:
            bid = int(pb.mmd_bone.bone_id)
        except Exception:
            bid = -1
        return (0, bid, ()) if bid >= 0 else (1, 0, tuple(_natural_key(pb.name)))

    out = {}
    todo = sorted((pb for pb in arm.pose.bones if pb.parent is None), key=sib_key, reverse=True)
    while todo:
        pb = todo.pop()
        out[pb.name] = len(out)
        todo.extend(sorted(pb.children, key=sib_key, reverse=True))
    return out


def _ap_frame_rank(root, arm):
    """ボーン名 → 表示枠の順番（そのボーンが最初に入っている枠）。枠の古いボーン名も引き当てる。"""
    by_j = _ap_fr_by_name_j(arm)
    out = {}
    for fi, f in enumerate(root.mmd_root.display_item_frames):
        for d in f.data:
            if d.type != "BONE":
                continue
            bn = _ap_fr_bone_of(arm, d.name, by_j)
            if bn and bn not in out:
                out[bn] = fi
    return out


def _ap_order_base(o):
    """並び順の番号（NNN_）を除いた、オブジェクトの元の名前。

    「HA1_R」のように、名前そのものが英数字 3 文字＋「_」で始まる剛体は、先頭を番号と取り違えると「R」だけになる
    （ボーン名 HA1_R〜HA9_R の剛体が 207_R〜215_R になった）。剛体・ジョイントの名前（name_j）と見比べて決める。
    すでに欠けてしまった名前は、name_j から戻す。"""
    nm = o.name
    nj = ""
    try:
        nj = (o.mmd_joint.name_j if _mmd_type(o) == "JOINT" else o.mmd_rigid.name_j) or ""
    except Exception:
        nj = ""
    # 名前が name_j そのもの（同名の 2 個目は .001 付き）なら、番号はまだ付いていない
    if nj and (nm == nj or (nm.startswith(nj + ".") and nm[len(nj) + 1:].isdigit())):
        return nm
    m = _AP_ORDER_PREFIX_RE.match(nm)
    if not m:
        return nm
    base = nm[m.end():]
    # 末尾の番号が欠けた名前（name_j が base＋「_100」など）は、name_j に戻す。
    # 名前の整形アドオンが、末尾の 3 桁を連番とみなして削っていた（133_J_100 → 133_J。2026-11-27）。
    # 複製（.001 など、name_j と違う名前）は、そのままにする
    if nj and base != nj and nj.startswith(base) and re.fullmatch(r"(?:[._]\d+)+", nj[len(base):]):
        return nj
    if nj and base != nj:
        # 欠けた名前: name_j の先頭 4 文字を番号として削った残りと同じなら、name_j に戻す
        core = base.rsplit(".", 1)[0] if (len(base) > 4 and base[-4] == "." and base[-3:].isdigit()) else base
        mj = _AP_ORDER_PREFIX_RE.match(nj)
        if mj and nj[mj.end():] == core:
            return nj
    return base


def _ap_apply_order(objs):
    """objs の順に、名前の先頭の番号（NNN_）を振り直す。番号の変わった数を返す。
    途中で同じ名前にぶつかると Blender が「.001」を付けてしまうので、いったん仮の名前にしてから付け直す。"""
    plan = []
    for i, o in enumerate(objs):
        plan.append((o, "%03d_%s" % (i, _ap_order_base(o))))
    todo = [(o, want) for o, want in plan if o.name != want]
    if not todo:
        return 0
    for k, (o, _want) in enumerate(todo):
        o.name = "~pbe_order_%05d" % k
    for o, want in todo:
        o.name = want
    return len(todo)


_AP_SIDE_L = re.compile(r"(^左|[_.]L$|[_.]L[_.]|左$)")
_AP_SIDE_R = re.compile(r"(^右|[_.]R$|[_.]R[_.]|右$)")


def _ap_side_rank(*names):
    """左右の順: 中央 0、左 1、右 2。最初に左右の分かる名前で決める（剛体名 → ボーン名）。"""
    for n in names:
        if not n:
            continue
        if _AP_SIDE_L.search(n):
            return 1
        if _AP_SIDE_R.search(n):
            return 2
    return 0


def _ap_sort_physics(root, arm, include_foreign=False):
    """剛体とジョイントを、表示枠の順 → 枠の中はボーンの順 に並べ替える。

    ・剛体は、関連ボーンの入っている表示枠の順。同じ枠の中は 中央 → 左 → 右、その中はボーンの順
      （ユーザー指示 2026-11-27「剛体の並び方を LLLL、RRRR で並べる」。ガードは左右とも同じ体のボーンに乗るので、
      ボーンの順だけでは L・R が交互になった）。
      どの枠にも入っていないボーンの剛体は、そのあとにボーンの順。同じボーンの剛体は、いまの順のまま。
    ・ジョイントは、子側の剛体（ふつう剛体B）のボーンの入っている表示枠の順。
      同じ枠の中は 縦を全部 → 逆縦を全部 → 横を全部 → 斜めを全部（→ 長い房の補助 → おもりの固定）。
      同じ種類の中は 左 → 右、その中はボーンの順
      （ユーザー指示 2026-11-27「縦縦縦縦、横横横横、斜め斜め斜め斜め」。逆縦を元の縦のすぐあとに置くと、縦の並びが途切れた）。
    ・include_foreign=False なら、このアドオンで作っていない剛体・ジョイントは触らない
      （いまの順のまま前に置き、このアドオンのものをそのあとに並べる）。
    戻り値 (番号の変わった剛体の数, ジョイントの数)。"""
    frank = _ap_frame_rank(root, arm)
    brank = _ap_bone_rank(arm)

    def bone_key(bn):
        if not bn:
            return (_AP_ORDER_BIG + 1, _AP_ORDER_BIG)
        return (frank.get(bn, _AP_ORDER_BIG), brank.get(bn, _AP_ORDER_BIG))

    counts = []
    for mmd_type in ("RIGID_BODY", "JOINT"):
        objs = sorted((o for o in _iter_descendants(root) if _mmd_type(o) == mmd_type),
                      key=lambda o: o.name)
        cur = {o: i for i, o in enumerate(objs)}

        def bal_bone(o):
            """重力バランサーのおもり（関連ボーンなし）は、持ち主の剛体のボーンの所に並べる。"""
            try:
                bn = o.get(_AP_BAL_KEY)
            except Exception:
                bn = None
            return bn if isinstance(bn, str) and bn != "-" else ""

        def guard_unit(o):
            if _ap_tag_of(o) != "GUARD":
                return ""
            try:
                u = o.get("mmd_pbe_guard_unit")
            except Exception:
                u = None
            return u if isinstance(u, str) and u else ""

        unit_frame = {}
        if mmd_type == "RIGID_BODY":
            for o in objs:
                gu = guard_unit(o)
                if gu:
                    fk = bone_key(o.mmd_rigid.bone)[0]
                    unit_frame[gu] = min(unit_frame.get(gu, fk), fk)

        def key(o):
            if mmd_type == "RIGID_BODY":
                if _ap_is_balancer(o):
                    fk, bk = bone_key(bal_bone(o))
                    return (fk, _ap_side_rank(bal_bone(o)), bk, 1, cur[o])   # 持ち主のすぐあと
                side = _ap_side_rank(o.mmd_rigid.name_j, o.name, o.mmd_rigid.bone)
                gu = guard_unit(o)
                if gu:
                    # グループのガードは 1 つのまとまりにする（腰・胸・脚とボーンの枠が分かれても、L 全部 → R 全部）
                    return (unit_frame[gu], side, _AP_ORDER_BIG, 0, cur[o])
                fk, bk = bone_key(o.mmd_rigid.bone)
                return (fk, side, bk, 0, cur[o])
            if _ap_is_balancer(o):
                fk, bk = bone_key(bal_bone(o))
                return (fk, 4, 0, 0, bk, cur[o])                        # 縦・横・斜め・補助のあと
            child = _ap_joint_child(o)
            try:
                bn = child.mmd_rigid.bone if child is not None else ""
            except Exception:
                bn = ""
            kind = {"V": 0, "S": 1, "D": 2, "H": 3}.get(_ap_joint_kind(o), 0)
            # 枠の中は、縦を全部 → 横を全部 → 斜めを全部。同じ種類の中はボーンの順
            #（ボーンごとに 縦・横・斜め と交互に並ぶと、PMXE の一覧で種類ごとにまとめて選べない）
            fk, bk = bone_key(bn)
            rev = 1 if _ap_is_reverse(o) else 0
            cname = ""
            try:
                cname = child.mmd_rigid.name_j if child is not None else ""
            except Exception:
                pass
            # 左右は、一覧に見えるジョイントの名前で決める（横の「→ジャケット_1_1_R」は、子が左の剛体でも右に並べる）
            jn = ""
            try:
                jn = o.mmd_joint.name_j
            except Exception:
                pass
            return (fk, kind, rev, _ap_side_rank(jn, o.name, cname, bn), bk, cur[o])

        if include_foreign:
            new = sorted(objs, key=key)
        else:
            new = [o for o in objs if not _ap_tag_of(o)] + sorted((o for o in objs if _ap_tag_of(o)), key=key)
        counts.append(_ap_apply_order(new))
    return tuple(counts)


class MMDPBE_OT_ap_sort_physics(Operator):
    bl_idname = "mmd_pbe.ap_sort_physics"
    bl_label = "剛体・ジョイントを表示枠順に並べる"
    bl_description = ("剛体とジョイントの並び順（PMX での番号順）を、表示枠の順、同じ枠の中はボーンの順に並べ替える。"
                      "ジョイントは枠ごとに、縦、横、斜めの順にまとめ、その中は子側の剛体のボーンの順に並べる。"
                      "このアドオンで作っていない剛体・ジョイントは、いまの順のまま前に残す")
    bl_options = {"REGISTER", "UNDO"}

    include_foreign: BoolProperty(
        name="元からある剛体・ジョイントも並べ替える", default=False,
        description="このアドオンで作っていない剛体・ジョイントも、同じ決まりで並べ替える")

    def execute(self, context):
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        nr, nj = _ap_sort_physics(root, arm, include_foreign=self.include_foreign)
        _post_apply_refresh(context)
        if nr or nj:
            self.report({"INFO"}, "表示枠の順に並べ替えました（番号の変わった剛体 %d 個 / ジョイント %d 個）" % (nr, nj))
        else:
            self.report({"INFO"}, "すでに表示枠の順に並んでいます")
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_pick(Operator):
    bl_idname = "mmd_pbe.ap_unit_pick"
    bl_label = "グループを選ぶ"
    bl_description = ("このグループを選んで編集する。作ったときの設定が下の欄に読み込まれるので、"
                      "数値を変えて「この設定で作り直す」か「数値だけ反映」を押す。"
                      "反映していない変更は、ほかのグループを選ぶと消える")
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        if not self.unit:
            # 選択を外す（設定はそのまま残り、これから作る物理の設定になる）
            s.ap_unit_active = ""
            _ap_up_redraw(context)
            return {"FINISHED"}
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        how = _ap_unit_load(s, root, self.unit)
        if not how:
            self.report({"WARNING"}, "グループ「%s」が見つかりません" % self.unit)
            return {"CANCELLED"}
        if how == "PRESET":
            self.report({"INFO"}, "「%s」には作ったときの記録が無いので、プリセットの値を読み込みました" % self.unit)
        _ap_up_redraw(context)
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_rebuild(Operator):
    bl_idname = "mmd_pbe.ap_unit_rebuild"
    bl_label = "グループを作り直す"
    bl_description = ("このグループの剛体とジョイントを、同じボーンに作り直す。"
                      "編集中のグループなら、いま下の欄に出ている設定で作る。"
                      "ほかのグループなら、そのグループを選んでから、作ったときの設定で作る")
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        name = self.unit or s.ap_unit_active
        e = _ap_units(root).get(name) if name else None
        if e is None:
            self.report({"WARNING"}, "作り直すグループを一覧から選んでください")
            return {"CANCELLED"}
        if name != s.ap_unit_active:
            _ap_unit_load(s, root, name)
        cfg = _ap_unit_cfg_parse(e["cfg"])
        olds = _ap_unit_objs(root, name)
        have = {o.mmd_rigid.bone for o in olds if _mmd_type(o) == "RIGID_BODY"}
        # 作ったときに選んでいたボーン（末端を除く設定で剛体の無いボーンも含む）。
        # ほかのグループの剛体が付いたボーンは、そちらのものなので取り返さない。
        others = {o.mmd_rigid.bone for o in _iter_descendants(root)
                  if _mmd_type(o) == "RIGID_BODY" and _ap_unit_of(o) not in ("", name)}
        want = set(have)
        if cfg:
            want |= {b for b in cfg.get("bones", []) if b not in others}
        bones = [b.name for b in arm.data.bones if b.name in want]      # ボーンの並び順で
        if not bones:
            self.report({"WARNING"}, "「%s」のボーンが見つかりません" % name)
            return {"CANCELLED"}
        prev = ops_autophys._ap_leave_edit(context)
        n_old = 0
        for o in sorted(olds, key=lambda x: 0 if _mmd_type(x) == "JOINT" else 1):   # 先にジョイント
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                n_old += 1
            except Exception:
                pass
        _purge_dead_physics(root)
        _ap_fr_activate(context, arm)
        result = {"CANCELLED"}
        try:
            ops_autophys._AP_BONE_OVERRIDE[0] = list(bones)
            ops_autophys._AP_UNIT_OVERRIDE[0] = name
            # 重なり順と質量の倍率を引き継ぐ（記録の無いグループはプリセットの質量で作り直すので、倍率は 1 に戻る）
            ops_autophys._AP_UNIT_KEEP[0] = (e.get("order"),
                                             (e.get("mass_mul") or 1.0) if (cfg and cfg.get("values")) else 1.0)
            # 記録の無い古い物理は、剛体のあるボーンしか分からない（末端はもう除かれている）
            ops_autophys._AP_SKIP_TIP_OFF[0] = not (cfg and cfg.get("bones"))
            result = bpy.ops.mmd_pbe.ap_chain_build(overwrite=False)
        except RuntimeError as ex:
            self.report({"ERROR"}, "作り直しに失敗しました: %s" % str(ex).strip().splitlines()[-1])
        finally:
            ops_autophys._AP_BONE_OVERRIDE[0] = None
            ops_autophys._AP_UNIT_OVERRIDE[0] = None
            ops_autophys._AP_UNIT_KEEP[0] = None
            ops_autophys._AP_SKIP_TIP_OFF[0] = False
            ops_autophys._ap_restore_mode(context, prev)
        if "FINISHED" not in result:
            _ap_heal_joints(root, arm)      # 作れなかったときも、消したぶんのつなぎ直しはしておく
            return {"CANCELLED"}
        nr = len(_ap_unit_objs(root, name, "RIGID_BODY"))
        nj = len(_ap_unit_objs(root, name, "JOINT"))
        self.report({"INFO"}, "「%s」を作り直しました（ボーン %d 本 → 剛体 %d / ジョイント %d。古い %d 個を削除）"
                    % (name, len(bones), nr, nj, n_old))
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_apply(Operator):
    bl_idname = "mmd_pbe.ap_unit_apply"
    bl_label = "数値だけ反映"
    bl_description = ("編集中のグループに、質量・減衰・回転制限・移動制限・バネの数値だけを反映する。"
                      "剛体は作り直さないので、手で直した位置や大きさはそのまま残る。"
                      "形状・ジョイントの張り方・向きを変えたときは「この設定で作り直す」を使う")
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        name = self.unit or s.ap_unit_active
        e = _ap_units(root).get(name) if name else None
        if e is None or name != s.ap_unit_active:
            self.report({"WARNING"}, "先に一覧でグループを選んでください")
            return {"CANCELLED"}
        scope0 = s.ap_grad_scope
        s.ap_grad_scope = "GROUP"          # 編集中のグループ全体へ
        try:
            r = bpy.ops.mmd_pbe.ap_gradient()
        except RuntimeError as ex:
            self.report({"ERROR"}, "反映に失敗しました: %s" % str(ex).strip().splitlines()[-1])
            return {"CANCELLED"}
        finally:
            s.ap_grad_scope = scope0
        if "FINISHED" not in r:
            return {"CANCELLED"}
        # 記録は、いま反映した数値のぶんだけ書き換える（形や張り方は作り直すまで元のまま）
        cfg = _ap_unit_cfg_parse(e["cfg"])
        if cfg and cfg.get("values"):
            vals = dict(cfg["values"])
            for k, v in _ap_up_collect(s, {"MAIN", "PEN"}).items():
                if _AP_UNIT_GRAD_RE.match(k):
                    vals[k] = v
            from .autophys import _ap_user_edited
            _ap_unit_store(root, name, {"preset": cfg.get("preset") or e["preset"],
                                        "values": vals, "bones": list(cfg.get("bones", [])),
                                        "edited": sorted(set(cfg.get("edited", ())) | _ap_user_edited(s))})
        self.report({"INFO"}, "「%s」の剛体 %d 個 / ジョイント %d 個に数値を反映しました" % (name, e["nr"], e["nj"]))
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_rename(Operator):
    bl_idname = "mmd_pbe.ap_unit_rename"
    bl_label = "グループ名を変える"
    bl_description = "このグループの名前を変える（剛体やジョイントの名前は変わらない）"
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})
    name: StringProperty(name="新しい名前", default="", options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.name = self.unit
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        new = self.name.strip()
        units = _ap_units(root)
        if self.unit not in units or not new or new == self.unit:
            return {"CANCELLED"}
        if new in units:
            self.report({"ERROR"}, "「%s」という名前のグループがすでにあります" % new)
            return {"CANCELLED"}
        n = 0
        for o in _ap_unit_objs(root, self.unit):
            try:
                o[_AP_UNIT_KEY] = new
                n += 1
            except Exception:
                pass
        # そのグループ用の布ガードも、新しい名前へ付け替える
        for o in _iter_descendants(root):
            try:
                if _mmd_type(o) == "RIGID_BODY" and o.get("mmd_pbe_guard_unit") == self.unit:
                    o["mmd_pbe_guard_unit"] = new
            except Exception:
                pass
        if s.ap_unit_active == self.unit:
            s.ap_unit_active = new
        _ap_up_redraw(context)
        self.report({"INFO"}, "グループ名を「%s」から「%s」に変えました（%d 個）" % (self.unit, new, n))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 取り込み: モデルにもとからある基礎剛体・物理剛体を、一覧のグループとして登録する
#   ・ボーン追従の剛体 → 体の基礎剛体。ただし、物理用のボーンに付いていて物理剛体とジョイントで
#     つながっているもの（房の付け根など）は、その物理のグループの根元にする
#   ・物理剛体 → ジョイントでつながったかたまりごとに、衝突グループと名前の種類（髪・スカートなど）を調べ、
#     同じものを 1 つのグループにまとめる
#   剛体やジョイントの数値・衝突グループは変えない（目印を付けるだけ）。
# ---------------------------------------------------------------------
def _ap_adopt_plan(root, arm):
    """取り込みの計画を立てる。
    戻り値: dict(body=[剛体], units=[dict(name, key, group, bodies=[(剛体, 列, 段)], joints=[(ジョイント, 種類, 列, 段)])])"""
    bones = arm.data.bones
    rigs, joints = [], []
    for o in _iter_descendants(root):
        mt = _mmd_type(o)
        if mt == "RIGID_BODY" and not _ap_tag_of(o) and not _ap_is_balancer(o):
            rigs.append(o)
        elif mt == "JOINT" and not _ap_tag_of(o):
            joints.append(o)
    rset = set(rigs)
    std = _ap_fr_standard(arm)

    def bone_of(o):
        bn = o.mmd_rigid.bone
        return bn if bn and bn in bones else ""

    def is_dyn(o):
        return o.mmd_rigid.type != "0"

    adj = {o: set() for o in rigs}
    ends = {}
    for j in joints:
        c = j.rigid_body_constraint
        if c is None or c.object1 is None or c.object2 is None:
            continue
        ends[j] = (c.object1, c.object2)
        if c.object1 in rset and c.object2 in rset:
            adj[c.object1].add(c.object2)
            adj[c.object2].add(c.object1)
    # 物理用のボーンに付いていて、物理剛体とつながっているボーン追従剛体は、物理の根元
    roots_static = {o for o in rigs if not is_dyn(o) and bone_of(o) and _ap_fr_usable(arm, bone_of(o), std)
                    and any(is_dyn(x) for x in adj[o])}
    members = [o for o in rigs if is_dyn(o) or o in roots_static]
    mset = set(members)
    body = [o for o in rigs if o not in mset]

    # ジョイントでつながったかたまり
    comp_of, comps = {}, []
    for o in members:
        if o in comp_of:
            continue
        ci = len(comps)
        stack, cur = [o], []
        comp_of[o] = ci
        while stack:
            x = stack.pop()
            cur.append(x)
            for y in adj[x]:
                if y in mset and y not in comp_of:
                    comp_of[y] = ci
                    stack.append(y)
        comps.append(cur)

    def kind_of(o):
        bn = bone_of(o)
        cands = [bn]
        try:
            cands.append(arm.pose.bones[bn].mmd_bone.name_j if bn else "")
        except Exception:
            pass
        cands.append(o.mmd_rigid.name_j or "")
        for t in cands:
            k = _ap_fr_kind(t) if t else None
            if k:
                return k
        return None

    def majority(vals):
        cnt = {}
        for v in vals:
            if v is not None:
                cnt[v] = cnt.get(v, 0) + 1
        return max(sorted(cnt), key=lambda k: cnt[k]) if cnt else None

    info = []
    for cur in comps:
        dyn = [o for o in cur if is_dyn(o)] or cur
        info.append((majority(int(o.mmd_rigid.collision_group_number) for o in dyn), majority(kind_of(o) for o in cur)))
    # 種類の分からないかたまりは、同じ衝突グループの種類が 1 つに決まっていれば、それに合わせる
    kinds_in = {}
    for g, k in info:
        if k:
            kinds_in.setdefault(g, set()).add(k)
    merged = {}
    for ci, (g, k) in enumerate(info):
        if k is None and len(kinds_in.get(g, ())) == 1:
            k = next(iter(kinds_in[g]))
        merged.setdefault((g, k), []).extend(comps[ci])

    # 表示枠（名前を付けるのに使う）
    frame_of = {}
    try:
        by_j = _ap_fr_by_name_j(arm)
        for fr in root.mmd_root.display_item_frames:
            if fr.is_special:
                continue
            for d in fr.data:
                if d.type != "BONE":
                    continue
                bn = _ap_fr_bone_of(arm, d.name, by_j)
                if bn and bn not in frame_of:
                    frame_of[bn] = fr.name
    except Exception:
        pass
    order = {b.name: i for i, b in enumerate(bones)}
    used = set(_ap_units(root))
    units = []
    for (g, k), objs in sorted(merged.items(), key=lambda kv: (kv[0][0] if kv[0][0] is not None else 99, kv[0][1] or "")):
        ubones = {bone_of(o) for o in objs if bone_of(o)}
        # 列と段: ボーンの親子から（グループの中でいちばん上の祖先が同じものを 1 列にする）
        top, depth = {}, {}
        for bn in ubones:
            b, d, t = bones[bn].parent, 0, bn
            while b is not None:
                if b.name in ubones:
                    d += 1
                    t = b.name
                b = b.parent
            top[bn], depth[bn] = t, d
        chain_ids = {t: i for i, t in enumerate(sorted(set(top.values()), key=lambda n: order.get(n, 0)))}
        extra = len(chain_ids)
        place = {}
        for o in objs:
            bn = bone_of(o)
            if bn:
                place[o] = (chain_ids[top[bn]], depth[bn])
            else:
                place[o] = (extra, 0)
                extra += 1
        # ジョイント: 親子（同じ列）= 縦、同じ段の別の列 = 横、それ以外 = 斜め
        oset = set(objs)
        js = []
        for j, (a, b) in ends.items():
            ina, inb = a in oset, b in oset
            if not ina and not inb:
                continue
            if ina and not inb and b in mset:
                continue            # 別のグループの物理剛体へつながるジョイントは、相手（剛体B）の側のグループで扱う
            if ina and inb:
                (ca, la), (cb, lb) = place[a], place[b]
                if ca == cb:
                    js.append((j, "V", ca, max(la, lb)))
                elif la == lb:
                    js.append((j, "S", ca, la))
                else:
                    js.append((j, "D", ca, min(la, lb)))
            else:
                c, lv = place[b] if inb else place[a]
                js.append((j, "V", c, lv))
        has_side = any(kk != "V" for _j, kk, _c, _l in js)
        key = k or ("SKIRT" if has_side else "RIBBON")
        # 名前の元: ほとんどのボーンが同じ表示枠で、その枠名が同じ種類を指しているなら枠名
        # （「その他」「体(上)」のような、いろいろ入っている枠の名前は使わない）。
        # そうでなければ剛体名の幹（左右と番号を除いたもの）、最後は種類の名前
        fr = majority(frame_of.get(bn) for bn in ubones)
        if fr and (sum(1 for bn in ubones if frame_of.get(bn) == fr) < 0.7 * max(1, len(ubones))
                   or _ap_fr_kind(_ap_fr_clean(fr)) != key):
            fr = None
        stems = [_adopt_stem(o.mmd_rigid.name_j or o.name) for o in objs]
        stem = majority(st or None for st in stems)
        if stem and sum(1 for st in stems if st == stem) < 0.5 * len(objs):
            stem = None
        base = (fr or stem or _ap_group_label(key) or "物理").strip() or "物理"
        sides = [_adopt_side(o.mmd_rigid.name_j or o.name) or _adopt_side(bone_of(o)) for o in objs]
        side = next((sd for sd in ("左", "右") if sum(1 for x in sides if x == sd) >= 0.7 * len(objs)), "")
        units.append(dict(name=base, base=base, stem=stem or "", from_frame=bool(fr), side=side, key=key,
                          group=(g if g is not None else 0) + 1,
                          bodies=[(o,) + place[o] for o in objs], joints=js))
    # 同じ表示枠の名前が複数のグループに付いたら、剛体名の幹のほうを使う（「リボン」の枠にベルトや瓶が入っているモデル）
    cnt = {}
    for u in units:
        cnt[u["base"]] = cnt.get(u["base"], 0) + 1
    by_side = {}
    for u in units:
        by_side.setdefault(u["base"], []).append(u["side"])
    for u in units:
        sd = by_side[u["base"]]
        split_ok = all(sd) and len(set(sd)) == len(sd)      # 左右だけで分けられる（髪（左）・髪（右））なら枠名のまま
        if u["from_frame"] and cnt[u["base"]] > 1 and u["stem"] and not split_ok:
            u["base"] = u["stem"]
    # 同じ名前になったものは、左右で分ける。それでも重なれば衝突グループの番号、最後は連番
    cnt = {}
    for u in units:
        cnt[u["base"]] = cnt.get(u["base"], 0) + 1
    for u in units:
        name = u["base"]
        if (cnt[name] > 1 or name in used) and u["side"]:
            name = "%s（%s）" % (u["base"], u["side"])
        if name in used or (cnt[u["base"]] > 1 and not u["side"]):
            name = "%s（G%d）" % (u["base"], u["group"])
        i = 2
        while name in used:
            name = "%s_%d" % (u["base"], i)
            i += 1
        used.add(name)
        u["name"] = name
    return dict(body=body, units=units)


def _adopt_side(name):
    """名前から左右を読む（左／右、_L / .L / -L、L_ など）。分からなければ空文字。"""
    nm = name or ""
    if nm.startswith("左") or nm.endswith("左") or re.search(r"(^|[._\-\s])[Ll]([._\-\s]|$)", nm):
        return "左"
    if nm.startswith("右") or nm.endswith("右") or re.search(r"(^|[._\-\s])[Rr]([._\-\s]|$)", nm):
        return "右"
    return ""


def _adopt_stem(name):
    """グループ名に使う幹: 番号・左右・列の記号を落とす（左スリーブ5 → スリーブ、右Hair-c7 → Hair、スカート_4_17 → スカート）。"""
    nm = (name or "").strip()
    nm = re.sub(r"^[左右]|[左右]$", "", nm)
    nm = _ap_fr_stem(nm) or nm
    nm = re.sub(r"[\s._\-]*[0-9０-９]+$", "", nm)
    nm = re.sub(r"[\s._\-]+[A-Za-z]$", "", nm)          # Hair-c → Hair（列の記号）
    return nm.strip(" ._-")


class MMDPBE_OT_ap_adopt(Operator):
    bl_idname = "mmd_pbe.ap_adopt"
    bl_label = "既存の剛体を取り込む"
    bl_description = ("モデルにもとからある剛体とジョイント（このアドオンで作っていないもの）を取り込む。"
                      "ボーン追従の剛体は「体の基礎剛体」に、物理剛体は衝突グループと名前の種類ごとに「作ったグループ」に登録する。"
                      "数値や衝突グループは変えない（目印を付けるだけ）。"
                      "取り込むと、一覧での選択・表示・重なり順・質量の倍率・作り直し・削除の対象になる")
    bl_options = {"REGISTER", "UNDO"}

    body: BoolProperty(name="基礎剛体（ボーン追従の剛体）", default=True,
                       description="ボーン追従の剛体を「体の基礎剛体」として登録する")
    physics: BoolProperty(name="物理剛体とジョイント", default=True,
                          description="物理剛体とジョイントを、グループに分けて一覧へ登録する")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        root = _pmxe_model_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            layout.label(text="MMDモデルが見つかりません", icon="ERROR")
            return
        plan = _ap_adopt_plan(root, arm)
        layout.prop(self, "body", text="基礎剛体（ボーン追従の剛体） %d 個" % len(plan["body"]))
        layout.prop(self, "physics", text="物理剛体とジョイント（グループ %d 個）" % len(plan["units"]))
        col = layout.column(align=True)
        col.active = self.physics
        for u in plan["units"][:14]:
            col.label(text="%s（%s）  剛体 %d / J %d  衝突グループ %d" % (
                u["name"], _ap_group_label(u["key"]), len(u["bodies"]), len(u["joints"]), u["group"]),
                icon="DOT", translate=False)
        if len(plan["units"]) > 14:
            col.label(text="ほか %d 個" % (len(plan["units"]) - 14), icon="BLANK1")
        layout.label(text="数値や衝突グループは変えません（目印を付けるだけ）", icon="INFO")

    def execute(self, context):
        root, arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        plan = _ap_adopt_plan(root, arm)
        nb = nr = nj = 0
        if self.body:
            for o in plan["body"]:
                _ap_tag(o, "BODY")
                o[_AP_ADOPT_KEY] = 1
                nb += 1
        names = []
        if self.physics:
            for u in plan["units"]:
                for o, c, lv in u["bodies"]:
                    _ap_tag(o, u["key"], level=lv, chain=c)
                    o[_AP_UNIT_KEY] = u["name"]
                    o[_AP_ADOPT_KEY] = 1
                    nr += 1
                for j, kind, c, lv in u["joints"]:
                    _ap_tag(j, u["key"], level=lv, chain=c)
                    j[_AP_JKIND_KEY] = kind
                    if kind != "V":
                        j[_AP_SIDE_KEY] = 1
                    j[_AP_COLS_KEY] = 0         # 列数でジョイントをゆるめる処理の対象にしない
                    j[_AP_UNIT_KEY] = u["name"]
                    j[_AP_ADOPT_KEY] = 1
                    nj += 1
                names.append(u["name"])
        if not (nb or nr or nj):
            self.report({"WARNING"}, "取り込める剛体がありません（もう全部登録されています）")
            return {"CANCELLED"}
        _ap_up_redraw(context)
        try:
            from .autophys import _ap_phys_collect_all
            _ap_phys_collect_all(root)          # ジャンルのコレクションへ（Physics の中）
        except Exception as e:
            print("[mmd_pbe] 物理をコレクションに分けられませんでした:", e)
        self.report({"INFO"}, "取り込みました: 基礎剛体 %d 個 / 物理のグループ %d 個（剛体 %d・ジョイント %d）%s"
                    % (nb, len(names), nr, nj, (": " + "・".join(names[:8])) if names else ""))
        return {"FINISHED"}


class MMDPBE_OT_ap_adopt_release(Operator):
    bl_idname = "mmd_pbe.ap_adopt_release"
    bl_label = "取り込みを外す"
    bl_description = ("取り込んだ剛体とジョイントの登録を外す（一覧から消える）。"
                      "剛体やジョイントそのものは消さない。数値もそのまま残る")
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        keys = (_AP_GROUP_KEY, _AP_LEVEL_KEY, _AP_CHAIN_KEY, _AP_JKIND_KEY, _AP_SIDE_KEY, _AP_COLS_KEY,
                _AP_UNIT_KEY, _AP_UNIT_CFG_KEY, _AP_UNIT_ORDER_KEY, _AP_UNIT_MASS_KEY, _AP_ADOPT_KEY)
        n = 0
        for o in _iter_descendants(root):
            if _mmd_type(o) not in ("RIGID_BODY", "JOINT"):
                continue
            try:
                if not o.get(_AP_ADOPT_KEY):
                    continue
                for k in keys:
                    if k in o:
                        del o[k]
                n += 1
            except Exception:
                pass
        if s.ap_unit_active and s.ap_unit_active not in _ap_units(root):
            s.ap_unit_active = ""
        _ap_up_redraw(context)
        try:
            from .autophys import _ap_phys_collect_all
            _ap_phys_collect_all(root)          # 印が無くなったものは、ジャンルのコレクションから外す
        except Exception as e:
            print("[mmd_pbe] 物理をコレクションから外せませんでした:", e)
        self.report({"INFO"}, "取り込みを外しました（%d 個。剛体とジョイントは残っています）" % n)
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_move(Operator):
    bl_idname = "mmd_pbe.ap_unit_move"
    bl_label = "重なり順を変える"
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})
    up: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        return ("このグループを一覧の%sへ動かす。一覧は重なり順で、上の行ほど上に重なる物理"
                "（スカートの上の鎖なら、鎖を上の行にする）。「上の行ほど軽くする」は、この順で質量を下げる"
                % ("上" if properties.up else "下"))

    def execute(self, context):
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        units = _ap_units(root)
        names = _ap_units_order(units)
        if self.unit not in names:
            return {"CANCELLED"}
        i = names.index(self.unit)
        j = i - 1 if self.up else i + 1
        if j < 0 or j >= len(names):
            return {"CANCELLED"}
        names[i], names[j] = names[j], names[i]
        for k, n in enumerate(names):
            if units[n].get("order") != k:
                _ap_unit_stamp(root, n, order=k)
        _ap_up_redraw(context)
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_mass(Operator):
    bl_idname = "mmd_pbe.ap_unit_mass"
    bl_label = "質量を倍率で変える"
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})
    down: BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        if properties.down:
            return ("このグループの質量を、下の「倍率」を掛けて下げる（0.5 なら半分）。押すたびに掛かる。"
                    "上に重なる物理を軽くすると、下の物理を押しつぶさない。"
                    "作ったときの記録も変えるので、作り直しても下げた質量のままになる")
        return "このグループの質量を、下の「倍率」で割って上げる（0.5 なら 2 倍）。「下げる」の逆"

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        if self.unit not in _ap_units(root):
            self.report({"WARNING"}, "グループ「%s」が見つかりません" % self.unit)
            return {"CANCELLED"}
        f = max(0.01, min(1.0, float(s.ap_layer_factor)))
        ratio = f if self.down else 1.0 / f
        n, mul = _ap_unit_mass_scale(root, self.unit, ratio, s)
        _post_apply_refresh(context)
        _ap_up_redraw(context)
        self.report({"INFO"}, "「%s」の質量を ×%.3g しました（剛体 %d 個。作ったときからの倍率 ×%.3g）"
                    % (self.unit, ratio, n, mul))
        return {"FINISHED"}


class MMDPBE_OT_ap_unit_stack(Operator):
    bl_idname = "mmd_pbe.ap_unit_stack"
    bl_label = "重なり順に質量を下げる"
    bl_options = {"REGISTER", "UNDO"}

    reset: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        if properties.reset:
            return "すべてのグループの質量を、ボタンで変える前（倍率 ×1）へ戻す"
        return ("一覧の順に質量を下げる。いちばん下の行はそのまま（×1）、1 つ上の行は ×倍率、その上は ×倍率の 2 乗…にする。"
                "何度押しても同じ結果になる（すでに掛けた倍率は数え直す）")

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, _arm = _ap_fr_context(context, self)
        if root is None:
            return {"CANCELLED"}
        units = _ap_units(root)
        names = _ap_units_order(units)
        if not names:
            self.report({"WARNING"}, "グループがありません")
            return {"CANCELLED"}
        f = max(0.01, min(1.0, float(s.ap_layer_factor)))
        changed = 0
        parts = []
        for i, n in enumerate(names):
            if units[n].get("order") != i:
                _ap_unit_stamp(root, n, order=i)        # いまの並びを、順序として確定させる
            target = 1.0 if self.reset else f ** (len(names) - 1 - i)
            cur = float(units[n].get("mass_mul") or 1.0)
            if abs(target / cur - 1.0) > 1e-9:
                _ap_unit_mass_scale(root, n, target / cur, s)
                changed += 1
            parts.append("%s ×%.3g" % (n, target))
        _post_apply_refresh(context)
        _ap_up_redraw(context)
        if self.reset:
            self.report({"INFO"}, "質量の倍率を戻しました（変えたグループ %d 個）" % changed)
        else:
            self.report({"INFO"}, "重なり順に質量を下げました（変えたグループ %d 個）: %s" % (changed, " / ".join(parts[:8])))
        return {"FINISHED"}


classes = (
    MMDPBE_OT_ap_sort_physics,
    MMDPBE_OT_ap_unit_pick,
    MMDPBE_OT_ap_adopt,
    MMDPBE_OT_ap_adopt_release,
    MMDPBE_OT_ap_unit_move,
    MMDPBE_OT_ap_unit_mass,
    MMDPBE_OT_ap_unit_stack,
    MMDPBE_OT_ap_unit_rebuild,
    MMDPBE_OT_ap_unit_apply,
    MMDPBE_OT_ap_unit_rename,
    MMDPBE_OT_ap_group_rebuild,
    MMDPBE_OT_ap_frames_build,
    MMDPBE_OT_ap_easy,
    MMDPBE_OT_ap_frames_split,
)
