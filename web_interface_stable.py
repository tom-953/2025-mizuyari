#別紙７

#!/usr/bin/env python3
"""
Stable version of Web Interface with improved BLE connection management
"""
from flask import Flask, render_template, jsonify, request, send_file
from flask_cors import CORS
import asyncio
import threading
import json
from datetime import datetime, timedelta
import logging
from pathlib import Path
import io
import base64
import time
from queue import Queue
import signal
import sys

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Global variables
control_system = None
loop = None
connection_thread = None
command_queue = Queue()
connection_status = {
    "connected": False,
    "last_attempt": None,
    "last_success": None,
    "retry_count": 0,
    "error_message": ""
}

config = {
    "watering_times": ["07:00", "18:00"],
    "dry_threshold": 30.0,
    "watering_duration": 3,
    "check_interval": 60,
    "auto_watering_enabled": True,
    "skip_if_moist": True,
    "moisture_skip_threshold": 60.0,
    "auto_reconnect": True,
    "reconnect_interval": 30,  # seconds
    "max_reconnect_attempts": 5
}

class ConnectionManager:
    """Manages BLE connection with auto-reconnection and health monitoring"""
    
    def __init__(self):
        self.control_system = None
        self.running = True
        self.last_health_check = time.time()
        self.health_check_interval = 10  # seconds
        self.connection_lock = threading.Lock()
        
    async def initialize_connection(self):
        """Initialize and maintain BLE connection"""
        from rpi_control_system import WateringControlSystem
        
        while self.running:
            try:
                if not self.is_connected():
                    logger.info("Attempting to connect to Pico-Water...")
                    connection_status["last_attempt"] = datetime.now().isoformat()
                    
                    # Create new control system instance
                    if self.control_system:
                        try:
                            await self.control_system.disconnect()
                        except:
                            pass
                    
                    self.control_system = WateringControlSystem()
                    
                    # Try to connect with timeout
                    connected = await asyncio.wait_for(
                        self.control_system.connect_to_pico(),
                        timeout=15.0
                    )
                    
                    if connected:
                        connection_status["connected"] = True
                        connection_status["last_success"] = datetime.now().isoformat()
                        connection_status["retry_count"] = 0
                        connection_status["error_message"] = ""
                        logger.info("Successfully connected to Pico-Water")
                        
                        # Set global reference
                        global control_system
                        control_system = self.control_system

                        # ★ 接続直後にキュー処理を追加
                        while not command_queue.empty():
                            cmd = command_queue.get()
                            try:
                                await self.control_system.send_control_command(cmd)
                                logger.info(f"Queued command executed: {cmd}")
                            except Exception as e:
                                logger.error(f"Failed to execute queued command: {e}")
                                command_queue.put(cmd)  # 失敗したら戻す
                        
                        # Monitor connection health
                        await self.monitor_connection()
                    else:
                        raise Exception("Connection failed")
                        
                else:
                    # Already connected, just monitor
                    await self.monitor_connection()
                    
            except asyncio.TimeoutError:
                logger.error("Connection timeout")
                connection_status["error_message"] = "Connection timeout"
                await self.handle_connection_failure()
                
            except Exception as e:
                logger.error(f"Connection error: {e}")
                connection_status["error_message"] = str(e)
                await self.handle_connection_failure()
                
            # Wait before next attempt
            if not self.is_connected() and config["auto_reconnect"]:
                wait_time = config["reconnect_interval"]
                logger.info(f"Waiting {wait_time} seconds before retry...")
                await asyncio.sleep(wait_time)
            else:
                await asyncio.sleep(1)
    
    async def monitor_connection(self):
        """Monitor connection health and reconnect if needed"""
        try:
            # Perform health check periodically
            current_time = time.time()
            if current_time - self.last_health_check > self.health_check_interval:
                self.last_health_check = current_time
                
                if self.control_system and self.control_system.client:
                    if not self.control_system.client.is_connected:
                        logger.warning("Connection lost, triggering reconnection...")
                        connection_status["connected"] = False
                        return
                    
                    # Try to read a characteristic as health check
                    try:
                        # This will fail if connection is broken
                        await asyncio.wait_for(
                            self.control_system.client.read_gatt_char(
                                "00002a6e-0000-1000-8000-00805f9b34fb"
                            ),
                            timeout=5.0
                        )
                    except:
                        logger.warning("Health check failed, connection may be unstable")
                        connection_status["connected"] = False
                        return
                        
        except Exception as e:
            logger.error(f"Monitor error: {e}")
            connection_status["connected"] = False
    
    async def handle_connection_failure(self):
        """Handle connection failures"""
        connection_status["connected"] = False
        connection_status["retry_count"] += 1
        
        if connection_status["retry_count"] >= config["max_reconnect_attempts"]:
            logger.error("Max reconnection attempts reached")
            connection_status["error_message"] = "Max reconnection attempts reached"
            
            # Reset retry count after a longer wait
            await asyncio.sleep(60)
            connection_status["retry_count"] = 0
    
    def is_connected(self):
        """Check if currently connected"""
        with self.connection_lock:
            return (self.control_system and 
                    self.control_system.client and 
                    self.control_system.client.is_connected)
    
    async def send_command(self, command):
        """Send command with retry logic"""
        if not self.is_connected():
            logger.warning("Not connected, queuing command")
            command_queue.put(command)  # ← キューに保存
            return False

        try:
            result = await self.control_system.send_control_command(command)
            return result
        except Exception as e:
            logger.error(f"Command failed: {e}")
            connection_status["connected"] = False
            command_queue.put(command)  # ← 再送のためキューに戻す
            return False

    
    def stop(self):
        """Stop connection manager"""
        self.running = False

