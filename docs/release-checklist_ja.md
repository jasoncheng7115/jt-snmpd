---
layout: default
title: リリースチェックリスト（日本語）
description: What must be true before anything is pushed or published
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/release-checklist.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/release-checklist_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/release-checklist.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# リリースと公開のチェックリスト

公開リポジトリ: <https://github.com/jasoncheng7115/jt-snmpd>

> **GitHub に載ったものは取り消せません。** GitHub はフォーク、キャッシュ、Git の履歴を
> 保持します。後から削除しても表示から消えるだけで、手の届かない場所に消えるわけではありません。
> したがって、ここに書かれていることはすべてプッシュの**前に**行う必要があります。

---

## 0. 一度だけ行うこと: 公開リポジトリの履歴の起点

このプロジェクトの開発履歴には、公開しない社内文書が含まれています。**いまそれを削除しても
役に立ちません。既存の履歴をプッシュすれば、その内容も一緒に運ばれてしまいます。** そのため、
公開リポジトリは**新しい履歴**から始めます。

```bash
# Build a repository containing only publishable content, in a clean temp dir
python3 tools/prepare-public-repo.py /tmp/jt-snmpd-public
cd /tmp/jt-snmpd-public
git init -b main
git add -A
git commit -m "jt-snmpd v<version>"
git remote add origin git@github.com:jasoncheng7115/jt-snmpd.git
git push -u origin main
```

ローカルの開発リポジトリは完全な履歴を保持したままで、影響を受けません。

---

## 固定された入力

固定しているものは 3 つあり、いずれも外部のレビューで指摘されるまでは固定されていませんでした。

- **`requirements-build.txt`** — ビルドがインストールするすべての Python パッケージです。
  エージェントは送出する BER を事前計算しているため、pysnmp と pyasn1 のバージョンが送出される
  バイト列を決めます。気付かないうちにアップグレードされ、エンコード後の長さが変わると、応答が
  1400 バイトの上限を超えます。そのとき LibreNMS 側に現れる症状はエラーではなく、データが
  断続的に欠けることです。
- **Pillow は、ウィザードの画像を生成したバージョンに固定。** CI は BMP を再生成してハッシュを
  比較するため、エンコーダーが異なると、リリースとは無関係な理由でそのチェックが失敗します。
- **すべての GitHub Action を、コミット SHA で固定。** タグは動くポインターであり、Action の
  所有者が付け替えることができます。コミットは足元で変えられることがありません。固定が読みやすい
  ままであるよう、タグは行末のコメントに残してあります。

これらのいずれかを更新するのは、CI の裏付けを伴う意図的なコミットであり、ビルドを別の日の朝に
実行したから起きる、というものではありません。

## 1. プッシュの前に毎回

### 1.1 プライバシーと機密情報のスキャン

```bash
python3 tools/check-privacy.py
python3 tools/check-terminology.py
```

2 つ目は台湾の用語をチェックします。このプロジェクトでは十数個の用語が、完成したページを人が
読んで初めて見つかりました。それは見つけるのに最も費用のかかる場所です。用語がリストに入るのは、
実際にこのプロジェクトで誤用されたことがあるときだけなので、検出結果には意味があります。リストは
ここに書き写すのではなく、`python3 tools/check-terminology.py --list` で読んでください。
禁止語を列挙した文書は、そのツール自身に検出されてしまいます。

**`HIGH` が 1 件でもあればプッシュしないでください。** スキャンの対象は作業ディレクトリ全体
ではなく、git が実際にプッシュするファイル（追跡されているものと、無視されていない未追跡の
もの）です。

**公開リポジトリだけでなく、開発リポジトリでも実行してください。** 実際の認証情報は
`tools/.privacy-secrets` にあります。このファイルは追跡されておらず、公開リポジトリに同期される
ことはありません。そしてスキャナーはそのリストを文字どおりに照合します。公開リポジトリには
このファイルが無いため、そこでスキャンを実行すると `known secrets: NONE` と表示されます。これは
このチェックがまったく実行されていないことを示すものです。この行は必ず読んでください。
何も見つからなかった場合と非常によく似て見えますが、意味はまったく異なります。

| レベル | 意味 | 対処 |
|---|---|---|
| `HIGH` | 秘密鍵、パスワード、コミュニティ文字列、MAC アドレス、API の認証情報、未確認の画像 | **必ず修正してください。** プッシュしないでください |
| `MED` | IP アドレス、シリアル番号、メールアドレス、UNC パス | 1 件ずつ、現場のデータではなく文書用の例であることを確認してください |
| `LOW` | ホスト名、社内ドメイン、ユーザーのパス | ホスト名は公開してよいとプロジェクトの所有者が判断しています。それでも、何が外に出たかは把握しておく価値があります |

