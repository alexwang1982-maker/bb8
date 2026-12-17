#ifndef _BOARD_CONFIG_H_
#define _BOARD_CONFIG_H_

#include <driver/gpio.h>

// ============================================================
// BB-8 板型配置（重建自项目实测记录，2026-12-03）
// 主控：ESP32-S3-N16R8 DevKitC-1
// 接线表见 spec/GPIO_AND_WIRING.md
// ============================================================

#define AUDIO_INPUT_SAMPLE_RATE  16000
#define AUDIO_OUTPUT_SAMPLE_RATE 24000

// ---- INMP441 麦克风 + MAX98357 喇叭（两路独立 I2S，simplex）----
// 实测：麦克风 GPIO4/5/6，喇叭 GPIO7/15/16
#define AUDIO_I2S_METHOD_SIMPLEX
#define AUDIO_I2S_MIC_GPIO_WS   GPIO_NUM_4
#define AUDIO_I2S_MIC_GPIO_SCK  GPIO_NUM_5
#define AUDIO_I2S_MIC_GPIO_DIN  GPIO_NUM_6
#define AUDIO_I2S_SPK_GPIO_DOUT GPIO_NUM_7
#define AUDIO_I2S_SPK_GPIO_BCLK GPIO_NUM_15
#define AUDIO_I2S_SPK_GPIO_LRCK GPIO_NUM_16

// ---- 按键 ----
// 按头开关 INPUT GPIO47（单击开关对话，长按物理急停）
// 内置 BOOT GPIO0（长按 = 安全复位，唯一复位入口）
#define BOOT_BUTTON_GPIO        GPIO_NUM_0
#define TOUCH_BUTTON_GPIO       GPIO_NUM_NC
#define VOLUME_UP_BUTTON_GPIO   GPIO_NUM_NC
#define VOLUME_DOWN_BUTTON_GPIO GPIO_NUM_NC

// ---- 眼睛灯（用户接的单色 LED）----
// 内置 WS2812 在 GPIO48（球体内，看不见，不用）
#define BUILTIN_LED_GPIO GPIO_NUM_48
#define EYE_LED_GPIO    GPIO_NUM_2

// ---- 头部限位与碰撞开关（全部低有效：常开 + 内部上拉 + 触发拉低）----
// 实测开机基线 L=1 R=1 C=1 HEAD=1 IMPACT=1
#define BB8_SWITCH_ACTIVE_LOW 1
#define BB8_LIMIT_LEFT_GPIO    GPIO_NUM_9
#define BB8_LIMIT_RIGHT_GPIO   GPIO_NUM_10
#define BB8_LIMIT_CENTER_GPIO  GPIO_NUM_11
#define BB8_HEAD_PRESS_GPIO    GPIO_NUM_47
#define BB8_IMPACT_GPIO        GPIO_NUM_13
// 软件消抖（毫秒）：2026-11-20 实测静止 45s 零跳变，但拧头有机械震动
#define BB8_SWITCH_DEBOUNCE_MS 30

// ---- TB6612 电机驱动 ----
// 通道归属 2026-11-20 定稿：A=头部旋转，B=驱动轮（滚轮）
#define BB8_MOTOR_A_AIN1_GPIO GPIO_NUM_42
#define BB8_MOTOR_A_AIN2_GPIO GPIO_NUM_41
#define BB8_MOTOR_A_PWM_GPIO  GPIO_NUM_40
#define BB8_MOTOR_B_BIN1_GPIO GPIO_NUM_21
#define BB8_MOTOR_B_BIN2_GPIO GPIO_NUM_39
#define BB8_MOTOR_B_PWM_GPIO  GPIO_NUM_38
// LEDC 频率与分辨率
#define BB8_MOTOR_PWM_FREQ_HZ  5000
#define BB8_MOTOR_PWM_RES      8

// ---- 软启动 / 限流（固件侧抑制 brownout 欠压重启）----
// 实测症状：发“前进/后退”瞬间整机重启，复位原因判定为 brownout。
// 原实现占空比 0 -> 目标值一步到位，TB6612 输出突变，电机启动浪涌把电源轨拉塌。
// 这里改为线性斜坡 + 峰值限速，把启动/刹车电流峰值摊开。
#define BB8_MOTOR_RAMP_STEP_MS        20   // 斜坡步长，与安全巡检粒度一致
#define BB8_DRIVE_SOFTSTART_MS       500   // 驱动轮 0 -> 目标速度的爬升时长
#define BB8_DRIVE_SOFTSTOP_MS        150   // 驱动轮到点后的回落时长（再短刹车）
#define BB8_HEAD_SOFTSTART_MS        200   // 头部电机爬升时长（单电机，浪涌小）
// 驱动轮占空比上限：满占空比启动峰值电流最大，限速是最直接的降流手段。
// 电源/升压模块整改到位后可以再调高。
#define BB8_DRIVE_MAX_SPEED_PERCENT   65

// ---- 摄像头（亚博眼 YB-MEV04 V1.1 + 独立通信板）----
// 走 UART2 @115200
#define BB8_CAMERA_UART_NUM     UART_NUM_2
#define BB8_CAMERA_UART_BAUD    115200
#define BB8_CAMERA_UART_TX_GPIO GPIO_NUM_17
#define BB8_CAMERA_UART_RX_GPIO GPIO_NUM_18
// 跟随判活窗口：超过就认为摄像头数据过期
#define BB8_CAMERA_STALE_MS     10000

// ---- 动作与安全参数（来自固件行为字符串反推）----
// 看门狗：drive cmd max 5000ms, continuous max 10000ms, head margin 500ms
#define BB8_DRIVE_CMD_MAX_MS        5000
#define BB8_DRIVE_CONTINUOUS_MAX_MS 10000
#define BB8_HEAD_MARGIN_MS          500
// 碰撞禁止窗
#define BB8_IMPACT_INHIBIT_MS       5000
// brake_now 最短保持期（期间 resume 一律拒绝）
#define BB8_BRAKE_NOW_HOLD_MS       2000
// 急停/复位长按
#define BB8_BOOT_LONG_PRESS_MS      1500
#define BB8_HEAD_LONG_PRESS_MS      1500
// 跟随模式默认关闭
#define BB8_FOLLOW_DEFAULT_ON       0
// 自检参数
#define BB8_SELFTEST_STEP_MS        400
#define BB8_SELFTEST_SPEED_PERCENT  12

#endif  // _BOARD_CONFIG_H_
