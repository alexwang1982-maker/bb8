// BB-8 板级实现（固件重建，2026-12-03）
//
// 目标板：ESP32-S3-N16R8 DevKitC-1
// 接线表：spec/GPIO_AND_WIRING.md
//
// 安全模型（两层，互相独立）：
//   域 P（永久锁存，只能物理长按 BOOT 1.5s 复位）
//     - estop        物理按头长按
//     - drive_fault  驱动轮看门狗（命令超时 / 连续运行超时 / 写占空比失败）
//     - head_fault   头部看门狗（命令超时 / 连续运行超时）
//   域 R（可恢复，self.motor.resume 或物理 BOOT 长按解除）
//     - collision_stop  IMPACT 碰撞开关
//     - visual_stop     self.nav.stop
//     - brake_now_stop  self.motor.brake_now（含最短保持期）
//   另有 motion_inhibit 计时窗（碰撞后的最短保持期）。
//
// 代次（safety_gen）：每次停止/恢复都 +1。MCP 调用在入队前捕获代次，
// 执行时严格比对；安全事件之后，旧的在飞命令一律作废，恢复后也不会复活。
//
// 注意：无编码器，以上只是“开环 + 时间”保护，不能证明位置/速度。

#include "wifi_board.h"
#include "ssid_manager.h"   // 写死 WiFi：开机把凭据注入 SsidManager 内存列表

#include "application.h"
#include "assets.h"
#include "assets/lang_config.h"
#include "bb8_camera.h"
#include "bb8_motor.h"
#include "button.h"
#include "codecs/no_audio_codec.h"
#include "led/led.h"
#include "config.h"
#include "mcp_server.h"

#include <atomic>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#include <driver/gpio.h>
#include <esp_attr.h>
#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <nvs.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#define TAG "Bb8Board"

// 写死 WiFi 凭据（根治反复配网）：
// 设备的 WiFi 配置存在 NVS 的 "wifi" 命名空间，该命名空间可能因固件更新/掉电而
// 读不到 ssid 键，导致开机进配网。这里在板子初始化时把固定凭据注入 SsidManager
// 的内存列表；WifiStation 扫描连接时读的就是这个内存列表，不再依赖 NVS 里是否有
// ssid 键。NVS 再坏也能连上 WiFi。换 WiFi 需重新编译烧录。
static void InjectHardcodedWifi() {
    auto& sm = SsidManager::GetInstance();
    for (const auto& item : sm.GetSsidList()) {
        if (item.ssid == "ORBI48") {
            ESP_LOGI(TAG, "Hardcoded WiFi already present");
            return;
        }
    }
    sm.AddSsid("ORBI48", "heavystreet271", 13);
    ESP_LOGI(TAG, "Injected hardcoded WiFi ORBI48");
}

// 写死服务器地址（根治"报验证码"）：
// ota.cc:59-69 从 NVS 的 wifi 命名空间读 ota_url，读不到或非法就回落到
// CONFIG_OTA_URL（官方云 api.tenclass.net）。一旦回落，设备就在 activating
// 状态念绑定码（用户听到的"验证码"），且唤醒词是关的 —— 叫不醒。
// ota_url 和 WiFi 凭据同在 wifi 命名空间，这个命名空间历史上多次索引损坏
// （见 docs/备忘-2026-12-01），所以这里跟 WiFi 一样：开机自检，不对就写回。
// 2026-12-11：12-01 的根治被放在 managed_components 里，工程重建时被覆盖，
// 而且只挡了 WiFi 没挡 ota_url —— 所以搬到这里（自己的文件，重建不丢）。
// 电脑 IP 变了就改这一行重新烧录。
static void InjectHardcodedOtaUrl() {
    static const char* kOtaUrl = "http://192.168.1.5:8003/xiaozhi/ota/";
    nvs_handle_t handle = 0;
    esp_err_t err = nvs_open("wifi", NVS_READWRITE, &handle);
    if (err != ESP_OK) {
        // 命名空间打不开时绝不能继续写：nvs_set_str 会直接 abort。
        ESP_LOGE(TAG, "ota_url: open NVS 'wifi' failed (%s) -> will use official cloud",
                 esp_err_to_name(err));
        return;
    }
    char current[160] = {0};
    size_t length = sizeof(current);
    bool present = (nvs_get_str(handle, "ota_url", current, &length) == ESP_OK);
    if (present && strcmp(current, kOtaUrl) == 0) {
        ESP_LOGI(TAG, "ota_url already correct: %s", current);
        nvs_close(handle);
        return;
    }
    ESP_LOGW(TAG, "ota_url wrong: '%s' -> writing '%s'", present ? current : "<missing>", kOtaUrl);
    esp_err_t write_err = nvs_set_str(handle, "ota_url", kOtaUrl);
    if (write_err == ESP_OK) {
        write_err = nvs_commit(handle);
    }
    nvs_close(handle);
    ESP_LOGI(TAG, "ota_url write result: %s", esp_err_to_name(write_err));
}

namespace {

inline int64_t NowUs() { return esp_timer_get_time(); }
inline int64_t MsToUs(int ms) { return (int64_t)ms * 1000; }

// ---- 2.6.9 复位面包屑（只读诊断）----
// esp_reset_reason() 只说"为什么复位"，说不出"复位前在干什么"。这台机器没有串口，
// 所以把最后一段运行状态写进 RTC 内存（复位不清、断电清），下次开机读出来，
// 由 self.status 上报。只记录，不改任何行为、不改速度/限幅/安全逻辑。
enum : uint8_t {
    kCrumbPhaseBoot = 0,
    kCrumbPhaseIdle,
    kCrumbPhaseRampUp,
    kCrumbPhaseDrive,
    kCrumbPhaseSoftStop,
    kCrumbPhaseBrake,
    kCrumbPhaseHead,
};

struct ResetCrumb {
    uint32_t magic;
    uint32_t seq;              // 每次写入 +1
    uint32_t uptime_ms;        // 写入时的开机时长
    uint32_t drive_elapsed_ms;  // 本次驱动已经跑了多久
    int16_t drive_speed;       // 当前驱动占空比
    int16_t head_speed;
    uint32_t min_heap_kb;      // 历史最小内部堆
    uint32_t reset_count;      // 连续复位次数（断电清零）
    uint8_t phase;
    uint8_t reserved[3];
};

constexpr uint32_t kResetCrumbMagic = 0x42423839;  // "BB89"

RTC_NOINIT_ATTR ResetCrumb g_crumb;
ResetCrumb g_crumb_last;  // 复位前最后一帧，开机时快照
bool g_crumb_valid = false;

const char* ResetCrumbPhaseName(uint8_t phase) {
    switch (phase) {
        case kCrumbPhaseIdle: return "idle";
        case kCrumbPhaseRampUp: return "ramp-up";
        case kCrumbPhaseDrive: return "drive";
        case kCrumbPhaseSoftStop: return "soft-stop";
        case kCrumbPhaseBrake: return "brake";
        case kCrumbPhaseHead: return "head";
        default: return "boot";
    }
}

// 开机第一件事：把上一次留下的帧快照下来，再开新的一页。
void ResetCrumbBoot() {
    if (g_crumb.magic == kResetCrumbMagic) {
        g_crumb_last = g_crumb;
        g_crumb_valid = true;
        g_crumb.reset_count += 1;
    } else {
        g_crumb.reset_count = 0;
    }
    g_crumb.magic = kResetCrumbMagic;
    g_crumb.seq = 0;
    g_crumb.uptime_ms = 0;
    g_crumb.drive_elapsed_ms = 0;
    g_crumb.drive_speed = 0;
    g_crumb.head_speed = 0;
    g_crumb.phase = kCrumbPhaseBoot;
}

void ResetCrumbWrite(uint8_t phase, int drive_speed, int head_speed, uint32_t drive_elapsed_ms) {
    g_crumb.seq += 1;
    g_crumb.uptime_ms = (uint32_t)(NowUs() / 1000);
    g_crumb.phase = phase;
    g_crumb.drive_speed = (int16_t)drive_speed;
    g_crumb.head_speed = (int16_t)head_speed;
    g_crumb.drive_elapsed_ms = drive_elapsed_ms;
    g_crumb.min_heap_kb =
        (uint32_t)(heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL) / 1024);
}

