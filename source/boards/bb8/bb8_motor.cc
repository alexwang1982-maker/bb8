// BB-8 电机驱动（TB6612 双通道，开环）
#include "bb8_motor.h"

#include <esp_log.h>

#include "config.h"

#define TAG "Bb8Motor"

namespace bb8 {

Bb8Motor::Bb8Motor(gpio_num_t in1, gpio_num_t in2, gpio_num_t pwm, ledc_timer_t timer,
                   ledc_channel_t channel)
    : in1_(in1), in2_(in2), pwm_(pwm), timer_(timer), channel_(channel) {
    ledc_timer_config_t timer_cfg = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .duty_resolution = (ledc_timer_bit_t)BB8_MOTOR_PWM_RES,
        .timer_num = timer_,
        .freq_hz = BB8_MOTOR_PWM_FREQ_HZ,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&timer_cfg));

    ledc_channel_config_t ch_cfg = {
        .gpio_num = pwm_,
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = channel_,
        .intr_type = LEDC_INTR_DISABLE,
        .timer_sel = timer_,
        .duty = 0,
        .hpoint = 0,
    };
    ESP_ERROR_CHECK(ledc_channel_config(&ch_cfg));

    gpio_config_t dir_cfg = {
        .pin_bit_mask = (1ULL << in1_) | (1ULL << in2_),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&dir_cfg));
    gpio_set_level(in1_, 0);
    gpio_set_level(in2_, 0);

    ESP_LOGI(TAG, "motor ready: in1=%d in2=%d pwm=%d ch=%d", (int)in1_, (int)in2_, (int)pwm_,
             (int)channel_);
}

bool Bb8Motor::WriteDutyPercent(int percent) {
    if (percent < 0) percent = 0;
    if (percent > 100) percent = 100;
    const int full = (1 << BB8_MOTOR_PWM_RES) - 1;
    const uint32_t duty = (uint32_t)((percent * full) / 100);
    esp_err_t err = ledc_set_duty(LEDC_LOW_SPEED_MODE, channel_, duty);
    if (err == ESP_OK) {
        err = ledc_update_duty(LEDC_LOW_SPEED_MODE, channel_);
    }
    if (err != ESP_OK) {
        hw_fault_.store(true);
        ESP_LOGE(TAG, "ledc write failed (%d)", (int)err);
        return false;
    }
    // 写入成功即视为硬件恢复正常，允许板级看门狗重试成功后清除该路 pending。
    // 若不做这一步，hw_fault_ 一旦置位将永久粘滞，SafetyReset 永远无法满足"硬件故障已解除"。
    hw_fault_.store(false);
    return true;
}

bool Bb8Motor::SetSpeed(int speed) {
    if (speed > 100) speed = 100;
    if (speed < -100) speed = -100;
    if (speed == 0) {
        return Brake();
    }
    if (speed > 0) {
        gpio_set_level(in1_, 1);
        gpio_set_level(in2_, 0);
    } else {
        gpio_set_level(in1_, 0);
        gpio_set_level(in2_, 1);
    }
    if (!WriteDutyPercent(speed > 0 ? speed : -speed)) {
        // 写占空比失败：立刻断电，不能让它继续转
        gpio_set_level(in1_, 0);
        gpio_set_level(in2_, 0);
        speed_.store(0);
        return false;
    }
    speed_.store(speed);
    return true;
}

bool Bb8Motor::Brake() {
    // TB6612 短刹车：IN1=IN2=1，PWM 拉低
    gpio_set_level(in1_, 1);
    gpio_set_level(in2_, 1);
    bool ok = WriteDutyPercent(0);
    speed_.store(0);
    return ok;
}

bool Bb8Motor::Coast() {
    gpio_set_level(in1_, 0);
    gpio_set_level(in2_, 0);
    bool ok = WriteDutyPercent(0);
    speed_.store(0);
    return ok;
}

}  // namespace bb8
