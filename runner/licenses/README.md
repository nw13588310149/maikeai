# 第三方许可证

执行端的小红书、抖音适配器（`mkrunner/adapters/xhs/`、`mkrunner/adapters/douyin/`）移植了下面四个开源项目的页面操作流程和选择器，每个文件头写了来源、提交号、许可证和修改说明。按许可证要求，分发执行端时随附这些许可证原文（从 `var/vendor/` 里各仓库的 LICENSE 原样复制）。

| 文件 | 来源 | 提交 | 许可证 |
|---|---|---|---|
| `xiaohongshu-mcp.LICENSE` | https://github.com/xpzouying/xiaohongshu-mcp | 795641f9ef051d8514b0ded54caf5a1658ce01b2 | Apache-2.0 |
| `xiaohongshu-skill.LICENSE` | https://github.com/DeliciousBuding/xiaohongshu-skill | 0bd4ce40020184b2ca1a802ee7b8ab11363380cf | Apache-2.0 |
| `social-auto-upload.LICENSE` | https://github.com/dreammis/social-auto-upload | ea113097bd14956975129f0008ecccd221d02218 | MIT |
| `dsh_douyin_tools.LICENSE` | https://github.com/kdcadmin/dsh_douyin_tools | 5c3a644d3586d81e9473b14ad76b7776d7137b93 | MIT |

两个 Apache-2.0 仓库都没有 NOTICE 文件。浏览器自动化库 patchright（Apache-2.0）的许可证随它的安装包分发，见仓库根目录 `THIRD_PARTY.md`。