struct DebouncedSwitch {
    std::atomic<int> stable{1};  // 1 = 未触发（高电平）；跨任务读取，用原子
    int last = 1;
    int count = 0;
};

}  // namespace

// 眼睛灯：跟设备状态自动亮/灭（原厂 R1 就有这段，重建时补回）。
// 待机/启动/配置/升级/故障 -> 灭；连接中/在听/在说/播报/激活/音频测试 -> 亮。
class Bb8EyeLed : public Led {
public:
    void OnStateChanged() override {
        auto state = Application::GetInstance().GetDeviceState();
        bool on = false;
        switch (state) {
            case kDeviceStateConnecting:
            case kDeviceStateListening:
            case kDeviceStateSpeaking:
            case kDeviceStateNotifying:
            case kDeviceStateActivating:
            case kDeviceStateAudioTesting:
                on = true;
                break;
            default:
                on = false;
                break;
        }
        gpio_set_level(EYE_LED_GPIO, on ? 1 : 0);
    }
};

class Bb8Board : public WifiBoard {
private:
    bb8::Bb8Motor head_motor_;
    bb8::Bb8Motor drive_motor_;
    bb8::Bb8Camera camera_;
    Button boot_button_;
    Button head_button_;

    // ---- 域 P：永久锁存 ----
    std::atomic<bool> estop_{false};
    std::atomic<bool> drive_fault_{false};
    std::atomic<bool> head_fault_{false};
    // 硬件故障 pending：Brake() 写失败时置位；仅对应路刹车成功后才由看门狗清除。
    // 与 drive_fault_/head_fault_ 的持久锁存分开，避免失败路被"成功路清账"连带抹掉。
    std::atomic<bool> hw_err_drive_pending_{false};
    std::atomic<bool> hw_err_head_pending_{false};
    // ---- 域 R：可恢复 ----
    std::atomic<bool> collision_stop_{false};
    std::atomic<bool> visual_stop_{false};
    std::atomic<bool> brake_now_stop_{false};
    // ---- 计时 ----
    std::atomic<int64_t> motion_inhibit_until_us_{0};
    std::atomic<int64_t> brake_now_until_us_{0};
    std::atomic<uint32_t> safety_gen_{1};  // 0 = 无来源哨兵
    std::atomic<int> follow_mode_{BB8_FOLLOW_DEFAULT_ON};

    // 看门狗账目
    std::atomic<int64_t> drive_deadline_us_{0};
    std::atomic<int64_t> drive_on_since_us_{0};
    std::atomic<int64_t> head_deadline_us_{0};
    std::atomic<int64_t> head_on_since_us_{0};

    // 消抖后的开关状态（1=未触发）
    // 眼睛灯状态跟随器
    Bb8EyeLed eye_led_;

    DebouncedSwitch sw_left_, sw_right_, sw_center_, sw_head_, sw_impact_;
    bool prev_impact_active_ = false;

    // 串行化「安全状态变更 + 电机写入」：否则急停刹车可能被在飞的 SetSpeed 重新写回占空比。
    // 只在微秒级临界区持有，绝不在 vTaskDelay 期间持有。
    std::recursive_mutex motor_mutex_;

    // ---------------- 开关 ----------------
    void InitSwitchInputs() {
        // 注意：GPIO47（按头）由 Button 自己配置（内部上拉，低有效），这里不能再配一遍，
        // 否则会覆盖 iot_button 的 GPIO 设置。限位/碰撞开关没有 Button 接管，在这里配置。
        gpio_config_t cfg = {
            .pin_bit_mask = (1ULL << BB8_LIMIT_LEFT_GPIO) | (1ULL << BB8_LIMIT_RIGHT_GPIO) |
                            (1ULL << BB8_LIMIT_CENTER_GPIO) | (1ULL << BB8_IMPACT_GPIO),
            .mode = GPIO_MODE_INPUT,
            .pull_up_en = GPIO_PULLUP_ENABLE,
            .pull_down_en = GPIO_PULLDOWN_DISABLE,
            .intr_type = GPIO_INTR_DISABLE,
        };
        ESP_ERROR_CHECK(gpio_config(&cfg));
        ESP_LOGI(TAG, "switch raw: L=%d R=%d C=%d HEAD=%d IMPACT=%d",
                 gpio_get_level(BB8_LIMIT_LEFT_GPIO), gpio_get_level(BB8_LIMIT_RIGHT_GPIO),
                 gpio_get_level(BB8_LIMIT_CENTER_GPIO), gpio_get_level(BB8_HEAD_PRESS_GPIO),
                 gpio_get_level(BB8_IMPACT_GPIO));
    }

    void InitEyeLed() {
        gpio_config_t cfg = {
            .pin_bit_mask = (1ULL << EYE_LED_GPIO),
            .mode = GPIO_MODE_OUTPUT,
            .pull_up_en = GPIO_PULLUP_DISABLE,
            .pull_down_en = GPIO_PULLDOWN_DISABLE,
            .intr_type = GPIO_INTR_DISABLE,
        };
        ESP_ERROR_CHECK(gpio_config(&cfg));
        gpio_set_level(EYE_LED_GPIO, 0);
        ESP_LOGI(TAG, "eye led on GPIO%d (off)", EYE_LED_GPIO);
    }

    bool LeftActive() const { return sw_left_.stable == 0; }
    bool RightActive() const { return sw_right_.stable == 0; }
    bool CenterActive() const { return sw_center_.stable == 0; }
    bool HeadPressActive() const { return sw_head_.stable == 0; }
    bool ImpactActive() const { return sw_impact_.stable == 0; }

    // ---------------- 安全层 ----------------
    bool DomainP() const {
        return estop_.load() || drive_fault_.load() || head_fault_.load();
    }
    bool DomainR() const {
        return collision_stop_.load() || visual_stop_.load() || brake_now_stop_.load();
    }
    bool Inhibited() const { return NowUs() < motion_inhibit_until_us_.load(); }
    bool Blocked() const { return DomainP() || DomainR() || Inhibited(); }

    void BumpGen() { safety_gen_.fetch_add(1); }

    // 电机收尾归因：只有 kOk 才允许上层报告正常完成。
    enum class FinishStatus {
        kOk,             // 无锁存、代次匹配、收尾刹车写成功
        kSafetyLatched,  // 收尾复核时发现安全锁存/代次失效（本次刹车可能成功，但不是正常完成）
        kHwWriteFail,    // 收尾刹车写失败（已置持久故障 + pending）
    };

    // 把一次 Brake() 的结果落板级故障：Brake 返回 false 或 motor 自报 hw_fault
    // 都进入持久故障，并置该路 pending（供看门狗在锁定态重试时按成功路清除）。
    // 调用方须已持 motor_mutex_。返回 true 表示这次刹车本身成功。
    bool RecordBrakeResult(bb8::Bb8Motor& motor, bool is_drive) {
        const bool brake_ret = motor.Brake();
        // 板级识别 bb8_motor.cc 记录的硬件故障（成功写入会清 hw_fault，见 motor.cc）。
        const bool hw_bad = !brake_ret || motor.hw_fault();
        if (hw_bad) {
            if (is_drive) {
                drive_fault_.store(true);
                hw_err_drive_pending_.store(true);
            } else {
                head_fault_.store(true);
                hw_err_head_pending_.store(true);
            }
        }
        return !hw_bad;
    }

