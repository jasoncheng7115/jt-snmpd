---
layout: default
title: セキュリティ検査の結果（日本語）
description: The current scan baseline, with a verdict on every finding
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/security-report.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/security-report_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/security-report.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# セキュリティ検査の結果

[ツールチェーンの文書](https://jasoncheng7115.github.io/jt-snmpd/security-scanning_ja.html)
は、何を実行すべきかを説明しています。このページは、実際に**何を実行し**、何が見つかったかです。

件数だけの報告書は提出する価値がありません。以下のすべての指摘には判定とその根拠を付けて
います。審査する側が本当に知りたいのは「何件あるか」ではなく、「それぞれがなぜ許容できるのか」
だからです。

| | |
|---|---|
| 日付 | 2026-08-27 |
| バージョン | jt-snmpd 1.1.3 |
| 対象範囲 | `deploy/`、`tools/`、`packaging/` — 14 ファイル、4,967 行 |

---

## 概要

| 検査 | ツール | 結果 |
|---|---|---|
| 静的解析（SAST） | Bandit 1.9.4 | **HIGH 0**、MEDIUM 3、LOW 12 — すべて以下で説明しています |
| 依存関係の脆弱性（SCA） | pip-audit 2.10.1 | **70 パッケージ中 0 件** |
| 個人情報と秘密情報 | `tools/check-privacy.py` | **HIGH 0** — プッシュのたびに実行 |
| テストスイート | pytest | 963 件成功、1 件スキップ — プッシュのたびに実行 |
| インストーラー成果物の検査 | Windows Installer のテーブル | 5 項目 — プッシュのたびに実行 |

**実行時の依存関係は 2 パッケージだけです。** `pysnmp 7.1.29` が `pyasn1 0.6.4` を必要とし、
`pyasn1` は何も必要としません。70 のうち残りはすべてビルドやテストのためのツールで、顧客の
端末に届くことはありません。これは意図的なものです。依存関係が少ないほど、この節も短くて
済みます。

---

## 静的解析: すべての指摘

Bandit は HIGH の指摘を報告していません。以下の 15 件は MEDIUM と LOW で、いずれも誤検知か、
文書化された判断のどちらかです。

**SNMPv3 のコードは、このうち 1 件も増やしていません。** `deploy/usm.py`（鍵のローカライズ、
DPAPI で保護された保存領域、アルゴリズムの許可リスト）は最も新しいファイルであり、秘密情報を
扱うファイルでもありますが、指摘はありません。合計から推し量ってもらうのではなく、はっきり
述べておく価値のある点です。

### B104 — 「すべてのインターフェイスへのバインドの可能性」（MEDIUM 3 件）

| 場所 | 判定 |
|---|---|
| `deploy/jt_agent.py:3441`、`:3716` | **設計上の判断として受け入れ。** エージェントは意図的に `0.0.0.0` にバインドしています。バインドするアドレスは送信者を絞り込むものではなく、どのローカルアドレスで受信するかを選ぶだけです。送信元の制限は二重に、しかも適切な場所で行われています。Windows ファイアウォールの規則は管理ネットワークに限定されており、解析前ゲートは pysnmp が 1 バイトも見る前に送信元アドレスを確認します。単一のアドレスにバインドすると複数のネットワークに接続したホストで動かなくなり、セキュリティ上の利点もありません。[セキュリティ評価 §1](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html) を参照してください。 |
| `tools/check-privacy.py:163` | **誤検知。** `"0.0.0.0"` は、ワイルドカードを漏えいとして報告しないよう IP の規則が*除外する*アドレスの一覧に含まれているものです。 |

### B105 — 「ハードコードされたパスワードの可能性」（LOW 2 件）

`deploy/diskhealth.py:314` と `:317`。**誤検知。** 該当する値は `{"health_pass": True}` の
真偽値です。Bandit のヒューリスティックは `pass` を含む名前すべてに反応しますが、`health_pass`
は SMART の結果であって認証情報ではありません。

### B110 / B112 — try/except pass と try/except continue（LOW 3 件）

| 場所 | 判定 |
|---|---|
| `deploy/jt_agent.py:220` | **受け入れ。** Windows のイベントログへの書き込みは、権限やソースの未登録によって失敗することがあります。エラーを記録できなかったために停止する監視エージェントは、動作を続けるエージェントより悪い結果を招きます。同じメッセージはすでにログファイルに書き込まれています。 |
| `deploy/jt_agent.py:1613` | **受け入れ。** すでに失敗した経路の中での最後の手段です。エンジンの識別情報の読み取りが例外を投げ、外側のハンドラーがその理由を記録済みで、ここはマシン GUID を取得する 2 回目の試みです。ここで失敗すると `"unknown"` が残り、不安定なエンジン ID になります。安定したエンジン ID より悪い状態ですが、エージェントがないよりはるかにましです。 |
| `deploy/diskhealth.py:413` | **受け入れ。** SMART コマンドに応答しないディスクは、値をでっち上げるのではなく読み飛ばします。応答しない USB ブリッジが 1 つあるだけで、他のすべてのディスクがスナップショットから消えてはなりません。 |

3 件とも範囲が狭く、それぞれ想定された特定の失敗だけを捕捉し、その理由を説明するコメントが
付いています。

### B404 / B603 / B607 — subprocess の使用（LOW 7 件）

`tools/check-privacy.py`、`tools/prepare-public-repo.py`、`tools/check-terminology.py` は、
追跡対象のファイルを一覧するために `git` を呼び出します。**受け入れ。** 3 つとも固定の引数
ベクターを渡しており、シェルも利用者からの入力も使いません。また、いずれも顧客の端末には
届かないリポジトリ用のツールです。B607 は同じ呼び出しが、絶対パスではなく `git` という名前で
指定していることを理由に再度指摘されたものです。エージェント自体は subprocess を一切起動
しません。これはプロジェクトの規則です。

---

## 依存関係の脆弱性

pip-audit は、PyPI Advisory Database と OSV に照らして、インストールされている 70 パッケージに
既知の脆弱性を見つけませんでした。

70 という数は露出を大きく見せすぎるため、分けて示します。

| | パッケージ | 顧客の端末に届くか |
|---|---|---|
| 実行時 | `pysnmp`、`pyasn1` | はい、MSI に同梱されます |
| パッケージング | `pyinstaller`、`pywin32` | その出力は届きますが、パッケージ自体は届きません |
| テストとツール | 残りすべて | いいえ |

---

## まだ実行していないもの

これをはっきり述べることも報告の一部です。ツールチェーンの文書には、実際に実行したものより
多くの項目が挙がっています。

| 項目 | 状況 |
|---|---|
| Semgrep（プロジェクト固有の規則を含む） | 未実行 |
| 全履歴に対する gitleaks | 未実行 |
| CycloneDX SBOM | 一度生成済み。定期的な更新はしていません |
| UDP/161 に対する 24 時間の boofuzz | 未実行 |
| PROTOS c06-snmpv1 | 未実行 |
| Windows プラットフォームの検査（`signtool`、`accesschk`、PrivescCheck） | まとめての実行はしていません。`sc qprivs` は手作業で確認済み |
| HVCI / WDAC が有効な端末での動作確認 | 実施不可。該当する端末がありません |

最後の項目を除き、どれも手間以外に妨げはありません。ツールチェーンの文書を読んだ人が、
そのすべてが実施済みだと思い込まないように、ここに挙げています。

---

## 再現方法

```bash
pip install bandit pip-audit
bandit -r deploy/ tools/ packaging/ -f json -o reports/bandit.json
pip-audit --format json -o reports/pip-audit.json
python3 tools/check-privacy.py
python3 -m pytest tests/ -q
```

`reports/` は公開していません。生の JSON にはローカルのファイルシステムのパスが含まれるため
です。このページが提出用の形です。

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [セキュリティ検査のツールチェーン](https://jasoncheng7115.github.io/jt-snmpd/security-scanning_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
