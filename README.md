# JavDB 首种采集器

Windows 图形界面版本。双击 `JavDB-Scraper.exe` 即可启动；程序启动后自动采集并在窗口中显示符合「今日首种」「昨日首种」标签的项目，包括封面、标题、番号、发行日期、演员和详情页入口。

## 使用方式

1. 下载 GitHub Actions 构建产物中的 `JavDB-Scraper-Windows-GUI`。
2. 解压 ZIP。
3. 双击 `JavDB-Scraper.exe`。无需安装 Python，也无需打开命令行。
4. 程序启动后自动采集；点击「刷新采集」可再次扫描。双击项目或点击「打开详情页」可在浏览器打开原始详情。

程序自动翻页并按详情链接去重。页面结构或网站访问规则变化时，部分字段或封面可能无法识别。

## 构建

GitHub Actions 在推送到 main 后自动构建 Windows EXE。构建命令使用 PyInstaller 的 `--windowed` 模式，不弹出命令行窗口。

本程序只读取网站公开可访问的页面，不绕过登录、验证码、访问控制或反爬限制。