    // 同一 motor_mutex_ 临界区内完成：安全状态复核 + 代次复核 + 刹车 + 最终归因。
    // 只有全部通过才返回 kOk；调用方可据此决定是否报告正常完成。
    // deadline/on_since 为运动账目，收尾一律清零（与运动结果无关）。
    FinishStatus MotorFinish(bb8::Bb8Motor& motor, bool is_drive,
                             std::atomic<int64_t>& deadline_us,
                             std::atomic<int64_t>* on_since_us, uint32_t cmd_gen) {
        deadline_us.store(0);
        if (on_since_us) on_since_us->store(0);
        // 复核顺序：先看是否已经发生安全事件（锁存/代次失效），再判断本次收尾刹车是否写成功。
        const bool unsafe = Blocked() || (cmd_gen != 0 && cmd_gen != safety_gen_.load());
        const bool brake_ok = RecordBrakeResult(motor, is_drive);
        if (!brake_ok) return FinishStatus::kHwWriteFail;
        if (unsafe) return FinishStatus::kSafetyLatched;
        return FinishStatus::kOk;
    }

    void BrakeAll() {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        RecordBrakeResult(head_motor_, false);   // A 通道 = 头部旋转
        RecordBrakeResult(drive_motor_, true);   // B 通道 = 独轮驱动轮
    }

    // 与服务端 bb8_safe_test.py 的 VALID_STOP_SOURCES 对齐（NONE/IMPACT/VISUAL/BRAKE_NOW）；
    // 只反映可恢复的域 R。域 P（estop/故障）由 estop/drive_fault/head_fault 三个布尔位表达。
    const char* StopSource() const {
        if (brake_now_stop_.load()) return "BRAKE_NOW";
        if (collision_stop_.load()) return "IMPACT";
        if (visual_stop_.load()) return "VISUAL";
        return "NONE";
    }

    std::string BlockedReason() const {
        if (estop_.load()) return "blocked: safety stop active (estop)";
        if (drive_fault_.load() || head_fault_.load())
            return "blocked: safety stop active (fault)";
        if (brake_now_stop_.load()) return "blocked: safety stop active (brake_now)";
        if (collision_stop_.load()) return "blocked: safety stop active (impact)";
        if (visual_stop_.load()) return "blocked: safety stop active (visual)";
        if (Inhibited())
            return "blocked: motion inhibited for " +
                   std::to_string((motion_inhibit_until_us_.load() - NowUs()) / 1000) + "ms";
        return "";
    }

    // 入队代次校验：0 表示来源未注册；不等表示安全事件发生后旧命令
    std::string StaleReason(uint32_t gen) const {
        if (gen == 0) return "refused: safety generation unavailable";
        if (gen != safety_gen_.load())
            return "refused: stale command (safety event occurred), re-issue the command";
        return "";
    }

    void TriggerImpact() {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        BrakeAll();
        collision_stop_.store(true);
        motion_inhibit_until_us_.store(NowUs() + MsToUs(BB8_IMPACT_INHIBIT_MS));
        BumpGen();
        ESP_LOGW(TAG, "COLLISION STOP (recoverable, source=IMPACT, hold=%dms, gen->%u)",
                 BB8_IMPACT_INHIBIT_MS, (unsigned)safety_gen_.load());
    }

    void TriggerEstop(const char* source) {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        estop_.store(true);
        BrakeAll();
        BumpGen();
        ESP_LOGW(TAG, "EMERGENCY STOP latched by %s; physical BOOT long-press required",
                 source);
    }

    void TriggerDriveFault(const char* why) {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        drive_fault_.store(true);
        BrakeAll();
        BumpGen();
        ESP_LOGW(TAG, "hw fault latched: drive (%s); physical BOOT long-press required", why);
    }

    void TriggerHeadFault(const char* why) {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        head_fault_.store(true);
        BrakeAll();
        BumpGen();
        ESP_LOGW(TAG, "hw fault latched: head (%s); physical BOOT long-press required", why);
    }

    void TriggerBrakeNow() {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        BrakeAll();
        brake_now_stop_.store(true);
        brake_now_until_us_.store(NowUs() + MsToUs(BB8_BRAKE_NOW_HOLD_MS));
        BumpGen();
        ESP_LOGW(TAG, "EMERGENCY BRAKE (recoverable, source=brake_now, gen->%u)",
                 (unsigned)safety_gen_.load());
    }

    void TriggerVisualStop() {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        BrakeAll();
        visual_stop_.store(true);
        BumpGen();
        ESP_LOGW(TAG, "VISUAL STOP (recoverable, source=VISION, gen->%u)",
                 (unsigned)safety_gen_.load());
    }

    // 唯一能清域 P 的入口：物理 BOOT 长按。
    // 前置闸门：必须先确认两路刹车都成功、且板级 pending 与 motor 层硬件故障都已解除；
    // 任何一路刹车失败都拒绝解锁（保持锁存），防止带故障的运动被放行。
    void SafetyReset(const char* source) {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        const bool head_brake_ok = RecordBrakeResult(head_motor_, false);   // A 通道=头部旋转
        const bool drive_brake_ok = RecordBrakeResult(drive_motor_, true);  // B 通道=独轮驱动
        // 硬件故障必须真正解除：motor 层 hw_fault 已清（成功写入会清），且两路刹车都成功。
        const bool hw_clear = !head_motor_.hw_fault() && !drive_motor_.hw_fault();
        if (!head_brake_ok || !drive_brake_ok || !hw_clear) {
            ESP_LOGW(TAG,
                     "safety reset REFUSED by %s: brake head=%d drive=%d hw_clear=%d "
                     "(still latched)",
                     source, (int)head_brake_ok, (int)drive_brake_ok, (int)hw_clear);
            return;
        }
        // 两路刹车成功且硬件故障解除后，才清掉按路 pending 与域 P/R 锁存。
        hw_err_head_pending_.store(false);
        hw_err_drive_pending_.store(false);
        bool had = estop_.exchange(false);
        had = drive_fault_.exchange(false) || had;
        had = head_fault_.exchange(false) || had;
        had = collision_stop_.exchange(false) || had;
        had = visual_stop_.exchange(false) || had;
        had = brake_now_stop_.exchange(false) || had;
        motion_inhibit_until_us_.store(0);
        brake_now_until_us_.store(0);
        drive_deadline_us_.store(0);
        drive_on_since_us_.store(0);
        head_deadline_us_.store(0);
        head_on_since_us_.store(0);
        BumpGen();
        ESP_LOGW(TAG, "safety reset by %s (had_stop=%d); unlock=physical BOOT long-press only",
                 source, (int)had);
    }

    // ---------------- 软启动 / 软停止 ----------------
    // brownout 复位的直接触发点是电机启停瞬间的电流峰值：
    // 原实现把占空比 0 -> 目标值一次写入，驱动轮（B 通道）启动浪涌最大，
    // 与项目文档记录的“前进/后退就重启”完全吻合。
    // 这里按 BB8_MOTOR_RAMP_STEP_MS 步长线性爬升/回落，每步只短暂持锁，
    // 使急停/看门狗在斜坡期间依然保持 20ms 内的响应。
    //
    // 返回空串 = 斜坡完成；非空 = 停止/失败原因（电机已刹车，调用方不要再写占空比）。
    std::string RampMotor(bb8::Bb8Motor& motor, int from_speed, int to_speed, int ramp_ms,
                          uint32_t cmd_gen, bool is_drive) {
        int steps = ramp_ms / BB8_MOTOR_RAMP_STEP_MS;
        if (steps < 1) steps = 1;
        const char* name = is_drive ? "drive" : "head";
        const char* phase = (from_speed == 0) ? "soft-start" : "soft-stop";
        int written = from_speed;  // 我们认为电机当前所处的占空比

        for (int i = 1; i <= steps; i++) {
            vTaskDelay(pdMS_TO_TICKS(BB8_MOTOR_RAMP_STEP_MS));
            int speed = from_speed + (int)((int64_t)(to_speed - from_speed) * i / steps);
            if (i == steps) speed = to_speed;

            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            if (cmd_gen != safety_gen_.load()) {
                RecordBrakeResult(motor, is_drive);
                return std::string("stopped: stale command during ") + phase + " of " + name;
            }
            if (Blocked()) {
                RecordBrakeResult(motor, is_drive);
                return std::string("stopped: safety stop during ") + phase + " of " + name +
                       "; stop_source=" + StopSource();
            }
            // 外部刹车（self.motor.stop / BrakeAll）会把 speed_ 清零：不要把它写回去。
            if (motor.speed() != written) {
                RecordBrakeResult(motor, is_drive);
                return std::string("stopped: externally braked during ") + phase + " of " + name;
            }
            if (speed == 0 && to_speed != 0) continue;  // 低速段避免误刹车
            if (!motor.SetSpeed(speed)) {
                if (is_drive) {
                    TriggerDriveFault("ledc write failed during ramp");
                } else {
                    TriggerHeadFault("ledc write failed during ramp");
                }
                return std::string("failed: hardware write error during ") + phase + " of " +
                       name + "; fault latched";
            }
            written = speed;
        }
        return "";
    }

