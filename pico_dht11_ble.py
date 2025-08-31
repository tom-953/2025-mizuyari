#別紙４

import machine
import utime
import dht
import bluetooth
import struct
from micropython import const

# BLE advertising constants
_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)
_IRQ_GATTS_READ_REQUEST = const(4)
_IRQ_GATTS_INDICATE_DONE = const(20)

# BLE service and characteristic UUIDs
_ENV_SENSING_UUID = bluetooth.UUID(0x181A)  # Environmental Sensing Service
_TEMP_CHAR_UUID = bluetooth.UUID(0x2A6E)    # Temperature Characteristic
_HUMIDITY_CHAR_UUID = bluetooth.UUID(0x2A6F) # Humidity Characteristic

# BLE characteristic flags
_FLAG_READ = const(0x0002)
_FLAG_NOTIFY = const(0x0010)
_FLAG_INDICATE = const(0x0020)

# Environmental Sensing Service
_ENV_SENSING_SERVICE = (
    _ENV_SENSING_UUID,
    (
        (_TEMP_CHAR_UUID, _FLAG_READ | _FLAG_NOTIFY),
        (_HUMIDITY_CHAR_UUID, _FLAG_READ | _FLAG_NOTIFY),
    ),
)

class BLETemperatureHumidity:
    def __init__(self, ble, name="Pico-Temp"):
        self._ble = ble
        self._ble.active(True)
        self._ble.irq(self._irq)
        ((self._temp_handle, self._humidity_handle),) = self._ble.gatts_register_services((_ENV_SENSING_SERVICE,))
        self._connections = set()
        self._payload = advertising_payload(name=name, services=[_ENV_SENSING_UUID])
        self._advertise()

    def _irq(self, event, data):
        if event == _IRQ_CENTRAL_CONNECT:
            conn_handle, _, _ = data
            self._connections.add(conn_handle)
            print("Connected")
        elif event == _IRQ_CENTRAL_DISCONNECT:
            conn_handle, _, _ = data
            self._connections.discard(conn_handle)
            print("Disconnected")
            self._advertise()

    def update_temperature(self, temp_c):
        # Temperature in 0.01 degrees Celsius
        temp_value = int(temp_c * 100)
        self._ble.gatts_write(self._temp_handle, struct.pack('<h', temp_value))
        for conn_handle in self._connections:
            self._ble.gatts_notify(conn_handle, self._temp_handle)

    def update_humidity(self, humidity):
        # Humidity in 0.01 percent
        humidity_value = int(humidity * 100)
        self._ble.gatts_write(self._humidity_handle, struct.pack('<H', humidity_value))
        for conn_handle in self._connections:
            self._ble.gatts_notify(conn_handle, self._humidity_handle)

    def _advertise(self, interval_us=500000):
        self._ble.gap_advertise(interval_us, adv_data=self._payload)

def advertising_payload(limited_disc=False, br_edr=False, name=None, services=None, appearance=0):
    payload = bytearray()

    def _append(adv_type, value):
        nonlocal payload
        payload += struct.pack("BB", len(value) + 1, adv_type) + value

    _append(
        0x01,
        struct.pack("B", (0x01 if limited_disc else 0x02) + (0x18 if br_edr else 0x04)),
    )

    if name:
        _append(0x09, name.encode())

    if services:
        for uuid in services:
            b = bytes(uuid)
            if len(b) == 2:
                _append(0x03, b)
            elif len(b) == 4:
                _append(0x05, b)
            elif len(b) == 16:
                _append(0x07, b)

    if appearance:
        _append(0x19, struct.pack("<h", appearance))

    return payload

def main():
    # Initialize LED
    led = machine.Pin("LED", machine.Pin.OUT)
    
    # Initialize DHT11 sensor on GPIO 16
    dht_sensor = dht.DHT11(machine.Pin(16))
    
    # Initialize BLE
    ble = bluetooth.BLE()
    ble_temp_humidity = BLETemperatureHumidity(ble, name="Pico-Temp")
    
    print("Starting BLE Temperature & Humidity Service...")
    print("Device name: Pico-Temp")
    
    # Main loop
    led_state = False
    last_reading_time = 0
    reading_interval = 10000  # 単位はmSec  1000=1秒 毎にスキャン
    
    while True:
        # Blink LED to show activity
        led_state = not led_state
        led.value(led_state)
        
        current_time = utime.ticks_ms()
        
        # Read sensor every 2 seconds
        if utime.ticks_diff(current_time, last_reading_time) >= reading_interval:
            try:
                dht_sensor.measure()
                temperature = dht_sensor.temperature()
                humidity = dht_sensor.humidity()
                
                print(f"Temperature: {temperature}°C, Humidity: {humidity}%")
                
                # Update BLE characteristics
                ble_temp_humidity.update_temperature(temperature)
                ble_temp_humidity.update_humidity(humidity)
                
                last_reading_time = current_time
                
            except Exception as e:
                print(f"Error reading sensor: {e}")
        
        utime.sleep_ms(500)  # LED blink interval

if __name__ == "__main__":
    main()