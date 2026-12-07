# AI Scene Assistant

在 Blender 的 3D 视图侧栏里用自然语言查看和修改场景。助手可以根据当前场景和选中的物体创建基础模型、调整变换和材质、布置灯光与相机。每次发送的场景修改作为一步 Blender 撤销记录。

[English](#english)

## 安装

1. 使用 Blender 4.2 或更新版本，下载 `ai_scene_assistant-0.0.0.zip`。[GitHub 安装包](https://github.com/zhifirefly/zhifirefly/releases/download/v0.0.0/ai_scene_assistant-0.0.0.zip)
2. 打开 **编辑 → 偏好设置 → 获取扩展**，在右上角菜单选择 **从磁盘安装**，选中 ZIP 文件。
3. 回到 3D 视图，按 **N** 打开右侧栏，选择 **AI** 标签页。界面语言随 Blender 的简体中文或英文设置切换。

## 使用 Magpie 已保存的模型

1. 打开本机 Magpie，并在 Magpie 中保存你要用的模型。
2. 在 Blender 的 **AI → 模型连接** 中保留默认的 **Magpie** 来源，从下拉列表挑选一个模型。
3. 点 **测试模型** 或发送场景指令。Magpie 使用它保存的服务商设置处理请求，Blender 只需要选模型。

插件启用时自动检测本机 Magpie 的网关和模型列表。如果 Magpie 刚启动，或你刚在 Magpie 修改了模型，点下拉框旁的刷新按钮。升级时，旧的模型名如果能唯一匹配到 Magpie 的列表，插件会预选它。

点 **测试模型** 可验证实际生成请求。若服务商返回 `unauthorized client detected`，说明该次调用未通过服务商的客户端授权。请使用服务商授权的连接方式，或在 Magpie 列表中选择一个能通过测试的模型。

## 直接连接服务商

在 **模型连接** 中切换到 **自定义 API**，选择服务商提供的接口协议，再填入 **API 地址**、**模型名称**和 **API 密钥**。API 地址可填写基础 URL，也可以填写完整接口地址。

| 接口协议 | 官方 API 地址示例 | 用途 |
| --- | --- | --- |
| OpenAI 兼容 | `https://api.openai.com/v1` | Chat Completions 对话与场景操作 |
| OpenAI Responses | `https://api.openai.com/v1` | Responses 对话与场景操作 |
| Anthropic 兼容 | `https://api.anthropic.com/v1` | Messages 对话与场景操作 |
| Gemini 兼容 | `https://generativelanguage.googleapis.com/v1beta` | generateContent 对话与场景操作 |
| System One | `https://api.typesafe.ai/v1` | 判断场景是否满足输入的条件 |

点 **测试模型** 会用当前协议、地址、模型和密钥发送一条固定的短请求。成功时显示耗时，失败时显示 HTTP 状态和服务商提供的错误详情。测试使用和实际发送相同的接口，调用量由服务商计费。

使用 Ollama 时选择 **OpenAI 兼容**，填 `http://127.0.0.1:11434/v1` 和已安装的模型名称，密钥留空。Anthropic 和 Gemini 默认使用各自的密钥请求头，若你的网关要求 `Authorization: Bearer`，勾选 **使用 Bearer 认证**。

密钥保留在本次 Blender 会话中，更换 API 地址会清空已填的密钥。Blender 偏好设置可保存接口协议、API 地址与模型名称。本地和云端请求都使用 Blender 的 **允许在线访问** 设置。

## 试用

- 「当前场景里有哪些物体？我选中了哪个？」
- 「在原点创建一个叫蓝色展品的球体，把它设为磨砂深蓝。」
- 「在展品下方添加一个地面，在左前方添加一盏暖色面光，再创建一台对准展品的相机。」
- 「把刚才的面光调亮一点，把相机镜头改成 50 毫米。」

发送后，助手会直接执行支持的操作。场景修改在物体模式下生效，使用 **Ctrl+Z** 可撤销整批操作。设置好相机后，可在侧栏点 **渲染图像**。如果模型经常返回格式错误，试试更擅长遵循指令的模型，或把复杂请求分成几句发送。

选择 **System One** 后，可以输入「当前场景有渲染相机吗？」之类的条件，然后点 **判断场景**。侧栏显示符合、不符合或信息不足，以及模型返回的置信度。[System One 协议文档](https://docs.typesafe.ai/api/system-one)

场景操作会发送本次指令、当前对话最近八轮和场景摘要。System One 会发送条件和场景摘要。摘要包含最多 64 个物体的名称、类型、选中状态、变换、尺寸和当前材质名称等信息，并优先列出选中的物体。

## 历史对话

已完成的对话自动保存在本机 Blender 配置目录的 `ai_scene_assistant/history.sqlite3`。重新打开同一个 `.blend` 和场景会继续上一次的对话。点发送旁的时钟图标可以切换到该场景的旧对话，点加号可以新建对话。开发版曾把消息保存在当时 Blender 会话的内存中，已结束的会话无法补录。

如果旧版还开着，先按 **Shift+F4** 打开 Blender 的 Python 控制台，运行仓库中的迁移脚本，再覆盖安装新版。把示例路径改成脚本在你电脑上的绝对路径。

```python
import runpy; runpy.run_path(r"C:\path\to\blender-scene-assistant\tools\recover_open_history.py", run_name="__main__")
```

## 调用 MMD Tools

在 Blender 中启用 **MMD Tools** 扩展。展开 **AI → MMD Tools**，选择 `.pmx` / `.pmd` 模型和可选的 `.vmd` 动作文件。也可以在场景指令中给出文件的完整路径。

- 「导入选中的 MMD 模型，命名为角色，然后给它套用选中的 VMD 动作。」
- 「给当前选中的 MMD 角色导入所选 VMD 动作。」

助手会调用 MMD Tools 的原生导入操作。模型目标可以是 MMD 根对象或模型中的成员对象。MMD 操作使用 Blender 的 **物体模式** 和 **全局撤销**，整批修改用 **Ctrl+Z** 撤销。通过侧栏选定的文件只把文件名发给模型，实际导入在 Blender 本机完成。

## 构建与发布

先在仓库根目录创建 `dist` 文件夹，再运行以下命令，其中 `blender` 是 Blender 的可执行文件。

```sh
blender --command extension build --source-dir ai_scene_assistant --output-dir dist
blender --command extension validate dist/ai_scene_assistant-0.0.0.zip
```

在 GitHub 创建 `v0.0.0` Release 时，将 `dist/ai_scene_assistant-0.0.0.zip` 上传为安装附件。扩展版本和维护者信息位于 `ai_scene_assistant/blender_manifest.toml`。

## English

AI Scene Assistant adds a chat panel to Blender’s 3D View sidebar. It can summarize the current scene, create basic meshes, transform objects, assign materials and set up lights and cameras.

1. In Blender 4.2 or newer, go to **Edit → Preferences → Get Extensions** and choose **Install from Disk** from the top-right menu. Select `ai_scene_assistant-0.0.0.zip`. [GitHub download](https://github.com/zhifirefly/zhifirefly/releases/download/v0.0.0/ai_scene_assistant-0.0.0.zip)
2. With Magpie running, press **N** in the 3D View, open **AI → Connection**, and choose a model from the Magpie dropdown. The local Magpie gateway uses its saved provider settings. Use the refresh button after changing models in Magpie. Enable **Allow Online Access** in Blender to send prompts.
3. Click **Test Model** to send a short request. The panel shows the elapsed time or the provider's error. For a direct provider connection, choose **Custom API** and configure its protocol, Base URL, model, and any required key. For Ollama, use OpenAI Compatible with `http://127.0.0.1:11434/v1` and an installed model. For an Anthropic or Gemini gateway that requires an Authorization header, enable **Use Bearer Authentication**.
4. Try “Create a matte blue sphere at the origin, add a warm area light, and aim a camera at the sphere.” The assistant applies supported edits in Object Mode. Use **Ctrl+Z** to undo a batch. System One accepts a condition such as “The scene has an active camera” and returns a decision.

Completed conversations are saved locally and restored per `.blend` file and scene. The clock beside Send reopens a saved conversation. Scene requests send the latest eight turns from the active conversation, the current prompt, and a summary of up to 64 objects. System One requests send the condition and scene summary. Model tests use a fixed sample.

With MMD Tools enabled, select a PMX or PMD model and an optional VMD motion under **AI → MMD Tools**. Ask the assistant to import them, or provide a full file path in your prompt. MMD operations run in Object Mode and use Global Undo.

The direct API key is kept in memory for the Blender session. Blender preferences can save the protocol, Base URL and model name.

Use the build and validate commands above to create a ZIP for GitHub Releases.

## License

[GPL-3.0-or-later](LICENSE)
