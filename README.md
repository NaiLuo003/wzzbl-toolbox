# 为指针变量工具箱

**把散落各处的本地工具和网页收藏，收进一个能搜、能分组、能一键启动的卡片墙。**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D4?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-2EA043)
![Dependencies](https://img.shields.io/badge/deps-PySide6%20%2B%20Fluent--Widgets-41CD52)

![深色主题](docs/screenshot-dark.png)

## 它解决什么

工具散在好几个盘里，想用的时候得靠 Everything 去搜；收藏夹存了几百个链接，
真要找某份文档时反而翻不到；每个工具怎么启动、要不要带参数，全靠记。

这个工具箱把**本地工具**和**网页资料**放进同一套卡片墙：分类、打标签、收藏，
搜索框敲几个字就能定位；卡片点一下直接启动程序或打开网址，不用再翻文件夹。

不只是书签管理器，也不只是启动器——它管的是「我手头这些东西放在哪、怎么用」。

## 特性

**管理**
- 工具 / POC / 资料 / 文档四类条目，卡片墙展示
- **自定义分组**：导航栏里新建、重命名、删除，点进去只看该组
- 分类 + 标签 + 全文搜索 + 收藏，多条件叠加筛选
- 卡片右键菜单：启动 / 定位 / 编辑 / 复制 / 收藏 / 删除

**使用**
- 一键启动本地工具：`.exe` 直接拉起、脚本用对应解释器跑、目录开资源管理器
- 命令里的 `{target}` 占位符，运行时弹框填参——批量检测脚本不用改代码就能换目标
- 网址条目一键在浏览器打开

**录入**
- 粘贴 URL 自动抓取标题、描述、站点图标
- 导入 Chrome / Edge 导出的书签 HTML，按原文件夹自动分类，重复的自动跳过

**外观**
- 浅色 / 深色 / 跟随系统，实时切换；主题色可调
- 背景支持**图片或视频**，可调遮罩强度与模糊，视频循环静音播放
- 卡片不透明度可调，调低能看到背景透出来

## 截图

浅色主题与设置页：

![浅色主题](docs/screenshot-light.png)

![设置页](docs/screenshot-settings.png)

## 快速开始

需要 **Python 3.10+** 和 **Windows**（见[常见问题](#常见问题)）。

```bash
pip install -r requirements.txt
python run.py
```

依赖只有两个：`PySide6` 和 `PySide6-Fluent-Widgets`。视频背景用到 PySide6 自带的
QtMultimedia，`pip install PySide6` 已经包含。

**首次运行是空库**，`data.json` 会在你添加第一条记录时自动创建。想先看看有内容的
样子，把 `data.example.json` 复制成 `data.json` 即可（里面是几条示例，随时可删）。

`config.json` 同样自动生成，存的是主题、背景、窗口大小这些本机偏好。

## 使用

| 操作 | 说明 |
|---|---|
| 新增 | 右上角「新增」，名称 / 网址 / 路径至少填一个 |
| 抓取标题 | 填好网址后点「抓取」，自动补标题和描述 |
| 启动 | 单击卡片。命令里带 `{target}` 会先弹框问目标 |
| 更多操作 | 右键卡片 |
| 新建分组 | 左侧导航栏底部「＋ 新建分组」 |
| 重命名 / 删除分组 | **右键**左侧的分组名。删组时可选是否连组内条目一起删 |
| 换背景 | 设置 → 背景 → 选「图片」或「视频」→ 选择文件 |
| 导入书签 | 设置 → 数据 → 导入浏览器书签 |

启动优先级是 **命令 → 路径 → 网址**。想让某个工具接受参数，把命令写成
`nuclei -u {target}` 这样即可。

**分组和分类是同一个东西**：给条目填的分类，就是它所属的分组。反过来，在导航栏
新建一个空分组，之后往里面加条目也行。在某个分组页里点「新增」，分类会自动填好。

## 数据

全部数据在 `data.json`，纯 JSON、可读可改、随时能备份。本机偏好（主题、背景、
窗口大小）在 `config.json`。

```json
{
  "version": 2,
  "groups": ["扫描器", "POC", "资料"],
  "items": [
    {
      "id": "a1b2c3d4e5f6",
      "name": "Nuclei",
      "type": "tool",
      "category": "扫描器",
      "tags": ["扫描", "模板"],
      "desc": "基于 YAML 模板的快速漏洞扫描器",
      "url": "",
      "path": "C:\\Tools\\nuclei\\nuclei.exe",
      "cmd": "nuclei -u {target}",
      "icon": "",
      "favorite": true,
      "added": "2026-09-11"
    }
  ]
}
```

`type` 取值：`tool` 工具、`poc` POC、`link` 资料、`doc` 文档。
「工具」页展示 `tool` + `poc`，「资料」页展示 `link` + `doc`。

`groups` 单独存一份，是为了让空分组也能留着。只有 `items` 没有 `groups` 的旧文件
能直接读，分类会自动聚合成分组；条目里出现、`groups` 里却没有的分类也会自动补进去，
手改数据文件不会把分组弄丢。

> `data.json` 和 `config.json` 都在 `.gitignore` 里——它们记着你的本地路径和收藏的
> 网址，不适合跟着代码一起公开。

## 常见问题

**支持 macOS / Linux 吗？**
暂不支持，目前是 Windows 专用。启动本地工具用的是 `os.startfile`，在资源管理器里
定位用的是 `explorer /select`，都是 Windows 专有 API。要跨平台得改
`app/services.py` 里的启动与定位逻辑，其余部分（界面、数据层）本身是可移植的。

**视频背景有点卡？**
视频背景要持续解码，比较吃 CPU。笔记本上建议换成图片背景（设置 → 背景 → 图片），
或者把遮罩调高、换张分辨率低一点的图。

**换电脑了怎么迁移？**
把 `data.json` 拷过去就行。如果工具路径变了，编辑对应条目或直接改 JSON。

**导入书签后重复了怎么办？**
导入时按 URL 去重，已经存在的会跳过，不会产生重复条目。

**抓取标题失败？**
抓取是唯一需要联网的功能，失败通常是网络不通、站点需要登录、或者页面不是标准
HTML。不影响手动填写。

**能打包成单个 exe 吗？**
项目本身没提供打包脚本。用 PyInstaller 理论上可行，注意把 PySide6 的 multimedia
插件一起带上，否则视频背景会失效。

## 项目结构

```
为指针变量工具箱/
├── run.py                    入口
├── requirements.txt
├── LICENSE
├── data.example.json         示例数据模板
├── data.json                 全部条目（首次添加时生成，不进版本库）
├── config.json               本机偏好（首次运行生成，不进版本库）
├── backgrounds/              背景素材放这里（可选）
├── app/
│   ├── config.py             配置读写与脏数据兜底
│   ├── store.py              条目模型、查询与分组
│   ├── services.py           抓网页 / 启动工具 / 解析书签
│   ├── main.py               应用启动
│   └── ui/
│       ├── window.py         主窗口与分组导航
│       ├── background.py     背景层（图片 / 视频 / 渐变）
│       ├── card.py           条目卡片
│       ├── dialogs.py        新增编辑 / 分组 / 目标填写
│       └── pages/
│           ├── library.py    卡片墙（四种视图 + 各分组共用）
│           └── settings.py   设置页
└── docs/                     截图
```

## 安全与隐私

- **纯本地运行**，没有任何后台联网行为。「抓取」是唯一会发起网络请求的动作，
  它只读取你填的那个网址，不回传任何本地数据。
- **只认 http / https**。抓取和打开链接都限定这两种协议，`file://` 之类一律拒绝——
  否则从别处导入一份 `data.json`，点一下「抓取」就能把本机文件内容读进条目里。
- **`data.json` 里的命令会被直接执行**，这正是「一键启动工具」的实现方式。
  所以只导入你自己维护的数据文件，来路不明的别用。
- 抓取时用的是通用浏览器 User-Agent，不暴露你装了本工具。
- 权限边界：应用读写的只有自己的 `data.json` / `config.json`，以及你为条目指定的路径。

## 开发

代码分两层：`app/` 是纯逻辑（配置、数据、抓取、启动），不 import Qt；`app/ui/` 是界面。

- **数据层**：`app/store.py` 读写 `data.json`，是唯一数据源。界面不缓存条目状态，
  每次变更后整页重建卡片——比增量维护可靠。
- **界面**：`LibraryPage` 一个类撑起「全部 / 工具 / 资料 / 收藏」和所有分组页，
  靠 `kind` 和 `group` 区分。加筛选维度只改这一个类。
- **背景**：`app/ui/background.py` 是独立的一层，视频每帧只重绘自己，不带着卡片一起重画。
- **主题**：qfluentwidgets 的控件自动跟随，自绘部分（卡片 / 背景 / 面板）要在
  `MainWindow._on_theme_changed()` 里手动跟着走。

欢迎 issue 和 PR。

## 许可

[MIT](LICENSE)
