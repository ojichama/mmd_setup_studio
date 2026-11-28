# MMD Setup Studio

MMD モデル（PMX）の剛体・ジョイントを、Blender の中でまとめて作り・直すためのアドオンです。
物理の揺れは、同梱のビューアでその場で確かめられます。

- Blender の 3D ビューのサイドバー（N キー）→ **PMXE** タブに出ます。
- [mmd_tools](https://extensions.blender.org/add-ons/mmd-tools/) で読み込んだモデルが対象です。

**使い方は [docs](docs/index.md) にあります**（はじめての手順、自動物理、PMXE 風エディタ、ビューア、よくある問題）。

## 主な機能

### PMXE 風エディタ
材質・ボーン・剛体・ジョイント・モーフを、PMX エディタに近い一覧で編集します。

- 一覧での選択・並べ替え・追加・削除
- ボーンを消すときに、ウェイトを親のボーンへ移す
- 剛体・ジョイントのボーンへの位置合わせ、左右の作成と対称化
- 不正なジョイントやデータの検証、重なっている剛体の赤表示

### 自動物理
髪・スカート・紐などの剛体とジョイントを、ボーンから一括で作ります。

- **簡易設定**：方式（柔軟剤 / 曲面自動）を選んで押すだけ
- **詳細設定**：形・ジョイント・数値を細かく調整
- 体の基礎剛体の作成と、服の内側に収める調整
- 貫通を避けるための、物理剛体の外への押し出し

### ビューア（同梱）
アドオンから PMX を書き出して、物理つきで再生します。Blender で変更すると、ビューアが読み直します。

- VMD モーションの再生、シークバー
- 交差した面・接触した剛体の表示
- ウェイトの色表示
- 材質の見た目の調整と、MME 用の .fx シェーダーの書き出し（AlternativeFull・ray-mmd のモード）

### そのほか
ボーンの作成・修正（捩りボーンの軸の修正など）、表示枠、モーフ作成（左右分割・材質）、SDEF 設定、CSV の入出力、名前の一括変更、身長に合わせた焼き込み など。

## 動作環境

| | |
|---|---|
| Blender | 4.2 以上（5.1・5.3 で確認） |
| OS | Windows 64bit、Mac（Apple Silicon、試験的） |
| 必要なもの | mmd_tools |

## インストール（Blender から）

Blender の「リモートリポジトリ」として登録すると、Blender の画面からインストール・更新できます。

1. **編集 → プリファレンス → 拡張機能を入手** を開く
2. 右上の **リポジトリ**（▼）→ **＋** → **リモートリポジトリを追加**
3. URL に次を入れる
   ```
   https://raw.githubusercontent.com/ojichama/mmd_setup_studio/dist/index.json
   ```
4. 一覧に出る **MMD Setup Studio** をインストール

> **非公開のあいだ**は、手順 3 で **認証** にチェックを付け、GitHub のアクセストークンを入れてください。
> トークンは GitHub の Settings → Developer settings → Fine-grained tokens で作り、
> 対象をこのリポジトリだけ、権限を **Contents: Read-only** にします。

## 更新

拡張機能を入手 → リポジトリの **更新を確認**（または Blender の起動時の自動確認）で、新しい版が出ていれば更新できます。
ビューアもアドオンの中に入っているので、一緒に新しくなります。

## ビューアについて

- アドオンの設定の **ビューアの exe** が空なら、同梱のビューアを使います。
- 別のビューアを使いたいときは、そこに実行ファイルを指定してください（Mac では `.app` を選びます）。
- ビューアのソースは別のリポジトリで管理しています。

## ライセンス

- アドオン：GPL-3.0-or-later
- 同梱のビューア：MIT。使っているライブラリのライセンスは、ビューアのフォルダの `licenses/` にあります
  （Dear ImGui・SDL3・Bullet Physics・stb_image・ufbx・Lucide・ray-mmd など）。

## 開発者向け

配布用の zip（ビューア同梱）と `index.json` は `tools/release.py` で作り、`dist` ブランチに置きます。

```
python tools/release.py --viewer <Windows のビューアの配布フォルダ> --mac-viewer <MMDSetupStudioViewer-<版>-mac.zip> --blender <blender.exe> --dist <dist ブランチの作業フォルダ>
```

zip は OS ごとに作ります（windows-x64 と macos-arm64）。Mac のビューアの zip は、ビューアのリポジトリの GitHub Actions（mac-build）の成果物を使います。

使い方のサイト（`docs/`）は MkDocs Material で作ります。`docs/`・`mkdocs.yml`・`.github/` は配布 zip には入りません。

```
pip install "mkdocs-material==9.5.39"
mkdocs serve
```

リポジトリを公開すると、`.github/workflows/docs.yml` が GitHub Pages（`https://ojichama.github.io/mmd_setup_studio/`）に出します。
その前に、リポジトリの Settings → Pages の Source を **GitHub Actions** にしてください。非公開のあいだは動きません。
