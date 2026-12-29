# -*- coding: utf-8 -*-
"""
内网文件共享网页 —— 按文件夹树浏览 + 下载 + 整目录打包
纯标准库,无第三方依赖。

用法:
    python serve.py          http://<本机IP>:8000/

文件放在 F:\共享文件夹 下即可,每次打开/刷新页面会自动重新扫描。
页面以「可折叠文件夹树」展示:默认只展开根目录下一级,子文件夹点开后才显示其内容,
不再把每个子文件平铺成一大串。搜索按文件名全库实时过滤,带所在文件夹路径。
"""
import html
import io
import json
import mimetypes
import os
import sys
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = r"F:\共享文件夹"      # 共享根目录
PORT = 8000                    # 监听端口
TITLE = "袁河珍文件共享"
# 这类文件直接在浏览器打开,其余一律作为附件下载
INLINE_EXTS = {".pdf", ".txt", ".md", ".csv", ".json", ".xml", ".log",
               ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico"}
# 不显示/不打包的扩展名(维护脚本、Unity .meta 元数据等)
SKIP_EXTS = {".py", ".pyc", ".pyw", ".bat", ".cmd", ".ps1", ".meta"}


def human_size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1024 ** 2:
        return "%.0f KB" % (n / 1024.0)
    if n < 1024 ** 3:
        return "%.1f MB" % (n / 1024.0 ** 2)
    return "%.2f GB" % (n / 1024.0 ** 3)


def fmt_time(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def file_icon(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in (".doc", ".docx"):
        return "word"
    if ext in (".xls", ".xlsx", ".csv"):
        return "sheet"
    if ext == ".pdf":
        return "pdf"
    if ext in (".zip", ".rar", ".7z", ".tar", ".gz"):
        return "zip"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"):
        return "img"
    if ext in (".txt", ".md", ".log"):
        return "text"
    return "file"


def scan_dir(path, root):
    """递归扫描目录 -> 树形结构,供前端渲染折叠树。

    节点形态:
      {type:'dir',  name, path(相对根, '/'), count(子树文件总数), children:[...]}
      {type:'file', name, path(相对根, '/'), size, mtime, ic:图标类}
    """
    entries = []
    try:
        with os.scandir(path) as it:
            items = list(it)
    except OSError:
        return entries
    dirs, files = [], []
    for e in items:
        if e.name.startswith((".", "$")):
            continue
        try:
            if e.is_dir():
                dirs.append(e)
            elif e.is_file():
                st = e.stat()
                files.append((e.name, st.st_size, st.st_mtime))
        except OSError:
            continue
    dirs.sort(key=lambda d: d.name.lower())
    files.sort(key=lambda f: f[0].lower())
    for d in dirs:
        children = scan_dir(d.path, root)
        rel = os.path.relpath(d.path, root).replace(os.sep, "/")
        cnt = sum(c["count"] for c in children if c["type"] == "dir")
        cnt += sum(1 for c in children if c["type"] == "file")
        entries.append({"type": "dir", "name": d.name, "path": rel,
                        "count": cnt, "children": children})
    for name, size, mt in files:
        if os.path.splitext(name)[1].lower() in SKIP_EXTS:
            continue
        p = os.path.join(path, name)
        rel = os.path.relpath(p, root).replace(os.sep, "/")
        entries.append({"type": "file", "name": name, "path": rel,
                        "size": size, "mtime": mt, "ic": file_icon(name)})
    return entries


def count_files(entries):
    n = 0
    for e in entries:
        if e["type"] == "file":
            n += 1
        else:
            n += count_files(e["children"])
    return n


def collect_files(root, sub):
    """递归收集 sub 目录下所有文件 -> [(相对根路径, 大小, mtime)];sub='' 收集整个根
    与页面树一致:跳过 . $ 开头的隐藏目录/文件与 SKIP_EXTS 后缀文件"""
    out = []
    base = os.path.join(root, sub) if sub else root
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if not d.startswith((".", "$"))]
        for f in sorted(files, key=str.lower):
            if f.startswith((".", "$")) or os.path.splitext(f)[1].lower() in SKIP_EXTS:
                continue
            ap = os.path.join(dirpath, f)
            try:
                st = os.stat(ap)
            except OSError:
                continue
            out.append((os.path.relpath(ap, root), st.st_size, st.st_mtime))
    out.sort(key=lambda t: t[0].lower())
    return out


def render_page(tree, ts, folder=""):
    """folder 非空 -> 渲染该文件夹的独立页面(只看本目录)"""
    total = count_files(tree)
    tree_json = json.dumps(tree, ensure_ascii=False).replace("</", "<\\/")
    if folder:
        parts = folder.split("/")
        fjson = json.dumps({"path": folder, "name": parts[-1]},
                           ensure_ascii=False).replace("</", "<\\/")
        title = "%s · %s" % (parts[-1], TITLE)
        sub = ""
    else:
        fjson = "null"
        title = TITLE
        sub = ""
    return (PAGE.replace("__TITLE__", title)
            .replace("__SUB__", sub)
            .replace("__TS__", ts)
            .replace("__TOTAL__", str(total))
            .replace("__FOLDER__", fjson)
            .replace("__TREE__", tree_json))


PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<script>
/* 防闪烁:跟随系统明暗,记忆键 ui-theme(与工具合集各页面共用) */
(function () {
    try {
        var t = localStorage.getItem('ui-theme');
        if (t !== 'light' && t !== 'dark') {
            t = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        }
        document.documentElement.setAttribute('data-theme', t);
    } catch (e) {}
})();
</script>
<style>
:root{
  --bg:#eef0fb;
  --bg1:rgba(0,113,227,.145); --bg2:rgba(122,92,255,.125); --bg3:rgba(255,154,186,.105);
  --bgbase1:#e7ecfb; --bgbase2:#eee9fc; --bgbase3:#f6ecf2;
  --page-bg-image:
    radial-gradient(900px 520px at 10% -10%, var(--bg1), transparent 60%),
    radial-gradient(760px 480px at 90% 0%, var(--bg2), transparent 60%),
    radial-gradient(840px 560px at 50% 108%, var(--bg3), transparent 60%),
    linear-gradient(165deg, var(--bgbase1) 0%, var(--bgbase2) 55%, var(--bgbase3) 100%);
  --card-bg:#ffffff; --input-bg:rgba(255,255,255,.85);
  --text:#1d1d1f; --text-secondary:#6e6e73; --border:#e2e2e7;
  --primary:#0071e3; --primary-soft:#e8f2fe; --focus-ring:rgba(0,113,227,.22);
  --hover-bg:rgba(0,0,0,.045); --chip-bg:rgba(0,0,0,.05); --chip-active-bg:rgba(0,113,227,.12);
  --shadow:0 1px 3px rgba(0,0,0,.06); --shadow-hover:0 8px 24px rgba(0,0,0,.12);
}
[data-theme="dark"]{
  --bg:#0f1016;
  --bg1:rgba(80,140,255,.13); --bg2:rgba(139,124,255,.10); --bg3:rgba(255,140,180,.06);
  --bgbase1:#12131f; --bgbase2:#0f0f1a; --bgbase3:#150f1b;
  --card-bg:#1a1b22; --input-bg:#14151c;
  --text:#ededf1; --text-secondary:#9a9ba5; --border:#2a2b33;
  --primary:#5ea2f5; --primary-soft:rgba(94,162,245,.16); --focus-ring:rgba(94,162,245,.30);
  --hover-bg:rgba(255,255,255,.06); --chip-bg:rgba(255,255,255,.08); --chip-active-bg:rgba(94,162,245,.18);
  --shadow:0 1px 2px rgba(0,0,0,.5);
}
*{box-sizing:border-box;margin:0;padding:0}
[hidden]{display:none!important}
html{color-scheme:light}
[data-theme="dark"]{color-scheme:dark}
body{
  background:var(--bg);
  background-image:var(--page-bg-image);
  background-attachment:fixed;
  color:var(--text);
  font:14px/1.6 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif;
  min-height:100vh;
}
.wrap{width:100%;padding:24px 28px 60px}
.hero{display:flex;align-items:stretch;gap:16px;margin-bottom:20px}
/* 标题块:自身垂直方向上下居中(图标行 + 副标题两行都列于中间) */
.hd{display:flex;align-items:center;gap:12px;min-width:0}
.ico{font-size:34px;line-height:1;flex-shrink:0;align-self:center}
.hdtext{display:flex;flex-direction:column;justify-content:center;min-width:0}
.hdtext h1{font-size:17px;font-weight:650;letter-spacing:-.2px}
.hdtext .subtitle{font-size:12px;color:var(--text-secondary);margin-top:1px}
.hdtext .subtitle:empty{display:none}
/* 工具条:固定在右上角 */
.bar{display:flex;flex-wrap:nowrap;gap:10px;align-items:flex-start;margin-left:auto}
#q{
  height:38px;flex:0 0 auto;width:300px;padding:0 16px;
  border:1px solid var(--border);border-radius:999px;background:var(--input-bg);
  color:var(--text);font-size:13px;caret-color:var(--primary);
  transition:border-color .15s,box-shadow .15s;
}
#q:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 3px var(--focus-ring)}
#q::placeholder{color:var(--text-secondary)}
.btn{
  height:38px;padding:0 14px;border:none;border-radius:10px;cursor:pointer;
  display:inline-flex;align-items:center;text-decoration:none;
  background:var(--card-bg);color:var(--text);font-size:13px;
  box-shadow:var(--shadow);transition:transform .12s,box-shadow .12s;
}
.btn:hover{box-shadow:var(--shadow-hover);transform:translateY(-1px)}
.btn.primary{background:var(--primary);color:#fff}
.btn.primary:hover{filter:brightness(1.05)}
.btn.round{width:38px;padding:0;justify-content:center;font-size:16px}
.note{margin:0 0 6px 2px;font-size:12px;color:var(--text-secondary)}
.card{background:var(--card-bg);border-radius:14px;box-shadow:var(--shadow);overflow:hidden}
#tree{padding:6px 0}
.foot{text-align:center;color:var(--text-secondary);font-size:12px;padding:22px 0 6px}
/* ---- 树 ---- */
.row,.file-row{display:flex;align-items:center;gap:10px;min-width:0}
.row{cursor:pointer;padding:8px 18px;padding-left:calc(12px + var(--d,0)*22px);-webkit-user-select:none;user-select:none}
.row:hover{background:var(--hover-bg)}
.chev{width:10px;flex:none;font-size:10px;color:var(--text-secondary);transition:transform .18s}
.row.open .chev{transform:rotate(90deg)}
.dir-ic{flex:none;font-size:16px;line-height:1}
.fname{flex:1;min-width:0;word-break:break-all;line-height:1.45}
.chip{
  flex:none;font-size:11px;color:var(--text-secondary);
  background:var(--chip-bg);border-radius:999px;padding:1px 9px;
}
.zlink{
  flex:none;text-decoration:none;color:var(--text-secondary);font-size:12px;
  border:1px solid var(--border);border-radius:7px;padding:1px 8px;line-height:1.6;
}
.zlink:hover{color:var(--primary);border-color:var(--primary);background:var(--primary-soft)}
.kids{overflow:hidden}
/* ---- 列表模式表头 + 列对齐 (6列 -> 5列: 去掉 ↗ 列) ---- */
.lhead{
  display:grid;grid-template-columns:24px 40px minmax(0,1fr) 138px 96px;
  gap:10px;align-items:center;padding:6px 18px;
  border-bottom:1px solid var(--border);
  color:var(--text-secondary);font-size:12px;user-select:none;
}
.lhead .sortable{cursor:pointer;white-space:nowrap}
.lhead .sortable:hover{color:var(--text)}
.lhead .sa{display:inline-block;min-width:14px;margin-left:3px;color:var(--primary);font-size:11px}
.lhead .col-size{text-align:right;padding-right:6px}
.file-row{
  display:grid;grid-template-columns:24px 40px minmax(0,1fr) 138px 96px;
  gap:10px;align-items:center;padding:7px 18px;border-top:1px dashed var(--border);
}
.file-row:hover{background:var(--hover-bg)}
.ic{width:16px;height:16px;flex:0 0 16px;border-radius:4px;display:inline-block}
.ic-word{background:linear-gradient(135deg,#2b7cd3,#5aa7f0)}
.ic-pdf{background:linear-gradient(135deg,#e0483e,#f07b72)}
.ic-sheet{background:linear-gradient(135deg,#1f9e5c,#55c78a)}
.ic-zip{background:linear-gradient(135deg,#d9a02b,#ecc25f)}
.ic-img{background:linear-gradient(135deg,#9b59b6,#c491db)}
.ic-text{background:linear-gradient(135deg,#7a8699,#a6b1c2)}
.ic-file{background:linear-gradient(135deg,#8a919e,#b4bac6)}
.fcell{min-width:0}
.file-link{display:block;width:100%;text-decoration:none;color:var(--text);word-break:break-all;line-height:1.5}
.file-link:hover{color:var(--primary)}
.fdate{color:var(--text-secondary);font-size:12px;white-space:nowrap}
.fsize{color:var(--text-secondary);font-size:12px;white-space:nowrap;text-align:right;padding-right:6px}
/* ---- 勾选 ---- */
.sel{flex:none;display:inline-flex;align-items:center;cursor:pointer}
.sel input{width:15px;height:15px;margin:0;accent-color:var(--primary);cursor:pointer}
.mthumb{width:24px;height:24px;flex:none;object-fit:cover;border-radius:4px;background:var(--chip-bg)}
.selbar{
  display:flex;align-items:center;gap:10px;flex-wrap:wrap;
  margin:0 0 14px 2px;font-size:13px;
}
.sb-txt b{color:var(--primary)}
.selbar .sp{flex:1}
.selbar .btn{height:32px;padding:0 12px;font-size:12px}
.btn[disabled],.btn:disabled{opacity:.45;cursor:default;pointer-events:none}
/* ---- 视图切换 ---- */
.seg{display:inline-flex;background:var(--input-bg);border:1px solid var(--border);border-radius:999px;padding:2px;gap:2px}
.segbtn{height:30px;padding:0 13px;border:none;border-radius:999px;background:transparent;color:var(--text-secondary);font-size:13px;cursor:pointer;transition:background .12s,color .12s}
.segbtn:hover{color:var(--text)}
.segbtn.on{background:var(--primary-soft);color:var(--primary);font-weight:600}
/* ---- 图标视图卡片 ---- */
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(118px,1fr));gap:12px;padding:16px 18px;border-top:1px dashed var(--border)}
.card-it{position:relative;background:var(--card-bg);border:1px solid var(--border);border-radius:12px;padding:12px 10px 10px;display:flex;flex-direction:column;align-items:center;gap:8px;transition:border-color .12s,box-shadow .12s}
.card-it:hover{border-color:var(--primary);cursor:pointer;user-select:none}
.card-it.on{border-color:var(--primary);box-shadow:0 0 0 2px var(--primary-soft)}
/* 图标模式勾选框叠在图片右上角,不单独占行 */
.card-it .sel{position:absolute;top:8px;right:8px;z-index:1}
.card-it .sel input{width:16px;height:16px;accent-color:var(--primary);border-radius:3px}
.cimg{height:88px;max-width:100%;object-fit:contain;background:var(--chip-bg);border-radius:8px}
.bigic{width:44px;height:44px;border-radius:8px}
.clink{display:flex;flex-direction:column;align-items:center;gap:8px;text-decoration:none;color:var(--text);min-width:0}
.cname{max-width:100%;word-break:break-all;line-height:1.4;font-size:12px;text-align:center;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.cmeta{font-size:11px;color:var(--text-secondary)}
/* ---- 搜索分组 ---- */
.cat{background:var(--card-bg);border-radius:14px;box-shadow:var(--shadow);overflow:hidden;margin-bottom:18px}
.cat-head{display:flex;align-items:center;gap:14px;padding:12px 18px;border-bottom:1px solid var(--border)}
.cat-title{font-size:15px;font-weight:600;white-space:nowrap}
.cat-line{flex:1;height:1px;background:linear-gradient(to right,var(--border),transparent)}
.cat-count{font-size:12px;color:var(--text-secondary);white-space:nowrap}
.cat .tools{padding:4px 0}
.cat .dl{flex:none;font-size:12px;color:var(--primary);text-decoration:none;padding:3px 10px;border:1px solid var(--primary);border-radius:7px}
.cat .dl:hover{background:var(--primary);color:#fff}
/* ---- 空态 ---- */
.empty-state{padding:56px 24px;text-align:center;color:var(--text-secondary);font-size:14px}
.empty-toggle{color:var(--primary);cursor:pointer;border:none;background:none;font-size:14px}
@media (max-width:860px){
  .wrap{padding-top:18px}
  .hero{flex-wrap:wrap;row-gap:10px}
  .bar{margin-left:auto}
  #q{width:200px}
  .row,.file-row{padding-left:calc(8px + var(--d,0)*16px)}
  .lhead,.file-row{grid-template-columns:24px 34px minmax(0,1fr) 118px 74px}
}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="hero">
      <div class="hd">
        <div class="ico">&#128193;</div>
        <div class="hdtext">
          <h1>__TITLE__</h1>
          <p class="subtitle">__SUB__</p>
        </div>
      </div>
      <div class="bar">
        <input id="q" type="search" placeholder="搜索文件名 ..." autocomplete="off">
        <button id="theme-toggle" class="btn round" title="切换明暗主题">☾</button>
      </div>
    </div>
  </header>

  <div class="selbar" id="selbar">
    <span class="sb-txt">已选 <b id="selcount">0</b> 个文件 · 共 __TOTAL__ 个文件 · 最后扫描 __TS__</span>
    <div class="seg" role="group" aria-label="视图切换">
      <button id="view-list" class="segbtn" type="button">列表</button>
      <button id="view-grid" class="segbtn" type="button">图标</button>
    </div>
    <span class="sp"></span>
    <button class="btn" type="button" onclick="selectAllVisible()">全选</button>
    <button class="btn" type="button" onclick="clearSel()">取消选中</button>
    <button class="btn primary" id="btn-sel-dl" type="button" onclick="downloadSelected()" disabled>&#11015; 下载选中</button>
    <button class="btn" id="copy-share" type="button" onclick="copyShareLink()" title="复制下载链接，发送给他人即可免操作直接下载">🔗 复制下载链接</button>
  </div>

  <main>
    <div class="card" id="tree"></div>
    <div id="empty" class="card empty-state" hidden>🔍 未找到匹配的文件 <button class="empty-toggle" onclick="document.getElementById('q').value='';render()">清空搜索</button></div>
  </main>

  </div>

<script>
var TREE = __TREE__;
var FOLDER = __FOLDER__;
var selected = new Set();
var view = 'list';
var sortCol = 'name', sortAsc = true;
try { var v0 = localStorage.getItem('share_view'); if (v0 === 'list' || v0 === 'grid') view = v0; } catch (e) {}
var q = document.getElementById('q');
var treeBox = document.getElementById('tree');
var emptyBox = document.getElementById('empty');
var selbar = document.getElementById('selbar');
var selcount = document.getElementById('selcount');
var btnSelDl = document.getElementById('btn-sel-dl');
var viewList = document.getElementById('view-list');
var viewGrid = document.getElementById('view-grid');
var copyShare = document.getElementById('copy-share');

function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function enc(s){return encodeURIComponent(s);}
function sizeF(n){if(n<1024)return n+' B';if(n<1024*1024)return Math.round(n/1024)+' KB';return (n/1048576).toFixed(1)+' MB';}
function timeF(t){var d=new Date(t*1000),p=function(x){return (x<10?'0':'')+x;};return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());}

/* 列表模式列排序:点击表头 升序/降序 切换 */
function bySort(a,b){
  var r;
  if(sortCol==='date'){r=a.mtime-b.mtime;}
  else if(sortCol==='size'){r=a.size-b.size;}
  else {var x=a.name.toLowerCase(),y=b.name.toLowerCase();r=x<y?-1:(x>y?1:0);}
  return sortAsc?r:-r;
}
function lhead(){
  var ar=function(c){return sortCol===c?(sortAsc?'▲':'▼'):'';};
  return '<div class="lhead">'
    +'<span></span><span></span>'
    +'<span class="sortable" data-sort="name">名称<span class="sa">'+ar('name')+'</span></span>'
    +'<span class="sortable" data-sort="date">修改日期<span class="sa">'+ar('date')+'</span></span>'
    +'<span class="sortable col-size" data-sort="size">文件大小<span class="sa">'+ar('size')+'</span></span>'
    +'</div>';
}

/* 与服务器直接路径路由配套: /a文件夹/b.png 可直接点开/下载,还可复制链接分享 */
function pathUrl(p){return '/'+p.split('/').map(encodeURIComponent).join('/');}

/* 图片显示真实缩略图预览 */
function thumb(f, cls){
  return '<img loading="lazy" class="'+cls+'" src="'+pathUrl(f.path)+'" alt="">';
}
function checkBox(f){
  return '<label class="sel" title="勾选后可在底部下载所选文件"><input type="checkbox" data-file="'+esc(f.path)+'"'+(selected.has(f.path)?' checked':'')+'></label>';
}

/* 一个文件行 computed:full=true 时副文字显示完整文件夹路径,否则只显示直属父文件夹名 */
function fileRow(f){
  var ic=f.ic==='img'?thumb(f,'mthumb'):'<span class="ic ic-'+esc(f.ic)+'"></span>';
  var u=pathUrl(f.path);
  return '<div class="file-row">'
    +checkBox(f)+ic
    +'<div class="fcell"><a class="file-link" data-file="'+esc(f.path)+'" href="'+u+'" title="单击选中,双击在新页打开">'+esc(f.name)+'</a></div>'
    +'<span class="fdate">'+timeF(f.mtime)+'</span>'
    +'<span class="fsize">'+sizeF(f.size)+'</span>'
    +'</div>';
}

/* 图标视图卡片:图片走大缩略图,其余走大图标块;文件名由 CSS 两行截断
   勾选框叠在卡片右上角,不占行;卡片单击=选中,双击=新标签页打开 */
function fileCard(f){
  var body=f.ic==='img'?thumb(f,'cimg'):'<span class="ic ic-'+esc(f.ic)+' bigic"></span>';
  var u=pathUrl(f.path);
  return '<div class="card-it'+(selected.has(f.path)?' on':'')+'" data-file="'+esc(f.path)+'">'
    +'<a class="clink" href="'+u+'" title="单击选中,双击在新页打开">'+body
    +'<span class="cname" title="'+esc(f.name)+'">'+esc(f.name)+'</span></a>'
    +checkBox(f)+'</div>';
}

function dirRow(e, depth){
  return '<div class="row dir" data-path="'+esc(e.path)+'" style="--d:'+depth+'" title="进入该文件夹的独立页面">'
    +'<span class="chev">&#9656;</span>'
    +'<span class="dir-ic">&#128193;</span>'
    +'<span class="fname">'+esc(e.name)+'</span>'
    +'<span class="chip">'+e.count+' 个文件</span>'
    +'<a class="zlink" href="/z?f='+enc(e.path)+'" title="下载该文件夹(zip 压缩包)">&#11015; 下载</a>'
    +'</div>';
}

/* 折叠树:文件夹行 + 本层文件(列表行 或 图标卡片网格) */
function treeHtml(entries, depth){
  var out='';
  entries.forEach(function(e){ if(e.type==='dir'){ out+=dirRow(e,depth); } });
  var files=entries.filter(function(e){return e.type==='file';});
  if(files.length){
    files.sort(bySort);
    if(view==='grid'){
      out+='<div class="grid">'+files.map(fileCard).join('')+'</div>';
    }else{
      out+=lhead()+files.map(fileRow).join('');
    }
  }
  return out;
}

/* 搜索:全库收匹配文件,按顶层文件夹分组展示,附完整路径 */
function renderSearch(v){
  var hits=[];
  (function walk(list){
    list.forEach(function(e){
      if(e.type==='dir')walk(e.children);
      else if(e.name.toLowerCase().indexOf(v)>-1)hits.push(e);
    });
  })(TREE);
  if(!hits.length){treeBox.innerHTML='';emptyBox.hidden=false;updateSelBar();return;}
  emptyBox.hidden=true;
  var groups={},order=[];
  hits.forEach(function(f){
    var t=f.path.split('/')[0]||'根目录';
    if(!groups[t]){groups[t]=[];order.push(t);}
    groups[t].push(f);
  });
  var html='';
  order.forEach(function(t){
    var items=groups[t];
    items.sort(bySort);
    var inner=view==='grid'
      ? '<div class="grid">'+items.map(fileCard).join('')+'</div>'
      : lhead()+items.map(fileRow).join('');
    html+='<section class="cat">'
      +'<div class="cat-head"><h2 class="cat-title">&#128193; '+esc(t)+'</h2>'
      +'<div class="cat-line"></div>'
      +(t!=='根目录'?'<a class="dl" href="/z?f='+enc(t)+'" title="下载该文件夹(zip 压缩包)">下载</a>':'')
      +'<span class="cat-count">'+items.length+' 个文件</span></div>'
      +'<div class="tools">'+inner+'</div></section>';
  });
  treeBox.innerHTML=html;
  updateSelBar();
}

function render(){
  var v=q.value.trim().toLowerCase();
  if(v){renderSearch(v);}
  else{emptyBox.hidden=true;treeBox.innerHTML=treeHtml(TREE,0);updateSelBar();}
}

q.addEventListener('input',render);

/* ---- 勾选 ----
   只维护 selected 集合;checkbox 的 change 更新集合与底栏。
   渲染时已按 selected 回填 checked,因此展开/切换视图不丢勾选。 */
treeBox.addEventListener('change',function(ev){
  var cb=ev.target;
  if(!cb||!cb.dataset||cb.dataset.file===undefined)return;
  if(cb.checked)selected.add(cb.dataset.file);else selected.delete(cb.dataset.file);
  var card=cb.closest('.card-it');
  if(card&&cb.checked)card.classList.add('on');
  if(card&&!cb.checked)card.classList.remove('on');
  updateSelBar();
});
function updateSelBar(){
  var n=selected.size;
  selcount.textContent=n;
  btnSelDl.disabled=(n===0);
  copyShare.title = n
    ? '复制仅含所选 '+n+' 个文件的下载链接(对方点开即自动下载)'
    : FOLDER
      ? '复制「点击即下载本目录」的分享链接'
      : '复制整库下载链接(对方点开即自动下载)';
}
function selectAllVisible(){
  treeBox.querySelectorAll('[data-file]').forEach(function(el){
    if(el.tagName==='INPUT'){el.checked=true;selected.add(el.dataset.file);}
    else if(el.classList.contains('card-it')){el.classList.add('on');selected.add(el.dataset.file);}
  });
  updateSelBar();
}
function clearSel(){
  selected.clear();
  treeBox.querySelectorAll('[data-file]').forEach(function(el){
    if(el.tagName==='INPUT')el.checked=false;
    else el.classList.remove('on');
  });
  updateSelBar();
}
function downloadSelected(){
  var paths=Array.from(selected);
  if(!paths.length){updateSelBar();return;}
  window.location.href='/zd?'+paths.map(function(p){return 'f='+encodeURIComponent(p);}).join('&');
}

/* 缩略图加载失败(损坏/非图片)自动隐藏,避免破图 */
document.addEventListener('error',function(ev){
  var t=ev.target;
  if(t&&t.tagName==='IMG'&&t.className){t.style.display='none';}
},true);

/* 表头排序 + 文件夹行进入独立页面 */
treeBox.addEventListener('click',function(ev){
  var s=ev.target.closest('.sortable');
  if(s){
    var c=s.dataset.sort;
    if(sortCol===c){sortAsc=!sortAsc;}else{sortCol=c;sortAsc=true;}
    render();
    return;
  }
  if(ev.target.closest('.zlink'))return;
  var row=ev.target.closest('.row.dir');
  if(!row)return;
  window.location.href=pathUrl(row.dataset.path);
});

/* ---- 选择交互 ----
   列表:勾选框调整选中,行内名字链接单击=选中(不再直接打开),双击=新页打开
   图标:卡片单击=选中/取消,卡片双击=新页打开图片预览(无勾选框)
   Shift+单击(勾选框/名字/卡片均可)=区间选中,首尾都算 */
var lastCheck=null;
/* 取点击位置对应的文件标识与包含元素:
   命中 INPUT[data-file] / label.sel / a.file-link[data-file] / .card-it[data-file] */
function hitFile(t){
  if(!t||!t.closest)return null;
  if(t.tagName==='INPUT'&&t.dataset&&t.dataset.file!==undefined)return {path:t.dataset.file,el:t};
  var lab=t.closest('label.sel');
  if(lab){
    var inp=lab.querySelector('input[data-file]');
    if(inp)return {path:inp.dataset.file,el:inp};
  }
  var cand=t.closest('[data-file]');
  if(cand)return {path:cand.dataset.file,el:cand};
  return null;
}
/* 按当前(列表/图标)显示顺序收集所有可选中文件标识 */
function selPaths(){
  var out=[];
  treeBox.querySelectorAll('[data-file]').forEach(function(el){
    if(el.tagName==='INPUT'&&el.closest('.file-row'))out.push(el.dataset.file);
    else if(el.classList.contains('card-it'))out.push(el.dataset.file);
  });
  return out;
}
/* 单文件标记选中态:勾选框回填 checked + 卡片高亮 on */
function setSelVisual(path,on){
  treeBox.querySelectorAll('[data-file]').forEach(function(el){
    if(el.dataset.file!==path)return;
    if(el.tagName==='INPUT')el.checked=on;
    else if(el.classList.contains('card-it'))el.classList.toggle('on',on);
  });
}
treeBox.addEventListener('click',function(ev){
  var h=hitFile(ev.target);
  if(!h)return;
  var path=h.path;
  /* Shift+单击 = 区间选中(含首尾) */
  if(ev.shiftKey&&lastCheck){
    var paths=selPaths();
    var a=-1,b=-1,i;
    for(i=0;i<paths.length;i++){
      if(paths[i]===lastCheck)a=i;
      if(paths[i]===path)b=i;
    }
    if(a>=0&&b>=0){
      var lo=Math.min(a,b),hi=Math.max(a,b);
      for(i=lo;i<=hi;i++){
        selected.add(paths[i]);
        setSelVisual(paths[i],true);
      }
      lastCheck=path;
      updateSelBar();
      ev.preventDefault();
      return;
    }
  }
  /* 直接点在勾选框上:交给原生勾选(change 事件精确增删),不触发"换选择" */
  if(h.el.tagName==='INPUT'){lastCheck=path;return;}
  /* 单击名字/卡片 = 换选择:只保留本文件,其余全部取消(打开留给双击) */
  var clickable=h.el.closest('a.file-link, .card-it');
  if(clickable){
    selected.clear();
    selected.add(path);
    treeBox.querySelectorAll('[data-file]').forEach(function(el2){
      var on=el2.dataset.file===path;
      if(el2.tagName==='INPUT')el2.checked=on;
      else if(el2.classList.contains('card-it'))el2.classList.toggle('on',on);
    });
    updateSelBar();
    ev.preventDefault();
  }
  lastCheck=path;
});
/* 双击名字/卡片 = 新标签页打开(图片直接预览) */
treeBox.addEventListener('dblclick',function(ev){
  var h=hitFile(ev.target);
  if(!h)return;
  /* 锚点在卡片上时,打开链接在卡片内部(closest 只能往上找) */
  var link=h.el.closest('a.file-link, a.clink');
  if(!link&&h.el.querySelector)link=h.el.querySelector('a.file-link, a.clink');
  if(link){
    /* 双击时浏览器先派发两次单击(会先选后取消),这里把该文件固定为已选中 */
    selected.add(h.path);
    setSelVisual(h.path,true);
    updateSelBar();
    ev.preventDefault();
    window.open(link.href, '_blank');
  }
});

/* 视图切换(列表 / 图标),记忆到 localStorage */
function setView(v){
  view=v;
  try{localStorage.setItem('share_view',v);}catch(e){}
  viewList.classList.toggle('on',v==='list');
  viewGrid.classList.toggle('on',v==='grid');
  render();
}
viewList.addEventListener('click',function(){setView('list');});
viewGrid.addEventListener('click',function(){setView('grid');});

/* 主题切换:图标显示「点击后将进入的模式」 */
(function(){
  var btn=document.getElementById('theme-toggle');
  function apply(theme){
    document.documentElement.setAttribute('data-theme',theme);
    btn.textContent=theme==='dark'?'☀':'☾';
  }
  btn.addEventListener('click',function(){
    var next=document.documentElement.getAttribute('data-theme')==='dark'?'light':'dark';
    try{localStorage.setItem('ui-theme',next);}catch(e){}
    apply(next);
  });
  apply(document.documentElement.getAttribute('data-theme'));
})();

/* 复制分享链接: 勾选了文件 -> 仅含所选文件的zip链接; 未勾选 -> 文件夹/整库zip。对方点开即自动下载 */
function copyShareLink(){
  var u;
  if(selected.size){
    var q=[];
    selected.forEach(function(p){ q.push('f='+encodeURIComponent(p)); });
    u=location.origin+'/zd?'+q.join('&');
  } else if(FOLDER){
    u=location.origin+pathUrl(FOLDER.path)+'?download';
  } else {
    u=location.origin+'/?download';
  }
  var tx=document.createElement('textarea');
  tx.value=u;tx.style.position='fixed';tx.style.left='-9999px';
  document.body.appendChild(tx);tx.select();
  try{document.execCommand('copy');}catch(e){}
  document.body.removeChild(tx);
  var old=copyShare.textContent;
  copyShare.textContent='已复制 ✓';
  setTimeout(function(){copyShare.textContent=old;},1500);
}

setView(view);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "ShareWeb/2.0"

    def log_message(self, *args):
        pass

    def _resolve(self, rel):
        """校验相对路径落在共享根目录内,防目录穿越;返回真实绝对路径"""
        rp = os.path.realpath(ROOT)
        rel = rel.replace("/", "\\").lstrip("\\")
        ap = os.path.realpath(os.path.join(rp, rel))
        if ap == rp or not ap.startswith(rp + os.path.sep):
            raise ValueError("bad path")
        return ap

    def do_GET(self):
        try:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            want_dl = "download" in qs
            if parsed.path == "/":
                # /?download -> 打包整个共享根目录 zip
                if want_dl:
                    self._send_zip("")
                else:
                    self._send_page()
            elif parsed.path == "/d":
                self._send_file(qs.get("f", [""])[0])
            elif parsed.path == "/z":
                self._send_zip(qs.get("f", [""])[0])
            elif parsed.path == "/zd":
                self._send_zip_selected(qs.get("f", []))
            else:
                # 直接路径式下载/预览: /a文件夹/b.png
                # ?download -> 跳过网页,目录直接下载 zip;文件强制附件下载(方便分享)
                if want_dl:
                    rel = urllib.parse.unquote(parsed.path).strip("/")
                    if not rel or rel in ("d", "z", "zd"):
                        self.send_error(404)
                        return
                    try:
                        ap = self._resolve(rel)
                    except ValueError:
                        self.send_error(400)
                        return
                    if os.path.isdir(ap):
                        self._send_zip(rel)
                    elif os.path.isfile(ap):
                        self._send_file(rel, force_attach=True)
                    else:
                        self.send_error(404)
                else:
                    self._send_direct(parsed.path)
        except BrokenPipeError:
            pass
        except PermissionError:
            self.send_error(403)
        except ValueError:
            self.send_error(400)  # 路径越界
        except Exception:
            self.send_error(500)

    def _send_page(self):
        tree = scan_dir(ROOT, ROOT)
        body = render_page(tree, time.strftime("%Y-%m-%d %H:%M:%S")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, rel, force_attach=False):
        if not rel:
            self.send_error(400)
            return
        ap = self._resolve(rel)
        if not os.path.isfile(ap):
            self.send_error(404)
            return
        size = os.path.getsize(ap)
        name = os.path.basename(ap)
        ext = os.path.splitext(name)[1].lower()
        mime, _ = mimetypes.guess_type(ap)
        if not mime:
            mime = "application/octet-stream"
        inline = ext in INLINE_EXTS and not force_attach
        disp = "inline" if inline else "attachment"
        cd = disp + '; filename*=UTF-8\'\'%s' % urllib.parse.quote(name)
        self.send_response(200)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Disposition", cd)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with open(ap, "rb") as f:
            while True:
                chunk = f.read(1024 * 256)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _send_direct(self, urlpath):
        """直接路径访问: /a文件夹/b.png 返回文件(内联预览/附件下载);
        /a文件夹 且解析为目录时 -> 渲染该文件夹的独立页面(只显示该目录内容)"""
        rel = urllib.parse.unquote(urlpath).strip("/")
        if not rel or rel in ("d", "z", "zd"):
            self.send_error(404)
            return
        ap = self._resolve(rel)
        if os.path.isdir(ap):
            self._send_folder_page(rel)
        elif os.path.isfile(ap):
            self._send_file(rel)
        else:
            self.send_error(404)

    def _send_folder_page(self, rel):
        tree = scan_dir(self._resolve(rel), ROOT)
        body = render_page(tree, time.strftime("%Y-%m-%d %H:%M:%S"), folder=rel).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_zip(self, folder):
        """folder 为空 -> 打包整个共享根目录;否则打包该子文件夹的整个子树"""
        if folder:
            ap = self._resolve(folder)
            if not os.path.isdir(ap):
                self.send_error(404)
                return
            rel = os.path.relpath(ap, ROOT)
            files = collect_files(ROOT, rel)
            zname = os.path.basename(ap.rstrip("\\/")) + ".zip"
        else:
            files = collect_files(ROOT, "")
            zname = "文件共享_全部.zip"
        if not files:
            self.send_error(404)
            return
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for rel, _size, _mt in files:
                try:
                    z.write(os.path.join(ROOT, rel.replace("/", "\\")), rel.replace("\\", "/"))
                except OSError:
                    continue
        data = buf.getvalue()
        cd = "attachment; filename*=UTF-8''" + urllib.parse.quote(zname)
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", cd)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_zip_selected(self, paths):
        """把勾选的文件打包为一个 zip(/zd?f=路径&f=路径...)"""
        files = []
        for p in paths:
            if not p:
                continue
            try:
                ap = self._resolve(p)
            except ValueError:
                continue
            if not os.path.isfile(ap):
                continue
            try:
                st = os.stat(ap)
            except OSError:
                continue
            files.append((os.path.relpath(ap, ROOT), st.st_size, st.st_mtime))
        files.sort(key=lambda t: t[0].lower())
        if not files:
            self.send_error(400)
            return
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for rel, _s, _m in files:
                try:
                    z.write(os.path.join(ROOT, rel.replace("/", "\\")), rel.replace("\\", "/"))
                except OSError:
                    continue
        data = buf.getvalue()
        # 取名: 所有选中文件的最短公共目录 -> 取最深一层作文件夹名
        # 同一目录选中 => 该目录名; 跨目录选中 => 公共目录名; 全在根目录 => 根目录
        # 注意 relpath 在 win 上返回反斜杠,统一切成正斜杠再按 "/" 切
        wdirs = [t[0].replace("\\", "/").split("/")[:-1] for t in files]
        common = []
        if wdirs:
            n = min(len(p) for p in wdirs)
            for i in range(n):
                seg = wdirs[0][i]
                if all(p[i] == seg for p in wdirs):
                    common.append(seg)
                else:
                    break
        folder = common[-1] if common else "根目录"
        zname = "%s_%d个文件_%s.zip" % (folder, len(files), time.strftime("%Y%m%d"))
        cd = "attachment; filename*=UTF-8''" + urllib.parse.quote(zname)
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", cd)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError as e:
        print("启动失败: %s (端口 %s 可能被占用)" % (e, PORT))
        sys.exit(1)
    print("共享根目录: %s" % ROOT)
    print("网页地址 : http://0.0.0.0:%d  (内网访问 http://<本机IP>:%d/)" % (PORT, PORT))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()