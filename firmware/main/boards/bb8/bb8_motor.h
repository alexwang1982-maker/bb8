#ifndef _BB8_MOTOR_H_
#define _BB8_MOTOR_H_

#include <atomic>

#include <driver/gpio.h>
#include <driver/ledc.h>

namespace bb8 {

// BB-8 电机（TB6612 双通道，无编码器、无位置反馈）
//   A 通道 = 头部旋转电机（AIN1/AIN2/PWMA）
//   B 通道 = 驱动轮（滚轮，BIN1/BIN2/PWMB）
//
// 速度语义：+100 = 满速正转，-100 = 满速反转，0 = 短刹车。
// 这里只做“开环 + 时间”级输出，不保证位置/速度。
class Bb8Motor {
public:
    Bb8Motor(gpio_num_t in1, gpio_num_t in2, gpio_num_t pwm, ledc_timer_t timer,
             ledc_channel_t channel);

    bool SetSpeed(int speed);
    bool Brake();
    bool Coast();

    int speed() const { return speed_.load(); }
    bool hw_fault() const { return hw_fault_.load(); }

private:
    bool WriteDutyPercent(int percent);

    gpio_num_t in1_;
    gpio_num_t in2_;
    gpio_num_t pwm_;
    ledc_timer_t timer_;
    ledc_channel_t channel_;
    std::atomic<int> speed_{0};
    std::atomic<bool> hw_fault_{false};
};

}  // namespace bb8

#endif  // _BB8_MOTOR_H_
