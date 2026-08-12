---
domain: peopleperhour.com
aliases: [www.peopleperhour.com]
updated: 2026-08-08
access: ok
---

# 平台特征

英国为主的付费任务平台。证据密度低——本轮 214 条里绝大多数是本地服务、建站、
营销、创作类，工具化空间稀薄。**做旁证可以，不值得当主力信源。**

# 有效模式

```
https://www.peopleperhour.com/freelance-jobs                 # 首页
https://www.peopleperhour.com/freelance-jobs?page=<N>        # 分页
https://www.peopleperhour.com/freelance-jobs/<category>      # 分类
```

常用分类：`data`、`business`、`technology-programming`、`design`、`writing-translation`、
`video-photo-image`、`music-audio`、`marketing-branding-sales`、`social-media`。

# 已知陷阱

- **卡片没有稳定的 class 名**（class 是编译后的哈希，如 `filters__form⤍Filters⤚3RGT-`）。
  用启发式：找含 `/freelance-jobs/` 链接的最近祖先，按 innerText 长度（120-1600 字符）过滤。
  `guru_pph.py` 的 `PPH_JS` 已封装这个启发式。
- 直接按 class 选择器抓会抓到筛选面板而不是职位卡片。
- 不同分类页会返回重复条目，需按链接去重。