安全と確認できた項目は `tools/privacy-allowlist.txt` に入れられますが、**すべてのエントリに
理由を書き残す必要があります。** 理由が書かれていない例外は、時間とともに、あらゆる警告を
止めてしまう場所になります。

### 1.2 人による画像の確認

正規表現にはピクセルが読めません。**新しい画像や変更された画像は、すべて人の目で確認する必要が
あります。**

これはすでに一度問題になっています。README 用に撮ったポートの比較スクリーンショットに、
LibreNMS が描画した SNMP の隣接機器 `host-101-ipmi`、`vas1`、`dc2`、`router-003`、`ap-112`、
`nas4` と、4 つの MAC アドレスが写っていました。これは社内ネットワークの地図です。

すべての画像について、次の点を確認します。

- [ ] MAC アドレス（スクリーンショットのスクリプトが `xx:xx:xx:xx:xx:xx` に書き換えますが、実際に反映されたかを確認してください）
- [ ] 社内の IP アドレス（`192.0.2.0/24` のような文書用の範囲ではなく、自組織の範囲）
- [ ] ハードウェアのシリアル番号、ライセンスキー、コミュニティ文字列
- [ ] 隣接機器の名前（LibreNMS のポートのページには SNMP と LLDP の隣接機器が表示されます）
- [ ] ユーザー名、アカウント名、メールアドレス
- [ ] ブラウザーのタブバーとブックマークバー（プライベートウィンドウかヘッドレスでのキャプチャーを使ってください）

そのうえで、確認したことを記録します。

```bash
python3 tools/check-privacy.py --update-images
```

画像を少しでも変更するとハッシュが合わなくなり、スキャンがプッシュを止め、確認をやり直す必要が
あります。

### 1.3 テストとバージョン

- [ ] `.venv/bin/python -m pytest tests/ -q` がすべて成功
- [ ] `deploy/version.py` を更新
- [ ] `CHANGELOG.md`（英語）と `CHANGELOG_zh-TW.md`（繁体字中国語）の**両方**を更新
- [ ] 2 つの README の間でバージョン番号が一致
- [ ] 実機で `tests/lifecycle.ps1` を実行し、`LIFECYCLE_RESULT=PASS`

### 1.4 インストーラー

- [ ] MSI をビルドし、`dist/releases/<version>/` に保管
- [ ] `BUILDINFO.txt` のソースのフィンガープリント（configure / wxs / agent）がリポジトリと一致
- [ ] **MSI そのものは git に入れない**（`.gitignore` で除外）。GitHub Release に添付する
- [ ] SHA-256 を MSI と並べて公開

---

## 2. 公開しないもの

`.gitignore` がこれらを除外していますが、`git add -f` などでそれをすり抜けたものが無いか、
毎回確認してください。

| 項目 | 理由 |
|---|---|
| 社内の仕様書 | 公開しません |
| 社内の作業メモ | 本番環境のアドレスと運用上の規律が書かれています |
| `reports/` | スキャンのレポートで、ローカルのパスを含みます |
| `*.log`、`logs/` | エージェントのログにはインターフェイス名、ディスクの型番、シリアル番号が記録されます |
| `state/`、`index-map.json`、`engine.json` | アダプターの LUID や engineID を含む実行時の状態です |
| `*.walk`、`*.snmpwalk` | 実機から取得したウォークの生の出力です |
| `dist/`、`build/`、`*.msi` | ビルドの成果物です |
| `.env`、`*.pem`、`*.key`、`*.pfx` | 証明書と鍵です |

---

## 3. 「エージェントが報告するもの」と「リポジトリにあるもの」は別の問題です

この 2 つは分けて考えてください。

- **エージェントは実際のシリアル番号、実際のインターフェイス名、実際のアドレスを報告します。**
  それがエージェントの役割です。どのディスクやどのメモリモジュールを交換すべきかを判断するとき、
  それを見つけられるようにするのがシリアル番号です。そのデータは**顧客自身の監視システム**の中に
  とどまります。
- **実在するどのホストの情報も、公開リポジトリに置くべきではありません。** 文書では RFC 5737 の
  予約済み範囲（`192.0.2.0/24`、`198.51.100.0/24`）を使い、シリアル番号は `****` に置き換えます。

言い換えれば、マスキングをするのは*この文書が公開されるから*であって、そのデータを収集すべきでは
なかったからではありません。

---

## 4. よく使うコマンド

```bash
# Full check
.venv/bin/python -m pytest tests/ -q && python3 tools/check-privacy.py

# Exactly which files would be pushed
git ls-files; git ls-files --others --exclude-standard

# Whether a path is ignored (note: this says nothing about *tracked* files;
# they need git rm --cached first)
git check-ignore -v <path>
```

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html)
- [セキュリティ検査のツールチェーン](https://jasoncheng7115.github.io/jt-snmpd/security-scanning_ja.html)