    // ---------------- 运动执行（阻塞，20ms 粒度检查） ----------------
    std::string DoDrive(int speed, int duration_ms, uint32_t cmd_gen) {
        if (speed > BB8_DRIVE_MAX_SPEED_PERCENT) speed = BB8_DRIVE_MAX_SPEED_PERCENT;
        if (speed < -BB8_DRIVE_MAX_SPEED_PERCENT) speed = -BB8_DRIVE_MAX_SPEED_PERCENT;
        if (duration_ms < 200) duration_ms = 200;
        if (duration_ms > BB8_DRIVE_CMD_MAX_MS) duration_ms = BB8_DRIVE_CMD_MAX_MS;

        // 短命令按比例缩短爬升，避免 200ms 的动作被 500ms 斜坡吃掉。
        int ramp_ms = BB8_DRIVE_SOFTSTART_MS;
        if (ramp_ms > duration_ms / 2) ramp_ms = duration_ms / 2;
        if (ramp_ms < BB8_MOTOR_RAMP_STEP_MS) ramp_ms = BB8_MOTOR_RAMP_STEP_MS;

        const int64_t start = NowUs();
        {
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            if (!StaleReason(cmd_gen).empty()) return StaleReason(cmd_gen);
            if (Blocked()) return BlockedReason() + " (stop_source=" + StopSource() + ")";
            if (speed == 0) {
                const bool brake_ok = RecordBrakeResult(drive_motor_, true);
                drive_on_since_us_.store(0);
                drive_deadline_us_.store(0);
                return brake_ok ? "ok: stopped"
                                : "failed: brake write error on stop; fault latched";
            }
            drive_on_since_us_.store(start);
            drive_deadline_us_.store(start + MsToUs(duration_ms));
        }

        // 软启动：0 -> speed 爬升。启动浪涌是 brownout 复位的直接触发点。
        ResetCrumbWrite(kCrumbPhaseRampUp, 0, head_motor_.speed(), 0);
        std::string fail = RampMotor(drive_motor_, 0, speed, ramp_ms, cmd_gen, true);
        if (!fail.empty()) {
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            drive_deadline_us_.store(0);
            drive_on_since_us_.store(0);
            return fail;
        }

        int elapsed = 0;
        while (elapsed < duration_ms) {
            vTaskDelay(pdMS_TO_TICKS(20));
            elapsed += 20;
            // 2.6.9：运动中每 20ms 记一次"跑到第几毫秒"，复位后能看出卡在第几秒。
            ResetCrumbWrite(kCrumbPhaseDrive, speed, head_motor_.speed(), (uint32_t)elapsed);
            bool stale = false;
            bool stopped = false;
            {
                std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
                if (cmd_gen != safety_gen_.load()) {
                    stale = true;
                } else if (Blocked()) {
                    stopped = true;
                }
                if (stale || stopped) {
                    RecordBrakeResult(drive_motor_, true);
                    drive_deadline_us_.store(0);
                    drive_on_since_us_.store(0);
                }
            }
            if (stale) {
                return "stopped: stale command during drive at " + std::to_string(elapsed) +
                       "ms; stop_source=" + StopSource();
            }
            if (stopped) {
                return "stopped: safety stop during drive (estop/fault/impact/expired) at " +
                       std::to_string(elapsed) + "ms; stop_source=" + StopSource();
            }
        }
        // 命令时长已到：先清看门狗账目，再做软停止回落，避免回落段被误判成超时。
        {
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            drive_deadline_us_.store(0);
            drive_on_since_us_.store(0);
        }
        ResetCrumbWrite(kCrumbPhaseSoftStop, speed, head_motor_.speed(), (uint32_t)elapsed);
        std::string soft = RampMotor(drive_motor_, speed, 0, BB8_DRIVE_SOFTSTOP_MS, cmd_gen, true);
        if (!soft.empty()) {
            // 回落段被急停/故障/外部刹车打断：如实上报，不能回 "ok"。
            ESP_LOGW(TAG, "drive soft-stop cut short: %s", soft.c_str());
            return soft;
        }
        ResetCrumbWrite(kCrumbPhaseBrake, 0, head_motor_.speed(), (uint32_t)elapsed);
        FinishStatus fs;
        {
            // 收尾必须在同一 motor_mutex_ 临界区内完成安全复核+代次复核+刹车结果判断+归因。
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            fs = MotorFinish(drive_motor_, true, drive_deadline_us_, &drive_on_since_us_,
                             cmd_gen);
        }
        ESP_LOGI(TAG, "drive finish: speed=%d %dms finish=%d", speed, elapsed, (int)fs);
        ResetCrumbWrite(kCrumbPhaseIdle, 0, head_motor_.speed(), (uint32_t)elapsed);
        if (fs == FinishStatus::kHwWriteFail)
            return "failed: brake write error on drive finish; fault latched";
        if (fs == FinishStatus::kSafetyLatched)
            return std::string("stopped: safety stop at drive finish; stop_source=") +
                   StopSource();
        return "ok: drove speed=" + std::to_string(speed) + " for " +
               std::to_string(elapsed) + "ms";
    }

    // dir: +1 = left（A+），-1 = right（A-）
    std::string MoveHead(int dir, int speed, int duration_ms, bool stop_on_center, uint32_t cmd_gen) {
        const int64_t start = NowUs();
        {
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            if (!StaleReason(cmd_gen).empty()) return StaleReason(cmd_gen);
            if (Blocked()) return BlockedReason() + " (stop_source=" + StopSource() + ")";
            if (dir > 0 && LeftActive())
                return "blocked: head is already at the LEFT limit, did not move";
            if (dir < 0 && RightActive())
                return "blocked: head is already at the RIGHT limit, did not move";
            head_on_since_us_.store(start);
            head_deadline_us_.store(start + MsToUs(duration_ms));
        }

        // 软启动：头部单电机浪涌较小，短斜坡即可，同样避免占空比突变。
        std::string soft = RampMotor(head_motor_, 0, dir > 0 ? speed : -speed,
                                     BB8_HEAD_SOFTSTART_MS, cmd_gen, false);
        if (!soft.empty()) {
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            head_deadline_us_.store(0);
            head_on_since_us_.store(0);
            return soft;
        }

        int elapsed = 0;
        std::string result = "ok: head turned " + std::string(dir > 0 ? "left" : "right");
        while (elapsed < duration_ms) {
            vTaskDelay(pdMS_TO_TICKS(20));
            elapsed += 20;
            ResetCrumbWrite(kCrumbPhaseHead, drive_motor_.speed(), dir > 0 ? speed : -speed,
                            (uint32_t)elapsed);
            bool stop = false;
            {
                std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
                if (cmd_gen != safety_gen_.load()) {
                    result = "stopped: stale command during head move at " +
                             std::to_string(elapsed) + "ms; stop_source=" + StopSource();
                    stop = true;
                } else if (Blocked()) {
                    result = "stopped: safety stop during head move at " +
                             std::to_string(elapsed) + "ms; stop_source=" + StopSource();
                    stop = true;
                } else if ((dir > 0 && LeftActive()) || (dir < 0 && RightActive())) {
                    result = std::string("failed: hit the ") + (dir > 0 ? "LEFT" : "RIGHT") +
                             " limit after " + std::to_string(elapsed) +
                             "ms, motion short-braked";
                    ESP_LOGW(TAG, "head limit hit at %dms, short brake", elapsed);
                    stop = true;
                } else if (stop_on_center && CenterActive()) {
                    result = "ok: center reached at " + std::to_string(elapsed) + "ms";
                    stop = true;
                }
                if (stop) {
                    RecordBrakeResult(head_motor_, false);
                    head_deadline_us_.store(0);
                    head_on_since_us_.store(0);
                }
            }
            if (stop) break;
        }
        const bool ended_ok = (result.rfind("ok:", 0) == 0);
        FinishStatus fs;
        {
            // 收尾在同一 motor_mutex_ 临界区内完成安全复核+代次复核+刹车结果判断+归因。
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            fs = MotorFinish(head_motor_, false, head_deadline_us_, &head_on_since_us_, cmd_gen);
        }
        if (fs == FinishStatus::kHwWriteFail)
            return "failed: brake write error on head finish; fault latched";
        // 凡收尾复核到安全锁存/代次失效，一律不能报 "ok"——即便循环里已经记了 ok。
        if (fs == FinishStatus::kSafetyLatched && ended_ok)
            return std::string("stopped: safety latch at head finish; stop_source=") +
                   StopSource();
        ResetCrumbWrite(kCrumbPhaseIdle, drive_motor_.speed(), 0, (uint32_t)elapsed);
        return result;
    }

