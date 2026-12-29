# 内网文件共享：FTP 搭建 + 网页目录

在自己的 Windows 上搭一套内网文件共享，同事浏览器看文件、FTP 直拷。

> **完整可复用手册**（含 serve.py 源码与启动/关闭脚本、IIS FTP 配置、换机替换清单）：
> 👉 [intranet-tools/README.md](../intranet-tools/README.md)
>
> 配套文件在仓库 [`intranet-tools/`](../intranet-tools/) 目录下，换新电脑时整个目录拷过去照着手册重建即可。

## 一句话方案

| 访问方式 | 什么 | 入口 |
|---|---|---|
| HTTP 网页 | Python 单文件服务，浏览/搜索/多选打包下载 | `http://<服务器IP>:8000/` |
| FTP | IIS 匿名 FTP，可读写，可加 TLS | `ftp://<服务器IP>/` |

两者共享同一个根目录（如 `F:\共享文件夹`），平时往这个文件夹放文件，同事两种方式都能拿。

## 三分钟上手

1. **网页**：把 `intranet-tools/serve.py`、`启动网页.bat`、`关闭文件服务器.bat` 拷到同一目录 → 改 `serve.py` 顶部的 `ROOT`（共享根目录）→ 双击 `启动网页.bat` → 浏览器打开 `http://127.0.0.1:8000/` 验证。
2. **FTP**：控制面板装「IIS + FTP 服务器」→ IIS 管理器新建 FTP 站点（根目录同上、匿名、读写）→ 防火墙放行 21 和被动端口段。
3. **换新电脑**：打开手册（`intranet-tools/README.md`）文末的「替换清单」表，替换 IP、机器名、证书指纹、路径即可。

详细配置、`applicationHost.config` 里 `<site>`/`<location>` 的 XML 结构、自签证书命令、以及排过的坑，全部写在手册里。