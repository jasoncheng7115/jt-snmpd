---
layout: default
title: セキュリティ検査（日本語）
description: Security scanning toolchain and the report a review will accept
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/security-scanning.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/security-scanning_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/security-scanning.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# セキュリティ検査のツールチェーンとレポート

| 項目 | 値 |
|---|---|
| 目的 | 官公庁や病院の入札におけるセキュリティ審査では、口頭での保証ではなく**提出できるレポート**が求められます |

## ZAP が当てはまらない理由

OWASP ZAP は **Web アプリケーション**向けの動的スキャナー（DAST）です。HTTP エンドポイントを
巡回し、ペイロードを注入して、その応答を調べます。jt-snmpd には **HTTP インターフェースが
ありません**。攻撃面は UDP/161 上の BER 符号化されたパケットです。ZAP には扱えるものが何も
ありません。

適切な組み合わせは 3 層です。**ソースの静的解析（SAST）+ 依存関係の脆弱性スキャン（SCA）+
プロトコルレベルのファジング（DAST。ただし SNMP 専用のもの）** です。

---

## 1. SAST — ソースの静的解析

| ツール | 目的 | 必要な理由 |
|---|---|---|
| **Bandit** | Python のセキュリティ上のアンチパターン | `eval`、`subprocess(shell=True)`、ハードコードされたパスワード、弱いハッシュ、安全でない一時ファイル、検証に使われた `assert` を検出します |
| **Semgrep** | ルールベースの SAST（`p/security-audit`、`p/secrets`） | Bandit より深いデータフロー解析を行い、カスタムルールでこのプロジェクト固有の危険箇所を狙えます |
| **Ruff**（`S` ルール） | 非常に高速な flake8-bandit の移植 | コミットのたびに実行できるほど速く、ルールは Bandit と重なりますが、はるかに高速です |
| **mypy** | 静的型検査 | ctypes の境界では型の誤りが特に危険です。型を間違えると、誤ったメモリを読み書きします |
| **CodeQL** | GitHub のデータフロー解析 | 「認証されていない入力 → 危険な操作」を関数をまたいで追跡します。人によるレビューに最も近いものです |

### このプロジェクト固有のパターン

これらには Semgrep のカスタムルールが必要です。標準のルールセットでは検出できません。

```yaml
# Every ctypes foreign function must declare argtypes/restype
# Without them a 64-bit return value is truncated -- measured: drive C: showing 0 GB
- id: ctypes-missing-argtypes
  pattern: $LIB.$FUNC(...)
  pattern-not-inside: |
      $LIB.$FUNC.argtypes = ...
      ...

# OCTET STRINGs must go through octet()
# A bare rfc1902.OctetString(str) raises PyAsn1UnicodeEncodeError on non-ASCII
- id: bare-octetstring
  pattern: rfc1902.OctetString($X)
  pattern-not: rfc1902.OctetString($X.encode(...))

# Internal timing must not use the wall clock
- id: wall-clock-timing
  patterns:
    - pattern-either:
        - pattern: datetime.now()
        - pattern: time.time()
```

---

## 2. SCA — 依存関係のスキャンと SBOM

| ツール | 目的 |
|---|---|
| **pip-audit** | PyPI Advisory DB と OSV に照らした、Python の依存関係の CVE |
| **OSV-Scanner** | Google によるエコシステム横断のスキャナー。pip-audit より対象範囲が広い |
| **CycloneDX-python** | セキュリティ審査で求められる **SBOM** を生成します |
| **Trivy** | ファイルシステムと SBOM もスキャンし、ついでにシークレットも検査します |

jt-snmpd の依存関係はごく少数です（`pysnmp` → `pyasn1`、それにパッケージング時の `pywin32` と
`pyinstaller`）。これは意図的なものです。**依存関係が少ないほど SCA レポートはきれいになり、
審査も楽になります。**

---

## 3. シークレットのスキャン

| ツール | 目的 |
|---|---|
| **gitleaks** | 作業ツリーだけでなく、git の全履歴をスキャンします |
| **detect-secrets** | ベースラインに対応しており、誤検知による疲弊を抑えられます |

プロジェクトの規則として、鍵は設定、ログ、イベントログ、MSI プロパティのいずれにも平文で
現れてはなりません。シークレットのスキャンは、この規則を自動的に強制する手段です。

---

## 4. DAST — プロトコルレベルのファジング（ここで ZAP の代わりになるもの）

必須のものが 2 つあります。

| 項目 | ツール | 合格条件 |
|---|---|---|
| 24 時間のファジング | **boofuzz** で UDP/161 に不正な BER を送信 | クラッシュ 0、ハング 0、RSS の増加なし |
| PROTOS c06-snmpv1 | オウル大学の SNMP コーパス | 同上 |

本ドキュメントで追加するもの:

