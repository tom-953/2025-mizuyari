# 別紙１

from machine import ADC, Pin
import time

# ADCピン（GP26 = 物理ピン31）にセンサーOUTを接続
adc = ADC(Pin(26))

while True:
    raw = adc.read_u16()                # 0〜65535の値を取得
    voltage = raw / 65535 * 3.3         # 電圧に変換（3.3V基準）
    print(f"Raw: {raw}, Voltage: {voltage:.2f} V")
    time.sleep(1)
