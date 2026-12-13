# 2025.03.31 Note by R. Yamada
1. git clone

2. Vch_name.txt
Vch_name.txtを同じdirに用意する. 以下命名規則.
```
・HV: [module]_[P/N]_HV
・LV: [module]_[P/N][2.5/2.3]
・GBT/RP: [GBT/RP]_[module]
・設定していないchは000とする.
```
ある程度は./make_Vch_name.pyで作ることが可能.

3. ./sts_voltage_manager.py or ./sts_voltage_manager_scl.py
```
display_nrow = 3
display_ncol = 1
window_width = 900
window_height = 600

d_sens = {0:'test', 1:'GBT', 2:'RP', 3:'RP', 4:'106', 5:'107', 6:'109', 7:'RP', 8:'GBT', 9:'RP'}

```
などと好きなように編集して配置を整える.


初めて書いたものなので、全てがベタ書きになっている.開発しにくい.

<重要事項!!!>
・バグった時は、
```
snmpset -v 2c -m +WIENER-CRATE-MIB -c guru 192.168.48.46 sysMainSwitch.0 i 0
```
で強制シャットダウン.電圧を変えたりして触ると変に高電圧がかかる可能性あり.


・最大出力端子電圧を変えたい場合、
```
ex)
snmpset -v 2c -m +WIENER-CRATE-MIB -c guru 192.168.48.46 outputSupervisionMaxTerminalVoltage.u407 F 4.1
```
などとする。これをGUI化していないのは安全のため.

## 外部操作（sts_voltage_manager_scl.py）

e16evb09 の e16daq で以下のディレクトリに移動して使う。
```bash
cd /e16/u/e16daq/Run1a/sts/sts_voltage_manager_fork
```

導入前の GUI は操作・Ramp が終わってから再起動する。チェック状態は起動時に CSV から読み直されるため status で確認する。全体版と分割版の同時操作は避ける。別プロセス間の電源操作は排他されない。

| GUI 起動 | CLI 指定 | 対象 |
|---|---|---|
| ./sts_voltage_manager_scl.py | -w full（省略可） | 全10モジュール |
| ./sts_voltage_manager_scl.py 1 | -w 1 | 101 102 103 104 106 107 |
| ./sts_voltage_manager_scl.py 2 | -w 2 | 108 109 206 207 |

同じホスト・UID の Unix ドメインソケット /run/user/<UID>/sts-voltage-{full,1,2}.sock を使用。TCP 待受なし。同一モードが複数ある場合は最初のリスナーのみ操作可能。

以下は読み取りとプレビュー。all は指定した画面の現在のチェック対象のみ（stop も同様）。分割時に両方を操作する場合は各画面に個別に要求する。個別指定はチェックに依存せず、チェックを変更しない。RP、GBT は対象外。
```bash
./sts_voltage_ctl.py -w 1 status
./sts_voltage_ctl.py -w 1 hv up all
./sts_voltage_ctl.py -w 1 hv down all
./sts_voltage_ctl.py -w 1 hv stop all
./sts_voltage_ctl.py -w 1 lv on all
./sts_voltage_ctl.py -w 1 lv off all
./sts_voltage_ctl.py -w 1 hv on 104
./sts_voltage_ctl.py -w 1 hv off 104
./sts_voltage_ctl.py -w 1 hv stop 104
./sts_voltage_ctl.py -w 1 lv on 104 P
./sts_voltage_ctl.py -w 1 lv off 104 N
./sts_voltage_ctl.py -w 2 lv on 206 PN
```

実行要求には --apply を付ける。例は ./sts_voltage_ctl.py -w 1 --apply lv on 104 P 。再起動後の外部操作では LV・HV ともに --apply で Yes/No を表示せず実行する。GUI ボタンの確認は従来どおり。実行中の書き込みステップは終了まで待つ。対象を含む外部 HV 要求が実行待ちなら、その要求全体も取り消す。チェックを外したモジュールの停止には個別指定を使う。

HV は常に P/N 同時。on/up は 75 V まで 5 V 刻み、15 秒間隔。off/down は 0 V まで 10 V 刻み、10 秒間隔。直近の読取が古い場合、P/N 設定値不一致、スイッチと設定値の不整合等では要求を拒否する。LV は P/N/PN を指定し各側の 1.8 V と 1.2 V を操作する。

JSON 応答の queued は実行待ち。旧 GUI から awaiting_GUI が返ったら確認待ちなので再送しない。status の last_request、ramps、ramp_results、lv_busy、lv_result、sample_age_s と channels（電流は A）で追跡する。dispatched は処理開始、writes complete は書き込み完了。実測値と異常は別途確認する。通信失敗時も再送前に状態を確認する。HV 安定時の絶対電流が 15 µA 超なら警告、20 µA 超なら Ramp 停止と警告を行う。これは運用者の監視が必要。LV 異常時は再投入しない。

オフライン試験は python3 -B check_voltage_ctl.py を引数なし、1、2 で実行。テスト専用ソケットと模擬書き込みを使用。
