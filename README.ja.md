# CrossShade-UE5

[![CI](https://github.com/green-notes/CrossShade-UE5/actions/workflows/ci.yml/badge.svg)](https://github.com/green-notes/CrossShade-UE5/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Unreal Engine 5.0–5.9](https://img.shields.io/badge/Unreal%20Engine-5.0%E2%80%935.9-0E1128.svg)](docs/reference.md)

[English (README.md)](README.md) | **日本語** · [クイックスタート](#クイックスタート) · [VRChat & BOOTH 移行ガイド](docs/vrchat-booth-guide.ja.md) · [技術リファレンス (EN)](docs/reference.md) · [トラブルシューティング (EN)](docs/troubleshooting.md)

Unity・VRChat・BOOTH のアニメ調／ハイブリッドPBRキャラクターを、手作業でマテリアルを組み直さずに **Unreal Engine 5 (5.0–5.9)** へ持ち込むためのツールキットです。

Unity の `.mat` ファイルの読み込み、テクスチャのパック＆法線反転、Blender での割れのない背面法アウトライン生成（表情・リップシンクのシェイプキー保持対応）、UE5 マテリアルの自動構築（従来モードと Substrate の両対応）まで一括で行えます。エンジン改造不要・外部 Python ライブラリ不要・静的スイッチゼロの軽量設計です。

![CrossShade-UE5 Live UE 5.4 Character Showcase](docs/images/ue5-character-demo.png)

*CrossShade-UE5 で生成し、Unreal Engine 5.4 で直接キャプチャした無加工レンダー（本リポジトリにキャラクター本体やテクスチャは同梱していません）：*
- **左 — [千駄ヶ谷 篠 (Sendagaya Shino)](https://hub.vroid.com/characters/6912965120285194650/models/4553255150821595180)**（[CC0 1.0 VRM ミラー](https://github.com/madjin/vrm-samples/blob/master/vroid/beta/Sendagaya_Shino.vrm)、pixiv 旧 VRoid β サンプル）— まつ毛カットアウト・両面衣装・ベース色馴染みアウトラインの BOOTH アニメ調ルック。
- **中央 — Cool Tiger**（`100Avatars R3` #283, Polygonal Mind / [Open Source Avatars](https://www.opensourceavatars.com), CC0 1.0）— Poiyomi 風 2 段階セルシェーディング＋リムライト＋黒インクアウトライン。
- **右 — Psichonaut**（`100Avatars R3` #210, Polygonal Mind / [Open Source Avatars](https://www.opensourceavatars.com), CC0 1.0）— 金属 PBR アーマー＋球面 MatCap ガラスバイザー。

---

## できること

- **Unity / VRChat の `.mat` を自動変換** — lilToon、Poiyomi (9.3 / 10.x)、Unity-Chan Toon Shader (UTS2/3)、Silent's Cel Shading (SCSS)、Mochie、Unity Standard / URP Lit、XSToon、Arktoon に対応。まつ毛のカットアウト、スカートやマントの両面表示、ガラス素材、日本語ファイル名（`顔.mat`、`髪.mat` 等）も自動で安全に処理します。
- **軽量な UE5 マスターマテリアル 4 種を自動生成** — 不透明セル／PBR、カットアウト＆両面衣装、半透明ガラス／バイザー、アウトラインの 4 つだけでキャラクター全体をカバー。従来マテリアルと UE 5.7–5.9 の Substrate プロジェクトを自動判別し、静的スイッチを使わないためマテリアルインスタンスを増やしてもコンパイルが高速で軽量です。
- **テクスチャ統合＆法線反転を自動化** — Metallic・Roughness / Smoothness・AO を UE5 向けのリニア MRO テクスチャへ統合し、Unity の OpenGL 法線を UE5 の DirectX 形式へ自動変換します。
- **Blender で割れのない背面法アウトラインを生成** — Blender 4.x / 5.2 LTS で UV シームの法線を溶接して押し出すため、エッジで線が途切れません。目や口元をボーンウェイトで除外でき（日本語ボーン名にも対応）、VRChat のリップシンク（`vrc.v_*`）や ARKit 表情シェイプキーもそのまま保持・追従します。

---

## クイックスタート

Python 3.10+ があればリポジトリをクローンしてそのまま実行できます。`pip` でコマンドとしてインストールすることも可能です：

```bash
pip install git+https://github.com/green-notes/CrossShade-UE5.git
# 任意：16bit PNG や非 PNG 画像を扱う場合は Pillow を追加
pip install "crossshade-ue5[pillow] @ git+https://github.com/green-notes/CrossShade-UE5.git"
```

### 1. Unity の `.mat` ファイルを変換する

まずは付属のサンプル `.mat`（7 点）で動作を確認できます：

```bash
python tools/extract_unity_mat_preset.py \
  ue5/examples/sample_unity_mats/*.mat \
  --material-dir /Game/Characters/MyHero/Materials \
  --texture-dir /Game/Characters/MyHero/Textures \
  --prefix MI_Hero_ \
  --output my_preset.json \
  --outline-output my_outline.json
```

ご自身の Unity / VCC プロジェクトを変換する場合は `--unity-project path/to/UnityProject` を付けると、テクスチャの自動インポート設定（法線マップの緑チャンネル反転を含む）まで一緒に書き出されます。さらに `--pack-textures-dir packed_mro` で MRO テクスチャの自動パック、`--per-slot-outlines` で部位別カラーアウトラインにも対応します。

すぐ使えるテンプレートから始めたい場合は **[VRChat & BOOTH 移行ガイド（日本語版）](docs/vrchat-booth-guide.ja.md)** と [`ue5/examples/vrchat_booth/`](ue5/examples/vrchat_booth/) をご覧ください。

### 2. Blender でアウトラインを作成する *（任意）*

```bash
blender --background --python blender/build_inverted_hull_outline.py -- \
  --input path/to/character.blend \
  --output path/to/character_outlined.fbx \
  --config my_outline.json \
  --width-unit m --fbx-scale 1.0
```

BOOTH / VRChat の標準メートル単位リグ（Blender 上で身長 1.5–1.8 程度）には `--width-unit m --fbx-scale 1.0`、UE5 のセンチメートル単位リグ（身長 150–180 程度）には `--width-unit cm --fbx-scale 0.01` を指定してください。シェイプキーはデフォルトでそのまま保持・転送されるため、UE5 への FBX インポート時に **Import Morph Targets** を有効にするだけで表情やリップシンクが動作します。

### 3. Unreal Engine 5 でマテリアルを自動生成する

`Edit → Plugins` から **Python Editor Script Plugin** を有効化して再起動し、`Window → Output Log` の入力欄を `Cmd` から **Python** に切り替えて実行します：

```python
import os, sys
os.environ["CROSSSHADE_CONFIG"] = "path/to/my_preset.json"
sys.argv = ["build_materials.py"]
exec(open("path/to/CrossShade-UE5/ue5/build_materials.py", encoding="utf-8").read(), {"__file__": "path/to/CrossShade-UE5/ue5/build_materials.py", "__name__": "__main__"})
```

バッチ処理や CI からヘッドレス実行する場合は `UnrealEditor-Cmd.exe` を使います：

```bash
UnrealEditor-Cmd.exe path/to/MyProject.uproject \
  -ExecutePythonScript="ue5/build_materials.py --config path/to/my_preset.json" \
  -stdout -utf8output -unattended -nop4
```

*通常の UE5 プロジェクトはこれで完了です。*（Virtual Texture を使っているプロジェクトでは JSON 内の `"require_no_virtual_textures": false` を設定してください。）UE 5.4 Mod 向けなど **`PCD3D_SM5` 単体インラインクック** が必要な場合は [SM5 インラインクック手順 (EN)](docs/sm5-inline-cooking.md) を参照してください。

---

## 対応シェーダー

`--shader auto` でファイルごとに自動判別されます（手動指定も可能）：

| 変換元シェーダー | 指定値 | 主な対応内容 |
|---|---|---|
| **lilToon 1.x / 2.x** | `liltoon` | 公式 GUID 自動判別、1影・2影・3影、AO シフト、リム、MatCap、発光、カットアウト、両面衣装、ガラス／宝石、アウトライン |
| **Poiyomi Toon 9.3 / 10.x** | `poiyomi` | Ramp・Multilayer・Wrapped・Skin・Cloth・Flat・Realistic PBR、2影、リム、MatCap、発光、カットアウト、両面衣装、ガラス、アウトライン |
| **UTS2 / UTS3 (Unity-Chan Toon)** | `uts` | 1影・2影ステップ＆フェザー、通常リム＆影側 Antipodean リム、MatCap、発光、カットアウト、両面衣装、`mm → cm` アウトライン |
| **Silent's Cel Shading (SCSS)** | `scss` | Crosstone・Lightramp、フレネルリム、MatCap、発光、カットアウト、両面衣装、色付き／単色アウトライン |
| **Mochie Uber / Standard** | `mochie` | セル＆PBR ワークフロー、`_PackedMap` 自動チャンネル入替、リム、MatCap、発光、カットアウト、両面衣装、アウトライン |
| **Unity Standard / URP Lit** | `standard` | UE5 ネイティブ Deferred PBR、Metallic / Smoothness・Albedo アルファ自動パック、カットアウト、両面、半透明ガラス |
| **XSToon 3.0 / Arktoon** | `auto` | 基本陰影・リム・MatCap・カットアウト・両面・アウトラインの軽量自動対応 |

AudioLink・GrabPass 屈折・ジオメトリシェーダー製ファーなど VRChat 固有のランタイム機能は標準の UE5 マテリアルには存在しないため、検出時にわかりやすい警告を出力します。プロパティ単位の詳細な対応表は [技術リファレンス (EN)](docs/reference.md) をご覧ください。

---

## 4 つのマスターマテリアル

![CrossShade-UE5 4-Mode Shader Showcase](docs/images/showcase.png)

- **`M_CrossShade_Surface`** — 不透明キャラクター向けのメインシェーダー。7 種の陰影モード（ランプ・最大3影のマルチレイヤーセル・Wrapped・Skin・Flat・Realistic PBR・Cloth）、リム＆影側リム、Z-up 球面 MatCap、発光を 1 本で切り替えます。
- **`M_CrossShade_Masked`** — まつ毛・髪カードのカットアウトと、スカートやマントの両面表示を 1 つで扱う両面シェーダー（`AlphaCutoff = 0.0` で両面不透明、`0.4–0.5` でカットアウト）。
- **`M_CrossShade_Visor`** — 眼鏡・ゴーグル・バイザー向けの半透明ガラスシェーダー（Z-up 球面 MatCap＋フレネルリム）。
- **`M_CrossShade_Outline`** — 背面法アウトライン専用シェーダー（単色黒インク・ベース色乗算アニメ調インク・発光ライン対応）。

4 つすべて静的スイッチゼロ（従来モード・Substrate 両対応）で、UE 5.4.4 (`PCD3D_SM5`) インラインクック時の合計サイズは約 246 KB です。詳しい互換性マトリクス・パラメータ一覧・クック検証値は [技術リファレンス (EN)](docs/reference.md) にまとめています。

---

## よくある質問

- **VRChat のリップシンク（`vrc.v_*`）や ARKit 表情は Blender のアウトライン処理後も残りますか？**
  はい。デフォルトで全シェイプキーを保持し、押し出したアウトライン側にもモーフ差分を自動転送するため、表情や口パクに合わせてアウトラインが割れずに追従します。UE5 への FBX インポート時に **Import Morph Targets** をオンにしてください。
- **対応している Unreal Engine 5 のバージョンと Substrate 対応状況は？**
  **Unreal Engine 5.0〜5.9** に対応しています。**UE 5.4.4**（`PCD3D_SM5` インラインクック＆従来モード）および **UE 5.9.0**（ネイティブ **Substrate** モード＆従来モードの両方）で実機検証済みで、プロジェクトの `r.Substrate` 設定を自動判別（`"material_backend": "auto"`）して構築します（UE 5.0–5.3 後方互換・UE 5.5–5.8 互換を含む）。詳細は [技術リファレンス (EN)](docs/reference.md) をご覧ください。
- **日本語で Issue や質問を投稿しても大丈夫ですか？**
  はい、バグ報告・機能要望ともに **日本語・英語どちらでも歓迎** です（[Issue テンプレート](.github/ISSUE_TEMPLATE/)）。

---

## ドキュメント・技術リファレンス・AI エージェント向け

**制作者・開発者向けガイド**
- **[VRChat & BOOTH 移行ガイド（日本語版）](docs/vrchat-booth-guide.ja.md)**（[English](docs/vrchat-booth-guide.md)）
- [トラブルシューティング (EN)](docs/troubleshooting.md) · [SM5 インラインクック手順 (EN)](docs/sm5-inline-cooking.md) · [アーキテクチャ＆シェーディング数式 (EN)](docs/architecture.md)
- [コントリビューションガイド](CONTRIBUTING.md) · [セキュリティポリシー](SECURITY.md) · [変更履歴](CHANGELOG.md)

**詳細スペック・AI コーディングエージェント向け**
- [技術リファレンス (`docs/reference.md`, EN)](docs/reference.md) — シェーダー変換詳細表・SM5 サイズ・全パラメータ一覧・ディレクトリ構成
- [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md) · [`skills/crossshade-ue5/SKILL.md`](skills/crossshade-ue5/SKILL.md) · [`schemas/`](schemas/)

テストの実行（Unreal Engine・Blender 不要）：`python -m unittest discover -s tests -v`

---

> **表記:** CrossShade-UE5 はオリジナルのコード・HLSL・サンプル・ドキュメントのみで構成された独立の MIT ライセンスプロジェクトです。Poiyomi、lilToon、UTS / Unity-Chan Toon Shader、Silent's Cel Shading Shader、Mochie、Unity Technologies、Epic Games / Unreal Engine、Blender、VRChat、BOOTH / pixiv のいずれとも提携・承認関係はありません。有償アバターや他者の 3D モデルを変換する際は、必ず元の作者の利用規約に従ってください。

[MIT License](LICENSE) の下で公開されています。