    std::string DoHeadCenter(uint32_t cmd_gen) {
        {
            std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
            if (!StaleReason(cmd_gen).empty()) return StaleReason(cmd_gen);
            if (Blocked()) return BlockedReason() + " (stop_source=" + StopSource() + ")";
            if (CenterActive()) return "ok: already centered";
        }
        const int speed = 50;
        // 顶着哪边限位，就先往反方向找；都不顶时默认先向右，再反向补一次。
        int first_dir = -1;
        if (RightActive() && !LeftActive()) {
            first_dir = +1;
        } else if (LeftActive() && !RightActive()) {
            first_dir = -1;
        }
        std::string r = MoveHead(first_dir, speed, 3000, true, cmd_gen);
        // 先传播已经发生的安全停止/硬件失败，绝不能用 CenterActive() 覆盖。
        if (r.rfind("stopped:", 0) == 0 || r.rfind("failed:", 0) == 0 ||
            r.rfind("blocked:", 0) == 0) return r;
        if (CenterActive()) return "ok: centered";

        const int second_dir = -first_dir;
        if ((second_dir > 0 && LeftActive()) || (second_dir < 0 && RightActive())) {
            return "blocked: center switch not triggered (C SW 2 wires not connected)";
        }
        r = MoveHead(second_dir, speed, 3000, true, cmd_gen);
        if (r.rfind("stopped:", 0) == 0 || r.rfind("failed:", 0) == 0 ||
            r.rfind("blocked:", 0) == 0) return r;
        if (CenterActive()) return "ok: centered";
        return "blocked: center switch not triggered (C SW 2 wires not connected)";
    }

    std::string DoSelftest(uint32_t cmd_gen) {
        const int speed = BB8_SELFTEST_SPEED_PERCENT;
        const int ms = BB8_SELFTEST_STEP_MS;
        std::string steps, skipped;

        struct Step {
            const char* label;
            bool head;
            int dir;
            bool skip;
        };
        Step steps_def[4] = {
            {"A+", true, +1, LeftActive()},
            {"A-", true, -1, RightActive()},
            {"B+", false, +1, false},
            {"B-", false, -1, false},
        };
        for (auto& s : steps_def) {
            if (s.skip) {
                skipped += std::string(s.label) + " ";
                ESP_LOGW(TAG, "step %s SKIP: limit active", s.label);
                continue;
            }
            if (!s.head) {
                vTaskDelay(pdMS_TO_TICKS(900));
            }
            {
                std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
                if (!StaleReason(cmd_gen).empty())
                    return "aborted: stale command; done so far: " + steps;
                if (Blocked())
                    return "aborted: safety stop during selftest; done so far: " + steps;
                const bool ok = s.head
                                    ? head_motor_.SetSpeed(s.dir > 0 ? speed : -speed)
                                    : drive_motor_.SetSpeed(s.dir > 0 ? speed : -speed);
                if (!ok) {
                    if (s.head) {
                        TriggerHeadFault("ledc write failed on motor start");
                    } else {
                        TriggerDriveFault("ledc write failed on motor start");
                    }
                    return "aborted: hardware write error; done so far: " + steps;
                }
            }
            int elapsed = 0;
            bool aborted = false;
            while (elapsed < ms) {
                vTaskDelay(pdMS_TO_TICKS(20));
                elapsed += 20;
                std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
                if (cmd_gen != safety_gen_.load() || Blocked()) {
                    aborted = true;
                    break;
                }
            }
            {
                std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
                RecordBrakeResult(head_motor_, false);   // A 通道=头部旋转
                RecordBrakeResult(drive_motor_, true);   // B 通道=独轮驱动
            }
            if (aborted) return "aborted: safety stop during selftest; done so far: " + steps;
            steps += std::string(s.label) + " ";
            vTaskDelay(pdMS_TO_TICKS(900));
        }
        std::string result = "selftest done: " + steps;
        if (!skipped.empty()) result += "; skipped: " + skipped;
        return result;
    }

    std::string DoResume() {
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        if (DomainP())
            return "refused: permanent safety latch active (estop/fault); physical BOOT "
                   "long-press required";
        if (head_motor_.speed() != 0 || drive_motor_.speed() != 0)
            return "refused: motors still moving (head=" + std::to_string(head_motor_.speed()) +
                   " drive=" + std::to_string(drive_motor_.speed()) + ")";
        if (ImpactActive()) return "refused: safety input active (re-check): impact pressed";
        if (HeadPressActive()) return "refused: safety input active (re-check): head pressed";
        const int64_t hold = brake_now_until_us_.load();
        if (NowUs() < hold)
            return "refused: brake_now hold " + std::to_string((hold - NowUs()) / 1000) + "ms";
        if (Inhibited())
            return "refused: collision hold " +
                   std::to_string((motion_inhibit_until_us_.load() - NowUs()) / 1000) + "ms";
        bool had = collision_stop_.exchange(false);
        had = visual_stop_.exchange(false) || had;
        had = brake_now_stop_.exchange(false) || had;
        BumpGen();
        if (had) ESP_LOGI(TAG, "recoverable stop cleared (conditions met, gen->%u)",
                          (unsigned)safety_gen_.load());
        return had ? "ok: resume granted, recoverable stop cleared"
                   : "ok: nothing to resume";
    }

