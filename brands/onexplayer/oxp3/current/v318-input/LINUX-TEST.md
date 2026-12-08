# ONEXPLAYER 3 SteamOS 输入适配测试包

适用于 x86_64 ONEXPLAYER 3 的 SteamOS，使用系统自带的 `deck` 用户和 InputPlumber 0.78.0。安装前需要 OP3 现有输入适配和受支持的 InputPlumber 系统文件。安装器会检查掌机型号、系统、InputPlumber 和已安装的陀螺仪启动组件。

V318 的键鼠切换键位于右摇杆下方两颗功能键的上方。短按松手打开原生 Steam 键盘，再短按收起。长按超过 1.5 秒由手柄固件切换键鼠模式。旧固件沿用 OP3 原有的 Ctrl+Meta+O 和现有能力表，其他按键和陀螺仪选项使用当前系统配置。

## 安装

将归档和随附的 SHA256SUMS 放在同一目录。先核对归档，然后进入解包目录执行安装。安装时会短暂重启输入服务，建议在 Steam 游戏模式主界面进行。

```sh
sha256sum -c SHA256SUMS
tar -xzf boiler-oxp3-input-2026.12.04.1-linux-x86_64.tar.gz
cd boiler-oxp3-input-2026.12.04.1-linux-x86_64
sha256sum -c FILES.sha256
sudo python3 -I -B manage.py install @MANIFEST_SHA256@
sudo python3 -I -B /var/lib/boiler-oxp3-v318-osk/manage.py status
```

## 验收

- 在游戏模式主界面短按并松手，检查软键盘打开，再短按收起。
- 长按超过 1.5 秒，检查键鼠模式切换且键盘未弹出。再切回手柄模式并验证下一次短按。
- 在旧固件设备上验证原有映射。先记录设备在安装前的按钮目标，安装后应相同。
- 在兼容 Steam 客户端更新后检查服务日志，等待文件变更触发或下次定时检查。若 Steam 已加载旧界面，下一次重新进入游戏模式时使用修复后的文件。

```sh
systemctl --user status boiler-oxp3-steam-keyboard.path boiler-oxp3-steam-keyboard.timer
journalctl --user -u boiler-oxp3-steam-keyboard.service -n 20
```

Steam 文件由 `deck` 用户修复。文件结构受支持时，更新覆盖后会自动重新应用同一处软键盘判断。Steam 发布不兼容的界面代码时，日志会显示 `unsupported`，对应文件会留作后续适配。系统更新若换掉 InputPlumber，启动入口会按已支持的基线选择回退；以上自动检查针对 Steam 客户端更新。

## 卸载

```sh
sudo python3 -I -B /var/lib/boiler-oxp3-v318-osk/manage.py remove
```

卸载会停止自动恢复、反向移除仍有匹配的 Steam 判断，并恢复安装前已识别的输入热修或原系统驱动。若旧的 Steam 界面仍在内存中，重新进入游戏模式即可加载恢复后的文件。

`source/` 包含对应的 InputPlumber 源码、补丁、构建脚本和许可证。此包用于公司验证。
