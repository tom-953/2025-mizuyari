#別紙６

import machine
import utime
import dht
import bluetooth
import struct
import json
import gc  # ガベージコレクション
from micropython import const

# BLE advertising constants
_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)

# BLE service and characteristic UUIDs
_ENV_SENSING_UUID = bluetooth.UUID(0x181A)
_TEMP_CHAR_UUID = bluetooth.UUID(0x2A6E)
_HUMIDITY_CHAR_UUID = bluetooth.UUID(0x2A6F)

# Custom service UUIDs
_CUSTOM_SERVICE_UUID = bluetooth.UUID("00001234-0000-1000-8000-00805f9b34fb")
_SOIL_MOISTURE_UUID = bluetooth.UUID("00001235-0000-1000-8000-00805f9b34fb")
_WATERING_STATUS_UUID = bluetooth.UUID("00001236-0000-1000-8000-00805f9b34fb")
_CONTROL_UUID = bluetooth.UUID("00001237-0000-1000-8000-00805f9b34fb")

# BLE characteristic flags
_FLAG_READ = const(0x0002)
_FLAG_WRITE = const(0x0008)
_FLAG_NOTIFY = const(0x0010)

# Services definition
_ENV_SENSING_SERVICE = (
    _ENV_SENSING_UUID,
    (
        (_TEMP_CHAR_UUID, _FLAG_READ | _FLAG_NOTIFY),
        (_HUMIDITY_CHAR_UUID, _FLAG_READ | _FLAG_NOTIFY),
    ),
)

_CUSTOM_SERVICE = (
    _CUSTOM_SERVICE_UUID,
    (
        (_SOIL_MOISTURE_UUID, _FLAG_READ | _FLAG_NOTIFY),
        (_WATERING_STATUS_UUID, _FLAG_READ | _FLAG_NOTIFY),
        (_CONTROL_UUID, _FLAG_WRITE | _FLAG_READ),
    ),
)