    std::string StatusJson() const {
        char buf[720];
        const int64_t inhibit_ms =
            Inhibited() ? (motion_inhibit_until_us_.load() - NowUs()) / 1000 : 0;
        const int64_t brake_hold_ms = (brake_now_until_us_.load() - NowUs()) / 1000;
        // 字段名必须与服务端 bb8_safe_test.py / bridge.py 一致：
        // left_limit/right_limit/center_limit/head_press/impact 都是“按下=1”，
        // 而 GPIO 是低有效（未按下=1），所以这里用 LeftActive()/... 取反。
        snprintf(buf, sizeof(buf),
                 "{\"left_limit\":%d,\"right_limit\":%d,\"center_limit\":%d,\"head_press\":%d,\"impact\":%d,"
                 "\"head_motor\":%d,\"drive_motor\":%d,"
                 "\"estop\":%d,\"impact_latched\":%d,\"drive_fault\":%d,\"head_fault\":%d,"
                 "\"collision_stop\":%d,\"visual_stop\":%d,\"brake_now_stop\":%d,"
                 "\"motion_inhibit_ms\":%d,\"brake_now_hold_ms\":%d,"
                 "\"stop_source\":\"%s\",\"follow_mode\":%d,\"safety_gen\":%u",
                 LeftActive() ? 1 : 0, RightActive() ? 1 : 0, CenterActive() ? 1 : 0,
                 HeadPressActive() ? 1 : 0, ImpactActive() ? 1 : 0,
                 head_motor_.speed(), drive_motor_.speed(),
                 (int)estop_.load(), (int)collision_stop_.load(),
                 (int)drive_fault_.load(), (int)head_fault_.load(),
                 (int)collision_stop_.load(), (int)visual_stop_.load(),
                 (int)brake_now_stop_.load(), (int)inhibit_ms,
                 (int)(brake_hold_ms > 0 ? brake_hold_ms : 0), StopSource(),
                 follow_mode_.load(), (unsigned)safety_gen_.load());

        // 2.6.4/2.6.5 只读诊断：唤醒词引擎是否起来、模型有没有加载、内存余量，
        // 以及待机期间喂帧/处理/音量/命中计数。不动电机/安全逻辑。
        int assets_ok = 0, wake_running = 0, afe_wake = 0, wake_words = 0;
        unsigned heap_int_kb = 0, heap_psram_kb = 0;
        std::string last_wake;
        // 全部是只读查询；固件关闭了异常（-fno-exceptions），这里不做 try/catch。
        assets_ok = Assets::GetInstance().partition_valid() ? 1 : 0;
        auto& as = Application::GetInstance().GetAudioService();
        wake_running = as.IsWakeWordRunning() ? 1 : 0;
        afe_wake = as.IsAfeWakeWord() ? 1 : 0;
        wake_words = (int)as.GetWakeWords().size();
        last_wake = as.GetLastWakeWord();
        heap_int_kb = (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024);
        heap_psram_kb = (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024);
        char diag[320];
        snprintf(diag, sizeof(diag),
                 ",\"assets_ok\":%d,\"wake_running\":%d,\"afe_wake\":%d,\"wake_words\":%d,"
                 "\"last_wake\":\"%.48s\",\"heap_int_kb\":%u,\"heap_psram_kb\":%u",
                 assets_ok, wake_running, afe_wake, wake_words, last_wake.c_str(),
                 heap_int_kb, heap_psram_kb);
        // 2.6.5: counters are additive and read-only. When the engine reports
        // nothing we still close the JSON object properly.
        // 2.6.9: 复位原因 + 复位前最后一帧（RTC 面包屑）。只读，不影响任何控制逻辑。
        // 缓冲压到 256：最坏情况（phase=soft-stop、数字全满）约 216 字节，
        // 再大就会把 StatusJson 的栈帧顶过 -Werror=frame-larger-than=1536。
        char crumb[256];
        if (g_crumb_valid) {
            snprintf(crumb, sizeof(crumb),
                     ",\"reset_reason\":\"%s\",\"reset_count\":%u,"
                     "\"last_state\":{\"phase\":\"%s\",\"uptime_ms\":%u,\"drive\":%d,\"head\":%d,"
                     "\"drive_ms\":%u,\"min_heap_kb\":%u,\"seq\":%u}",
                     Board::ResetReasonName(esp_reset_reason()), (unsigned)g_crumb.reset_count,
                     ResetCrumbPhaseName(g_crumb_last.phase), (unsigned)g_crumb_last.uptime_ms,
                     (int)g_crumb_last.drive_speed, (int)g_crumb_last.head_speed,
                     (unsigned)g_crumb_last.drive_elapsed_ms,
                     (unsigned)g_crumb_last.min_heap_kb, (unsigned)g_crumb_last.seq);
        } else {
            // 首次上电（或 RTC 内容无效）：没有上一帧可报。
            snprintf(crumb, sizeof(crumb),
                     ",\"reset_reason\":\"%s\",\"reset_count\":%u,\"last_state\":null",
                     Board::ResetReasonName(esp_reset_reason()), (unsigned)g_crumb.reset_count);
        }
        std::string out = std::string(buf) + diag + as.GetWakeDiagnostics();
        out += crumb;
        out += "}";
        return out;
    }

    // ---------------- 看门狗 ----------------
    static void WatchdogTask(void* arg) { static_cast<Bb8Board*>(arg)->WatchdogLoop(); }

    // 安全锁定态（域 P：estop/两路 fault）下持续重试两路刹车：
    // - 仅当该路 Brake() 成功且 motor 层无 hw_fault 时，才清除该路 pending；
    // - 失败路保留 pending 与持久 fault，等待后续重试；
    // - 持久 fault 锁存(域 P)与 estop 只能由 SafetyReset 清，看门狗绝不碰；
    // - 不重新进入 InLockLatch 语义（不 bump gen、不改 estop），只是幂等重试输出。
    void RetryBrakesWhileLatched() {
        if (!(estop_.load() || head_fault_.load() || drive_fault_.load())) return;
        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
        if (hw_err_head_pending_.load()) {
            const bool ok = head_motor_.Brake();   // A 通道=头部旋转
            if (ok && !head_motor_.hw_fault()) hw_err_head_pending_.store(false);
        }
        if (hw_err_drive_pending_.load()) {
            const bool ok = drive_motor_.Brake();  // B 通道=独轮驱动
            if (ok && !drive_motor_.hw_fault()) hw_err_drive_pending_.store(false);
        }
    }

    void UpdateDebounce(DebouncedSwitch& s, gpio_num_t pin) {
        const int raw = gpio_get_level(pin);
        if (raw != s.last) {
            s.last = raw;
            s.count = 0;
            return;
        }
        if (s.count < 1000) s.count++;
        if (s.count * 20 >= BB8_SWITCH_DEBOUNCE_MS) {
            s.stable = raw;
        }
    }

    void WatchdogLoop() {
        ESP_LOGI(TAG,
                 "watchdog: on (drive cmd max %dms, continuous max %dms, head margin %dms); "
                 "safety: persistent(estop/hw fault) + recoverable(collision/visual/brake_now); "
                 "unlock=physical BOOT long-press",
                 BB8_DRIVE_CMD_MAX_MS, BB8_DRIVE_CONTINUOUS_MAX_MS, BB8_HEAD_MARGIN_MS);
        int tick = 0;
        while (true) {
            vTaskDelay(pdMS_TO_TICKS(20));
            tick++;

            // 2.6.9：待机期间每 100ms 刷一次面包屑，这样"空闲时复位"也能看出
            // 复位前已经空闲了多久、堆掉到多少。运动中由驱动/头部流程自己写，
            // 这里不覆盖，避免把真实阶段冲掉。
            if (tick % 5 == 0 &&
                (g_crumb.phase == kCrumbPhaseBoot || g_crumb.phase == kCrumbPhaseIdle)) {
                ResetCrumbWrite(kCrumbPhaseIdle, 0, 0, 0);
            }

            UpdateDebounce(sw_left_, BB8_LIMIT_LEFT_GPIO);
            UpdateDebounce(sw_right_, BB8_LIMIT_RIGHT_GPIO);
            UpdateDebounce(sw_center_, BB8_LIMIT_CENTER_GPIO);
            UpdateDebounce(sw_head_, BB8_HEAD_PRESS_GPIO);
            UpdateDebounce(sw_impact_, BB8_IMPACT_GPIO);

            const bool impact_active = ImpactActive();
            if (impact_active && !prev_impact_active_) {
                TriggerImpact();
            }
            prev_impact_active_ = impact_active;

            if (drive_motor_.speed() != 0) {
                const int64_t now = NowUs();
                const int64_t deadline = drive_deadline_us_.load();
                const int64_t on_since = drive_on_since_us_.load();
                if (deadline != 0 && now > deadline + MsToUs(BB8_HEAD_MARGIN_MS)) {
                    TriggerDriveFault("drive deadline expired");
                } else if (on_since != 0 &&
                           now - on_since > MsToUs(BB8_DRIVE_CONTINUOUS_MAX_MS)) {
                    TriggerDriveFault("continuous drive too long");
                }
            }
            if (head_motor_.speed() != 0) {
                const int64_t now = NowUs();
                const int64_t deadline = head_deadline_us_.load();
                const int64_t on_since = head_on_since_us_.load();
                if (deadline != 0 && now > deadline + MsToUs(BB8_HEAD_MARGIN_MS)) {
                    TriggerHeadFault("head deadline expired");
                } else if (on_since != 0 &&
                           now - on_since > MsToUs(BB8_DRIVE_CONTINUOUS_MAX_MS)) {
                    TriggerHeadFault("continuous head move too long");
                }
            }

            // 锁定态每 100ms 幂等重试两路刹车：成功路清 pending、失败路保留，
            // 直到 SafetyReset 在"两路刹车成功且硬件故障已解除"后才清域 P。
            if (tick % 5 == 0) RetryBrakesWhileLatched();

            if (follow_mode_.load() != 0) {
                int age = -1;
                if (!camera_.Fresh(BB8_CAMERA_STALE_MS, &age)) {
                    follow_mode_.store(0);
                    ESP_LOGW(TAG, "follow auto-off: no camera data for 10s (age=%d)", age);
                }
            }

            if (tick % 50 == 0) {
                ESP_LOGI(TAG, "switch raw: L=%d R=%d C=%d HEAD=%d IMPACT=%d | safety: %s gen=%u",
                         gpio_get_level(BB8_LIMIT_LEFT_GPIO),
                         gpio_get_level(BB8_LIMIT_RIGHT_GPIO),
                         gpio_get_level(BB8_LIMIT_CENTER_GPIO),
                         gpio_get_level(BB8_HEAD_PRESS_GPIO), gpio_get_level(BB8_IMPACT_GPIO),
                         StopSource(), (unsigned)safety_gen_.load());
            }
        }
    }

