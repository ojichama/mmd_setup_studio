# 布・房の物理の「理論値」。段数（ボーンの数）とボーンの長さから、質量・減衰・ジョイントの値を出す。
#
# MMD の物理は Bullet 2.75 で、次の値が決まっている（ビューアの移植元のソースで確かめた）。
#   重力 98、1 秒 60 歩、ソルバー 10 回（前の歩の答えは引き継がない）、
#   6DOF ジョイントの制限の ERP 0.5（下限＝上限なら両側＝ロック、違えば片側）、
#   バネは「力 = k × ずれ」（質量で割らない）、減衰は 1 歩ごとに速度 ×(1−d)^(1/60)。
# ここの式は、その値から出したもの。同じ Bullet で剛体とジョイントだけを回す測定器（physsim）で確かめてある
# （2026-11-19。記録は side-session-notes の physics_theory_2026-11-19.md）。
# bpy に頼らない純粋な計算なので、Blender の外でもテストできる（scratchpad の test_ap_theory.py）。
import math

G = 98.0            # 重力（MMD の単位）
FPS = 60.0          # 1 秒の歩数
ERP = 0.5           # ジョイントの制限の ERP
DAMP_MAX = 0.999999     # 減衰の上限。1.0 だと Bullet が速度を毎歩 0 にして、重力で垂れなくなる


def swing_omega(length):
    """全長 length の鎖の、いちばんゆっくりした揺れの角速度 ω1 = 1.2·√(g/L)。
    測定器: L=1.2 で周期 0.54 秒（式 0.58）、L=2.4 で 0.77 秒（式 0.82）。"""
    return 1.2 * math.sqrt(G / max(length, 1e-6))


def damping_for(length, zeta):
    """全長 length の鎖が、揺り返し zeta（減衰比）になる減衰。
    減衰 d の時定数は 1/(−ln(1−d)) 秒なので、ζ = −ln(1−d) / (2·ω1)。逆に解いて d = 1 − exp(−2·ζ·ω1)。
    測定器での揺り返しの回数: ζ 0.15 で 6〜8 回、0.3 で 4 回、0.45 で 2 回、0.6 以上で 1 回。
    長い鎖ほど揺れがゆっくりなので、同じ収まり方に要る減衰は小さい（長さ 2.4 で 0.9995、10 で 0.977、20 で 0.930）。"""
    return min(DAMP_MAX, max(0.0, 1.0 - math.exp(-2.0 * zeta * swing_omega(length))))


def zeta_of(length, damp):
    """damping_for の逆。いまの減衰で、揺り返しがどのくらいになるか。"""
    return -math.log(max(1e-12, 1.0 - min(damp, DAMP_MAX))) / (2.0 * swing_omega(length))


def mass_ratio_for(rows, load=4.0, tip_min=0.02):
    """1 段ごとの質量の比 q（下の段 = 上の段 × q）。
    いちばん上のジョイントが支える重さ（自分より下の合計）を、自分の質量の load 倍までにする。
    同じ質量だと「段数」倍を支えることになり、10 回のソルバーでは 6 段あたりから支えきれず、伸びて震える
    （測定器: 同じ質量の鎖は 6 段で震え 0.2、8 段で伸び 0.5、16 段で震え 0.8）。
    先端が軽くなりすぎない（根元の tip_min 倍より軽くしない）ように下限を付ける。"""
    if rows <= 1:
        return 1.0
    if rows <= load:
        q = 1.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(60):                       # (1 − q^N)/(1 − q) = load を二分法で解く
            q = (lo + hi) / 2.0
            if (1.0 - q ** rows) / (1.0 - q) > load:
                hi = q
            else:
                lo = q
        q = (lo + hi) / 2.0
    return max(q, tip_min ** (1.0 / (rows - 1)))


def spring_max(mass, bone_len):
    """回転バネの上限。バネは「力 = k × ずれ」を 1 歩ごとに足すので、k が慣性に比べて大きいと 1 歩で行き過ぎて暴れる。
    限界は k < 4·fps²·I（I = m·ℓ²/3）。その 1/4 を上限にする（1200·m·ℓ²）。
    測定器: 質量 0.1・長さ 0.4 の先端に k=100 は震え、k=10 は震えなかった（上限 19.2）。"""
    return 1200.0 * mass * bone_len * bone_len


