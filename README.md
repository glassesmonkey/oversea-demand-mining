# oversea-demand-mining

海外需求挖掘 skill：采集并保存来源词表，按 SIM 规模做粗筛，再用 SEM 补意图和完整 SERP，交付可追溯的候选建议。

默认分工：

**SIM 网站词表 → 本地任务粗筛 → SIM 规模门槛 → 词簇精筛 → SEM 只补意图/完整 SERP → 候选卡。**

SIM = Similarweb（镜像 `sim.3ue.co`）；SEM = Semrush（镜像 `sem.3ue.co`）。
SaaS 核心词以 SIM「规模」至少 3000 为硬门槛。重叠字段以 SIM 为准；SEM 不回填规模、点击量或 SW-KD。

完整边界、筛选规则和命令见 [SKILL.md](./SKILL.md)、[增长榜与关键词流水线](./references/growth-list-keyword-pipeline.md)、[筛选规则](./references/screening-rules.md)。

## 安装

```bash
git clone https://github.com/glassesmonkey/oversea-demand-mining.git
mkdir -p ~/.codex/skills ~/.claude/skills ~/.grok/skills
ln -s "$(pwd)/oversea-demand-mining" ~/.codex/skills/oversea-demand-mining
ln -s ~/.codex/skills/oversea-demand-mining ~/.claude/skills/oversea-demand-mining
ln -s ~/.codex/skills/oversea-demand-mining ~/.grok/skills/oversea-demand-mining
```

也可以直接把仓库克隆到 `~/.codex/skills/oversea-demand-mining`，再给 Claude / Grok 建同样的符号链接。

## 配置

真实密钥保存在 skill 包外，不进入 Git：

```bash
mkdir -p ~/.config/oversea-demand-mining
cp config.example.toml ~/.config/oversea-demand-mining/config.toml
```

然后填写 `web_cafe_kd_token`（哥飞 KD）。`capsolver_api_key` 可留空。可选 `similarweb_base_url`、`proxy_server`、`cdp_port`。

## 常用入口

```bash
python3 scripts/check_deps.py
python3 scripts/website_keywords.py --help
python3 scripts/source_keywords.py --help
python3 scripts/sem_keywords.py --help
```

查询结果和原始证据写到调用方研究包，不写回本仓库。

## 验证

```bash
python3 scripts/check_deps.py
python3 -m unittest discover -s tests -v
```