    // ---------------- 工具 ----------------
    void InitializeTools() {
        auto& mcp = McpServer::GetInstance();
        mcp.SetSafetyGenSource([this]() { return (uint32_t)safety_gen_.load(); });

        mcp.AddTool("self.selftest.motor",
                    "电机自检。依次做 4 个极小动作：A通道正转、A通道反转、B通道正转、B通道反转，"
                    "每步只转 0.4 秒、力度 12%。急停/故障锁定时拒绝执行；头部已顶限位时跳过对应步骤。",
                    PropertyList(),
                    [this](const PropertyList&, const McpRequestContext& ctx) -> ToolResult {
                        return DoSelftest(ctx.safety_gen);
                    });

        mcp.AddTool(
            "self.motor.drive",
            "让 BB-8 滚动。speed 正数=前进，负数=后退（-100~100）；duration_ms 毫秒后自动停"
            "（上限 5000ms，超过会被截断）。固件会把驱动轮幅度限制在 ±65% 并做 0.5s 软启动，"
            "以抑制启动浪涌导致的欠压重启。急停/故障/碰撞保护生效时会被拒绝或提前刹停。",
            PropertyList({Property("speed", kPropertyTypeInteger, 40, -100, 100),
                          Property("duration_ms", kPropertyTypeInteger, 1000, 200, 10000)}),
            [this](const PropertyList& properties, const McpRequestContext& ctx) -> ToolResult {
                return DoDrive(properties["speed"].value<int>(),
                               properties["duration_ms"].value<int>(), ctx.safety_gen);
            });

        mcp.AddTool("self.motor.stop", "立刻停止滚动。", PropertyList(),
                    [this](const PropertyList&) -> ToolResult {
                        std::lock_guard<std::recursive_mutex> lk(motor_mutex_);
                        const bool brake_ok = RecordBrakeResult(drive_motor_, true);
                        drive_deadline_us_.store(0);
                        drive_on_since_us_.store(0);
                        return brake_ok ? std::string("ok: drive stopped")
                                        : std::string("failed: brake write error; fault latched");
                    });

        mcp.AddTool(
            "self.head.turn",
            "转动头部。direction 只能是 left 或 right；speed 30~100；duration_ms 毫秒后自动停"
            "（撞到限位会提前刹停并返回失败状态）。",
            PropertyList({Property("direction", kPropertyTypeString, std::string("left")),
                          Property("speed", kPropertyTypeInteger, 60, 30, 100),
                          Property("duration_ms", kPropertyTypeInteger, 600, 100, 5000)}),
            [this](const PropertyList& properties, const McpRequestContext& ctx) -> ToolResult {
                std::string dir = properties["direction"].value<std::string>();
                const int d = (dir == "right") ? -1 : 1;
                return MoveHead(d, properties["speed"].value<int>(),
                                properties["duration_ms"].value<int>(), false, ctx.safety_gen);
            });

        mcp.AddTool("self.head.center", "让头部回到中位（靠中位开关 C SW）。", PropertyList(),
                    [this](const PropertyList&, const McpRequestContext& ctx) -> ToolResult {
                        return DoHeadCenter(ctx.safety_gen);
                    });

        mcp.AddTool("self.eye.set", "控制眼睛灯。on=true 点亮，on=false 熄灭。",
                    PropertyList({Property("on", kPropertyTypeBoolean, true)}),
                    [this](const PropertyList& properties) -> ToolResult {
                        const bool on = properties["on"].value<bool>();
                        gpio_set_level(EYE_LED_GPIO, on ? 1 : 0);
                        return std::string(on ? "ok: eye on" : "ok: eye off");
                    });

        mcp.AddTool(
            "self.status",
            "读取机器人状态：限位/按头/碰撞开关、两个电机速度，以及分离后的安全状态："
            "域 P(estop/drive_fault/head_fault) 与域 R(collision_stop/visual_stop/"
            "brake_now_stop/stop_source/motion_inhibit_ms)、safety_gen。动作被拒时先调它区分原因。",
            PropertyList(), [this](const PropertyList&) -> ToolResult { return StatusJson(); });

        mcp.AddTool(
            "self.camera.send",
            "向摄像头串口发一条命令并等回复（用于切识别模式/查IP）。命令示例：ai_mode:0 普通图传、"
            "ai_mode:1 猫狗、ai_mode:3 颜色、ai_mode:5 二维码、sta_ip 查IP。"
            "ai_mode:2/4 人脸模式会关闭摄像头串口配置与 WiFi 图传，已禁用。"
            "命令末尾自带冒号，不要再加换行。",
            PropertyList({Property("command", kPropertyTypeString, std::string("")),
                          Property("wait_ms", kPropertyTypeInteger, 2000, 500, 5000)}),
            [this](const PropertyList& properties) -> ToolResult {
                std::string raw = properties["command"].value<std::string>();
                std::string cmd;
                cmd.reserve(raw.size());
                for (char c : raw) {
                    if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
                    if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
                    cmd.push_back(c);
                }
                bool allowed = false;
                if (cmd.size() <= 32) {
                    if (cmd == "sta_ip" || cmd == "ap_ip") {
                        allowed = true;
                    } else if (cmd.size() == 9 && cmd.rfind("ai_mode:", 0) == 0) {
                        const char n = cmd[8];
                        allowed = (n >= '0' && n <= '5');
                    }
                }
                if (!allowed) {
                    ESP_LOGW(TAG, "camera send blocked: %s", raw.c_str());
                    return std::string("blocked: command not allowed");
                }
                if (cmd == "ai_mode:2" || cmd == "ai_mode:4") {
                    return std::string("refused: ai_mode 2/4 disabled (closes camera uart and "
                                       "wifi stream)");
                }
                return camera_.Send(cmd, properties["wait_ms"].value<int>());
            });

        mcp.AddTool(
            "self.camera.latest",
            "秒回摄像头最近的识别输出（坐标/人脸id/二维码文本等，最近约600字符）以及数据距今多少"
            "毫秒（age_ms）。用于回答\"摄像头识别到什么/有人吗/什么颜色/扫到什么\"。"
            "不发命令；要切识别模式请用 self.camera.send。",
            PropertyList(),
            [this](const PropertyList&) -> ToolResult {
                int age = -1;
                const std::string text = camera_.Latest(&age);
                if (age < 0)
                    return std::string(
                        "{\"age_ms\":-1,\"text\":\"\",\"note\":\"no camera data yet\"}");
                return std::string("{\"age_ms\":") + std::to_string(age) + ",\"text\":\"" + text +
                       "\"}";
            });

        mcp.AddTool(
            "self.behavior.set",
            "开关『自主跟随』。默认关闭（2026-11-24 起，开机不会自动跟随）。on=true 一直跟随"
            "（需摄像头在线）；on=false 关闭。只动头，不动轮子。开启前会检查摄像头是否有数据，"
            "没数据返回 blocked。急停/碰撞保护生效期间无法开启。",
            PropertyList({Property("on", kPropertyTypeBoolean, false)}),
            [this](const PropertyList& properties) -> ToolResult {
                if (!properties["on"].value<bool>()) {
                    follow_mode_.store(0);
                    ESP_LOGI(TAG, "follow off");
                    return std::string("ok: follow off");
                }
                if (Blocked()) return BlockedReason();
                int age = -1;
                if (!camera_.Fresh(BB8_CAMERA_STALE_MS, &age)) {
                    ESP_LOGW(TAG, "follow on refused: camera stale %dms", age);
                    return std::string("blocked: camera not reporting (age_ms=") +
                           std::to_string(age) + ")";
                }
                follow_mode_.store(1);
                ESP_LOGI(TAG, "follow on (always)");
                return std::string("ok: follow on");
            });

        mcp.AddTool(
            "self.camera.i2c",
            "读取摄像头 IIC 识别结果（自检用）。返回 ok x=.. y=.. area=.. mode=..；"
            "area=0 表示没检测到目标；no ack 表示 SDA/SCL 没接好或地址不对。",
            PropertyList(),
            [this](const PropertyList&) -> ToolResult {
                if (!camera_.ProbeI2c()) return std::string("i2c: no ack at 0x33");
                const int mode = camera_.I2cReadMode();
                char b[128];
                snprintf(b, sizeof(b),
                         "ok ack=1 mode=%d; x/y/area not decoded in this build", mode);
                return std::string(b);
            });

        mcp.AddTool(
            "self.camera.i2c_mode",
            "通过 IIC 设置摄像头 AI 模式（0普通 1猫狗 2人脸检测 3颜色 4人脸识别 5二维码）。"
            "设置后等 0.5 秒再读 self.camera.i2c。",
            PropertyList({Property("mode", kPropertyTypeInteger, 2, 0, 5)}),
            [this](const PropertyList& properties) -> ToolResult {
                if (!camera_.ProbeI2c()) return std::string("i2c not ready (run i2c_scan first)");
                const int mode = properties["mode"].value<int>();
                if (!camera_.I2cWriteMode(mode)) return std::string("i2c write failed");
                vTaskDelay(pdMS_TO_TICKS(500));
                return std::string("ok mode=") + std::to_string(mode);
            });

        mcp.AddTool(
            "self.camera.i2c_scan",
            "扫描摄像头 IIC 接线：自动试 SDA/SCL 的几种引脚组合和速率，找到能应答地址 0x33 的一组"
            "并保留。接线不确定时用它。",
            PropertyList(),
            [this](const PropertyList&) -> ToolResult {
                if (!camera_.ProbeI2c())
                    return std::string(
                        "no ack: tried SDA=8 SCL=14 at 100kHz, address 0x33 not responding");
                return std::string("ok: ack at 0x33 on SDA=8 SCL=14 (100kHz), retained");
            });

        mcp.AddTool(
            "self.motor.brake_now",
            "紧急刹车（头部和驱动轮都停）。属于域 R 可恢复停止：之后所有运动被拒绝，但不会永久"
            "锁机；最短保持期结束后需显式恢复（self.motor.resume 或 BOOT 长按）。"
            "物理按头长按才是域 P 永久急停。",
            PropertyList(), [this](const PropertyList&) -> ToolResult {
                TriggerBrakeNow();
                return std::string("ok: emergency brake latched (recoverable, domain R). All "
                                   "motion refused until self.motor.resume or BOOT long-press.");
            });

        mcp.AddTool(
            "self.nav.stop",
            "视觉导航判定前方障碍时请求可恢复运动停止（不永久锁机）。驱动轮视觉导航尚未实现；"
            "本工具只提供受控入口，不得因摄像头未报告障碍就恢复运动。",
            PropertyList(), [this](const PropertyList&) -> ToolResult {
                TriggerVisualStop();
                return std::string("ok: visual stop requested (recoverable, domain R)");
            });

        mcp.AddTool(
            "self.motor.resume",
            "显式恢复域 R 可恢复停止（碰撞/视觉/brake_now）。仅在物理输入已释放、电机已停、"
            "最短保持期已过且无域 P 持久锁存时生效；无法解除物理急停或硬件故障。",
            PropertyList(), [this](const PropertyList&) -> ToolResult { return DoResume(); });

        ESP_LOGI(TAG, "bb8 tools registered (16)");
    }