def soft_lock_deg(bone_len):
    """回転を 0 に止めた（ロックした）ジョイント 1 個が、重力で曲がる角度（度）。θ = 1.5·g / (fps²·ERP·ℓ)。
    ロックは無限に硬いわけではなく、1 歩に入った速度を次の歩で ERP の分だけ戻すので、そのぶんずれて止まる。
    質量・減衰によらない。ボーンが短いほど大きく曲がる（測定器: 長さ 0.4 で 11.4°）。"""
    return math.degrees(1.5 * G / (FPS * FPS * ERP * max(bone_len, 1e-6)))


STRAND_BEND_DEG = 120.0     # 1 本の房が根元から先までで曲がれる角度の合計（度）


def strand_limit_deg(rows, bone_len, cap_deg, total_deg=STRAND_BEND_DEG):
    """髪・紐など 1 本ずつ垂れる房の、縦ジョイント 1 個の曲げの範囲（± 度）。
    房全体で total_deg まで曲がれるように、関節の数（段数）で分け、
    ロックしても出る曲がり（soft_lock_deg。ボーンが短いほど大きい）を引く。cap_deg より大きくしない。
    ボーンが多い・短い（メッシュに対して密）ほど小さくなり、ロックの曲がりだけで足りれば 0 になる。
    手付けのモデルとの比べ（2026-11-27、ユーザー指示「モデル F はボーンが多い代わりに数値が 0 だったりほぼ 0」）:
      モデル F のツインテール 19 段・長さ 1.0 … 式 1.6°、モデル F 1.8°
      モデル F のネクタイ 9 段・長さ 0.44 … 式 2.6°、モデル F 5.0°
      モデル B の腰紐 15 段・長さ 0.42 … 式 0°、手付け 10°
      モデル B の頭のリボン 2 段・長さ 1.34 … 式 56°（上限 40° で 40°）、手付け 0〜40°の片側"""
    rows = max(1, int(rows))
    a = total_deg / rows - soft_lock_deg(bone_len)
    return float(max(0.0, min(float(cap_deg), a)))


REVERSE_ROWS = 6        # この段数から、裏ジョイント（同じジョイントをもう 1 本）を入れる


def values(rows, bone_len, zeta=0.5, mass_top=1.0, side_bend_deg=0.0):
    """段数 rows・ボーンの長さ bone_len の布（房）の、理論値の組を返す。
      length          全長（段数 × ボーンの長さ）
      mass_top / mass_bottom / mass_ratio   質量（段ごとに等比）
      lin_damp / ang_damp   減衰（全段同じ）
      reverse         裏ジョイントを入れるか。6 段以上で入れる（10 回のソルバーを、実質 20 回ぶんにする。
                      測定器: 8 段の鎖の伸び 0.49 → 0.06）
      side_lin        横・斜めジョイントの移動（0）
      side_ang        横・斜めジョイントの回転（0）
                      遊び（下限 < 上限）のある自由度は、戻す力が無いと、ソルバーの誤差で震える。
                      測定器: 横の移動 ±0.4 で震え 0.12〜0.17、移動 0・回転 ±15° で 0.03〜0.1、両方 0 で 0.000（2〜16 段）
      side_ang_x      横・斜めジョイントの X 回転の遊び（ラジアン、side_bend_deg から）。布が体に沿って丸まる向き。
                      測定器（モデル A の前垂れ・後ろ裾）: 0° だと板のまま動いて硬い（形の変わり方 0.10、垂れ 0.16）。
                      X だけ ±20° で 0.13 / 0.25、震えは 0.021 → 0.010 に減る。Y・Z も開けると震えが増える（0.031）。
                      ビューアの静止: 動いた画素 505 → 193。20° より大きくしても変わらない（そこまで曲がらない）
      spring_rot_max  回転バネを入れるときの上限（先端の段の質量で決まる）
      soft_lock_deg   ロックしたジョイント 1 個が重力で曲がる角度（度）"""
    rows = max(1, int(rows))
    length = rows * bone_len
    q = mass_ratio_for(rows)
    d = damping_for(length, zeta)
    m_bot = mass_top * q ** (rows - 1)
    return dict(
        rows=rows, bone_len=bone_len, length=length, zeta=zeta,
        mass_top=mass_top, mass_bottom=m_bot, mass_ratio=q,
        lin_damp=d, ang_damp=d,
        reverse=rows >= REVERSE_ROWS,
        side_lin=0.0, side_ang=0.0, side_ang_x=math.radians(max(0.0, side_bend_deg)),
        spring_rot_max=spring_max(m_bot, bone_len),
        soft_lock_deg=soft_lock_deg(bone_len),
    )
