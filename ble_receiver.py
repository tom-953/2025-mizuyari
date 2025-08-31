#別紙５

#!/usr/bin/env python3
import asyncio
import csv
import struct
from datetime import datetime
from pathlib import Path
from bleak import BleakClient, BleakScanner

# BLE UUIDs
ENV_SENSING_SERVICE_UUID = "0000181a-0000-1000-8000-00805f9b34fb"
TEMP_CHAR_UUID = "00002a6e-0000-1000-8000-00805f9b34fb"
HUMIDITY_CHAR_UUID = "00002a6f-0000-1000-8000-00805f9b34fb"

# CSV file name
CSV_FILE = "temperature_humidity_log.csv"

class PicoTemperatureReceiver:
    def __init__(self):
        self.csv_file = Path(CSV_FILE)
        self.current_temp = None
        self.current_humidity = None
        self._init_csv()
    
    def _init_csv(self):
        """Initialize CSV file with headers if it doesn't exist"""
        if not self.csv_file.exists():
            with open(self.csv_file, 'w', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(['Timestamp', 'Temperature (°C)', 'Humidity (%)'])
            print(f"Created CSV file: {self.csv_file}")
    
    def _save_to_csv(self, temp, humidity):
        """Append temperature and humidity data to CSV"""
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with open(self.csv_file, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow([timestamp, temp, humidity])
        print(f"Saved to CSV: {timestamp}, {temp}°C, {humidity}%")
    
    def temperature_handler(self, sender, data):
        """Handle temperature notifications"""
        # Temperature is sent as signed 16-bit integer in 0.01 degrees Celsius
        temp_raw = struct.unpack('<h', data)[0]
        self.current_temp = temp_raw / 100.0
        print(f"Temperature: {self.current_temp}°C")
        
        # Save to CSV if we have both values
        if self.current_temp is not None and self.current_humidity is not None:
            self._save_to_csv(self.current_temp, self.current_humidity)
            # Reset values to wait for next pair
            self.current_temp = None
            self.current_humidity = None
    
    def humidity_handler(self, sender, data):
        """Handle humidity notifications"""
        # Humidity is sent as unsigned 16-bit integer in 0.01 percent
        humidity_raw = struct.unpack('<H', data)[0]
        self.current_humidity = humidity_raw / 100.0
        print(f"Humidity: {self.current_humidity}%")
        
        # Save to CSV if we have both values
        if self.current_temp is not None and self.current_humidity is not None:
            self._save_to_csv(self.current_temp, self.current_humidity)
            # Reset values to wait for next pair
            self.current_temp = None
            self.current_humidity = None
    
    async def connect_and_receive(self):
        """Main function to connect to Pico and receive data"""
        max_retries = 3
        retry_count = 0
        
        while retry_count < max_retries:
            print(f"\nSearching for Pico-Temp device... (Attempt {retry_count + 1}/{max_retries})")
            
            # Scan for devices with longer timeout
            devices = await BleakScanner.discover(timeout=10.0)
            
            # Debug: Show all found devices
            print(f"Found {len(devices)} BLE device(s)")
            for device in devices:
                if device.name:
                    rssi_info = f", RSSI: {device.rssi}" if hasattr(device, 'rssi') and device.rssi else ""
                    print(f"  - {device.name} ({device.address}{rssi_info})")
            
            pico_device = None
            
            # Look for exact match first
            for device in devices:
                if device.name == "Pico-Temp":
                    pico_device = device
                    print(f"\n✓ Found Pico-Temp at {device.address}")
                    break
            
            # If not found, look for partial match
            if not pico_device:
                for device in devices:
                    if device.name and "Pico" in device.name:
                        print(f"\nFound device with 'Pico' in name: {device.name}")
                        use_this = input("Use this device? (y/n): ")
                        if use_this.lower() == 'y':
                            pico_device = device
                            break
            
            if pico_device:
                break
            
            retry_count += 1
            if retry_count < max_retries:
                print(f"\nPico-Temp not found. Retrying in 5 seconds...")
                await asyncio.sleep(5)
        
        if not pico_device:
            print("\n❌ Pico-Temp device not found after all retries.")
            print("\nTroubleshooting steps:")
            print("1. Make sure pico_dht11_ble.py is running on Pico2W")
            print("2. Check that Pico2W's LED is blinking")
            print("3. Verify Bluetooth is enabled on Mac (System Settings > Bluetooth)")
            print("4. Try moving Pico2W closer to your Mac")
            print("5. Run 'python3 ble_scanner.py' to see all available devices")
            return
        
        # Connect to the device
        async with BleakClient(pico_device.address) as client:
            print(f"Connected to {pico_device.name}")
            
            # Start notifications for temperature and humidity
            await client.start_notify(TEMP_CHAR_UUID, self.temperature_handler)
            await client.start_notify(HUMIDITY_CHAR_UUID, self.humidity_handler)
            
            print("Receiving data... Press Ctrl+C to stop")
            print(f"Data will be saved to: {self.csv_file.absolute()}")
            
            try:
                # Keep the connection alive
                while True:
                    await asyncio.sleep(1)
            except KeyboardInterrupt:
                print("\nStopping...")
            finally:
                # Stop notifications
                await client.stop_notify(TEMP_CHAR_UUID)
                await client.stop_notify(HUMIDITY_CHAR_UUID)
                print("Disconnected")

async def main():
    receiver = PicoTemperatureReceiver()
    await receiver.connect_and_receive()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nProgram terminated by user")