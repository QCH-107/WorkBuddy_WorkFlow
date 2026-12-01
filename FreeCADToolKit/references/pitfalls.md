# 环境与踩坑记录

## FreeCAD 环境

- 支持 FreeCAD 1.x；`freecad` 用于 GUI 预览，`freecadcmd` 用于无界面建模。
- 路径通过环境变量提供：`FREECAD_HOME`（安装根目录）、`FREECAD_EXE`（GUI 可执行文件）、`FREECADCMD`（命令行可执行文件）。
- 用户插件目录通常为 `%APPDATA%\FreeCAD\v1-1\Mod\`（Windows）或对应平台的用户数据目录。

## 必记踩坑

1. **中文路径崩溃**：部分 FreeCAD 版本的 `freecadcmd` 执行路径含非 ASCII 字符的 `.py` 会直接退出且无 traceback。必须先复制到纯 ASCII 临时路径再执行。`scripts/run_build.py` 已封装。
2. **预览首图空白**：GUI 宏中修改可见性后的第一张 `saveImage` 常为空白。必须先做一次丢弃的预热渲染，再正式导出。`assets/export_previews.FCMacro` 已内置。
3. **视图滚转**：对已有相机状态的文档调用 `viewRight()` 可能得到倾斜视图。在新建 GUI 文档中先设视图再截图，或用 `Gui.SendMsgToActiveView("ViewFit")` 重置缩放。
4. **无界面文档缺视图数据**：用 `freecadcmd` 生成的 FCStd 在 GUI 中首次打开时截图可能全白。解决：在 GUI 中打开后 `Gui.updateGui()` 并预热，或直接在 GUI 中重建模型。
5. **控制台编码**：Windows 下 FreeCAD 控制台输出可能为本地编码（如 GBK），Python 子进程捕获时不要用 UTF-8 解码，否则中文乱码。
6. **对象爆炸**：几千个独立座椅对象会显著拖慢 GUI。只有用户明确要求每把椅子可外部编辑时才拆分；否则用 `Part.makeCompound` 按行合并。
7. **STEP 体积**：复杂模型导出 STEP 可能很大，属正常；中文路径导出时文件名可能乱码，但文件可用。

## FreeCAD MCP 桥接器（通用配置）

本工具包不附带任何第三方插件源码。需要交互式操作时，自行选择并审查 FreeCAD MCP 桥接器，按项目文档安装插件与服务端。

通用步骤：

1. 安装桥接器插件到 FreeCAD 用户 Mod 目录，重启 FreeCAD。
2. 在插件菜单开启 RPC Server，或启用 Auto-Start；默认监听本地 `127.0.0.1:9875`。
3. 按 `mcp-config.example.json` 填写 WorkBuddy 的 MCP 配置；路径、Python 版本均为占位符。
4. 修改 MCP 配置后需重启 WorkBuddy，并在连接器管理中信任新 server。
5. 验证：`freecad-mcp --help` 可用；FreeCAD 启动日志出现 RPC 监听信息；端口连通。

常用工具（视具体桥接器而定）：`create_document`、`create_object`、`edit_object`、`get_objects`、`get_view`、`execute_code`、`execute_code_headless`、`get_rpc_status`。

注意：`execute_code` 在 GUI 线程执行；大批量建模优先用脚本通道，MCP 用于查看、局部编辑和截图。
