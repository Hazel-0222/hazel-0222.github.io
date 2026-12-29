# 内网文件共享：FTP 搭建 + 网页目录（可复用手册）

> 本文记录在 **Windows + IIS** 上搭建「内网匿名 FTP」与「纯 Python 文件共享网页」的完整方法，
> 供换新电脑 / 换服务器时照着重建。**AI 可读性优先**：步骤、配置文件、坑都写全，
> 敏感值以 `<占位符>` 标注，见文末 [替换清单](#替换清单)。

---

## 0. 最终形态

一台 Windows（以下简称「服务器」）同时提供两种访问方式，根目录都是同一个共享文件夹：

| 方式 | 协议 | 端口 | 入口 | 用途 |
|---|---|---|---|---|
| HTTP 文件网页 | http | 8000 | `http://<服务器IP>:8000/` | 浏览器浏览 / 搜索 / 多选打包下载 |
| FTP | ftp（SFTP 想用可加 TLS） | 21 | `ftp://<服务器IP>/` | WinSCP / 资源管理器直接拷文件 |

- HTTP 网页：**只读**（浏览、搜索、下载），文件在 `F:\共享文件夹`
- FTP：**匿名可读写**，同样根目录
- 网页「整目录打包」「选中打包」在服务端用 Python `zipfile` 现打现下，不落盘

---

## 1. 前置条件（全新机器清单）

- **Windows 10/11 Pro**（IIS 需要 Pro 及以上；家庭版没有 IIS）
- **Python 3.10+**（网页服务用，纯标准库零依赖）
- 管理员权限（配 IIS / 防火墙 / 自启任务都要）

检查结果示例（这两条命令在任何 Win 机器通用）：

```bat
:: 有 Python 吗
python --version

:: 本机内网 IP（供同事填 ftp:// 地址用）
ipconfig | findstr IPv4
```

---

## 2. 网页搭建（serve.py + 启动脚本）★ 最关键一步是 fs 根目录

### 2.1 放文件

把本仓库 `intranet-tools/serve.py` 拷到服务器，**和 `启动网页.bat`、`关闭文件服务器.bat` 放同一目录**。

### 2.2 改配置（serving 根目录 / 标题 / 过滤）

打开 `serve.py` 顶部，改这三处：

```python
ROOT = r"F:\共享文件夹"      # ① 共享根目录 —— 换成你的
PORT = 8000                    # ② 网页端口(默认 8000)
TITLE = "XXX文件共享"          # ③ 页面标题
```

内置两条过滤规则（一般不用动）：

```python
INLINE_EXTS  # 在浏览器直接打开的类型(pdf/txt/图片...)其余强制下载
SKIP_EXTS    # 不显示也不打包的类型(默认已含 .py/.bat/.cmd/.ps1/.meta/)
```

### 2.3 启动

双击 `启动网页.bat`（无窗口静默启动）。验证：

```bat
:: 本机访问
curl http://127.0.0.1:8000/
:: 应为 200
```

### 2.4 开机自启（可选，推荐）

```bat
schtasks /create /tn "内网文件网页服务" /tr "C:\<路径>\启动网页.bat" /sc onstart /ru SYSTEM /rl highest
```

### 2.5 关闭

双击 `关闭文件服务器.bat` —— 它 `netstat -ano | findstr ":8000"` 找到 LISTENING 的 PID 逐个 `taskkill /F`，
**只在服务器本机运行才有效**（同事拿到此 bat 也无法关你服务器）。

### 2.6 页面功能速览

- 列表 / 图标两种视图，记忆在浏览器 localStorage
- 搜索实时全库过滤（带所在文件夹）
- 单击 = 选中(换选择)，**双击** = 新标签打开/预览
- Shift+单击 = 区间连续选中；勾选框精确增删
- 勾选后 `⬇ 下载选中` 打包成 zip；`🔗 复制下载链接` 生成「对方点开即自动下载所选文件」的链接
- 文件夹目录页是「聚焦模式」：只有本目录内容 + 搜索，**无面包屑/上级入口**，链接发给谁就只看哪

### 2.7 已知坑（serve.py 与 bat）

1. **中文 .bat 必须存 GBK(ANSI)**，加 `chcp 936`。UTF-8 存中文会解析成乱码命令报「不是内部或外部命令」。
2. **`if(...)` 块内 echo 不能含半角括号 `)`**，否则 cmd 报「此时不应有」。
3. 每次改 serve.py 后重启：先 `关闭文件服务器.bat`（杀掉所有 8000 监听，旧进程会残留）再启动。

---

## 3. FTP 搭建（IIS）★ 匿名可读写 + TLS

### 3.1 开启 IIS + FTP 功能

控制面板 → 程序和功能 → 启用或关闭 Windows 功能：

```
Internet Information Services
└─ FTP 服务器
   ├─ FTP 服务
   └─ FTP 扩展性
└─ Web 管理工具
   └─ IIS 管理控制台
```

装好后 cmd 验证：

```bat
sc query ftpsvc        :: 应为 RUNNING / START_PENDING
```

### 3.2 新建 FTP 站点

IIS 管理器 → 网站 → 添加 FTP 站点：

- 名称：`ftpshare`
- 物理路径：`F:\共享文件夹`
- 绑定：**IP 任意，端口 21，无SSL→先「允许」，后面再配证书启用 TLS**
- 身份验证：匿名
- 授权：所有用户，读取+写入

### 3.3 关键坑：schema 决定的 XML 结构（排了几小时才定位）

**IIS FTP 的 `system.ftpServer/security` 里 `ssl` 和 `anonymousAuthentication` 必须放在
`<site>` 元素内，不能放 `<location>`**。`Ftp_schema.xml` 只让 site 级声明 anonymous/basic/ssl；
把 `<ssl>` 误写进 location 会让 ftpsvc 报 **7023「不支持该请求」** 启动失败。

正确结构（这是 site 元素内部，`applicationHost.config`）：

```xml
<site name="ftpshare" id="3" serverAutoStart="true">
  <application path="/">
    <virtualDirectory path="/" physicalPath="F:\共享文件夹" />
  </application>
  <bindings>
    <binding protocol="ftp" bindingInformation="*:21:" />
  </bindings>
  <ftpServer>
    <security>
      <!-- TLS: 允许+证书=SslAllow,强制=SslRequire；证书指纹换成你自己的 -->
      <ssl controlChannelPolicy="SslAllow" dataChannelPolicy="SslAllow"
           serverCertStoreName="MY" serverCertHash="<证书指纹SHA1>" />
      <authentication>
        <anonymousAuthentication enabled="true" />
        <basicAuthentication enabled="false" />
      </authentication>
    </security>
  </ftpServer>
</site>
```

而 `location` 块里**只能放 authorization / ipSecurity / denyByFailure**：

```xml
<location path="ftpshare">
  <system.ftpServer>
    <security>
      <authorization>
        <add accessType="Allow" users="*" permissions="Read, Write" />
      </authorization>
    </security>
  </system.ftpServer>
</location>
```

### 3.4 证书（TLS，可选但建议）

自签一个（机器名、CN 随意）然后导入 `LocalMachine\My`：

```powershell
New-SelfSignedCertificate -DnsName "<机器名>" -CertStoreLocation Cert:\LocalMachine\My
# 把指纹填到上面 <ssl serverCertHash="...">
```

> 自签证书客户端会报警告，Windows 资源管理器/FileZilla 勾「信任」即可；公司域有 CA 就用 CA 签发。

### 3.5 防火墙

```bat
:: 控制端口 21
netsh advfirewall firewall add rule name="FTP Server Control" dir=in action=allow protocol=TCP localport=21

:: 被动模式数据端口段(与 IIS FTP 设置里的"数据通道端口范围"一致)
netsh advfirewall firewall add rule name="FTP Passive Data" dir=in action=allow protocol=TCP localport=30000-30100
```

同步在 IIS 的 FTP 站点 → FTP 防火墙支持：数据通道端口范围填 `30000-30100`，外部 IP 地址留空或填服务器外网 IP。

### 3.6 验证

```bat
:: 用匿名账户连一下(无密码)
curl -u anonymous: ftp://127.0.0.1/   --list-only
:: 或浏览器打 ftp://127.0.0.1/
:: 同事用: FTP 地址填 ftp://<服务器IP> 端口 21 用户名/密码留空(匿名)
```

### 3.7 匿名 UAC 的小细节

Anonymous 登录用的是 **IUSR 伪账户**（已知 SID `S-1-5-17`），`IIS_IUSRS` 无需本地 SAM 账户即可读
`F:\共享文件夹`。**读**通常没问题；**写**如果无权限，给 `F:\共享文件夹` 的 ACL 里加 `IUSR` 授予
修改/写入即可（资源管理器右键文件夹 → 属性 → 安全 → 编辑 → 添加 `IUSR`）。

---

## 4. 替换清单（换机必改）

| 占位符 | 含义 | 例子 |
|---|---|---|
| `<服务器IP>` | 服务器内网 IPv4 | `192.168.x.x`（`ipconfig /findstr IPv4` 查） |
| `<机器名>` | 计算机名 / 证书 CN | `ipconfig` 的 hostname |
| `<证书指纹SHA1>` | My 证书库里的 thumbprint | certlm → 证书 → 详细信息 → 指纹 |
| `<路径>` | serve.py 所在目录 | 如 `d:\tools\fileshare` |
| `<USER>` | 服务器登录用户名 | bat 里 pythonw 路径中的用户目录 |

---

## 5. 本仓库文件

```
intranet-tools/
├─ README.md              ← 本文档
├─ serve.py               ← 网页服务(966 行, 零依赖)
├─ 启动网页.bat            ← 静默启动(GBK)
└─ 关闭文件服务器.bat      ← 关停(:8000 taskkill)(GBK)
```

> **bat 换机后请用记事本另存为「ANSI(GBK)」编码**再双击；`启动网页.bat` 里 `set "PYW=..."` 那行改成那台机的 pythonw 路径。