class StableWateringSystem:
    def __init__(self):
        # Pin definitions
        self.valve_pin1 = machine.Pin(14, machine.Pin.OUT)
        self.valve_pin2 = machine.Pin(15, machine.Pin.OUT)
        self.led = machine.Pin("LED", machine.Pin.OUT)
        
        # Initialize valve pins
        self.valve_pin1.value(0)
        self.valve_pin2.value(0)
        
        # Sensor setup
        self.dht_sensor = dht.DHT11(machine.Pin(16))
        self.soil_adc = machine.ADC(machine.Pin(26))
        
        # System state
        self.temperature = 0
        self.humidity = 0
        self.soil_moisture = 0
        self.soil_voltage = 0
        self.watering_threshold = 1.8
        self.last_watering_time = 0
        self.watering_interval = 10000
        self.auto_watering_enabled = True
        self.valve_is_open = False
        
        # Connection management
        self.connected = False
        self.connection_count = 0
        self.last_disconnect_time = 0
        self.advertise_retry_count = 0
        
        # Timing
        self.last_sensor_read = 0
        self.sensor_read_interval = 10000
        self.last_gc_run = 0
        self.gc_interval = 30000  # Run garbage collection every 30 seconds
        
        # Valve timing
        self.valve_pulse_time = 0.05  # 50ms pulse
        
        # Initialize BLE
        self.init_ble()
        
        print("\n" + "="*60)
        print("STABLE WATERING SYSTEM v3")
        print("="*60)
        print("Enhanced connection stability")
        print("Auto-recovery from disconnections")
        print("Memory management enabled")
        print("="*60 + "\n")
        
    def init_ble(self):
        """Initialize BLE with error handling"""
        try:
            self.ble = bluetooth.BLE()
            self.ble.active(False)  # Reset BLE
            utime.sleep(0.5)
            self.ble.active(True)
            self.ble.irq(self._irq)
            
            # Register services
            (
                (self._temp_handle, self._humidity_handle),
                (self._soil_handle, self._watering_handle, self._control_handle),
            ) = self.ble.gatts_register_services((_ENV_SENSING_SERVICE, _CUSTOM_SERVICE))
            
            self._connections = set()
            
            # Start advertising
            self._advertise()
            
            print("BLE initialized successfully")
            
        except Exception as e:
            print(f"BLE initialization error: {e}")
            # Retry after delay
            utime.sleep(5)
            self.init_ble()
    
    def _irq(self, event, data):
        """Handle BLE events with stability improvements"""
        try:
            if event == _IRQ_CENTRAL_CONNECT:
                conn_handle, _, _ = data
                self._connections.add(conn_handle)
                self.connected = True
                self.connection_count += 1
                print(f"✓ BLE Connected (Connection #{self.connection_count})")
                
                # Stop advertising when connected
                self.ble.gap_advertise(None)
                
            elif event == _IRQ_CENTRAL_DISCONNECT:
                conn_handle, _, _ = data
                self._connections.discard(conn_handle)
                self.connected = False
                self.last_disconnect_time = utime.ticks_ms()
                print("✗ BLE Disconnected")
                
                # Restart advertising immediately
                self._advertise()
                
            elif event == _IRQ_GATTS_WRITE:
                conn_handle, value_handle = data
                if value_handle == self._control_handle:
                    value = self.ble.gatts_read(self._control_handle)
                    self.handle_control_command(value)
                    
        except Exception as e:
            print(f"IRQ error: {e}")
    
    def handle_control_command(self, data):
        """Handle control commands with error recovery"""
        try:
            command = json.loads(data.decode())
            cmd_type = command.get('type', '')
            
            print(f">>> Command received: {cmd_type}")
            
            if cmd_type == 'water_now':
                duration = command.get('duration', 3)
                print(f">>> Manual watering: {duration}s")
                self.water_plants(duration, force=True)
                
            elif cmd_type == 'set_threshold':
                self.watering_threshold = command.get('threshold', 1.8)
                print(f"Threshold set: {self.watering_threshold}V")
                
            elif cmd_type == 'enable_auto':
                self.auto_watering_enabled = command.get('enabled', True)
                print(f"Auto watering: {self.auto_watering_enabled}")
                
            elif cmd_type == 'ping':
                # Health check command
                print("Ping received - connection healthy")
                
        except Exception as e:
            print(f"Command error: {e}")
    
    def open_valve(self):
        """Open valve with pulse control"""
        print(">>> Opening valve")
        self.valve_pin1.value(1)
        self.valve_pin2.value(0)
        utime.sleep(self.valve_pulse_time)
        self.valve_pin1.value(0)
        self.valve_pin2.value(0)
        self.valve_is_open = True
    
    def close_valve(self):
        """Close valve with pulse control"""
        print(">>> Closing valve")
        self.valve_pin1.value(0)
        self.valve_pin2.value(1)
        utime.sleep(self.valve_pulse_time)
        self.valve_pin1.value(0)
        self.valve_pin2.value(0)
        self.valve_is_open = False
    
    def water_plants(self, duration=3, force=False):
        """Execute watering with safety checks"""
        current_time = utime.ticks_ms()
        
        # Check interval unless forced
        if not force:
            time_since_last = utime.ticks_diff(current_time, self.last_watering_time)
            if time_since_last < self.watering_interval:
                remaining = (self.watering_interval - time_since_last) / 1000
                print(f"Wait {remaining:.1f}s before next watering")
                return False
        
        try:
            print(f"\n{'='*40}")
            print(f"WATERING: {duration} seconds")
            print(f"{'='*40}")
            
            # Ensure valve is closed first
            if self.valve_is_open:
                self.close_valve()
                utime.sleep(0.5)
            
            # Open valve
            self.open_valve()
            
            # Water for specified duration
            for i in range(duration):
                print(f"  Watering... {i+1}/{duration}")
                utime.sleep(1)
            
            # Close valve
            self.close_valve()
            
            print(f"{'='*40}")
            print("COMPLETE")
            print(f"{'='*40}\n")
            
            self.last_watering_time = current_time
            self.send_watering_status(True, duration)
            
            return True
            
        except Exception as e:
            print(f"Watering error: {e}")
            # Emergency close valve
            self.close_valve()
            return False
    
    def read_sensors(self):
        """Read sensors with error handling"""
        try:
            # Read DHT11
            self.dht_sensor.measure()
            self.temperature = self.dht_sensor.temperature()
            self.humidity = self.dht_sensor.humidity()
            
            # Read soil moisture
            raw = self.soil_adc.read_u16()
            self.soil_voltage = raw / 65535 * 3.3
            self.soil_moisture = 100 - (self.soil_voltage / 3.3 * 100)
            
            print(f"T:{self.temperature}°C H:{self.humidity}% S:{self.soil_voltage:.2f}V")
            
            # Update BLE if connected
            if self.connected:
                self.update_ble_values()
            
        except Exception as e:
            print(f"Sensor error: {e}")
    
    def update_ble_values(self):
        """Update BLE values with error handling"""
        if not self.connected:
            return
            
        try:
            # Temperature
            temp_value = int(self.temperature * 100)
            self.ble.gatts_write(self._temp_handle, struct.pack('<h', temp_value))
            
            # Humidity  
            humidity_value = int(self.humidity * 100)
            self.ble.gatts_write(self._humidity_handle, struct.pack('<H', humidity_value))
            
            # Soil moisture
            soil_data = json.dumps({
                'moisture': self.soil_moisture,
                'voltage': self.soil_voltage,
                'timestamp': utime.time(),
                'valve_open': self.valve_is_open
            })
            self.ble.gatts_write(self._soil_handle, soil_data.encode())
            
            # Send notifications
            for conn_handle in self._connections:
                try:
                    self.ble.gatts_notify(conn_handle, self._temp_handle)
                    self.ble.gatts_notify(conn_handle, self._humidity_handle)
                    self.ble.gatts_notify(conn_handle, self._soil_handle)
                except OSError:
                    # Connection might be stale
                    self._connections.discard(conn_handle)
                except:
                    pass
                    
        except Exception as e:
            print(f"BLE update error: {e}")
    
    def send_watering_status(self, watered, duration=0):
        """Send watering status with error handling"""
        if not self.connected:
            return
            
        try:
            status_data = json.dumps({
                'watered': watered,
                'duration': duration,
                'timestamp': utime.time(),
                'soil_moisture': self.soil_moisture
            })
            self.ble.gatts_write(self._watering_handle, status_data.encode())
            
            for conn_handle in self._connections:
                try:
                    self.ble.gatts_notify(conn_handle, self._watering_handle)
                except:
                    pass
                    
        except Exception as e:
            print(f"Status send error: {e}")
    
    def check_auto_watering(self):
        """Check auto watering conditions"""
        if not self.auto_watering_enabled:
            return
            
        if self.soil_voltage > self.watering_threshold:
            print(f"Dry soil detected: {self.soil_voltage:.2f}V")
            self.water_plants()
    
    def _advertise(self, interval_us=500000):
        """Start BLE advertising with retry logic"""
        try:
            print("Starting BLE advertising...")
            
            # Create advertising data
            adv_data = bytearray()
            adv_data += b'\x02\x01\x06'  # Flags
            
            name = b'Pico-Water'
            adv_data += bytes([len(name) + 1, 0x09]) + name
            
            # Service UUID
            adv_data += b'\x03\x03\x1A\x18'
            
            self.ble.gap_advertise(interval_us, adv_data=adv_data)
            self.advertise_retry_count = 0
            print("✓ Advertising as 'Pico-Water'")
            
        except OSError as e:
            self.advertise_retry_count += 1
            print(f"Advertising error (attempt {self.advertise_retry_count}): {e}")
            
            if self.advertise_retry_count < 5:
                utime.sleep(2)
                self._advertise()
            else:
                print("Max advertising retries reached, resetting BLE...")
                self.reset_ble()
    
    def reset_ble(self):
        """Reset BLE subsystem"""
        print("Resetting BLE...")
        try:
            self.ble.active(False)
            utime.sleep(1)
            self.init_ble()
        except:
            pass
    
    def run_maintenance(self):
        """Run periodic maintenance tasks"""
        current_time = utime.ticks_ms()
        
        # Garbage collection
        if utime.ticks_diff(current_time, self.last_gc_run) > self.gc_interval:
            gc.collect()
            free_mem = gc.mem_free()
            print(f"Memory: {free_mem} bytes free")
            self.last_gc_run = current_time
        
        # Check for stale connections
        if not self.connected and self._connections:
            print("Clearing stale connections")
            self._connections.clear()
        
        # Re-advertise if disconnected for too long
        if not self.connected and self.last_disconnect_time:
            disconnect_duration = utime.ticks_diff(current_time, self.last_disconnect_time)
            if disconnect_duration > 30000:  # 30 seconds
                print("Long disconnection detected, re-advertising...")
                self._advertise()
                self.last_disconnect_time = current_time
    
    def run(self):
        """Main loop with stability improvements"""
        print("System ready - waiting for connections\n")
        
        # Ensure valve is closed at startup
        self.close_valve()
        
        led_state = False
        error_count = 0
        
        while True:
            try:
                # LED blink (slower when connected)
                led_state = not led_state
                self.led.value(led_state)
                
                current_time = utime.ticks_ms()
                
                # Read sensors
                if utime.ticks_diff(current_time, self.last_sensor_read) >= self.sensor_read_interval:
                    self.read_sensors()
                    self.check_auto_watering()
                    self.last_sensor_read = current_time
                
                # Run maintenance
                self.run_maintenance()
                
                # Adjust sleep based on connection status
                if self.connected:
                    utime.sleep_ms(1000)  # Slower blink when connected
                else:
                    utime.sleep_ms(500)   # Faster blink when disconnected
                
                # Reset error count on successful iteration
                error_count = 0
                
            except Exception as e:
                error_count += 1
                print(f"Main loop error #{error_count}: {e}")
                
                # Reset if too many errors
                if error_count > 10:
                    print("Too many errors, resetting system...")
                    machine.reset()
                
                utime.sleep(1)

# Main execution
if __name__ == "__main__":
    try:
        system = StableWateringSystem()
        system.run()
    except Exception as e:
        print(f"Fatal error: {e}")
        # Emergency valve close
        try:
            p1 = machine.Pin(14, machine.Pin.OUT)
            p2 = machine.Pin(15, machine.Pin.OUT)
            p1.value(0)
            p2.value(1)
            utime.sleep(0.05)
            p1.value(0)
            p2.value(0)
        except:
            pass
        machine.reset()