| 項目 | 方法 |
|---|---|
| 解析前ゲートの有効性 | 許可リスト外の送信元には応答が 1 つも返ってはなりません。`tests/test_preauth_gate.py` に敵対的なケースが 27 件あります |
| 認証されていないパケットの大量送信 | CPU が予算内に収まり、RSS が増えず、正規のマネージャーが SLA 内に留まること |
| 応答サイズ | すべての応答が 1400 バイト未満で、IP フラグメンテーションが起きないこと |

---

## 5. Windows 固有の検査

これらは SAST ツールからは見えず、セキュリティ監査では必ず取り上げられます。

| 項目 | ツールまたは方法 | 理由 |
|---|---|---|
| **Authenticode 署名** | `signtool verify /pa /v`、Sysinternals `sigcheck` | 証明書が用意されるまでは、自分で署名した後の結果を検証します。[コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html) を参照してください |
| **引用符で囲まれていないサービスパス** | `sc qc jt-snmpd` で binPath が引用符で囲まれていることを確認 | 監査で最もよく指摘される項目です。既定のインストールパスには空白が含まれています |
| **サービスアカウントと特権** | `sc qprivs jt-snmpd` | 特権の削除が有効になっていることを確認します |
| **ファイルとディレクトリの ACL** | Sysinternals `accesschk -d` | `C:\ProgramData` は既定で Users にサブディレクトリの作成を許すため、攻撃者が先回りして作成できます |
| **弱い ACL による権限昇格経路** | **PowerUp** / **PrivescCheck** | Windows サービスの権限昇格経路に特化したツールで、上の 3 項目も網羅します |
| **DLL ハイジャック** | one-file ではなく one-folder であることを確認し、Process Monitor で読み込みパスを監視 | one-file は `%TEMP%` に展開され、そこから実行されます |
| **Defender / EDR の誤検知** | Defender と HVCI を有効にした端末にインストールし、隔離されないかを確認 | PyInstaller の出力には誤検知の前歴があります |
| **メモリ整合性との互換性** | HVCI を有効にして再起動し、サービスが引き続き動作することを確認 | 顧客の端末では一般に有効になっています |

---

## 6. 推奨する CI の構成

```
Every commit (fast)
  ruff check --select S       # security rules
  mypy deploy/
  pytest tests/ -q

Every PR (medium)
  bandit -r deploy/ -f json -o reports/bandit.json
  semgrep --config p/security-audit --config p/secrets --json -o reports/semgrep.json
  pip-audit --format json -o reports/pip-audit.json
  gitleaks detect --report-format json --report-path reports/gitleaks.json
  cyclonedx-py env -o reports/sbom.json

Every release (slow; required before shipping)
  all of the above, plus
  boofuzz for 24 hours against UDP/161
  PROTOS c06-snmpv1
  Windows platform checks (signtool / accesschk / PrivescCheck)
  the installation test matrix
  30-day stability (major releases)
```

## 7. レポートの出力

ここに挙げたツールはどれも JSON または SARIF を出力できます。これらを、提出できる 1 つの
要約にまとめます。

```
reports/
├── sbom.json                 CycloneDX SBOM (dependency list; reviews require it)
├── bandit.json               SAST
├── semgrep.json              SAST, including the custom rules
├── pip-audit.json            Dependency CVEs
├── gitleaks.json             Secret scan
├── fuzzing-summary.txt       boofuzz 24-hour result
├── windows-checks.txt        Signature / ACLs / privileges / unquoted path
└── SECURITY-REPORT.md        A human-readable summary of the above, with a pass or fail verdict
```

**判定の規則**: SAST の High および Critical の指摘は 0 件であるか、書面による例外が付いている
必要があります。High 以上の依存関係の CVE は 0 件でなければなりません。ファジングはクラッシュ
0 件でなければなりません。これに満たないものは出荷しません（`TEST_PLAN.md` §10、Release Gate）。

## 8. 現状と結果の所在

**[セキュリティ検査の結果](https://jasoncheng7115.github.io/jt-snmpd/security-report_ja.html)**
に、すべての指摘に判定を付けた現在のベースラインがあります。要約すると、Bandit の HIGH は 0 件、
pip-audit は 62 パッケージすべてで問題なし、実行時の依存関係は 2 パッケージです。

GitHub Actions で push のたびに実行しているもの:

| 検査 | 場所 |
|---|---|
| テストスイート全体 | `tests.yml`、Linux |
| 個人データとシークレットのスキャン | `tests.yml`、Linux |
| 実行ファイルと MSI のビルド | `tests.yml`、Windows |
| MSI 自身のテーブルから読み取る、インストーラー成果物の検査 | `tests.yml`、Windows |

手動で実行しているが、まだ CI に入っていないもの: Bandit と pip-audit。まだ一度も実行して
いないもの: Semgrep、gitleaks、各段階のファジング、Windows プラットフォームの一連の検査。
本ドキュメントがそれらを実施済みであるかのように読まれないよう、結果のページではそれらを
明示的に列挙しています。

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html)
- [リリースチェックリスト](https://jasoncheng7115.github.io/jt-snmpd/release-checklist_ja.html)
