# ONEXPLAYER 3 手柄接收器 V318

适用项为 OXP3 的 InputPlumber 0.78.0 输入适配。接收器在 USB 上报告 `045e:028e` 和 `bcdDevice=0318`。独立的 `1a86:fe00` MCU 仍报告自己的版本号。映射按实际设备、接口和报告格式选择。

| 物理输入 | V317 | V318 | SteamOS 映射 |
| --- | --- | --- | --- |
| 右下上键，键鼠切换键 | Ctrl+Meta+O | 厂商报告 02，短按产生按下和释放。长按切换固件模式，只有按下帧 | V318 在 1.5 秒内松手时发出一次 Steam + X。旧固件按现有能力图处理 Ctrl+Meta+O |
| 右下下键，ONEXCONSOLE | Ctrl+Alt+Meta | 厂商报告 03，按下和释放分别上报 | 采用原组合键的快捷菜单映射 |
| 十字键 | 标准手柄报告中字节 2 的低四位，键鼠路径使用四个方向键 | 这两条路径与 V317 相同 | 手柄方向走 xpad。V318 修复直接反向的释放顺序；掌机 MCU 的键盘方向仅在缺少键盘目标、无显式重映射且有对应手柄目标时转给十字键 |

V318 两颗功能键从 MCU 接口 02 发出 64 字节报告。前六字节为 `BA 3F 01 01 <键> <状态>`，后缀为 `3F BA`，状态 01/02 对应按下/释放。十字键上、下、左、右依次对应 `01/02/04/08`。固件回放以厂商 V317 和提供的 V318 映像为输入，模拟其扫描、编码和 USB 发送函数。固件映像在私有验证区保留。

## 构建和恢复

在 x86_64 Linux 使用 Python 3.12+、Rust 1.98.1、libudev、libiio 0.x 和 clang 开发依赖。预先准备上游 Cargo.lock 对应的 crate 缓存。在两个空目录下运行下列构建，参数依次为锁定的上游归档、适配库现有陀螺仪补丁、构建工作目录和输出目录。

```sh
python3 build.py "$upstream_archive" "$gyro_patch" "$work_dir" "$output_dir"
```

使用 root 拥有且经交付收据核对的本地载荷目录运行 `python3 -I -B deploy.py install "$stage" "$expected_manifest_sha256"`。部署新增一个 systemd drop-in，保留原有手柄配置和 BMI260 启动条件。恢复命令为 `sudo /var/lib/boiler-oxp3-v318-input/restore`。生产机型包和安装器版本由各自既有发布流程管理。

## 公司 Linux 验证包

通过 `build-linux-test.py` 从 OP3 TOON 的 input 项构建。安装包使用 Steam 用户级 path 与 timer 在登录及客户端文件更新后恢复游戏模式主页的软键盘调用。安装、日志和卸载见随包 README。
