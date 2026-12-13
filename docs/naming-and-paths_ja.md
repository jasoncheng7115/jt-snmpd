---
layout: default
title: 名称とパス（日本語）
description: Naming and paths, and the encoding rules that came out of real bugs
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/naming-and-paths.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/naming-and-paths_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/naming-and-paths.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# 名称とパス

## 名称

**名前は 1 つだけ、どこでも同じ `jt-snmpd` です。**

以前は 3 通りに分かれていました。技術的な識別子としての `jt-snmpd`、人が読む表示名としての
「JT SNMP Agent」、そしてデータディレクトリの `JT-SNMP` です。表示名と識別子を分けること自体は
Windows ではごく普通の慣習です。ファイアウォールは「Windows Defender ファイアウォール」と
表示されますが、そのサービス名は `mpssvc` です。しかしここでは、それが明快さではなく混乱を
生みました。GitHub で jt-snmpd を見つけ、「アプリと機能」では別の名前に出会い、ディスク上では
さらに 3 つ目の綴りを目にすることになったのです。0.9.6 以降はすべて一致しています。

| 項目 | 名前 | 理由 |
|---|---|---|
| プロジェクトとリポジトリ | **jt-snmpd** | 末尾の `d` は `snmpd` や `sshd` と同じデーモンの慣習に従ったもので、常駐サービスであることが読み取れます |
| Windows のサービス名 | **jt-snmpd** | `sc query jt-snmpd` と打つのが自然だからです |
| サービスの表示名 | **jt-snmpd** | サービス名と一致させることで、services.msc に 2 つではなく 1 つの名前だけが表示されます |
| 製品名（MSI、アプリと機能） | **jt-snmpd** | GitHub で見つけたものが、そのままコントロールパネルに表示されます |
| インストーラーのタイトル | **jt-snmpd Setup** | |
| サービスの説明 | 標準の MIB を通じて Windows ホストの指標を提供する、読み取り専用の SNMP エージェント | |
| 実行ファイル | **jt-snmpd.exe** | サービス本体です |
| 管理用 CLI | **jt-snmpdctl.exe** | systemctl と同様に、サービスのバイナリと分けることで両者を取り違えないようにしています |
| インストールディレクトリ | **jt-snmpd** | これによりパスから空白が無くなり、引用符で囲まれていないサービスパスという種類の指摘がまとめて無くなります |
| データディレクトリ | **jt-snmpd** | 0.9.5 以前は `JT-SNMP` でした。インストーラーが移動します。下記を参照してください |
| ファイアウォールの規則 | **jt-snmpd (UDP 161)**、**jt-snmpd (ICMPv4)** | |
| グループポリシーのキー | `HKLM\SOFTWARE\Policies\JasonTools\JTSNMPD` | レジストリキーは意図的に変更していません。名前を変えると既存のすべての GPO が機能しなくなるからです |

### 0.9.5 以前からのアップグレード

インストーラーは `%ProgramData%\JT-SNMP` を `%ProgramData%\jt-snmpd` へ**移動します**。
この手順は省略できません。`state\index-map.json` には ifIndex の割り当てが入っており、これを
失うと LibreNMS はすべてのポートを削除して再検出し、過去の RRD がどこからも参照されない状態で
取り残されます。`state\ms-snmp-restore.json` は、Windows 標準の SNMP サービスが無効化される前に
どういう状態だったかを示す唯一の記録です。

移動に失敗した場合は代わりにコピーを行い、その旨をログに記録します。ディレクトリが重複しても
回復できますが、失われたものは回復できないからです。
`tests/test_data_dir_migration.py` がこの動作を保証しています。

## インストールパス: プログラムとデータを厳密に分離する

以下は計画ではなく、実際にディスク上にあるものです。*（予定）*と記した項目はまだ存在しません。

```
%ProgramFiles%\jt-snmpd\            <- プログラム本体、読み取り専用。ProgramData には置かない
    jt-snmpd.exe                        サービス本体。インストーラーの設定処理も兼ねる
    _internal\                          PyInstaller の one-folder 形式のランタイム
    jt-snmpdctl.exe                     （予定）管理用 CLI
    mibs\                               （予定）LibreNMS と snmpwalk 用の MIB ファイル

%ProgramData%\jt-snmpd\             <- 設定と状態、書き込み可
    config.json                         インストーラーが書き込み、エージェントが起動時に読み込む
    state\index-map.json                ifIndex の割り当て（失うと LibreNMS がすべてのポートを作り直す）
    state\engine.json                   engineID と engineBoots
    state\ms-snmp-restore.json          標準サービスの元のスタートアップの種類と状態
    state\disk-maxtemp.json             実際に観測したディスクの最高温度。再起動をまたいで保持
    logs\jt-snmpd.log                   5 MB でローテーションし、3 世代を保持（4 ファイル、約 20 MB）
    logs\msi-configure.log              インストーラー自身のログ
    secrets\usm.dat                     SNMPv3 のローカライズされた鍵。DPAPI のマシンスコープ
```

