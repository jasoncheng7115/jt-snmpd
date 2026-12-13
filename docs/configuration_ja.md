---
layout: default
title: インストール後の設定変更（日本語）
description: Changing the community, networks and SNMPv3 accounts after installation
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/configuration.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/configuration_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/configuration.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# インストール後の設定変更

インストーラーが尋ねた値は、どれも再インストールせずに後から変更できます。

**手順は常に「ファイルを編集してサービスを再起動する」です。** 設定はサービスの起動時に
一度だけ読み込まれます。これは意図的な仕様です。スナップショットを作るたびに読み直すと、
担当者が編集している途中のファイルを読み込んでしまうためです。

```
sc stop jt-snmpd && sc start jt-snmpd
```

---

## 1. SNMPv2c: コミュニティと管理ネットワーク

```
C:\ProgramData\jt-snmpd\config.json
```

このディレクトリは SYSTEM と Administrators に限定されているため、管理者権限で開いてください。

```json
{
  "schema_version": 1,
  "community": "your-community",
  "allowed_networks": ["192.168.1.0/24"],
  "port": 161,
  "enable_arp_table": false,
  "rate_pps": 50,
  "rate_burst": 300,
  "v3_only": false
}
```

| キー | 型 | 既定値 | 説明 |
|---|---|---|---|
| `community` | 文字列 | インストール時の値 | v2c のコミュニティ。空文字列は無視され、組み込みの既定値（こちらも空）が使われるため、エージェントは v2c に一切応答しなくなります |
| `allowed_networks` | 文字列の配列 | インストール時の値 | **事前認証ゲートの送信元許可リスト。** これ以外から届いたパケットは、解析される前に破棄されます。空の配列はループバックのみを意味します |
| `port` | 整数 | 161 | 1 から 65535 |
| `enable_arp_table` | 真偽値 | `false` | `ipNetToPhysicalTable` を提供します。**これは水平展開のための標的一覧をそのまま渡すのと同じ**であるため、既定では無効です |
| `rate_pps` | 整数 | 50 | 1 つの送信元アドレスから許可する 1 秒あたりのパケット数 |
| `rate_burst` | 整数 | 300 | バースト許容量。1 回のフルウォークは varbind 25 個あたり約 1 リクエストに相当し、この値がそれを上回っていないと通常のポーリングでエージェント自身のレート制限に掛かります |
| `v3_only` | 真偽値 | `false` | SNMPv2c を完全に拒否します。第 3 節を参照 |

**変更が反映されたことを確認する方法。** サービスを再起動し、ログの冒頭を読みます。

```
C:\ProgramData\jt-snmpd\logs\jt-snmpd.log

2026-08-27 14:18:43 config loaded from C:\ProgramData\jt-snmpd\config.json:
                    community, allowed_networks(1), port, enable_arp_table, v3_only
```

**この行には、実際に適用されたキーだけが並びます。** ここに出ていないキーは反映されていません。
型が違う、値が範囲外、名前の綴り間違いは、いずれも黙って読み飛ばされます。
それを知る手段はこの行だけです。

---

## 2. SNMPv3 アカウント

