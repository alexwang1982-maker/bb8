# Windows 互斥体测试证据（Review3，真实 Windows，非 mock 所有权）

原始输出：`unittest_py312.txt` / `unittest_py311.txt`。以下行逐字摘自原始输出。

## 多线程所有权（真实 CreateMutexW / WaitForSingleObject / ReleaseMutex）

```
test_same_thread_ownership_and_cross_thread_release_refused ... ok
test_release_mutex_failure_is_not_ignored ... ok
```

含义：
- 持锁线程之外调用 `release_owned()` 抛 `MutexOwnerError`，不会误释放；
- 持锁期间另一线程 `acquire_in_current_thread(0)` 得到 `WAIT_TIMEOUT` → `MutexBusy`；
- 取得线程释放后，另一线程可正常取得；
- 伪造 `ReleaseMutex` 返回 `False` 时抛 `MutexError`，句柄仍被关闭，不静默吞错。

## 跨进程

Python 3.12 原始行：
```
MEASURE cross_process busy='BUSY 命名互斥体已被占用（Local\\BB8P2Proc_1f7a3f0ce' ok='OK acquired'
```

Python 3.11 原始行：
```
MEASURE cross_process busy='BUSY 命名互斥体已被占用（Local\\BB8P2Proc_ca32125b1' ok='OK acquired'
```

含义：父进程持锁时子进程拿不到；父进程释放后子进程成功取得。探针脚本
`tests/mutex_probe_child.py` 在独立进程里走同一套真实 API。

## 句柄泄漏

```
MEASURE mutex_handle_delta=0 (before=150 after=150)     # py312
MEASURE mutex_handle_delta=0 (before=153 after=153)     # py311
```

30 次真实互斥体取放循环，句柄数增量为 0。

## 断流上限与恢复（同一批测试的额外证据）

```
MEASURE handshake_only_exit_ms=1515 attempts=3 no_frame=4 connections=4   # py312
MEASURE handshake_only_exit_ms=1468 attempts=3 no_frame=4 connections=4   # py311
MEASURE recover_ms=360 no_frame=1 attempts=0 frames=1                     # py312
MEASURE recover_ms=359 no_frame=1 attempts=0 frames=1                     # py311
```

含义：HTTP 200 + multipart 握手成功但永远无完整 JPEG 的服务器，在 `max_attempts=3`
内进入 `failed`；第一次无帧失败后第二次连接收到完整帧，`attempts` 归零。
