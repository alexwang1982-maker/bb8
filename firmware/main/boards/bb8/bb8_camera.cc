// 摄像头通信板串口 + I2C 链路（只收发，不解析识别协议）
#include "bb8_camera.h"

#include <cstring>

#include <esp_log.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#define TAG "Bb8Camera"

namespace bb8 {
namespace {
constexpr int kMaxKeep = 600;
constexpr uint8_t kCamI2cAddr = 0x33;
constexpr uint8_t kRegMode = 0x03;

void AppendKeep(std::string& out, const char* data, int len) {
    for (int i = 0; i < len; ++i) {
        char c = data[i];
        if (c == '\r') continue;
        out.push_back(c);
    }
    if ((int)out.size() > kMaxKeep) {
        out.erase(0, out.size() - kMaxKeep);
    }
}
}  // namespace

bool Bb8Camera::Init(uart_port_t uart_num, int tx_gpio, int rx_gpio, int baud) {
    uart_num_ = uart_num;
    uart_config_t cfg = {
        .baud_rate = baud,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    esp_err_t err = uart_driver_install(uart_num_, 2048, 1024, 0, nullptr, 0);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "camera uart install failed: %d", (int)err);
        return false;
    }
    err = uart_param_config(uart_num_, &cfg);
    if (err == ESP_OK) {
        err = uart_set_pin(uart_num_, tx_gpio, rx_gpio, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "camera uart config failed: %d", (int)err);
        return false;
    }
    ready_ = true;
    BaseType_t ok = xTaskCreate(RxTask, "cam_rx", 3072, this, 5, nullptr);
    if (ok != pdPASS) {
        ready_ = false;
        ESP_LOGE(TAG, "camera rx task create failed");
        return false;
    }
    ESP_LOGI(TAG, "camera uart ready: tx=%d rx=%d @%d", tx_gpio, rx_gpio, baud);
    return true;
}

void Bb8Camera::RxTask(void* arg) {
    auto* self = static_cast<Bb8Camera*>(arg);
    uint8_t buf[256];
    while (true) {
        int n = uart_read_bytes(self->uart_num_, buf, sizeof(buf), pdMS_TO_TICKS(50));
        if (n <= 0) continue;
        std::lock_guard<std::mutex> lock(self->mutex_);
        AppendKeep(self->latest_, reinterpret_cast<const char*>(buf), n);
        for (auto& c : self->latest_) {
            if ((unsigned char)c < 0x20 && c != '\n' && c != '\t') c = ' ';
        }
        self->last_rx_us_ = esp_timer_get_time();
        self->rx_seq_++;
    }
}

std::string Bb8Camera::Send(const std::string& command, int wait_ms) {
    std::string cmd = command;
    while (!cmd.empty() && (cmd.back() == '\n' || cmd.back() == '\r' || cmd.back() == ' ')) {
        cmd.pop_back();
    }
    if (cmd.empty()) {
        return "refused: empty command";
    }
    if (cmd.back() != ':') cmd.push_back(':');
    if (!ready_) {
        return "failed: camera uart not ready";
    }
    uart_flush_input(uart_num_);
    uint32_t seq_before;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        seq_before = rx_seq_;
    }
    int wrote = uart_write_bytes(uart_num_, cmd.data(), cmd.size());
    if (wrote < 0) {
        return "failed: camera uart write error";
    }
    int waited = 0;
    while (waited < wait_ms) {
        vTaskDelay(pdMS_TO_TICKS(20));
        waited += 20;
        std::lock_guard<std::mutex> lock(mutex_);
        if (rx_seq_ != seq_before) {
            return latest_ + "\n(reply after " + std::to_string(waited) + "ms)";
        }
    }
    std::lock_guard<std::mutex> lock(mutex_);
    if (latest_.empty()) return "no reply";
    return "no reply in " + std::to_string(wait_ms) + "ms; last data: " + latest_;
}

std::string Bb8Camera::Latest(int* age_ms) const {
    std::lock_guard<std::mutex> lock(mutex_);
    if (last_rx_us_ == 0) {
        if (age_ms) *age_ms = -1;
        return "";
    }
    if (age_ms) *age_ms = (int)((esp_timer_get_time() - last_rx_us_) / 1000);
    return latest_;
}

bool Bb8Camera::Fresh(int max_age_ms, int* age_ms) const {
    std::lock_guard<std::mutex> lock(mutex_);
    if (last_rx_us_ == 0) {
        if (age_ms) *age_ms = -1;
        return false;
    }
    int age = (int)((esp_timer_get_time() - last_rx_us_) / 1000);
    if (age_ms) *age_ms = age;
    return age <= max_age_ms;
}

bool Bb8Camera::EnsureI2cBus() {
    if (i2c_bus_ != nullptr) return true;
    i2c_master_bus_config_t bus_cfg = {};
    bus_cfg.i2c_port = I2C_NUM_0;
    bus_cfg.sda_io_num = (gpio_num_t)i2c_sda_;
    bus_cfg.scl_io_num = (gpio_num_t)i2c_scl_;
    bus_cfg.clk_source = I2C_CLK_SRC_DEFAULT;
    bus_cfg.glitch_ignore_cnt = 7;
    bus_cfg.flags.enable_internal_pullup = true;
    esp_err_t err = i2c_new_master_bus(&bus_cfg, &i2c_bus_);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "camera i2c bus init failed: %d", (int)err);
        i2c_bus_ = nullptr;
        return false;
    }
    i2c_device_config_t dev_cfg = {};
    dev_cfg.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    dev_cfg.device_address = kCamI2cAddr;
    dev_cfg.scl_speed_hz = 100000;
    err = i2c_master_bus_add_device(i2c_bus_, &dev_cfg, &i2c_dev_);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "camera i2c add device failed: %d", (int)err);
        i2c_dev_ = nullptr;
        return false;
    }
    return true;
}

bool Bb8Camera::ProbeI2c() {
    std::lock_guard<std::mutex> lock(i2c_mutex_);
    if (i2c_probed_) return i2c_ok_;
    i2c_probed_ = true;
    if (!EnsureI2cBus()) {
        i2c_ok_ = false;
        return false;
    }
    esp_err_t err = i2c_master_probe(i2c_bus_, kCamI2cAddr, 50);
    i2c_ok_ = (err == ESP_OK);
    ESP_LOGI(TAG, "camera i2c probe 0x%02x on SDA=%u SCL=%u: %s", kCamI2cAddr, i2c_sda_,
             i2c_scl_, i2c_ok_ ? "ack" : "no ack");
    return i2c_ok_;
}

bool Bb8Camera::I2cWriteMode(int mode) {
    std::lock_guard<std::mutex> lock(i2c_mutex_);
    if (!i2c_ok_ || i2c_dev_ == nullptr) return false;
    uint8_t buf[2] = {kRegMode, (uint8_t)mode};
    return i2c_master_transmit(i2c_dev_, buf, sizeof(buf), 50) == ESP_OK;
}

int Bb8Camera::I2cReadMode() {
    std::lock_guard<std::mutex> lock(i2c_mutex_);
    if (!i2c_ok_ || i2c_dev_ == nullptr) return -1;
    uint8_t reg = kRegMode;
    uint8_t val = 0xFF;
    if (i2c_master_transmit_receive(i2c_dev_, &reg, 1, &val, 1, 50) != ESP_OK) return -1;
    return val;
}

}  // namespace bb8