# Global connection manager
connection_manager = ConnectionManager()

def run_connection_manager():
    """Run connection manager in background thread"""
    global loop
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    try:
        loop.run_until_complete(connection_manager.initialize_connection())
    except Exception as e:
        logger.error(f"Connection manager error: {e}")

# Flask routes
@app.route('/')
def index():
    """Serve main web interface"""
    return render_template('index.html')

@app.route('/api/status')
def get_status():
    """Get current system status"""
    status = {
        "running": True,
        "config": config,
        "connection": connection_status,
        "current_data": None,
        "queue_size": command_queue.qsize()   # ★追加
        
    }
    
    if control_system:
        try:
            status["current_data"] = control_system.get_latest_data()
        except:
            pass
    
    return jsonify(status)

@app.route('/api/sensor-data')
def get_sensor_data():
    """Get latest sensor readings"""
    if control_system:
        try:
            data = control_system.get_latest_data()
            return jsonify(data)
        except Exception as e:
            logger.error(f"Error getting sensor data: {e}")
            return jsonify({"error": "Failed to get data"}), 500
    else:
        return jsonify({"error": "System not connected"}), 503

@app.route('/api/water-now', methods=['POST'])
def water_now():
    """Trigger immediate watering"""
    if not connection_manager.is_connected():
        return jsonify({"error": "System not connected"}), 503
    
    data = request.json
    duration = data.get('duration', 3)
    
    async def do_watering():
        command = {
            'type': 'water_now',
            'duration': duration
        }
        return await connection_manager.send_command(command)
    
    if loop:
        future = asyncio.run_coroutine_threadsafe(do_watering(), loop)
        try:
            result = future.result(timeout=10)
            if result:
                return jsonify({"status": f"Watering for {duration} seconds"})
            else:
                return jsonify({"error": "Command failed"}), 500
        except Exception as e:
            return jsonify({"error": str(e)}), 500
    else:
        return jsonify({"error": "System not ready"}), 503

@app.route('/api/reconnect', methods=['POST'])
def force_reconnect():
    """Force reconnection to Pico-Water"""
    connection_status["retry_count"] = 0
    connection_status["connected"] = False
    return jsonify({"status": "Reconnection initiated"})

@app.route('/api/config', methods=['GET', 'POST'])
def handle_config():
    """Get or update configuration"""
    global config
    
    if request.method == 'GET':
        return jsonify(config)
    else:
        data = request.json
        config.update(data)
        
        # Save to file
        try:
            with open('scheduler_config.json', 'w') as f:
                json.dump(config, f, indent=2)
            logger.info("Configuration saved")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")
        
        return jsonify({"status": "Configuration updated"})

@app.route('/api/connection-log')
def get_connection_log():
    """Get connection history and diagnostics"""
    log_data = {
        "status": connection_status,
        "config": {
            "auto_reconnect": config["auto_reconnect"],
            "reconnect_interval": config["reconnect_interval"],
            "max_attempts": config["max_reconnect_attempts"]
        }
    }
    return jsonify(log_data)

