#ifndef _BB8_CAMERA_H_
#define _BB8_CAMERA_H_

#include <cstdint>
#include <mutex>
#include <string>

#include <driver/i2c_master.h>
#include <driver/uart.h>

namespace bb8 {

// 摄像头通信板（亚博眼）链路：
//   - UART2 @115200：流式识别输出缓存 + 命令透传
//   - I2C（SDA=8 / SCL=14，地址 0x33）：识别坐标/模式的备用读取口
// 识别协议本身不在固件里解析，原样交给上位机/模型。
class Bb8Camera {
public:
    bool Init(uart_port_t uart_num, int tx_gpio, int rx_gpio, int baud);
    bool ready() const { return ready_; }

    // 发命令（自动补末尾冒号），等 wait_ms 看有没有新回复。返回最近输出或说明。
    std::string Send(const std::string& command, int wait_ms);

    // 最近输出 + 距今毫秒数；无数据时 age_ms = -1。
    std::string Latest(int* age_ms) const;
    bool Fresh(int max_age_ms, int* age_ms) const;

    // I2C：探测 0x33、写模式寄存器 0x03、读模式寄存器 0x03
    bool ProbeI2c();
    bool I2cWriteMode(int mode);
    int I2cReadMode();

private:
    static void RxTask(void* arg);
    bool EnsureI2cBus();

    mutable std::mutex mutex_;
    std::string latest_;
    int64_t last_rx_us_ = 0;
    uint32_t rx_seq_ = 0;
    uart_port_t uart_num_ = UART_NUM_2;
    bool ready_ = false;

    std::mutex i2c_mutex_;
    i2c_master_bus_handle_t i2c_bus_ = nullptr;
    i2c_master_dev_handle_t i2c_dev_ = nullptr;
    bool i2c_probed_ = false;
    bool i2c_ok_ = false;
    uint32_t i2c_sda_ = 8;
    uint32_t i2c_scl_ = 14;
};

}  // namespace bb8

#endif  // _BB8_CAMERA_H_