**`config.json` には入りません。** 鍵は暗号化して保存され、CLI で管理します。多数の端末に
展開する場合は、エージェントが一度だけ読み込んで削除するプロビジョニングファイルを使います
（[SNMPv3](https://jasoncheng7115.github.io/jt-snmpd/snmpv3_ja.html) を参照）。

```
"C:\Program Files\jt-snmpd\jt-snmpd.exe" user list
"C:\Program Files\jt-snmpd\jt-snmpd.exe" user add librenms
"C:\Program Files\jt-snmpd\jt-snmpd.exe" user remove librenms
```

パスフレーズは対話的に入力を求められ、引数としては受け付けません。引数はコマンドの実行中、
その端末の全ユーザーからプロセス一覧に見えてしまい、コンソールの履歴にも残るためです。
無人実行では標準入力から渡せます。

```
(echo auth-passphrase& echo priv-passphrase) | "C:\Program Files\jt-snmpd\jt-snmpd.exe" user add librenms
```

アルゴリズムは `--auth` と `--priv` で指定します。選択肢と得失は
[SNMPv3](https://jasoncheng7115.github.io/jt-snmpd/snmpv3_ja.html) にまとめてあります。

**ここでの変更にもサービスの再起動が必要です。**

---

## 3. v2c を完全に拒否する

```json
{ "v3_only": true }
```

再起動後、エージェントは v2c を登録せず、その旨を記録します。

```
v3_only is set: SNMPv2c is not registered on this agent
```

**`v3_only` が有効で、使用できる SNMPv3 アカウントが 1 つもない場合、サービスは起動を拒否し**、
ログに理由と 2 つの対処方法を示します。これは意図的な動作です。待ち受けているのに誰も認証できない
状態は、Windows から見ると正常に見えるのに実際には誰にも応答しておらず、担当者は設定ファイルに
ある原因をネットワーク側に探しに行くことになるからです。

切り替えは**この順序で**行ってください。**まず v3 アカウントを作成し、監視サーバーから到達できる
ことを確認してから `v3_only` を設定します。** 逆の順序では、どちらも機能しない時間が生じます。

---

## 4. グループポリシーで上書きできるもの、できないもの

```
HKLM\SOFTWARE\Policies\JasonTools\JTSNMPD
```

**このキーで制御できるのは `SysContact` と `SysLocation` の 2 つだけです。** これらは
Windows 標準の SNMP サービスから引き継いだ値よりも優先されます。

| | 決定するもの |
|---|---|
| `SysContact` / `SysLocation` | グループポリシー、次に Windows 標準 SNMP のレジストリ値 |
| コミュニティ、ネットワーク、ポート、レート制限、`v3_only` | **`config.json` のみ。** グループポリシーでは上書きされません |
| SNMPv3 アカウント | `secrets\usm.dat` のみ。CLI で管理します |

数百台規模でコミュニティや管理ネットワークを変更する場合は、新しいプロパティを付けて MSI を
`/qn` で再配布してください。インストーラーが `config.json` を書き換えます。アップグレードでは
`index-map.json` は失われないため、LibreNMS 側のポートとその履歴はそのまま維持されます。

---

## 5. 設定が誤っている場合の挙動

**JSON が壊れている場合。** ログに位置を含む正確な理由が出ます。

```
ERROR config file at C:\ProgramData\jt-snmpd\config.json could not be read:
      JSONDecodeError('Expecting value: line 1 column 43 (char 42)')
ERROR no community configured — refusing to serve. Set "community" in
      C:\ProgramData\jt-snmpd\config.json and restart the service.
```

**その場合サービスは起動を拒否し**、停止したままになります。読めないファイルはコミュニティが
無いことを意味し、**コミュニティが無ければ提供するものが何もありません**。組み込みの既定値で
動き続けると、担当者は自分の編集が反映されたと思い込んでしまいます。停止して理由を述べるほうが
害が小さいという判断です。

**ファイルが無い場合。** 同じく起動を拒否し、その前に `no config file at ...; using built-in
defaults` が記録されます。

**管理ネットワークが空で、コミュニティが有効な場合**、サービスは**起動します**。ただし応答するのは
ループバックのみで、`no management networks configured — only loopback will be answered` が
記録されます。全許可ではなく既定で拒否です。空のリストがかつて「フィルターなし」として扱われて
おり、それはフェイルオープンでした。

**値の型が違う場合。** そのキーだけが読み飛ばされ、残りは適用されます。`config loaded from ...`
の行が適用されたものを列挙するので、そこから反映されなかったものが分かります。

**インストーラーが書いた設定に戻したい場合**は、同じ MSI を当初のプロパティ付きで `/qn` から
もう一度実行してください。

---

## 6. 設定例

### SNMPv2c のみ（最も一般的な構成）

`C:\ProgramData\jt-snmpd\config.json`:

```json
{
  "schema_version": 1,
  "community": "mon-readonly-2026",
  "allowed_networks": ["192.168.1.0/24", "10.20.0.0/16"],
  "port": 161,
  "enable_arp_table": false,
  "rate_pps": 50,
  "rate_burst": 300,
  "v3_only": false
}
```

LibreNMS 側: Devices → Add Device、SNMP Version は **v2c**、コミュニティは
`mon-readonly-2026`。

先に LibreNMS のホストから確認します。

```
snmpwalk -v2c -c mon-readonly-2026 <host> 1.3.6.1.2.1.1
```

---

### 移行期間中に v2c と v3 を併用する

設定ファイルは上記のままで、`v3_only` は `false` にしておきます。監視対象のホストで
アカウントを追加します。

```
"C:\Program Files\jt-snmpd\jt-snmpd.exe" user add librenms
  authentication passphrase: ****************
  confirm:                   ****************
  privacy passphrase:        ****************
  confirm:                   ****************

added librenms (SHA-256 + AES-128).
Only the localized keys were stored; the passphrases were not.

sc stop jt-snmpd && sc start jt-snmpd
```

これで両方が応答します。**移行中はこの状態で留まってください。** 既存の監視を止めずに、
新しい経路をホストごとに確認していけます。

LibreNMS 側を変更する前に、v3 で到達できることを確認します。

```
snmpwalk -v3 -l authPriv -u librenms \
  -a SHA-256 -A '<auth passphrase>' \
  -x AES     -X '<privacy passphrase>' \
  <host> 1.3.6.1.2.1.1
```

確認できたら装置を切り替えます。装置のページ → 歯車 → Edit → SNMP

| 項目 | 値 |
|---|---|
| SNMP Version | v3 |
| Auth Level | authPriv |
| Auth User Name | `librenms` |
| Auth Password | 認証用パスフレーズ |
| Auth Algorithm | SHA-256 |
| Crypto Password | 暗号化用パスフレーズ |
| Crypto Algorithm | AES |

**切り替えても LibreNMS が装置を再検出することはありません。** ポート、ストレージ、センサーは
既存のエントリのまま維持され、履歴も引き継がれます。

---

### SNMPv3 のみ（v2c を拒否）

**順序が重要です。v3 が動作することを確認し、`v3_only` は最後に設定してください。**

```json
{
  "schema_version": 1,
  "community": "",
  "allowed_networks": ["192.168.1.0/24"],
  "port": 161,
  "enable_arp_table": false,
  "rate_pps": 50,
  "rate_burst": 300,
  "v3_only": true
}
```

再起動後、ログは次のようになります。

```
v3_only is set: SNMPv2c is not registered on this agent
SNMPv3 user 'librenms' registered (SHA-256 + AES-128)
LISTENING 0.0.0.0:161 varbinds=652
```

v2c が拒否され、v3 は拒否されないことを確認します。

```
snmpget -v2c -c anything <host> 1.3.6.1.2.1.1.5.0
  → Timeout: No Response

snmpget -v3 -l authPriv -u librenms -a SHA-256 -A '...' -x AES -X '...' <host> 1.3.6.1.2.1.1.5.0
  → STRING: "WIN11-PRO-1"
```

**`v3_only` が有効でアカウントが無い場合、サービスは起動を拒否し**、その旨を明示します。

```
ERROR refusing to start: v3_only is set but no SNMPv3 user could be loaded,
so nothing could authenticate. Provision one with `jt-snmpd.exe user add <name>`,
or clear v3_only in config.json to serve v2c again
```

---

## 関連ドキュメント

- [SNMPv3](https://jasoncheng7115.github.io/jt-snmpd/snmpv3_ja.html)
- [名称とパス](https://jasoncheng7115.github.io/jt-snmpd/naming-and-paths_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [手動での削除](https://jasoncheng7115.github.io/jt-snmpd/manual-removal_ja.html)