> この一覧にはかつて `config.yaml`、`engine-state.json`、`ms-snmp-migration.json` と
> 書かれていました。3 つとも誤りでした。ドキュメントに書くパスは、書き留める前に実際に動いて
> いる端末と照合しなければなりません。

## パスに関する規則

1. **ImagePath は引用符で囲まなければなりません。** 実測: 引用符の無い
   `C:\程式集測試\JT SNMP 代理程式\jt_snmpd.py` は最初の空白で `C:\程式集測試\JT` に切り詰め
   られ、プロセスはどのログにも何も残さずに終了しました。これはセキュリティ監査で最も頻繁に
   指摘される、*引用符で囲まれていないサービスパス*の問題です。

2. **ProgramData の ACL は、作成するだけでなく検証してリセットしなければなりません。**
   `C:\ProgramData` の既定の ACL は Users にサブディレクトリの作成を許しているため、攻撃者が
   こちらのディレクトリを先に作成し、書き込み権限を持ち続けることができます。
   存在しなければ作成する、というだけでは不十分です。目標とする ACL は `SYSTEM: Full`、
   `Administrators: Full` で、それ以外は何もありません。

3. **ASCII 以外のパスでも動作しなければなりません。** 顧客は自分の言語のパスにインストールする
   かもしれません。下記のとおり検証済みです。

## 実機での検証: 2026-08-24、Windows 11 ビルド 26200、繁体字中国語

`C:\程式集測試\JT SNMP 代理程式\` からエージェントを実行しました。ASCII 以外の文字**と**
空白の両方を含むパスです。

```
LISTENING 0.0.0.0:16162 varbinds=131
fs_encoding=utf-8
sysDescr     = Hardware: AMD64 Family 25 Model 80 Stepping 0 AT/AT COMPATIBLE
               - Software: Windows Version 6.3 (Build 26200 Multiprocessor Free)
sysServices  = 76                        <- see the note below
ifName       = 乙太網路                   <- non-ASCII, correct UTF-8
ifDescr      = Red Hat VirtIO Ethernet Adapter
hrProcLoad   = 8                         <- a real CPU sample
diskIODevice = PhysicalDrive0            <- UCD-DISKIO
```

> `sysServices` は、ここでもしばらくの間そのように使っていましたが、2 つのエージェントを
> 見分ける手段にはなりません。この値はレジストリの `RFC1156Agent\sysServices` から来ており、
> 管理者がサービスのプロパティの「エージェント」タブで設定するものなので、ソフトウェアではなく
> 端末を表しています。Windows Server 2016 のドメインコントローラーで計測したところ、手を加えて
> いない標準サービスは **76** を報告しました。このエージェントが報告するのと同じ値です。見分けるには
> `sysDescr` を使うか、専用のサブツリーの下に `jtAgentVersion` があるかどうかを確認してください。
> 標準サービスにはそれを生成する手段がありません。

### エンコーディングの規則: 実際の障害から生まれたもの

**SNMP の OCTET STRING はテキストではなくバイト列です。** pyasn1 は既定で `str` を latin-1 として
エンコードし、その範囲外の文字があると `PyAsn1UnicodeEncodeError` を送出します。繁体字中国語の
Windows では、ネットワークアダプターの別名がそもそも ASCII 以外です。乙太網路 は単に
「Ethernet」の呼び名にすぎません。したがって対象の環境では、これは例外的なケースではなく、
必ず起きることです。

すべての文字列は、明示的に UTF-8 へエンコードする `octet()` を通します。
`rfc1902.OctetString(str)` をそのまま使うことは許されません。

ファイルについても同じです。ファイルを開くときは必ず `encoding="utf-8"` を指定します。Windows の
`open()` は既定でシステムの ANSI コードページを使い、繁体字中国語の環境では cp950 です。その
範囲外の文字を書き込むと `UnicodeEncodeError` が送出されます。

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [手動での削除](https://jasoncheng7115.github.io/jt-snmpd/manual-removal_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
