# KK修复饰品头发落地 1.5

一个免费的 Windows 小工具，用于修复 Koikatsu `.zipmod` 中能明确匹配的空 Renderer 引用，并清理根骨骼引用明确为空的 DynamicBone。

Windows 版可从 [GitHub Releases](https://github.com/Qes001/zipmod-acc-pid-repair/releases) 下载。使用说明提供[中文](manuals/zh-CN_使用说明.txt)、[English](manuals/en_English_Instructions.txt)、[日本語](manuals/ja_日本語_使い方.txt)、[한국어](manuals/ko_한국어_사용법.txt)和[Русский](manuals/ru_Русский_Инструкция.txt)。

1.4 起提供两个独立的单文件 exe，功能完全一致，只是界面语言不同：

- `KK修复饰品头发落地.exe`：中文界面，副本后缀为 `_修复版_Fixed`。
- `KK Accessory Hair Fixer.exe`：English UI，副本后缀为 `_Fixed`。

GitHub 上传附件时会把非 ASCII 文件名改写成 `default.exe`，所以 Releases 里的附件改用英文名，下载后可以自行改名（内容与上面两个 exe 一一对应）：

- `KK-fix-accessory-hair_zh-CN.exe` = `KK修复饰品头发落地.exe`
- `KK-fix-accessory-hair_en.exe` = `KK Accessory Hair Fixer.exe`

English users: both executables work the same way. `KK Accessory Hair Fixer.exe` prints everything in English and writes `your-mod_Fixed.zipmod` when it does not overwrite the original file.

## 使用

1. 双击 `KK修复饰品头发落地.exe` 打开终端菜单，按提示输入序号：
   - `1`：自动扫描程序所在目录（含子目录；可直接回车确认，也可粘贴或拖入其他目录）中的 `.zipmod`，逐个修复并汇总结果，已生成的 `_修复版_Fixed` 产物会被跳过。
   - `2`：把一个或多个 `.zipmod` 直接拖进终端窗口后回车，程序自动识别路径（支持带空格的路径和批量拖入，也可拖入目录）并修复。
   - `0`：退出。
2. 也可以直接把 `.zipmod` 拖到 exe 图标上，等同于菜单选择 2。
3. 选定模式并确认文件后，程序会询问是否覆盖原始 mod：
   - 输入 `y`：直接覆盖原文件，不生成副本（原包被替换，无法还原）；
   - 直接回车：保留原包，在原文件旁生成 `原文件名_修复版_Fixed.zipmod`。
4. 结果直接打印在窗口中（不再生成修复报告文件）。使用修复版时须把原包停用或移出 mods，再单独启用修复版。
5. 完整重启 KK/Studio 后确认饰品是否正确挂接。

默认不覆盖原包：工具只在输入文件旁保存修复结果，选择覆盖时才会替换原文件。修复包保留原 MOD GUID，因此不能与原包同时启用。

## 处理速度

- 每个 Bundle 只解析两次：Renderer 补齐与空根 DynamicBone 清理在同一次加载里完成，写回后只回读一次做校验（1.4 及更早需要三到四次解析、两次写回）。
- 不再对整个 zipmod 做 `testzip()` 全量校验：只按需解压 `.unity3d` 条目，其余条目在确定要写回时流式读取，因此“扫完发现没问题”的包不会被整体解压两遍。
- 批量处理默认多进程并行（默认取 CPU 核数，最多 8 个进程）。可用 `KK修复饰品头发落地.exe --jobs 4 <目录>` 指定进程数，`--serial` 强制单进程（排查问题时用）。英文版参数相同。

## 修复范围

- Renderer 修复仅处理脚本名为 `ChaAccessoryComponent` 的对象。
- `rendNormal` 列表含空引用时，沿该组件所在 GameObject 的 Transform 子层级查找 MeshRenderer 和 SkinnedMeshRenderer。
- 只有当前组件的已有引用都属于该子层级、且子层级没有嵌套的 `ChaAccessoryComponent` 时，且仅有一个未分配的候选、rendAlpha 与 rendHair 为空时，才补入该引用。
- Renderer 归属不明确时，把原因打印在窗口。若同时有可独立清理的空根 DynamicBone，仍可生成仅清理骨骼的副本。UnityBundle 读取或写回校验失败时整包停止。
- 1.1 只摘除并禁用已挂载、脚本身份可确认、`m_Root` 明确为 `(FileID=0, PathID=0)` 的 DynamicBone。保留有根、跨文件或状态无法确定的骨骼以及所有植入组件和碰撞体。对产物复扫时，已摘除组件不会再计入清理。

它不能诊断所有饰品掉地原因，也不保证其他结构或其他类型问题可以自动修复。修复候选需由用户在 KK/Studio 中实测。

## 开发和构建

源码需要 Python 3.10 或更新版本及 `requirements.txt` 中的 UnityPy。构建 exe 还需要 PyInstaller。

```powershell
py -m pip install -r requirements.txt
py -m pip install PyInstaller
```

双击 `build.bat` 构建，会依次打包两个 exe，产物在 `dist\KK修复饰品头发落地.exe` 和 `dist\KK Accessory Hair Fixer.exe`。英文版只是换掉界面文案，修复逻辑仍来自 `kk_accessory_fixer.py`。

## 双击闪退排查

1.3 起程序不会在出错时静默关闭：异常会打印到窗口并等待回车，同时把详细信息写入 exe 同目录的 `KK修复饰品头发落地_错误日志.txt`（英文版为 `KK Accessory Hair Fixer_error_log.txt`）；若该目录不可写，日志改存 `%TEMP%`。

- 窗口提示“UnityPy 组件未加载”：源码运行执行 `py -m pip install -r requirements.txt`，打包版用 `build.bat` 重新构建。
- 完全没有任何窗口闪现：多为 exe 被杀软拦截或 PyInstaller 的单文件解包失败。重新用 `build.bat` 构建（已加 `--noupx`），必要时把 exe 加入杀软白名单。
- 反馈问题时请附上错误日志。

## 1.0 已验证样本

使用用户提供的凯茜娅原始 zipmod 执行端到端校验。工具自动识别并补齐三个饰品组件，路径结果为 `560 → [2643]`、`579 → [2617]`、`600 → [2645, 2549]`。UnityPy 回读、修复包 ZIP 完整性及未修改条目一致性检查通过。游戏/Studio 运行验证由用户完成。

## 反馈和贡献

欢迎通过 [Issues](https://github.com/Himura-Megumin/KK/issues) 报告问题、建议功能，或提交 Pull Request。反馈时请附工具版本、KK 或 Studio 版本、复现步骤以及去除个人路径后的终端输出或错误日志。

## 许可

源码公开。可用工具做付费动画、接单等商业创作，也可免费分享原版或修改版。销售工具本身、收费提供下载，或随付费整合包分发原版或修改版，需取得作者书面授权。完整条款见 [LICENSE](LICENSE)。
