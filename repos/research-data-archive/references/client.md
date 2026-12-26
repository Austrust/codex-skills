# 客户端接入

使用 Linux、Python 3.11+ 和隔离环境中的 `smbprotocol`，已验证版本为 1.18.0。`scripts/archive.py` 是由本地适配器调用的模块。只对接已验证的专网主机和用户拥有的目录。以普通用户建立 SMB 3 加密会话，禁止自动转向其他共享。凭据通过宿主提供的安全通道在内存中使用。

适配器将技能的 `scripts` 目录加入模块路径，核实目的主机和路由后按下例接入。变量来自已批准的私有配置，`root` 为用户专属 UNC 路径，`area` 为其中的归档区名称。`argv` 是已审核的操作参数，不含凭据。

```python
import archive
import smbclient

smbclient.ClientConfig(skip_dfs=True, require_secure_negotiate=True)
session = smbclient.register_session(server, username=user, password=secret,
                                     encrypt=True, require_signing=True, connection_timeout=10)
info = dict(encrypted=session.encrypt_data, dialect=hex(session.connection.dialect))
result = archive.run(argv, archive.Store(smbclient, root, area), info)
```

`status` 返回账号可用字节，`list [相对目录]` 最多返回 100 个直接子项。`plan` 仅检查文件元数据。`archive` 以项目和批次为单位提交，`verify` 会完整重读目标，对大数据有明显 I/O 开销。目标已有同名目录时不会覆盖。回执和清单用于发现意外损坏，不能替代独立备份。索引登记由适配器或知识库维护流程处理。

首次上线用独立的合成小样验证目标身份、映射、空间、写入、恢复、内容校验、冲突保护和清理。离线执行 `python3 -B -m unittest discover -s scripts -p 'test_*.py'`。不要把测试样本登记成真实科研数据。
