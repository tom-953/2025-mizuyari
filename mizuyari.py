#別紙２

from machine import ADC, Pin
import time

PIN1 = Pin(14, Pin.OUT)
PIN2 = Pin(15, Pin.OUT)
adc = ADC(Pin(26))

def open_valve():
    PIN1.value(1)
    PIN2.value(0)
    time.sleep(3)

def close_valve():
    PIN1.value(0)
    PIN2.value(1)
    time.sleep(1)

def off_valves():
    PIN1.value(0)
    PIN2.value(0)
    time.sleep(1)

def main():
    while True:
        raw = adc.read_u16() 
        if (raw / 65535 * 3.3) > 2.0:
            print((raw / 65535 * 3.3))
            open_valve()
            close_valve()
            off_valves()  
       
if __name__ == "__main__":
    main()