@app.route('/api/health-check')
def health_check():
    """Perform system health check"""
    health = {
        "web_server": "ok",
        "ble_connection": "disconnected",
        "database": "unknown",
        "last_sensor_update": None
    }
    
    if connection_manager.is_connected():
        health["ble_connection"] = "connected"
        
    if control_system:
        data = control_system.get_latest_data()
        if data and data.get('timestamp'):
            health["last_sensor_update"] = data['timestamp']
            
            # Check if data is recent (within last minute)
            try:
                update_time = datetime.fromisoformat(data['timestamp'])
                if (datetime.now() - update_time).seconds < 60:
                    health["data_freshness"] = "good"
                else:
                    health["data_freshness"] = "stale"
            except:
                pass
    
    # Check database
    try:
        if control_system and Path(control_system.db_path).exists():
            health["database"] = "ok"
    except:
        pass
    
    return jsonify(health)

# HTML Template with stability improvements
def create_stable_html_template():
    """Create HTML template with connection stability features"""
    templates_dir = Path(__file__).parent / "templates"
    templates_dir.mkdir(exist_ok=True)
    
    html_content = '''<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>自動水やりシステム - 安定版</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            padding: 20px;
        }
        
        .container {
            max-width: 1200px;
            margin: 0 auto;
        }
        
        h1 {
            color: white;
            text-align: center;
            margin-bottom: 30px;
            font-size: 2.5rem;
            text-shadow: 2px 2px 4px rgba(0,0,0,0.2);
        }
        
        .connection-banner {
            background: rgba(255,255,255,0.95);
            padding: 10px 20px;
            margin-bottom: 20px;
            border-radius: 10px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        
        .connection-good {
            border-left: 5px solid #4caf50;
        }
        
        .connection-warning {
            border-left: 5px solid #ff9800;
        }
        
        .connection-error {
            border-left: 5px solid #f44336;
        }
        
        .dashboard {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        
        .card {
            background: white;
            border-radius: 15px;
            padding: 20px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.2);
        }
        
        .card h2 {
            color: #333;
            margin-bottom: 15px;
            font-size: 1.3rem;
        }
        
        .sensor-value {
            font-size: 2.5rem;
            font-weight: bold;
            color: #667eea;
            margin: 10px 0;
        }
        
        .sensor-label {
            color: #666;
            font-size: 0.9rem;
        }
        
        .button {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border: none;
            padding: 12px 30px;
            border-radius: 25px;
            font-size: 1rem;
            cursor: pointer;
            transition: transform 0.2s;
            margin: 5px;
        }
        
        .button:hover:not(:disabled) {
            transform: translateY(-2px);
        }
        
        .button:disabled {
            opacity: 0.5;
            cursor: not-allowed;
        }
        
        .button-reconnect {
            background: linear-gradient(135deg, #f093fb 0%, #f5576c 100%);
        }
        
        .status-indicator {
            display: inline-block;
            width: 12px;
            height: 12px;
            border-radius: 50%;
            margin-right: 8px;
            animation: pulse 2s infinite;
        }
        
        .status-connected {
            background: #4caf50;
        }
        
        .status-connecting {
            background: #ff9800;
        }
        
        .status-disconnected {
            background: #f44336;
        }
        
        @keyframes pulse {
            0% { opacity: 1; }
            50% { opacity: 0.5; }
            100% { opacity: 1; }
        }
        
        .auto-reconnect-info {
            font-size: 0.9rem;
            color: #666;
            margin-top: 10px;
        }
        
        .connection-details {
            font-size: 0.85rem;
            color: #666;
            margin-top: 10px;
            padding: 10px;
            background: #f5f5f5;
            border-radius: 5px;
        }
        
        @media (max-width: 768px) {
            h1 {
                font-size: 1.8rem;
            }
            
            .sensor-value {
                font-size: 2rem;
            }
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🌱 自動水やりシステム - 安定版</h1>
        
        <!-- Connection Status Banner -->
        <div id="connection-banner" class="connection-banner connection-error">
            <div>
                <span id="connection-icon" class="status-indicator status-disconnected"></span>
                <span id="connection-text">接続確認中...</span>
            </div>
            <button class="button button-reconnect" onclick="forceReconnect()">再接続</button>
        </div>
        
        <div class="dashboard">
            <!-- Connection Details Card -->
            <div class="card">
                <h2>接続状態</h2>
                <div id="connection-status">
                    <div class="connection-details">
                        <div>状態: <span id="conn-state">未接続</span></div>
                        <div>最終接続: <span id="last-success">-</span></div>
                        <div>再試行: <span id="retry-count">0</span></div>
                        <div>自動再接続: <span id="auto-reconnect">有効</span></div>
                        <div id="error-message"></div>
                        <div>送信待ちコマンド: <span id="queue-size">0</span></div> <!-- ★追加 -->
                    </div>
                </div>
                <div class="auto-reconnect-info">
                    自動再接続が有効です（30秒間隔）
                </div>
            </div>
            
            <!-- Sensor Values -->
            <div class="card">
                <h2>温度</h2>
                <div class="sensor-value" id="temperature">--</div>
                <div class="sensor-label">°C</div>
            </div>
            
            <div class="card">
                <h2>湿度</h2>
                <div class="sensor-value" id="humidity">--</div>
                <div class="sensor-label">%</div>
            </div>
            
            <div class="card">
                <h2>土壌水分</h2>
                <div class="sensor-value" id="soil-moisture">--</div>
                <div class="sensor-label">%</div>
            </div>
        </div>
        
        <!-- Control Panel -->
        <div class="card">
            <h2>手動制御</h2>
            <button class="button" id="water-3" onclick="waterNow(3)">3秒間水やり</button>
            <button class="button" id="water-5" onclick="waterNow(5)">5秒間水やり</button>
            <button class="button" id="water-10" onclick="waterNow(10)">10秒間水やり</button>
        </div>
        
        <!-- System Health -->
        <div class="card">
            <h2>システムヘルス</h2>
            <div id="health-status"></div>
            <button class="button" onclick="checkHealth()">ヘルスチェック</button>
        </div>
    </div>
    
    <script>
        let connectionCheckInterval;
        let healthCheckInterval;
        let isConnected = false;
        
        // Update connection status
        function updateConnectionStatus() {
            fetch('/api/status')
                .then(response => response.json())
                .then(data => {
                    const conn = data.connection;
                    const banner = document.getElementById('connection-banner');
                    const icon = document.getElementById('connection-icon');
                    const text = document.getElementById('connection-text');
                    
                    isConnected = conn.connected;
                    
                    // Update banner style
                    banner.className = 'connection-banner';
                    if (conn.connected) {
                        banner.classList.add('connection-good');
                        icon.className = 'status-indicator status-connected';
                        text.textContent = '接続済み';
                    } else if (conn.retry_count > 0) {
                        banner.classList.add('connection-warning');
                        icon.className = 'status-indicator status-connecting';
                        text.textContent = `再接続中... (${conn.retry_count}回目)`;
                    } else {
                        banner.classList.add('connection-error');
                        icon.className = 'status-indicator status-disconnected';
                        text.textContent = '未接続';
                    }
                    
                    // Update details
                    document.getElementById('conn-state').textContent = 
                        conn.connected ? '接続済み' : '未接続';
                    document.getElementById('last-success').textContent = 
                        conn.last_success ? new Date(conn.last_success).toLocaleTimeString('ja-JP') : '-';
                    document.getElementById('retry-count').textContent = 
                        conn.retry_count;
                    document.getElementById('auto-reconnect').textContent = 
                        data.config.auto_reconnect ? '有効' : '無効';
                    // ★ここでキュー残数を反映
                    document.getElementById('queue-size').textContent = data.queue_size;
                    
                    if (conn.error_message) {
                        document.getElementById('error-message').textContent = 
                            'エラー: ' + conn.error_message;
                    } else {
                        document.getElementById('error-message').textContent = '';
                    }
                    
                    // Enable/disable buttons
                    document.querySelectorAll('.button').forEach(btn => {
                        if (btn.id && btn.id.startsWith('water-')) {
                            btn.disabled = !isConnected;
                        }
                    });
                })
                .catch(error => {
                    console.error('Status update error:', error);
                });
        }
        
        // Update sensor data
        function updateSensorData() {
            if (!isConnected) return;
            
            fetch('/api/sensor-data')
                .then(response => response.json())
                .then(data => {
                    if (data.error) return;
                    
                    document.getElementById('temperature').textContent = 
                        data.temperature ? data.temperature.toFixed(1) : '--';
                    document.getElementById('humidity').textContent = 
                        data.humidity ? data.humidity.toFixed(1) : '--';
                    document.getElementById('soil-moisture').textContent = 
                        data.soil_moisture ? data.soil_moisture.toFixed(1) : '--';
                })
                .catch(error => {
                    console.error('Sensor update error:', error);
                });
        }
        
        // Force reconnection
        function forceReconnect() {
            fetch('/api/reconnect', { method: 'POST' })
                .then(response => response.json())
                .then(data => {
                    console.log('Reconnection initiated');
                })
                .catch(error => {
                    console.error('Reconnect error:', error);
                });
        }
        
        // Trigger watering
        function waterNow(duration) {
            if (!isConnected) {
                alert('システムが接続されていません');
                return;
            }
            
            if (confirm(`${duration}秒間水やりを実行しますか？`)) {
                fetch('/api/water-now', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({duration: duration})
                })
                .then(response => response.json())
                .then(data => {
                    alert(data.status || data.error);
                })
                .catch(error => {
                    alert('エラー: ' + error);
                });
            }
        }
        
        // Health check
        function checkHealth() {
            fetch('/api/health-check')
                .then(response => response.json())
                .then(data => {
                    const healthDiv = document.getElementById('health-status');
                    healthDiv.innerHTML = `
                        <div style="padding: 10px; background: #f5f5f5; border-radius: 5px; margin-top: 10px;">
                            <div>Webサーバー: ${data.web_server}</div>
                            <div>BLE接続: ${data.ble_connection}</div>
                            <div>データベース: ${data.database}</div>
                            <div>データ更新: ${data.last_sensor_update ? '正常' : '停止'}</div>
                            <div>データ鮮度: ${data.data_freshness || '不明'}</div>
                        </div>
                    `;
                })
                .catch(error => {
                    console.error('Health check error:', error);
                });
        }
        
        // Initialize
        document.addEventListener('DOMContentLoaded', function() {
            console.log('Initializing stable web interface...');
            
            // Initial updates
            updateConnectionStatus();
            updateSensorData();
            checkHealth();
            
            // Set up periodic updates
            connectionCheckInterval = setInterval(updateConnectionStatus, 3000);
            setInterval(updateSensorData, 5000);
            healthCheckInterval = setInterval(checkHealth, 30000);
        });
        
        // Clean up on page unload
        window.addEventListener('beforeunload', function() {
            if (connectionCheckInterval) clearInterval(connectionCheckInterval);
            if (healthCheckInterval) clearInterval(healthCheckInterval);
        });
    </script>
</body>
</html>'''
    
    html_file = templates_dir / "index.html"
    html_file.write_text(html_content, encoding='utf-8')
    logger.info(f"Stable HTML template created at {html_file}")

def signal_handler(sig, frame):
    """Handle shutdown gracefully"""
    logger.info('Shutting down gracefully...')
    connection_manager.stop()
    sys.exit(0)

def start_stable_web_server():
    """Start the stable web server with connection management"""
    create_stable_html_template()
    
    # Set up signal handler for graceful shutdown
    signal.signal(signal.SIGINT, signal_handler)
    
    # Load configuration
    global config
    if Path('scheduler_config.json').exists():
        try:
            with open('scheduler_config.json', 'r') as f:
                loaded_config = json.load(f)
                config.update(loaded_config)
                logger.info("Configuration loaded")
        except Exception as e:
            logger.error(f"Error loading config: {e}")
    
    # Start connection manager in background thread
    global connection_thread
    connection_thread = threading.Thread(target=run_connection_manager, daemon=True)
    connection_thread.start()
    
    # Wait for initial connection attempt
    logger.info("Waiting for initial connection...")
    time.sleep(3)
    
    # Start Flask app
    logger.info("Starting stable web server on http://0.0.0.0:5000")
    logger.info("Features: Auto-reconnection, Health monitoring, Connection stability")
    app.run(host='0.0.0.0', port=5000, debug=False)

if __name__ == "__main__":
    start_stable_web_server()