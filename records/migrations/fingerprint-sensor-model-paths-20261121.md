# 指纹传感器公共资源路径 · 2026-11-21

FTE3600 的来源、内核模块锁和加载文件移至 common/fingerprint/model/FTE3600/。BF63112 的来源移至 common/fingerprint/model/BF63112/。两个机型 TOON 按传感器引用，共用的 Decky 插件仍来自 common/fingerprint/bridge/。

OXP3 引用 BF63112。X2 Mini 支持两种传感器定义，并在实际识别到匹配的 FTE3600 后使用锁定模块。各机型的 udev 规则、现有安装路径、事务构件 ID 和恢复目标沿用原值。本次路径迁移不代表新增硬件验收。