    void InitializeButtons() {
        boot_button_.OnClick([this]() {
            auto& app = Application::GetInstance();
            if (app.GetDeviceState() == kDeviceStateStarting) {
                EnterWifiConfigMode();
                return;
            }
            app.ToggleChatState();
        });
        boot_button_.OnLongPress([this]() { SafetyReset("BOOT long-press"); });

        head_button_.OnClick([this]() { Application::GetInstance().ToggleChatState(); });
        head_button_.OnLongPress([this]() { TriggerEstop("head long-press"); });
    }

public:
    Bb8Board()
        : head_motor_(BB8_MOTOR_A_AIN1_GPIO, BB8_MOTOR_A_AIN2_GPIO, BB8_MOTOR_A_PWM_GPIO,
                      LEDC_TIMER_0, LEDC_CHANNEL_0),
          drive_motor_(BB8_MOTOR_B_BIN1_GPIO, BB8_MOTOR_B_BIN2_GPIO, BB8_MOTOR_B_PWM_GPIO,
                       LEDC_TIMER_1, LEDC_CHANNEL_1),
          boot_button_(BOOT_BUTTON_GPIO, false, BB8_BOOT_LONG_PRESS_MS),
          head_button_(BB8_HEAD_PRESS_GPIO, false, BB8_HEAD_LONG_PRESS_MS) {
        ESP_LOGI(TAG, "BB-8 board init");
        ResetCrumbBoot();        // 2.6.9：先把上次复位前的最后一帧存下来
        InjectHardcodedWifi();   // 写死 WiFi，避免 NVS 失效导致反复配网
        InjectHardcodedOtaUrl(); // 写死服务器地址，避免回落到官方云（绑定验证码）
        InitSwitchInputs();
        InitEyeLed();
        camera_.Init(BB8_CAMERA_UART_NUM, BB8_CAMERA_UART_TX_GPIO, BB8_CAMERA_UART_RX_GPIO,
                     BB8_CAMERA_UART_BAUD);
        InitializeButtons();
        InitializeTools();
        xTaskCreate(WatchdogTask, "bb8_watchdog", 4096, this, 4, nullptr);
    }

    // 交给核心在状态变化时驱动 GPIO2 眼睛灯
    Led* GetLed() override { return &eye_led_; }

    AudioCodec* GetAudioCodec() override {
        static NoAudioCodecSimplex audio_codec(
            AUDIO_INPUT_SAMPLE_RATE, AUDIO_OUTPUT_SAMPLE_RATE, AUDIO_I2S_SPK_GPIO_BCLK,
            AUDIO_I2S_SPK_GPIO_LRCK, AUDIO_I2S_SPK_GPIO_DOUT, AUDIO_I2S_MIC_GPIO_SCK,
            AUDIO_I2S_MIC_GPIO_WS, AUDIO_I2S_MIC_GPIO_DIN);
        return &audio_codec;
    }
};

DECLARE_BOARD(Bb8Board);
