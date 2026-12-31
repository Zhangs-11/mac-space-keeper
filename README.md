# Mac Space Keeper

[简体中文](README.md) | [English](README.en.md)

macOS 本地磁盘维护工具。使用 Python 3.9 及以上版本的标准库和当前用户的 launchd，按需启动。默认运行只显示磁盘余量和内存压力。工具不上传扫描结果。

## 查看本机

先确认已安装 Xcode Command Line Tools，且 `/usr/bin/python3 --version` 可用。在仓库目录运行以下命令。

```sh
/usr/bin/python3 -I keeper.py
/usr/bin/python3 -I keeper.py --preview
/usr/bin/python3 -I keeper.py --projects "$PWD"
```

`--preview` 检查固定缓存路径，输出符合条件的文件数量和分配字节数。APFS 共享块和同时发生的磁盘写入都会影响实际释放空间。`--projects` 只统计指定目录下的 node_modules、.next 和 dist。项目目录不会传入自动清理流程。

## 启用定时维护

两种模式只选一种。仅监测会记录状态并向本机通知中心请求提醒。

```sh
/usr/bin/python3 -B install.py monitor
```

自动模式在监测基础上永久删除下表指定的过期缓存。重新下载可能需要网络，离线构建环境建议使用监测模式。

```sh
/usr/bin/python3 -B install.py auto
```

| 工具 | 允许处理的内容 |
| --- | --- |
| npm | ~/.npm/_logs 中符合 npm 调试日志命名的文件 |
| pip | ~/Library/Caches/pip/http-v2 中按哈希命名的响应及正文 |
| Go | ~/Library/Caches/go-build 中按哈希命名的构建缓存 |
| Homebrew | ~/Library/Caches/Homebrew/downloads 中带摘要前缀的下载文件 |
| uv | 仅对 ~/.cache/uv 调用 Homebrew 安装的 uv cache prune，由 uv 判定可清理的环境及缓存 |

前四项要求访问、修改和元数据变更时间都超过 30 天。跳过符号链接、多重硬链接、跨卷子目录和其他用户的文件。uv 使用自身规则，不受 30 天限制。检测到相关进程时跳过该工具。进程检查只反映检查瞬间的情况。运行中的工具不会被强制退出。

## 触发时间和记录

- 登录加载后检查一次，此后每 15 分钟检查磁盘和内存。连续两次相隔 10 至 25 分钟的采样都显示内存压力偏高时请求提醒。磁盘低于 50 GiB 和 20 GiB 分级提醒。同类提醒至少间隔 6 小时。提醒能否显示取决于 macOS 通知设置。
- 按本地时间每天 19:30 判断是否清理。周日执行，其他日期只在剩余空间低于 80 GiB 时执行。睡眠错过多次检查时合并处理，每个自然日最多尝试一次。并发触发时只让一个进程执行。
- 运行记录保留最近 30 次清理尝试。遇到错误时停止本次清理，已完成的操作不会回滚。查看记录中的 incomplete 和 error.log 排查原因。磁盘压力与内存压力分别处理，脚本不会结束应用或删除交换文件。

```sh
launchctl print "gui/$(id -u)/local.mac-space-keeper"
cat "$HOME/Library/Application Support/mac-space-keeper/state.json"
```

## 停用和更新

先在终端执行以下命令停用当前任务。停用前请确认维护已结束。

```sh
launchctl bootout "gui/$(id -u)/local.mac-space-keeper"
```

在访达中将 `~/Library/LaunchAgents/local.mac-space-keeper.plist` 移出 LaunchAgents，避免下次登录加载。安装器会拒绝覆盖不同内容。更新前另外备份并移出 `~/Library/Application Support/mac-space-keeper/keeper.py`，再执行所选模式的安装命令。保留 state.json 可以延续原来的检查记录。

## 运行测试

测试需要 npm，通过 npm cache verify 在隔离目录生成真实日志。测试覆盖日程、首次唤醒、进程锁、实际文件清理、链接保护和 launchd 配置。

```sh
/usr/bin/python3 -B -m unittest -v
```
